"""What Granary does for the phone app (remote.py). No Silo server needed.

    python3 -m unittest tests/test_remote.py -v
"""

import json
import os
import sys
import tempfile
import unittest
from urllib.parse import parse_qs, urlparse

HERE = os.path.dirname(os.path.abspath(__file__))
os.environ.setdefault("GRANARY_TEST_PROFILE", tempfile.mkdtemp(prefix="granary-"))
sys.path.insert(0, os.path.join(HERE, "kodistub"))
sys.path.insert(0, os.path.join(HERE, "..", "plugin.video.granary", "resources", "lib"))

import xbmc  # noqa: E402
import xbmcgui  # noqa: E402

from granary import kodiutils as ku  # noqa: E402
from granary import player as pl  # noqa: E402
from granary import remote, service, subtitleplace  # noqa: E402

VERSION = {
    "file_id": 42, "duration": 7200,
    "audio_tracks": [{"language": "eng", "codec": "eac3", "channels": 6}, {"language": "ger", "codec": "aac", "channels": 2}],
    "subtitle_tracks": [
        {"language": "eng", "external": True, "title": "film.eng.srt"},
        {"language": "eng", "hearing_impaired": True, "title": "SUBRIP"},
        {"language": "eng", "forced": True},
        {"language": "ger", "title": "Commentary"},
    ],
}
PLAN = {"protocol": "http_progressive", "subtitles": [{"source": "external", "combined_index": 0, "language": "eng"}],
        "url": "http://silo/secret-stream-address"}
DETAIL = {"title": "Metropolis", "type": "movie", "year": 1927}
KODI = [{"index": 0, "language": "eng", "name": ""}, {"index": 1, "language": "eng", "name": ""},
        {"index": 2, "language": "ger", "name": "Commentary"},
        {"index": 3, "language": "eng", "name": "granary 0 (External)"}]


class PlayLink(unittest.TestCase):
    def test_audio(self):
        self.assertEqual(remote.audio_choice(VERSION, "1"), 1)
        for bad in ("2", "-1", "x", "", None):
            self.assertIsNone(remote.audio_choice(VERSION, bad))

    def test_subtitles(self):
        self.assertEqual(remote.subtitle_choice(VERSION, "off"), {"kind": "off"})
        got = [remote.subtitle_choice(VERSION, str(n)) for n in range(4)]
        self.assertEqual([(c["kind"], c["ord"]) for c in got],
                         [("external", 0), ("embedded", 0), ("embedded", 1), ("embedded", 2)])
        for bad in ("4", "on", "", None):
            self.assertIsNone(remote.subtitle_choice(VERSION, bad))


class Film(unittest.TestCase):
    """A film on the TV, and a phone listening."""

    def setUp(self):
        about = remote.describe(DETAIL, {"label": "Complete"}, VERSION, PLAN, lambda c: pl.subtitle_target(c, PLAN))
        self.player = service.GranaryPlayer()
        self.player.session = service.Session({
            "session_id": "s", "content_id": "movie-1", "file_id": 42, "duration": 7200, "media_type": "movie",
            "url": PLAN["url"], "about": json.loads(json.dumps(about))})
        self.announcer = remote.Announcer()
        self.phone = remote.Listener(self.player, self.announcer)
        xbmc.KODI_SUBTITLES[:] = KODI
        xbmc.PLAYER_PROPS.clear()
        xbmc.PLAYER_PROPS.update(subtitleenabled=False, currentsubtitle={"index": 0}, currentaudiostream={"index": 0})
        xbmc.Player.playing, xbmc.Player.position = True, 100.0
        del xbmc.Player.CALLS[:]
        del xbmc.JSONRPC_CALLS[:]
        xbmcgui.Window.PROPS.clear()

    def tearDown(self):
        xbmc.Player.playing = False
        xbmc.PLAYER_PROPS.clear()
        del xbmc.KODI_SUBTITLES[:]

    def now(self):
        self.announcer.now(self.player)
        raw = ku.HOME.getProperty(remote.NOW_PROP)
        return json.loads(raw) if raw else None

    def pushed(self):
        return [c["params"]["message"] for c in xbmc.JSONRPC_CALLS if c["method"] == "JSONRPC.NotifyAll"]


class Playing(Film):
    def test_says_what_is_playing_with_kodis_numbers(self):
        now = self.now()
        self.assertEqual((now["content_id"], now["edition"], now["title"]), ("movie-1", "Complete", "Metropolis"))
        self.assertEqual([(t["index"], t["label"], t["note"]) for t in now["subtitles"]], [
            (3, "English", ""), (0, "English", "For the hard of hearing"), (1, "English", "Forced"),
            (2, "German", "Commentary")])
        self.assertEqual([(a["label"], a["note"]) for a in now["audio"]], [("English", "DD+ 5.1"), ("German", "AAC 2.0")])

    def test_pushed_once_per_change_and_cleared_at_the_end(self):
        self.now(), self.now()
        self.assertEqual(self.pushed(), ["now"])
        self.player.session = None
        self.assertIsNone(self.now())
        self.assertEqual(self.pushed(), ["now", "now"])

    def test_nothing_secret_is_told(self):
        ku.state().update(server_url="http://silo.example", access_token="tok-1", refresh_token="tok-2",
                          profile_id="7", profile_name="Living room")
        self.announcer.info()
        self.now()
        said = json.dumps(xbmcgui.Window.PROPS) + json.dumps(xbmc.JSONRPC_CALLS)
        for secret in ("secret-stream-address", "tok-1", "tok-2", "silo.example"):
            self.assertNotIn(secret, said)
        self.assertEqual(json.loads(ku.HOME.getProperty(remote.INFO_PROP))["profile"], "Living room")

    def test_what_did_they_say(self):
        self.now()
        self.phone.onNotification("granary-remote", "Other.said", "null")
        self.assertEqual(xbmc.Player.CALLS, [("setSubtitleStream", 3), ("showSubtitles", True), ("seekTime", 90.0)])
        self.assertTrue(self.now()["said"])
        xbmc.PLAYER_PROPS.update(subtitleenabled=True, currentsubtitle={"index": 3})
        xbmc.Player.position = 99.0
        remote.said_tick(self.player)
        self.assertTrue(self.player.session.said)
        xbmc.Player.position = 100.5
        del xbmc.Player.CALLS[:]
        remote.said_tick(self.player)
        self.assertEqual(xbmc.Player.CALLS[-1], ("showSubtitles", False))
        self.assertIn(("setSubtitleStream", 0), xbmc.Player.CALLS)      # the earlier choice is back
        self.assertFalse(self.now()["said"])

    def test_pressed_twice_goes_further_back_and_ends_in_the_same_place(self):
        self.now()
        remote.said(self.player)
        xbmc.Player.position = 92.0
        remote.said(self.player)
        self.assertEqual(xbmc.Player.position, 82.0)
        self.assertEqual(self.player.session.said["until"], 100.0)

    def test_the_viewers_own_choice_meanwhile_is_kept(self):
        self.now()
        remote.said(self.player)
        xbmc.PLAYER_PROPS.update(subtitleenabled=True, currentsubtitle={"index": 2})
        xbmc.Player.position = 101.0
        del xbmc.Player.CALLS[:]
        remote.said_tick(self.player)
        self.assertEqual(xbmc.Player.CALLS, [])
        self.assertIsNone(self.player.session.said)

    def test_does_nothing_with_subtitles_already_on(self):
        self.now()
        xbmc.PLAYER_PROPS["subtitleenabled"] = True
        self.assertFalse(remote.said(self.player))
        self.assertEqual(xbmc.Player.CALLS, [])

    def test_follows_the_spoken_language(self):
        self.now()
        xbmc.PLAYER_PROPS["currentaudiostream"] = {"index": 1}
        remote.said(self.player)
        self.assertIn(("setSubtitleStream", 2), xbmc.Player.CALLS)

    def test_follows_the_spoken_language_in_a_converted_stream(self):
        for picked, languages in ((1, ["ger"]), (0, ["eng"]), (None, []), (9, [])):
            plan = dict(PLAN, protocol="hls", audio_index=picked)
            about = remote.describe(DETAIL, {"label": "Complete"}, VERSION, plan, lambda c: None)
            self.assertEqual((about["audio"], about["spoken"]), ([], [remote.pb.lang_key(x) for x in languages]))
        self.player.session.about["spoken"] = [remote.pb.lang_key("ger")]
        self.now()
        remote.said(self.player)
        self.assertIn(("setSubtitleStream", 2), xbmc.Player.CALLS)

    def test_ignores_other_senders(self):
        self.phone.onNotification("someone", "Other.said", "null")
        self.assertEqual(xbmc.Player.CALLS, [])


class Place(Film):
    """Where the subtitles sit (subtitleplace.py)."""

    def setUp(self):
        super(Place, self).setUp()
        if os.path.exists(subtitleplace._path()):
            os.remove(subtitleplace._path())
        xbmc.JSONRPC_SETTINGS.update({subtitleplace.ALIGN: 1, subtitleplace.MARGIN: 4.95})
        del xbmcgui.Window.CONTROLS[:]

    def ask(self, **data):
        self.phone.onNotification("granary-remote", "Other.place", json.dumps(data))

    def kodi(self):
        return xbmc.JSONRPC_SETTINGS[subtitleplace.ALIGN], round(xbmc.JSONRPC_SETTINGS[subtitleplace.MARGIN], 2)

    def test_moves_keeps_and_puts_back(self):
        self.ask(edge="bottom", at=21.4, bars=12.8, done=True)
        self.assertEqual(self.kodi(), (2, 13.45))
        self.assertEqual(self.now()["place"], {"edge": "bottom", "at": 21.4, "bars": 12.8})
        self.ask(edge="top", at=8.6, bars=0, done=True)
        self.assertEqual(self.kodi(), (4, 4.95))
        self.phone.place.tick(None)                     # the film ended
        self.assertEqual(self.kodi(), (1, 4.95))
        again = service.Session({"content_id": "movie-1", "about": {}, "url": "x"})
        again.about = self.player.session.about
        self.phone.place.tick(again)                    # the same film another day
        self.assertEqual(self.kodi(), (4, 4.95))
        again.content_id, again.place = "movie-2", False
        self.phone.place.tick(again)                    # and then a different one
        self.assertEqual(self.kodi(), (1, 4.95))

    def test_a_series_shares_its_place(self):
        self.player.session.about["series_id"] = "series-1"
        self.ask(edge="bottom", at=14, bars=5.6, done=True)
        other = service.Session({"content_id": "ep-2", "about": dict(self.player.session.about), "url": "x"})
        self.assertEqual(subtitleplace.saved(other)["at"], 14)

    def test_put_back_after_kodi_closed_mid_film(self):
        self.ask(edge="top", at=14, done=True)
        remote.Listener(self.player, self.announcer).place.tick(None)      # a new start
        self.assertEqual(self.kodi(), (1, 4.95))

    def test_sample_line_while_moving(self):
        self.ask(edge="bottom", at=20, done=False)
        self.ask(edge="bottom", at=30, done=False)
        self.assertEqual(len(xbmcgui.Window.CONTROLS), 2)
        self.assertEqual(xbmcgui.Window.CONTROLS[0].position[1], 1080 - 324 - 64)
        self.assertEqual(self.kodi(), (1, 4.95))        # Kodi's own only once let go
        self.phone.place.sample.until = 0               # the phone went quiet
        self.phone.place.tick(self.player.session)
        self.assertEqual(xbmcgui.Window.CONTROLS, [])

    def test_nonsense_is_ignored(self):
        for data in ({}, {"edge": "left", "at": 3}, {"edge": "top", "at": "x"}, {"edge": "top", "at": 300}):
            self.ask(done=True, **data)
        self.assertEqual(self.kodi(), (1, 4.95))

    def test_subtitles_that_cant_move(self):
        self.assertEqual([subtitleplace.is_fixed({"codec": c}) for c in
                          ("hdmv_pgs_subtitle", "PGS", "dvd_subtitle", "ass", "subrip", "webvtt", "mov_text", None)],
                         [True] * 4 + [False] * 4)


class Connect(unittest.TestCase):
    def test_link(self):
        link = urlparse(remote.connect_link("192.168.1.20", 9090, "Living room", "https://silo.example"))
        self.assertEqual((link.scheme, link.netloc), ("granaryremote", "connect"))
        self.assertEqual(parse_qs(link.query), {"host": ["192.168.1.20"], "port": ["9090"], "name": ["Living room"],
                                                "silo": ["https://silo.example"]})

    def test_turns_on_kodis_connection(self):
        xbmc.JSONRPC_SETTINGS.update({"services.esenabled": False, "services.esallinterfaces": False})
        self.assertTrue(remote.open_connection())
        self.assertTrue(xbmc.JSONRPC_SETTINGS["services.esallinterfaces"])


if __name__ == "__main__":
    unittest.main()
