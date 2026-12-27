"""The `play` action: choose edition and version, ask about resume, start a
Silo playback session and hand the stream to Kodi."""

import os
import uuid

import xbmc
import xbmcgui
import xbmcplugin

from granary import items
from granary import kodiutils as ku
from granary import playback as pb
from granary import remote
from granary.api import SiloError


def _fail(handle, msg=None):
    if msg:
        ku.error(msg)
    if handle >= 0:
        xbmcplugin.setResolvedUrl(handle, False, xbmcgui.ListItem(offscreen=True))


def _select(heading, rows, preselect=0):
    lis = []
    for label, label2 in rows:
        li = xbmcgui.ListItem(label, label2, offscreen=True)
        lis.append(li)
    return xbmcgui.Dialog().select(heading, lis, preselect=preselect, useDetails=True)


def choose_edition(detail, eds, ask):
    pref = pb.preferred_edition_index(detail, eds)
    if len(eds) < 2 or not ask:
        return eds[pref]
    last_key = (detail.get("user_data") or {}).get("last_edition_key")
    rows = []
    for e in eds:
        res = []
        for f in e["files"]:
            r = pb.RES_LABELS.get(f.get("resolution") or "", f.get("resolution") or "")
            if r not in res:
                res.append(r)
        bits = []
        if e["duration"]:
            bits.append(pb.fmt_duration(e["duration"]))
        bits.append(", ".join(res))
        if last_key and e["key"] == last_key:
            bits.append("last watched")
        rows.append((e["label"], " · ".join(b for b in bits if b)))
    idx = _select("Choose edition", rows, pref)
    return eds[idx] if idx >= 0 else None


def choose_file(detail, edition, ask, max_res):
    files = edition["files"]
    best = pb.pick_file(files, max_res)
    if len(files) < 2 or not ask:
        return best
    last_file = str((detail.get("user_data") or {}).get("last_file_id") or "")
    rows = []
    for f in files:
        extra = []
        if str(f["file_id"]) == last_file:
            extra.append("last played")
        if f.get("bitrate"):
            extra.append("%.1f Mbps" % (float(f["bitrate"]) / 1000.0))
        rows.append((pb.version_label(f), " · ".join(extra)))
    idx = _select("%s: choose version" % edition["label"], rows, files.index(best))
    return files[idx] if idx >= 0 else None


def _same_lang(a, b):
    a, b = pb.lang_key(a), pb.lang_key(b)
    return bool(a) and a == b


def choose_tracks(version, detail, ask_audio=True, ask_subs=True):
    """Audio language / subtitle choice before playback.

    Returns (audio, subtitle, cancelled):
      audio     None (Silo's profile choice) or the audio ordinal within the file
      subtitle  None (profile setting), {"kind": "off"}, {"kind": "embedded", "ord": k},
                or {"kind": "external", "title": ..., "language": ...}
    Audio goes to Silo in the start request; Kodi applies both once playing.
    """
    audio = version.get("audio_tracks") or []
    subs = version.get("subtitle_tracks") or []
    original = detail.get("original_language") or ""
    a_choice = s_choice = None
    if ask_audio and len(audio) > 1:
        pre = version.get("effective_audio_track_index")
        if not isinstance(pre, int) or not 0 <= pre < len(audio):
            pre = 0
        rows = []
        for a in audio:
            codec = pb.AUDIO_NAMES.get((a.get("codec") or "").lower(), (a.get("codec") or "").upper())
            notes = []
            if _same_lang(a.get("language"), original):
                notes.append("original language")
            if a.get("default"):
                notes.append("file default")
            if a.get("title") and pb.lang_name(a.get("language")).lower() not in a["title"].lower():
                notes.append(a["title"])
            rows.append(("%s  ·  %s %s" % (pb.lang_name(a.get("language")), codec,
                                               pb.channels_label(a.get("channels"))),
                         ", ".join(notes)))
        sel = _select("Audio language", rows, pre)
        if sel < 0:
            return None, None, True
        a_choice = sel
    if ask_subs and subs:
        rows = [("Off", "No subtitles")]
        for t in subs:
            flags = [f for f, on in (("forced", t.get("forced")), ("SDH", t.get("hearing_impaired")),
                                     ("external file", t.get("external"))) if on]
            rows.append((pb.lang_name(t.get("language")) + ("  ·  " + t["title"] if t.get("title")
                                                             and not t.get("external") else ""),
                         ", ".join(flags)))
        # Preselect what the profile would show: its subtitle language, else Off.
        pre = 0
        if (detail.get("effective_subtitle_mode") or "off") not in ("off", "none"):
            want = detail.get("effective_subtitle_language")
            for i, t in enumerate(subs):
                if _same_lang(t.get("language"), want) and not t.get("forced"):
                    pre = i + 1
                    break
        sel = _select("Subtitles", rows, pre)
        if sel < 0:
            return None, None, True
        if sel == 0:
            s_choice = {"kind": "off"}
        else:
            chosen = subs[sel - 1]
            if chosen.get("external"):
                # Silo lists external files in the same (catalog) order here and
                # in the playback plan, so their position identifies them. Titles
                # can't: Silo hides a title that is only a file name from
                # non-admin profiles (issue #3).
                externals = [t for t in subs if t.get("external")]
                s_choice = {"kind": "external", "ord": externals.index(chosen),
                            "title": chosen.get("title") or "", "language": chosen.get("language") or ""}
            else:
                embedded = [t for t in subs if not t.get("external")]
                s_choice = {"kind": "embedded", "ord": embedded.index(chosen),
                            "title": chosen.get("title") or "", "language": chosen.get("language") or ""}
    return a_choice, s_choice, False


def plan_subtitle_choice(plan, version):
    """The subtitle Silo selected from the profile's settings, as a choice."""
    mode = plan.get("subtitle_mode")
    if mode == "off":
        return {"kind": "off"}
    if mode not in ("render", "convert"):
        return None  # burn-in or unknown: nothing for Kodi to select
    stream = plan.get("subtitle_stream_index")
    if stream is not None and plan["protocol"] == "http_progressive":
        embedded = [t for t in version.get("subtitle_tracks") or [] if not t.get("external")]
        for k, t in enumerate(embedded):
            if t.get("index") == stream:
                return {"kind": "embedded", "ord": k}
    tid = plan.get("subtitle_track_id")
    for i, sub in enumerate(plan["subtitles"]):
        if tid and sub.get("track_id") == tid:
            return {"kind": "added", "ord": i}
    return None


def subtitle_target(choice, plan):
    """Which of the subtitle files Granary adds (or which embedded stream)
    the choice means. Returns {"mode": "off"|"embedded"|"added", "ord": n}.

    The plan's inventory numbers subtitles in one space: external files
    first, in catalog order (combined_index 0..E-1), then the file's embedded
    streams in container order, then downloaded ones. The version's track
    list uses the same orders, so positions identify a track; titles and
    labels don't (Silo hides file-name titles from non-admin profiles).
    """
    if not choice:
        return None
    if choice["kind"] == "off":
        return {"mode": "off"}
    if choice["kind"] == "added":
        return {"mode": "added", "ord": choice["ord"]}
    added = plan["subtitles"]
    direct = plan["protocol"] == "http_progressive"
    if choice["kind"] == "embedded" and direct:
        return {"mode": "embedded", "ord": choice["ord"]}
    # An external file, or (converted stream) an embedded track sent as a file.
    want_source = "external" if choice["kind"] == "external" else "embedded"
    same_source = sorted([(s.get("combined_index"), i) for i, s in enumerate(added)
                          if s.get("source") == want_source and s.get("combined_index") is not None])
    ord_ = choice.get("ord")
    if ord_ is not None and 0 <= ord_ < len(same_source):
        return {"mode": "added", "ord": same_source[ord_][1]}
    # Last resort: the first file of that source in the chosen language.
    want_lang = pb.lang_key(choice.get("language"))
    for i, s in enumerate(added):
        if s.get("source") == want_source and want_lang and pb.lang_key(s.get("language")) == want_lang:
            return {"mode": "added", "ord": i}
    return None

def download_subtitles(client, subs):
    """Silo's subtitle URLs need the account token, which Kodi does not send,
    so fetch them here and give Kodi local files. Named so Kodi shows the
    language: granary.<n>.<lang>[.forced].vtt"""
    folder = os.path.join(ku.profile_dir(), "subtitles")
    if os.path.isdir(folder):
        for name in os.listdir(folder):
            try:
                os.remove(os.path.join(folder, name))
            except OSError:
                pass
    else:
        os.makedirs(folder)
    out = []
    for i, s in enumerate(subs):
        try:
            data = client.fetch(s["url"])
        except SiloError as exc:
            ku.log("subtitle download failed: %s" % exc)
            break
        lang = (s.get("language") or "und").replace(".", "")[:8]
        ext = "srt" if ".srt" in s["url"].split("?")[0] else "vtt"
        name = "granary.%d.%s%s.%s" % (i, lang, ".forced" if s.get("forced") else "", ext)
        path = os.path.join(folder, name)
        with open(path, "wb") as fh:
            fh.write(data)
        out.append(path)
    return out


def scrobble_info(detail):
    try:
        from granary import scrobble
        return scrobble.info_from_detail(detail)
    except Exception:  # noqa: BLE001 - never stop playback for Trakt
        return None


def resume_position(detail, start_param, kodi_resume=None):
    if start_param is not None:
        try:
            return float(start_param)
        except ValueError:
            return 0.0
    ud = detail.get("user_data") or {}
    pos = float(ud.get("position_seconds") or detail.get("position_seconds") or 0)
    if kodi_resume is not None:
        # Kodi already showed its own "Resume from ..." dialog: don't ask twice.
        return pos if kodi_resume else 0.0
    if pos < 10 or ud.get("played") and not ud.get("is_in_progress"):
        return 0.0
    mode = ku.setting_int("resume_mode", 0)
    if mode == 1:
        return pos
    if mode == 2:
        return 0.0
    choice = xbmcgui.Dialog().contextmenu(["Resume from %s" % pb.fmt_duration(pos), "Play from beginning"])
    if choice < 0:
        return None
    return pos if choice == 0 else 0.0


def stop_orphan(client):
    """Close a Silo session Granary started but Kodi never played (Kodi
    failed to open it, or it was cancelled). Ordinary Silo accounts have a
    limit on simultaneous streams, and a forgotten session counts against
    it until the server times it out."""
    pending = ku.take_pending()
    if not pending or not pending.get("session_id"):
        return
    try:
        client.playback_stop(pending["session_id"], str(uuid.uuid4()))
        ku.log("closed unused session %s" % pending["session_id"])
    except SiloError as exc:
        ku.log("could not close unused session: %s" % exc)


def play(handle, content_id, ask=False, start=None, kodi_resume=None, auto=False, file_id=None,
         audio=None, subs=None):
    """auto: started by Up Next, so no questions: the usual edition, the best
    version, the profile's audio and subtitles, resuming if already begun.
    file_id: play that file (picking up after a lost connection).
    audio, subs: tracks chosen on the phone (see remote.py)."""
    client = ku.client()
    stop_orphan(client)
    try:
        detail = client.item(content_id, image_size=ku.image_size())
    except SiloError as exc:
        return _fail(handle, exc.friendly)

    # A series (or season) plays its next episode.
    if detail.get("type") in ("series", "season") and detail.get("play_content_id"):
        try:
            detail = client.item(detail["play_content_id"], image_size=ku.image_size())
        except SiloError as exc:
            return _fail(handle, exc.friendly)

    eds = pb.editions(detail)
    if not eds:
        return _fail(handle, "No playable file for this item")

    if auto:
        ask = False
    same = None
    if file_id:
        for e in eds:
            for f in e["files"]:
                if str(f.get("file_id")) == str(file_id):
                    same = (e, f)
    if same:
        edition, version = same
    else:
        edition = version = None
    edition = edition or choose_edition(detail, eds, not auto and (ask or ku.setting_int("edition_mode", 0) == 0))
    if edition is None:
        return _fail(handle)
    max_res = ku.max_resolution()
    version = version or choose_file(detail, edition, not auto and (ask or ku.setting_int("version_mode", 0) == 0),
                                     max_res)
    if version is None:
        return _fail(handle)

    audio_choice = remote.audio_choice(version, audio)
    sub_choice = remote.subtitle_choice(version, subs)
    ask_audio = not auto and audio_choice is None and (ask or ku.setting_int("audio_mode", 0) == 1)
    ask_subs = not auto and sub_choice is None and (ask or ku.setting_int("subtitle_mode", 0) == 1)
    if ask_audio or ask_subs:
        asked_audio, asked_sub, cancelled = choose_tracks(version, detail, ask_audio, ask_subs)
        if cancelled:
            return _fail(handle)
        audio_choice = asked_audio if ask_audio else audio_choice
        sub_choice = asked_sub if ask_subs else sub_choice

    if auto and start is None:
        ud = detail.get("user_data") or {}
        in_progress = ud.get("is_in_progress") and float(ud.get("position_seconds") or 0) >= 10
        start = float(ud.get("position_seconds") or 0) if in_progress else 0.0
    position = resume_position(detail, start, kodi_resume)
    if position is None:
        return _fail(handle)
    # A resume point from a longer cut must not overshoot a shorter one.
    if version.get("duration") and position >= float(version["duration"]) - 5:
        position = 0.0

    prefs = {
        "max_resolution": max_res,
        "hdr": ku.setting_bool("hdr"),
        "dolby_vision": ku.setting_bool("dolby_vision"),
        "av1": ku.setting_bool("av1"),
        "allow_transcode": ku.setting_bool("allow_transcode"),
    }

    def start(audio_index=None):
        body = pb.build_start_request(
            version["file_id"], client.state.get("profile_id") or "", prefs,
            start_position=position, audio_index=audio_index,
            app_version=ku.version(), device=ku.device_info())
        return pb.resolve_plan(client.playback_start(body), client.absolute)

    try:
        plan = start(audio_choice)
    except SiloError as exc:
        return _fail(handle, "Playback failed: %s" % exc.friendly)
    except pb.PlanError as exc:
        return _fail(handle, str(exc))
    try:
        from granary import cdn
        ku.log("API reply: %s" % cdn.describe(client.last_headers))
    except Exception:  # noqa: BLE001
        pass
    ku.log("playing %s file %s (%s) via %s (%s)%s" % (
        content_id, version["file_id"], edition["label"], plan["delivery"], plan["decision_reason"],
        (" warnings: " + ", ".join(str(w) for w in plan["warnings"])) if plan["warnings"] else ""))
    direct = plan["protocol"] == "http_progressive"
    if sub_choice is None:
        sub_choice = plan_subtitle_choice(plan, version)
    if not ku.setting_bool("external_subs") and not (sub_choice and sub_choice["kind"] in ("external", "added")):
        plan["subtitles"] = []
    sub_target = subtitle_target(sub_choice, plan)
    # Direct play hands Kodi every track, so Kodi switches to the audio Silo
    # chose (your pick, or the profile's language). A converted stream
    # already carries only that track.
    audio_target = plan["audio_index"] if direct else None

    built = items.build(detail, client, cc=False)
    li = built[1] if built else xbmcgui.ListItem(detail.get("title") or "", offscreen=True)
    li.setPath(plan["url"])
    li.setContentLookup(False)
    if plan["mime_type"]:
        li.setMimeType(plan["mime_type"])
    if plan["protocol"] == "hls" and xbmc.getCondVisibility("System.HasAddon(inputstream.adaptive)"):
        li.setProperty("inputstream", "inputstream.adaptive")
        if plan["headers"]:
            hdr = "&".join("%s=%s" % (k, v) for k, v in plan["headers"].items())
            li.setProperty("inputstream.adaptive.manifest_headers", hdr)
            li.setProperty("inputstream.adaptive.stream_headers", hdr)
    if plan["start_offset"] > 0:
        li.setProperty("StartOffset", "%.3f" % plan["start_offset"])
    if plan["subtitles"]:
        local = download_subtitles(client, plan["subtitles"])
        if len(local) != len(plan["subtitles"]):
            # Keep Kodi's stream numbering in step with what was really added.
            sub_target = None
        plan["subtitles"] = plan["subtitles"][:len(local)]
        li.setSubtitles(local)
    # Show which edition/version is playing in the OSD.
    tag = li.getVideoInfoTag()
    if edition["label"] != pb.STANDARD_EDITION or len(eds) > 1:
        tag.setTitle("%s (%s)" % (detail.get("title") or "", edition["label"]))
    # When Kodi was told "resume" by its own dialog it seeks to the resolved
    # item's resume point (falling back to its own, possibly stale, bookmark
    # when that is empty), so hand it ours. Otherwise clear it, so StartOffset
    # is the only seek.
    duration = float(version.get("duration") or detail.get("duration_seconds") or 0)
    if kodi_resume and plan["start_offset"] > 0:
        tag.setResumePoint(plan["start_offset"], duration or plan["start_offset"] + 1)
    else:
        tag.setResumePoint(0.0, 0.0)

    ku.set_pending({
        "session_id": plan["session_id"],
        "content_id": detail.get("content_id"),
        "url": plan["url"],
        "timeline_offset": plan["timeline_offset"],
        # Where Kodi's clock should be once playback starts; the service
        # corrects it if Kodi started somewhere else.
        "expected_start": plan["start_offset"],
        "duration": float(version.get("duration") or detail.get("duration_seconds") or 0),
        "audio_index": audio_target,
        "subtitle": sub_target,
        "added_subtitles": len(plan["subtitles"]),
        "delivery": plan["delivery"],
        "headers": plan.get("headers") or {},
        "file_id": version.get("file_id"),
        "media_type": detail.get("type"),
        "series_title": detail.get("series_title") or "",
        "trakt": scrobble_info(detail),
        "about": remote.describe(detail, edition, version, plan, lambda choice: subtitle_target(choice, plan)),
    })
    if handle >= 0:
        xbmcplugin.setResolvedUrl(handle, True, li)
    else:
        xbmc.Player().play(plan["url"], li)
    check_stream_source(client, plan)


def check_stream_source(client, plan):
    """Log where the stream comes from (Silo, a proxy node, a CDN) and how
    fast its first megabyte arrives. Runs after Kodi has the stream, so it
    never delays playback; failures only go to the log."""
    try:
        from granary import cdn
        host = cdn.host_of(plan["url"])
        server_host = cdn.host_of(client.server)
        if host and host != server_host:
            # Report a problem hides these like the server address.
            hosts = [h for h in client.state.get("stream_hosts") or [] if h != host][-9:] + [host]
            client.state.update(stream_hosts=hosts)
        result = cdn.probe(plan["url"], headers=plan.get("headers") or {}, context=client._ctx)
        from granary import servers
        name = servers.current_name()
        ku.log(cdn.summary(result, client.server) + ("; server %s" % name if name else ""))
    except Exception as exc:  # noqa: BLE001
        ku.log("stream source check failed: %s" % exc)
