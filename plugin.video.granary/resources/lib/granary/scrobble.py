"""Scrobbling to Trakt: what you watch in Granary shows on Trakt as you
watch it (start, pause, stop with the position), and counts as watched at
the end (Trakt's 80%, or Granary's end-credits rule).

Every call goes through one background thread, so Trakt never holds up
playback. A stop that can't be sent (no internet, Trakt down) is kept on
the device and sent when Trakt answers again; a finished film or episode is
then added to the history with the time it was really watched. Starts and
pauses that fail are dropped: they're only "watching now".

Titles are named to Trakt by their ids (TMDB, IMDb, TVDB; an episode by its
series' ids and its season and number), or else by title and year.
"""

import json
import os
import queue
import threading
import time

from granary import kodiutils as ku
from granary import trakt

WATCHED_AT = 80.0           # Trakt counts a play from 80%
KEEP_FOR = 7 * 86400        # unsent stops older than this are dropped
RETRY_EVERY = 120           # seconds between tries to send saved stops
QUEUE_FILE = "trakt_scrobble_queue.json"


def notify(msg):
    """Settings > Trakt > Notify when scrobbling (off by default)."""
    if ku.setting_bool("trakt_scrobble_notify", False):
        ku.trakt_notify("Trakt: " + msg, ms=3000)


def enabled():
    if not ku.setting_bool("trakt_scrobble", True):
        return False
    try:
        from granary import traktui
        return traktui.in_use() and traktui.tokens().signed_in
    except Exception:  # noqa: BLE001
        return False


def _now_iso():
    return time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime())


def _ids(item, prefix=""):
    out = {}
    for k in ("tmdb", "imdb", "tvdb"):
        v = item.get(prefix + k + "_id")
        if v in (None, "", 0):
            continue
        if k == "imdb":
            out[k] = str(v)
        else:
            try:
                out[k] = int(v)
            except (TypeError, ValueError):
                continue
    return out


def media_of(info, silo=None, cache=None):
    """The Trakt body naming what played: {"movie": ...} or {"show": ...,
    "episode": ...}. `info` is what the playback record carries; an
    episode's series ids are read from Silo (once per series). None when it
    can't be named."""
    cache = cache if cache is not None else {}
    if info.get("media_type") == "movie":
        ids = info.get("ids") or {}
        movie = {"ids": ids} if ids else {}
        if info.get("title"):
            movie["title"] = info["title"]
        if info.get("year"):
            movie["year"] = int(info["year"])
        return {"movie": movie} if (ids or info.get("title")) else None
    if info.get("media_type") == "episode":
        season, number = info.get("season"), info.get("episode")
        if season is None or number is None:
            return None
        sid = info.get("series_id")
        series = cache.get(sid)
        if series is None and sid and silo is not None:
            try:
                series = silo.item(sid, image_size="small") or {}
            except Exception:  # noqa: BLE001 - offline: name it by title only
                series = None
            if series is not None:
                cache[sid] = series
        show = {}
        ids = _ids(series or {})
        if ids:
            show["ids"] = ids
        title = (series or {}).get("title") or info.get("series_title")
        if title:
            show["title"] = title
        year = (series or {}).get("year")
        if year:
            show["year"] = int(year)
        if not show:
            return None
        return {"show": show, "episode": {"season": int(season), "number": int(number)}}
    return None


def info_from_detail(detail):
    """What the playback record keeps for scrobbling, from Silo's detail."""
    t = detail.get("type")
    if t == "movie":
        return {"media_type": "movie", "ids": _ids(detail), "title": detail.get("title"),
                "year": detail.get("year")}
    if t == "episode":
        return {"media_type": "episode", "series_id": detail.get("series_id"),
                "series_title": detail.get("series_title"), "season": detail.get("season_number"),
                "episode": detail.get("episode_number")}
    return None


class Scrobbler(object):
    """One background thread sending scrobbles in order."""

    def __init__(self, client_factory=None, silo_factory=None, folder=None, log=None):
        self.jobs = queue.Queue()
        self.client_factory = client_factory or self._trakt
        self.silo_factory = silo_factory or ku.client
        self.folder = folder or ku.profile_dir()
        self.log = log or ku.log
        self.series = {}
        self.last_retry = 0.0
        self.lock = threading.Lock()
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    @staticmethod
    def _trakt():
        from granary import traktui
        return traktui.client()

    # -- events from the player (never block)
    def start(self, info, progress):
        self.jobs.put(("start", info, progress, _now_iso()))

    def pause(self, info, progress):
        self.jobs.put(("pause", info, progress, _now_iso()))

    def stop(self, info, progress):
        self.jobs.put(("stop", info, progress, _now_iso()))

    def retry_saved(self):
        """Called by the service loop: send saved stops, at most every
        RETRY_EVERY seconds."""
        if time.time() - self.last_retry < RETRY_EVERY or not self._saved():
            return
        self.last_retry = time.time()
        self.jobs.put(("retry", None, None, None))

    def wait(self, timeout=5.0):
        """Tests: until the queue is empty."""
        end = time.time() + timeout
        while (not self.jobs.empty() or getattr(self, "busy", False)) and time.time() < end:
            time.sleep(0.02)

    # -- the thread
    def _run(self):
        while True:
            job = self.jobs.get()
            self.busy = True
            try:
                if job[0] == "retry":
                    self._send_saved()
                else:
                    self._send(*job)
            except Exception as exc:  # noqa: BLE001 - never stop the thread
                self.log("trakt scrobble failed: %s" % exc)
            finally:
                self.busy = False

    def _send(self, action, info, progress, at):
        media = media_of(info, self._silo(), self.series)
        what = self._what(info)
        if not media:
            self.log("trakt scrobble %s skipped: can't name %s" % (action, what))
            return
        progress = max(0.0, min(100.0, float(progress or 0)))
        body = dict(media, progress=round(progress, 2), app_version=ku.version())
        try:
            reply = self.client_factory().call("POST", "/scrobble/%s" % action, body) or {}
        except trakt.TraktError as exc:
            if exc.status == 409:              # already scrobbled in the last hour
                self.log("trakt scrobble %s: %s already scrobbled" % (action, what))
                return
            if exc.status == 404:
                self.log("trakt scrobble %s: Trakt doesn't know %s" % (action, what))
                return
            self.log("trakt scrobble %s failed for %s at %.0f%%: %s" % (action, what, progress, exc.friendly))
            if action == "stop" and exc.status in (0, 429, 500, 502, 503, 504, 520, 521, 522):
                self._save({"info": info, "progress": progress, "at": at})
                notify("Couldn't reach Trakt: kept to send later")
            return
        except trakt.NotConfigured:
            return
        self.log("trakt scrobble %s: %s at %.0f%% (%s)" % (action, what, progress, reply.get("action") or "ok"))
        if action == "start":
            notify("Watching %s" % self._name(info))
        elif action == "stop":
            notify("%s %s" % (self._name(info), "watched" if reply.get("action") == "scrobble"
                                                else "saved at %.0f%%" % progress))
        if action == "stop" and progress >= WATCHED_AT:
            self._watched_changed()

    def _send_saved(self):
        saved = self._saved()
        keep = []
        now = time.time()
        for entry in saved:
            if now - entry.get("saved", now) > KEEP_FOR:
                self.log("trakt: dropped an unsent scrobble older than a week (%s)" % self._what(entry["info"]))
                continue
            try:
                self._send_late(entry)
            except trakt.TraktError as exc:
                if exc.status in (0, 429) or exc.status >= 500:
                    keep.append(entry)
                    continue
                self.log("trakt late scrobble dropped (%s): %s" % (self._what(entry["info"]), exc.friendly))
        self._write(keep)

    def _send_late(self, entry):
        """A stop that couldn't be sent at the time. Watched: added to the
        history at the time it ended. Part way: sent as a stop now, which
        keeps the position for Trakt's Continue Watching."""
        media = media_of(entry["info"], self._silo(), self.series)
        what = self._what(entry["info"])
        if not media:
            return
        tc = self.client_factory()
        if entry["progress"] >= WATCHED_AT:
            if "movie" in media:
                body = {"movies": [dict(media["movie"], watched_at=entry["at"])]}
            else:
                ep = media["episode"]
                body = {"shows": [dict(media["show"], seasons=[{"number": ep["season"], "episodes": [
                    {"number": ep["number"], "watched_at": entry["at"]}]}])]}
            tc.call("POST", "/sync/history", body)
            self.log("trakt: %s added to history (watched %s, sent late)" % (what, entry["at"]))
            self._watched_changed()
        else:
            tc.call("POST", "/scrobble/stop", dict(media, progress=round(entry["progress"], 2), app_version=ku.version()))
            self.log("trakt: %s stopped at %.0f%% (sent late)" % (what, entry["progress"]))

    # -- helpers
    def _silo(self):
        try:
            return self.silo_factory()
        except Exception:  # noqa: BLE001
            return None

    @staticmethod
    def _name(info):
        info = info or {}
        if info.get("media_type") == "episode":
            return "%s %sx%02d" % (info.get("series_title") or "?", info.get("season"), int(info.get("episode") or 0))
        return info.get("title") or "?"

    @staticmethod
    def _what(info):
        info = info or {}
        if info.get("media_type") == "episode":
            return "%s %sx%02d" % (info.get("series_title") or "?", info.get("season"), int(info.get("episode") or 0))
        return "'%s' (%s)" % (info.get("title") or "?", info.get("year") or "?")

    def _path(self):
        return os.path.join(self.folder, QUEUE_FILE)

    def _saved(self):
        try:
            with open(self._path(), "r") as fh:
                return json.load(fh) or []
        except (IOError, OSError, ValueError):
            return []

    def _write(self, entries):
        with self.lock:
            try:
                if not entries:
                    if os.path.exists(self._path()):
                        os.remove(self._path())
                    return
                with open(self._path() + ".tmp", "w") as fh:
                    json.dump(entries, fh)
                os.replace(self._path() + ".tmp", self._path())
            except (IOError, OSError) as exc:
                self.log("trakt queue not saved: %s" % exc)

    def _save(self, entry):
        entry["saved"] = time.time()
        self._write(self._saved() + [entry])
        self.log("trakt: kept the scrobble to send when Trakt answers again")

    @staticmethod
    def _watched_changed():
        """The watched tick: read the history again on the next list."""
        try:
            from granary import traktwatched
            traktwatched.forget()
        except Exception:  # noqa: BLE001
            pass


def has_saved():
    return os.path.exists(os.path.join(ku.profile_dir(), QUEUE_FILE))


def progress_of(position, duration):
    if not duration:
        return 0.0
    return 100.0 * float(position) / float(duration)


def other_scrobbler():
    """script.trakt's scrobbling: None when it isn't installed, else
    {"movies": bool, "episodes": bool} (its settings scrobble_movie and
    scrobble_episode, both on by default)."""
    try:
        import xbmcaddon
        other = xbmcaddon.Addon("script.trakt")
    except Exception:  # noqa: BLE001 - not installed
        return None
    return {"movies": (other.getSetting("scrobble_movie") or "true") == "true",
            "episodes": (other.getSetting("scrobble_episode") or "true") == "true"}


MESSAGE = ("Granary now scrobbles what you watch to Trakt. The Trakt add-on (script.trakt) does too. To avoid "
           "counting each play twice, turn off scrobbling in its settings (Trakt add-on > Settings > Scrobbling), "
           "or turn off Granary's in Settings > Trakt.")


def warn_other_scrobbler(during_playback=False):
    """Once: script.trakt scrobbles too, which double-counts plays. A
    dialog from the Trakt menu; during playback, a notification."""
    if ku.setting_bool("trakt_double_warned", False):
        return
    status = other_scrobbler()
    if not status or not (status["movies"] or status["episodes"]):
        return
    ku.set_setting("trakt_double_warned", "true")
    if during_playback:
        ku.trakt_notify("The Trakt add-on scrobbles too: turn off its scrobbling (its settings > Scrobbling)", ms=12000)
    else:
        import xbmcgui
        xbmcgui.Dialog().ok("Trakt", MESSAGE)
