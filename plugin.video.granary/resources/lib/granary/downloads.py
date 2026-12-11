"""Downloads: Silo's managed (device) downloads, saved to a folder Kodi can
write to, and played from there, also when the server can't be reached.

The plugin registers a download with Silo (POST /downloads) and records it
in downloads.json. The background service then waits for the file to be
ready (Silo may first have to convert it), fetches it with resume support,
fetches its external subtitles next to it, and reports "completed" back.
Watching a downloaded file reports progress to Silo afterwards (and later,
if the server can't be reached then).
"""

import datetime
import json
import os
import re
import threading
import time

import xbmc
import xbmcgui
import xbmcvfs

from granary import kodiutils as ku
from granary import playback as pb
from granary.api import SiloError

INDEX = "downloads.json"
CAP_MAX_AGE = 6 * 3600          # re-read Silo's download capability after this
POLL_SECONDS = 15               # registry poll while something is in progress
WAKE_PROP = "granary.downloads.wake"
CHUNK = 1024 * 1024
DONE = "completed"
QUALITY_NAMES = {"original": "Original quality"}


# ------------------------------------------------------------------ index
class Index(object):
    """downloads.json: {download id: entry}. The plugin and the service both
    write it, so every change is load-modify-save under a lock file."""

    def __init__(self):
        self.path = os.path.join(ku.profile_dir(), INDEX)
        self.lock_path = self.path + ".lock"

    def _lock(self):
        for _ in range(100):
            try:
                os.close(os.open(self.lock_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
                return
            except FileExistsError:
                try:
                    if time.time() - os.path.getmtime(self.lock_path) > 30:
                        os.remove(self.lock_path)   # left by a process that died
                        continue
                except OSError:
                    continue
                time.sleep(0.05)
        raise RuntimeError("downloads index is locked")

    def _unlock(self):
        try:
            os.remove(self.lock_path)
        except OSError:
            pass

    def read(self):
        try:
            with open(self.path, encoding="utf-8") as fh:
                data = json.load(fh)
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def change(self, fn):
        """Apply fn(entries) and save; returns fn's result."""
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        self._lock()
        try:
            entries = self.read()
            result = fn(entries)
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as fh:
                json.dump(entries, fh)
            os.replace(tmp, self.path)
            return result
        finally:
            self._unlock()

    def update(self, download_id, **fields):
        def fn(entries):
            if download_id in entries:
                entries[download_id].update(fields)
                return True
            return False
        return self.change(fn)

    def remove(self, download_id):
        return self.change(lambda entries: entries.pop(download_id, None))


def now_iso():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.") + "%03dZ" % (
        int(time.time() * 1000) % 1000)


def wake_service():
    xbmcgui.Window(10000).setProperty(WAKE_PROP, str(time.time()))


# ------------------------------------------------------------------ capability
def capability(client, refresh=False):
    st = client.state
    cap = st.get("downloads_cap") or {}
    if refresh or not cap or time.time() - cap.get("at", 0) > CAP_MAX_AGE \
            or cap.get("profile") != st.get("profile_id"):
        try:
            raw = client.download_capability()
        except SiloError as exc:
            ku.debug("download capability: %s" % exc)
            return cap
        cap = {
            "at": time.time(), "profile": st.get("profile_id"),
            "allowed": bool(raw.get("enabled") and raw.get("allowed") and raw.get("quality_presets")),
            "options": raw.get("quality_options") or [{"preset": p} for p in raw.get("quality_presets") or []],
            "file_delivery": bool(raw.get("file_delivery", True)),
        }
        st.update(downloads_cap=cap)
    return cap


def allowed_cached(state):
    """Whether to offer Download in menus, without asking the server."""
    return bool((state.get("downloads_cap") or {}).get("allowed"))


def quality_label(opt):
    preset = opt.get("preset") or ""
    if preset == "original":
        return "Original quality", "the file as it is on the server"
    kbps = opt.get("bitrate_kbps")
    label = "%g Mbps" % (kbps / 1000.0) if kbps else preset
    height = opt.get("max_height")
    return "Converted, %s" % label, ("up to %dp · smaller file, Silo converts it first" % height) if height \
        else "smaller file, Silo converts it first"


def device_caps():
    """What this Kodi plays, as download creation wants it (flat lists)."""
    video = list(pb.VIDEO_CODECS) + (["av1"] if ku.setting_bool("av1") else [])
    return {
        "codecs_video": video,
        "codecs_audio": list(pb.AUDIO_CODECS),
        "containers": list(pb.CONTAINERS),
        "max_resolution": ku.max_resolution() or "2160p",
        "hdr": bool(ku.setting_bool("hdr")),
    }


# ------------------------------------------------------------------ folder
def download_folder(ask=True):
    folder = ku.setting("download_path")
    if folder or not ask:
        return folder
    folder = xbmcgui.Dialog().browse(3, "Download to which folder?", "files")
    if folder:
        ku.set_setting("download_path", folder)
    return folder


def _is_local(path):
    return os.path.isdir(os.path.dirname(xbmcvfs.translatePath(path)) or "/")


def _join(folder, name):
    sep = "\\" if "\\" in folder and "/" not in folder else "/"
    return folder.rstrip("/\\") + sep + name


SAFE = re.compile(r'[\\/:*?"<>|\x00-\x1f]+')


def safe_name(name):
    name = SAFE.sub(" ", name or "").strip(" .")
    return re.sub(r"\s+", " ", name)[:180] or "download"


def filename_from_headers(headers, fallback):
    cd = headers.get("Content-Disposition") or ""
    m = re.search(r"filename\*=(?:UTF-8|utf-8)''([^;]+)", cd)
    if m:
        from urllib.parse import unquote
        return safe_name(unquote(m.group(1)))
    m = re.search(r'filename="?([^";]+)"?', cd)
    return safe_name(m.group(1)) if m else safe_name(fallback)


# ------------------------------------------------------------------ titles
def title_of(item):
    t = item.get("type")
    title = item.get("title") or "?"
    if t == "episode":
        s, e = item.get("season_number"), item.get("episode_number")
        code = "S%02dE%02d" % (int(s), int(e)) if s is not None and e is not None else ""
        return " - ".join(x for x in (item.get("series_title") or "", code, title) if x)
    year = item.get("year")
    return "%s (%s)" % (title, year) if year and t == "movie" else title


KEEP = ("content_id", "type", "title", "year", "overview", "series_title", "series_id", "season_number",
        "episode_number", "poster_url", "backdrop_url", "still_url", "series_poster_url",
        "series_backdrop_url", "logo_url", "genres", "content_rating", "release_date", "air_date",
        "duration_seconds", "runtime", "overlay_summary", "studios", "tmdb_id", "imdb_id")


def snapshot(detail):
    """What the Downloads list needs to show an entry, also offline."""
    return {k: detail[k] for k in KEEP if detail.get(k) not in (None, "", [])}


# ------------------------------------------------------------------ plugin side
def add(client, content_id):
    """Context menu "Download...": choose edition, version and quality, then
    register the download with Silo. The service does the rest."""
    from granary import player
    cap = capability(client, refresh=True)
    if not cap.get("allowed"):
        ku.error("Downloads are not allowed for this account on your Silo server")
        return
    try:
        detail = client.item(content_id, image_size=ku.image_size())
    except SiloError as exc:
        ku.error(exc.friendly)
        return
    if detail.get("type") not in ("movie", "episode"):
        ku.error("Only films and episodes can be downloaded")
        return
    eds = pb.editions(detail)
    if not eds:
        ku.error("No file to download for this item")
        return
    edition = player.choose_edition(detail, eds, True)
    if edition is None:
        return
    version = player.choose_file(detail, edition, True, None)
    if version is None:
        return
    options = cap.get("options") or [{"preset": "original"}]
    if len(options) > 1:
        rows = []
        for opt in options:
            label, label2 = quality_label(opt)
            if opt.get("preset") == "original" and version.get("file_size"):
                label2 = "%s · %s" % (pb.human_size(version["file_size"]), label2)
            rows.append((label, label2))
        idx = player._select("Download quality", rows, 0)
        if idx < 0:
            return
        quality = options[idx].get("preset") or "original"
    else:
        quality = options[0].get("preset") or "original"
    folder = download_folder()
    if not folder:
        return

    episode = detail.get("type") == "episode"
    body = {
        "content_id": detail.get("series_id") if episode else detail.get("content_id"),
        "media_file_id": str(version["file_id"]),
        "quality": quality,
        "caps": device_caps(),
        "expected_revision": 0,
    }
    if episode:
        body["episode_id"] = detail.get("content_id")
    try:
        resp = client.create_download(body)
    except SiloError as exc:
        if exc.status != 409:
            ku.error("Download failed: %s" % exc.friendly)
            return
        # This Kodi already has an entry for the title: replace it.
        existing = _find_remote(client, detail.get("content_id"))
        if not existing:
            ku.error("Download failed: %s" % exc.friendly)
            return
        if existing["id"] in Index().read() and Index().read()[existing["id"]].get("status") == DONE \
                and not xbmcgui.Dialog().yesno(ku.NAME, "%s is already downloaded. Download it again?"
                                               % title_of(detail)):
            return
        body.update(expected_revision=int(existing.get("revision") or 1), expected_download_id=existing["id"])
        try:
            resp = client.create_download(body)
        except SiloError as exc2:
            ku.error("Download failed: %s" % exc2.friendly)
            return
    rows = resp.get("items") or []
    if not rows:
        skipped = resp.get("skipped") or [{}]
        ku.error("Silo did not accept the download (%s)" % (skipped[0].get("reason") or "no reason given"))
        return
    row = rows[0]
    entry = {
        "id": row["id"], "play_id": detail.get("content_id"), "item": snapshot(detail),
        "title": title_of(detail), "media_file_id": row.get("media_file_id"),
        "quality": quality, "revision": row.get("revision") or 1, "status": row.get("status") or "preparing",
        "size": row.get("file_size") or version.get("file_size") or 0, "bytes": 0, "folder": folder,
        "path": "", "added": time.time(), "version": pb.version_label(version),
    }

    def put(entries):
        old = entries.get(row["id"])
        if old and old.get("path") and old.get("revision") != entry["revision"]:
            _remove_files(old)
        entries[row["id"]] = entry
    Index().change(put)
    wake_service()
    if entry["status"] == "preparing":
        ku.notify("Added to Downloads: Silo is preparing %s" % entry["title"])
    else:
        ku.notify("Downloading %s" % entry["title"])


def _find_remote(client, play_id):
    try:
        for row in client.list_downloads():
            if play_id in (row.get("episode_id"), row.get("content_id")):
                return row
    except SiloError:
        pass
    return None


def _remove_files(entry):
    path = entry.get("path")
    if not path:
        return
    for p in [path, path + ".part"] + list(entry.get("subtitles") or []):
        try:
            if xbmcvfs.exists(p):
                xbmcvfs.delete(p)
        except Exception:  # noqa: BLE001
            pass


def delete(client, download_id, ask=True):
    entry = Index().read().get(download_id)
    if not entry:
        return
    if ask and not xbmcgui.Dialog().yesno(ku.NAME, "Delete the download of %s?" % entry.get("title")):
        return
    Index().remove(download_id)      # the worker notices and stops a transfer
    _remove_files(entry)
    try:
        client.delete_download(download_id)
    except SiloError as exc:
        if exc.status not in (404,):
            ku.log("could not delete download %s on the server: %s" % (download_id, exc))
    ku.notify("Deleted %s" % entry.get("title"))


def status_text(entry):
    st = entry.get("status")
    if st == DONE:
        return ""
    if st == "preparing":
        prep = entry.get("preparation") or {}
        if prep.get("state") == "running" and prep.get("progress") is not None:
            return "Silo is converting: %d%%" % int(float(prep["progress"]) * 100)
        if prep.get("state") == "queued" and prep.get("queue_position"):
            return "Waiting on the server (number %d in line)" % int(prep["queue_position"])
        return "Silo is preparing the file"
    if st == "failed":
        return "Failed: %s" % (entry.get("error") or "Silo could not prepare the file")
    if entry.get("bytes") and entry.get("size"):
        pct = min(99, int(100.0 * entry["bytes"] / entry["size"]))
        return "Downloading: %d%% of %s" % (pct, pb.human_size(entry["size"]))
    return "Waiting to download" + (" (paused while you watch)" if entry.get("paused") else "")


def play(handle, client, download_id, kodi_resume=None):
    import xbmcplugin
    from granary import items, player
    entry = Index().read().get(download_id)
    if not entry or entry.get("status") != DONE or not xbmcvfs.exists(entry.get("path") or ""):
        ku.error("This download is not on this Kodi (any more)")
        xbmcplugin.setResolvedUrl(handle, False, xbmcgui.ListItem(offscreen=True))
        return
    item = dict(entry.get("item") or {})
    # The resume point: Silo's when the server answers, else the last one
    # recorded here.
    detail = {"position_seconds": entry.get("position") or 0, "user_data": {}}
    try:
        client.timeout = 6
        fresh = client.item(entry["play_id"], image_size=ku.image_size())
        detail = fresh
    except Exception as exc:  # noqa: BLE001 - offline is fine
        ku.log("playing download offline (%s)" % exc)
    position = player.resume_position(detail, None, kodi_resume)
    if position is None:
        xbmcplugin.setResolvedUrl(handle, False, xbmcgui.ListItem(offscreen=True))
        return
    built = items.build(item, client, cc=False)
    li = built[1] if built else xbmcgui.ListItem(entry.get("title") or "", offscreen=True)
    li.setPath(entry["path"])
    duration = float(item.get("duration_seconds") or (item.get("runtime") or 0) * 60 or 0)
    tag = li.getVideoInfoTag()
    if position > 0:
        li.setProperty("StartOffset", "%.3f" % position)
    if kodi_resume and position > 0:
        tag.setResumePoint(position, duration or position + 1)
    else:
        tag.setResumePoint(0.0, 0.0)
    from granary import player
    ku.set_pending({"local": True, "download_id": download_id, "content_id": entry["play_id"],
                    "url": entry["path"], "duration": duration, "expected_start": position,
                    "media_type": item.get("type"), "trakt": player.scrobble_info(item)})
    xbmcplugin.setResolvedUrl(handle, True, li)


# ------------------------------------------------------------------ offline progress
PROGRESS_QUEUE = "progress-queue.json"


def queue_progress(content_id, position, duration, download_id=None, client=None):
    """Record where a downloaded file was left, send it to Silo now if it
    answers, otherwise keep it for later."""
    if download_id:
        try:
            Index().update(download_id, position=float(position))
        except RuntimeError:
            pass
    path = os.path.join(ku.profile_dir(), PROGRESS_QUEUE)
    try:
        with open(path, encoding="utf-8") as fh:
            queue = json.load(fh)
    except (OSError, ValueError):
        queue = []
    queue = [q for q in queue if q.get("media_item_id") != content_id]
    queue.append({"media_item_id": content_id, "position_ms": int(max(position, 0) * 1000),
                  "duration_ms": int(max(duration, 0) * 1000), "updated_at": now_iso()})
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(queue, fh)
    flush_progress(client)


def flush_progress(client=None):
    path = os.path.join(ku.profile_dir(), PROGRESS_QUEUE)
    try:
        with open(path, encoding="utf-8") as fh:
            queue = json.load(fh)
    except (OSError, ValueError):
        return
    if not queue:
        return
    try:
        client = client or ku.client()
        if not client.state.signed_in:
            return
        client.sync_progress(queue)
    except SiloError as exc:
        ku.debug("progress kept for later: %s" % exc)
        return
    ku.log("sent %d offline progress update(s) to Silo" % len(queue))
    try:
        os.remove(path)
    except OSError:
        pass


# ------------------------------------------------------------------ service side
class Worker(threading.Thread):
    """Runs in the service: follows the registry, fetches ready files."""

    def __init__(self, monitor, player):
        super(Worker, self).__init__(name="granary-downloads")
        self.daemon = True
        self.monitor = monitor
        self.player = player
        self.index = Index()
        self.last_wake = ""
        self.last_poll = 0.0
        self.last_full_check = 0.0

    def run(self):
        self.monitor.waitForAbort(10)    # let Kodi finish starting
        while not self.monitor.abortRequested():
            try:
                self.step()
            except Exception as exc:  # noqa: BLE001 - never let the worker die
                ku.log("downloads: %s" % exc)
            for _ in range(POLL_SECONDS):
                if self.monitor.waitForAbort(1) or self._woken():
                    break

    def _woken(self):
        w = xbmcgui.Window(10000).getProperty(WAKE_PROP)
        if w and w != self.last_wake:
            self.last_wake = w
            return True
        return False

    def watching(self):
        try:
            return self.player.isPlayingVideo()
        except RuntimeError:
            return False

    def step(self):
        entries = self.index.read()
        open_ = [e for e in entries.values() if e.get("status") not in (DONE, "failed")]
        hourly = time.time() - self.last_full_check > 3600
        if not open_ and not (entries and hourly):
            return
        client = ku.client()
        if not client.state.signed_in:
            return
        flush_progress(client)
        try:
            remote = {r["id"]: r for r in client.list_downloads()}
        except SiloError as exc:
            ku.debug("downloads: registry not reachable: %s" % exc)
            return
        self.last_full_check = time.time()
        for e in list(entries.values()):
            r = remote.get(e["id"])
            if r is None:
                continue
            if r.get("status") == "revoked":
                self.index.remove(e["id"])
                _remove_files(e)
                try:
                    client.delete_download(e["id"])
                except SiloError:
                    pass
                ku.notify("Your Silo server removed the download of %s" % e.get("title"))
                continue
            if e.get("status") == DONE:
                if int(r.get("revision") or 1) != int(e.get("revision") or 1):
                    # Silo replaced the file: fetch the new one.
                    _remove_files(e)
                    self.index.update(e["id"], status=r.get("status"), revision=r.get("revision"),
                                      bytes=0, path="", size=r.get("file_size") or 0)
                continue
            fields = {"preparation": r.get("preparation"), "revision": r.get("revision") or e.get("revision")}
            if r.get("status") in ("preparing", "ready", "failed"):
                fields["status"] = r["status"]
            if r.get("file_size"):
                fields["size"] = r["file_size"]
            self.index.update(e["id"], **fields)
        for e in self.index.read().values():
            if e.get("status") in ("ready", "downloading"):
                if self.watching():
                    self.index.update(e["id"], paused=True)
                    return
                self.transfer(client, e)
                return

    def transfer(self, client, e):
        did = e["id"]
        self.index.update(did, status="downloading", paused=False)
        try:
            client.report_download(did, "downloading", e.get("revision") or 1, now_iso())
        except SiloError as exc:
            ku.debug("downloads: report downloading: %s" % exc)
        path = e.get("path")
        local = _is_local(e.get("folder") or "")
        offset = 0
        if path and local:
            part = xbmcvfs.translatePath(path + ".part")
            offset = os.path.getsize(part) if os.path.exists(part) else 0
        try:
            resp = client.open_download(did, offset)
        except SiloError as exc:
            if exc.code == "prepared_file_expired":
                try:
                    client.prepare_download(did)
                except SiloError:
                    pass
                self.index.update(did, status="preparing")
            elif exc.status in (404, 409):
                self.index.update(did, status="failed", error=exc.friendly)
            else:
                self.index.update(did, status="ready")
                ku.log("downloads: %s will be retried: %s" % (e.get("title"), exc))
            return
        if not path:
            name = filename_from_headers(resp.headers, e.get("title") or did)
            if "." not in name[-6:]:
                name += ".mkv"
            path = _join(e["folder"], name)
            self.index.update(did, path=path)
        if resp.status == 200:
            offset = 0
        length = int(resp.headers.get("Content-Length") or 0)
        total = offset + length if length else int(e.get("size") or 0)
        ku.log("downloads: fetching %s to %s from byte %d of %d" % (e.get("title"), path, offset, total))
        if not offset:
            ku.notify("Downloading %s" % e.get("title"))
        part = path + ".part"
        done = offset
        last_save = time.time()
        stopped = None
        try:
            if local:
                fh = open(xbmcvfs.translatePath(part), "ab" if offset else "wb")
            else:
                fh = xbmcvfs.File(part, "w")
            try:
                while True:
                    chunk = resp.read(CHUNK)
                    if not chunk:
                        break
                    fh.write(chunk)
                    done += len(chunk)
                    if time.time() - last_save > 3:
                        last_save = time.time()
                        if e["id"] not in self.index.read():
                            stopped = "deleted"
                            break
                        self.index.update(did, bytes=done, size=total)
                        if self.monitor.abortRequested():
                            stopped = "kodi"
                            break
                        if self.watching():
                            stopped = "watching"
                            break
            finally:
                fh.close()
                resp.close()
        except (OSError, IOError) as exc:
            ku.log("downloads: transfer of %s interrupted: %s" % (e.get("title"), exc))
            self.index.update(did, status="ready", bytes=done)
            return
        if stopped == "deleted":
            _remove_files({"path": path})
            return
        if stopped:
            self.index.update(did, status="ready", bytes=done, paused=stopped == "watching")
            if not local:
                xbmcvfs.delete(part)            # no resume on network folders
                self.index.update(did, bytes=0)
            return
        if total and done < total:
            self.index.update(did, status="ready", bytes=done)
            return
        if xbmcvfs.exists(path):
            xbmcvfs.delete(path)
        if not xbmcvfs.rename(part, path):
            xbmcvfs.copy(part, path)
            xbmcvfs.delete(part)
        subs = self.fetch_subtitles(client, e, path)
        self.index.update(did, status=DONE, bytes=done, size=done, subtitles=subs, finished=time.time())
        try:
            client.report_download(did, "completed", e.get("revision") or 1, now_iso())
        except SiloError as exc:
            ku.log("downloads: report completed: %s" % exc)
        ku.notify("Downloaded %s" % e.get("title"))

    def fetch_subtitles(self, client, e, path):
        """External subtitle files go next to the video, named so Kodi finds
        them: <video name>.<language>[.forced].<format>."""
        saved = []
        try:
            manifest = client.download_manifest(e["id"])
        except SiloError as exc:
            ku.debug("downloads: manifest: %s" % exc)
            return saved
        base = path.rsplit(".", 1)[0]
        for n, sub in enumerate(manifest.get("subtitles") or []):
            if not sub.get("external") or not sub.get("fetch_url"):
                continue
            lang = safe_name(sub.get("language") or "und").replace(" ", "")
            fmt = safe_name(sub.get("format") or "srt").replace(" ", "")
            name = "%s.%s%s%s.%s" % (base, lang, ".forced" if sub.get("forced") else "",
                                     ".%d" % n if any(s.startswith("%s.%s." % (base, lang)) for s in saved) else "",
                                     fmt)
            try:
                data = client.fetch(client.absolute(sub["fetch_url"]))
                fh = xbmcvfs.File(name, "w")
                fh.write(bytearray(data))
                fh.close()
                saved.append(name)
            except Exception as exc:  # noqa: BLE001
                ku.log("downloads: subtitle %s: %s" % (sub.get("language"), exc))
        return saved
