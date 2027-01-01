"""Granary Remote, the phone app: what Granary does for it.

The phone talks to Kodi's own remote connection (JSON-RPC on port 9090,
"Allow remote control from applications on other systems"), which has no
password. Nothing secret may therefore go through here: no tokens, no
stream addresses, no server address.

- play link: `audio=<n>` and `subs=<n>|off`, positions in Silo's own track
  lists for the chosen file, so the phone needs no question on the TV;
- the `granary.now` property of Kodi's Home window says what is playing in
  Silo's terms, and each change is also pushed as Kodi's "Other.now" message;
- "What did they say?": the phone sends "Other.said", and the service goes
  back ten seconds with subtitles until the film is back where it was.
- where the subtitles sit: the phone sends "Other.place" (subtitleplace.py).
"""

import json
import time

import xbmc

from granary import kodiutils as ku
from granary import playback as pb
from granary import subtitleplace

NOW_PROP = "granary.now"
INFO_PROP = "granary.info"
PHONE_PROP = "granary.phone"
FROM_PHONE = "granary-remote"      # the sender name in the phone's messages
FROM_GRANARY = "granary"
PROTOCOL = 2           # 2: "Other.place", `place`, and `fixed` on subtitles
SAID_BACK = 10.0
PORT = 9090            # fixed in Kodi (services.esport is the event server's, not this)
INFO_EVERY = 5          # seconds between looks at who is signed in


# ------------------------------------------------------------------ the play link
def audio_choice(version, value):
    """`audio=` as the audio ordinal in the file, or None when it isn't one."""
    n = _number(value)
    return n if n is not None and n < len(version.get("audio_tracks") or []) else None


def subtitle_choice(version, value):
    """`subs=` as a choice like player.choose_tracks makes, or None."""
    if value == "off":
        return {"kind": "off"}
    n = _number(value)
    subs = version.get("subtitle_tracks") or []
    return track_choice(subs, n) if n is not None and n < len(subs) else None


def track_choice(subs, n):
    """Track n of Silo's list. Silo lists external and embedded tracks in the
    same order in the playback plan, so its place among its own kind finds it."""
    t = subs[n]
    external = bool(t.get("external"))
    return {"kind": "external" if external else "embedded",
            "ord": sum(1 for x in subs[:n] if bool(x.get("external")) == external),
            "title": t.get("title") or "", "language": t.get("language") or ""}


def _number(value):
    return int(value) if value is not None and str(value).isdigit() else None


# ------------------------------------------------------------------ what is playing
def describe(detail, edition, version, plan, find_target):
    """The part of granary.now that is known before playback starts. Kept with
    the pending playback; the service adds Kodi's own numbers.
    find_target(choice): where that subtitle ends up (player.subtitle_target)."""
    subs = version.get("subtitle_tracks") or []
    direct = plan["protocol"] == "http_progressive"
    audio = version.get("audio_tracks") or []
    out = {
        "title": detail.get("title") or "",
        "series": detail.get("series_title") or "",
        "series_id": detail.get("series_id") or "",
        "season": detail.get("season_number"),
        "episode": detail.get("episode_number"),
        "year": detail.get("year"),
        "edition": edition["label"] if edition["label"] != pb.STANDARD_EDITION else "",
        # A converted stream carries only the track Silo picked.
        "audio": [{"index": i, "label": pb.lang_name(a.get("language")), "note": audio_note(a)}
                  for i, a in enumerate(audio)] if direct else [],
        "subtitles": [],
    }
    for n, t in enumerate(subs):
        target = find_target(track_choice(subs, n))
        if target:
            out["subtitles"].append({"label": pb.lang_name(t.get("language")), "note": subtitle_note(t),
                                     "language": pb.lang_key(t.get("language")), "forced": bool(t.get("forced")),
                                     "sdh": bool(t.get("hearing_impaired")),
                                     "fixed": subtitleplace.is_fixed(t), "target": target})
    if not direct:
        picked = plan.get("audio_index")
        audio = audio[picked:picked + 1] if isinstance(picked, int) and picked >= 0 else []
    out["spoken"] = [pb.lang_key(a.get("language")) for a in audio]
    return out


def audio_note(a):
    codec = pb.AUDIO_NAMES.get((a.get("codec") or "").lower(), (a.get("codec") or "").upper())
    return ("%s %s" % (codec, pb.channels_label(a.get("channels")))).strip()


def subtitle_note(t):
    notes = [text for text, on in (("Forced", t.get("forced")), ("For the hard of hearing", t.get("hearing_impaired")))
             if on]
    title = (t.get("title") or "").strip()
    # Silo titles an unnamed track after its format ("SUBRIP"), which says nothing to a viewer.
    dull = [pb.lang_name(t.get("language")).lower()] + pb.SUBTITLE_CODECS
    if title and not t.get("external") and title.lower() not in dull:
        notes.append(title)
    return ", ".join(notes)


class Announcer(object):
    """Keeps granary.now and granary.info up to date for the phone."""

    def __init__(self):
        self.last = {}
        self.info_at = 0.0

    def _set(self, prop, message, data):
        text = json.dumps(data, sort_keys=True, separators=(",", ":")) if data else ""
        if self.last.get(prop) == text:
            return
        self.last[prop] = text
        if text:
            ku.HOME.setProperty(prop, text)
        else:
            ku.HOME.clearProperty(prop)
        ku.jsonrpc("JSONRPC.NotifyAll", sender=FROM_GRANARY, message=message, data=data or {})

    def info(self):
        if time.time() < self.info_at:
            return
        self.info_at = time.time() + INFO_EVERY
        st = ku.state()
        self._set(INFO_PROP, "info", {
            "protocol": PROTOCOL, "version": ku.version(), "signed_in": st.signed_in,
            "profile_id": str(st.get("profile_id") or ""), "profile": st.get("profile_name") or ""})

    def now(self, player):
        s = player.session
        if not s or not s.about:
            return self._set(NOW_PROP, "now", None)
        if s.kodi_tracks is None:
            s.kodi_tracks = self.kodi_tracks(player, s)
        about = dict((k, v) for k, v in s.about.items() if k not in ("subtitles", "spoken"))
        about.update(
            protocol=PROTOCOL, content_id=s.content_id, file_id=str(s.file_id or ""), type=s.media_type,
            offset=s.offset, duration=s.duration or s.kodi_total, subtitles=s.kodi_tracks or [],
            said=bool(s.said), place=subtitleplace.saved(s),
            segments=[{"kind": m["kind"], "start": m["start"], "end": m["end"]}
                      for m in (s.skip.segments if s.skip else [])],
            next=next_up(s))
        self._set(NOW_PROP, "now", about)

    @staticmethod
    def kodi_tracks(player, s):
        """Silo's subtitles with Kodi's stream numbers, or None while Kodi is
        still adding the subtitle files."""
        kodi = player._kodi_subtitles()
        out = []
        for t in s.about.get("subtitles") or []:
            match = player.pick_subtitle(t["target"], kodi)
            if match is not None:
                out.append({"index": match["index"], "label": t["label"], "note": t["note"],
                            "language": t["language"], "forced": t["forced"], "sdh": t["sdh"],
                            "fixed": bool(t.get("fixed"))})
        if len(out) < len(s.about.get("subtitles") or []) and s.track_tries < 10:
            s.track_tries += 1
            return None
        return out


def next_up(s):
    ep = s.skip.next_ep if s.skip else None
    if not ep:
        return None
    from granary import skipper
    return {"content_id": ep.get("content_id"), "title": ep.get("title") or "", "code": skipper.episode_code(ep)}


# ------------------------------------------------------------------ "What did they say?"
def said_track(s, spoken=None):
    """Which subtitles to show for a moment: the language being spoken, plain
    ones before those for the hard of hearing, never forced-only ones; else
    whatever there is."""
    tracks = [t for t in s.kodi_tracks or [] if not t["forced"]]
    if not tracks:
        return None
    return sorted(tracks, key=lambda t: (t["language"] != spoken, t["sdh"], t["index"]))[0]


def subtitle_state():
    """(subtitles on?, Kodi's current subtitle stream, audio stream)"""
    players = ku.jsonrpc("Player.GetActivePlayers") or []
    pid = next((p.get("playerid") for p in players if p.get("type") == "video"), 1)
    got = ku.jsonrpc("Player.GetProperties", playerid=pid,
                     properties=["subtitleenabled", "currentsubtitle", "currentaudiostream"]) or {}
    return (bool(got.get("subtitleenabled")), (got.get("currentsubtitle") or {}).get("index"),
            (got.get("currentaudiostream") or {}).get("index"))


def said(player):
    """Go back ten seconds, with subtitles until the film is here again."""
    s = player.session
    now = player._now()
    if not s or now is None:
        return False
    if s.said:                                  # pressed again: further back, same end
        player.seekTime(max(0.0, now - SAID_BACK))
        return True
    on, before, audio = subtitle_state()
    if on:
        return False                            # they can already read it
    spoken = s.about.get("spoken") or [] if s.about else []
    track = said_track(s, spoken[audio] if audio is not None and 0 <= audio < len(spoken) else None)
    if track is None:
        ku.log("what did they say: no subtitles to show")
        return False
    s.said = {"until": now, "track": track["index"], "before": before}
    player.setSubtitleStream(int(track["index"]))
    player.showSubtitles(True)
    player.seekTime(max(0.0, now - SAID_BACK))
    if s.paused:
        player.pause()                          # Kodi's pause() toggles
    ku.log("what did they say: subtitles %s until %s" % (track["index"], pb.fmt_duration(now)))
    return True


def said_tick(player):
    """Hide the subtitles again once the film is back where it was. If the
    viewer turned them off or chose others meanwhile, leave that alone."""
    s = player.session
    if not s or not s.said:
        return
    now = player._now()
    if now is None or now < s.said["until"]:
        return
    kept, s.said = s.said, None
    on, current, _audio = subtitle_state()
    if on and current == kept["track"]:
        player.showSubtitles(False)
        if kept["before"] is not None and kept["before"] != kept["track"]:
            player.setSubtitleStream(int(kept["before"]))
            player.showSubtitles(False)         # choosing a stream turns them on


class Listener(xbmc.Monitor):
    """The service's monitor, which also hears the phone's messages."""

    def __init__(self, player, announcer):
        super(Listener, self).__init__()
        self.player = player
        self.announcer = announcer
        self.place = subtitleplace.Place()

    def onNotification(self, sender, method, data):
        if sender != FROM_PHONE:
            return
        try:
            if method == "Other.said":
                said(self.player)
                self.announcer.now(self.player)
            elif method == "Other.place":
                self.place.asked(self.player.session, json.loads(data or "{}"))
                self.announcer.now(self.player)
            elif method == "Other.hello":
                name = str((json.loads(data or "{}") or {}).get("name") or "Phone")[:60]
                ku.HOME.setProperty(PHONE_PROP, name)
        except Exception as exc:  # noqa: BLE001 - never take the service down
            ku.log("phone message %s failed: %s" % (method, exc))


# ------------------------------------------------------------------ Settings > Connect a phone
def setting_value(key):
    return (ku.jsonrpc("Settings.GetSettingValue", setting=key) or {}).get("value")


def open_connection():
    """Turn on Kodi's remote connection. Kodi asks on the TV by itself and
    the answer may be No."""
    for key in ("services.esenabled", "services.esallinterfaces"):
        if setting_value(key) is not True:
            ku.jsonrpc("Settings.SetSettingValue", setting=key, value=True)
    return setting_value("services.esenabled") is True and setting_value("services.esallinterfaces") is True


def connect_link(address, port, name, server):
    from urllib.parse import urlencode
    return "granaryremote://connect?" + urlencode(
        [("host", address), ("port", port), ("name", name), ("silo", server)])


def connect_phone():
    """The QR code Granary Remote scans: where this Kodi and Silo are."""
    import xbmcgui
    from granary import qrwindow
    if not open_connection():
        ku.notify("The phone needs Kodi's remote connection: choose Yes when Kodi asks", ms=8000)
        return False
    address = xbmc.getIPAddress()
    if not address or address.startswith("127."):
        ku.error("Kodi isn't on a network, so a phone can't reach it")
        return False
    name = xbmc.getInfoLabel("System.FriendlyName") or "Kodi"
    ku.HOME.clearProperty(PHONE_PROP)
    win, path = qrwindow.show("Connect a phone", connect_link(address, PORT, name, ku.state().get("server_url") or ""), (
        "Open Granary Remote on your phone and scan this code.\n\n"
        "Or type this address in the app: %s\n\n"
        "Any device on this network can now control Kodi. To stop that, turn off \"Allow remote control from "
        "applications on other systems\" in Kodi's Settings > Services > Control." % address))
    win.status.setLabel("Waiting for your phone...")
    try:
        while qrwindow.wait(win, 0.5):
            phone = ku.HOME.getProperty(PHONE_PROP)
            if phone:
                ku.notify("%s is connected" % phone)
                return True
    finally:
        qrwindow.close(win, path)
    return False
