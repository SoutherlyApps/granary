"""Scrobbling to Trakt, against the stand-in Trakt API (tests/fake_trakt.py).

    python3 -m unittest tests/test_scrobble.py -v
"""

import os
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
os.environ.setdefault("GRANARY_TEST_PROFILE", tempfile.mkdtemp(prefix="granary-"))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "kodistub"))
sys.path.insert(0, os.path.join(HERE, "..", "plugin.video.granary", "resources", "lib"))

import xbmcaddon  # noqa: E402

import fake_trakt  # noqa: E402
from granary import scrobble, service, trakt  # noqa: E402

FILM = {"type": "movie", "title": "The Odyssey", "year": 2026, "tmdb_id": "1368337", "imdb_id": "tt33764258"}
EPISODE = {"type": "episode", "series_id": "series-1", "series_title": "Slow Horses", "season_number": 2,
           "episode_number": 3}


class Silo(object):
    def __init__(self, up=True):
        self.up = up
        self.asked = []

    def item(self, cid, image_size=None):
        self.asked.append(cid)
        if not self.up:
            raise RuntimeError("offline")
        return {"type": "series", "title": "Slow Horses", "year": 2022, "tvdb_id": "395843", "tmdb_id": "95480",
                "imdb_id": "tt5875444"}


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ["GRANARY_TRAKT_API"] = fake_trakt.start()
        os.environ["GRANARY_TRAKT_CLIENT_ID"] = fake_trakt.CLIENT_ID
        os.environ["GRANARY_TRAKT_CLIENT_SECRET"] = fake_trakt.CLIENT_SECRET

    def setUp(self):
        fake_trakt.STATE.reset()
        self.folder = tempfile.mkdtemp()
        tokens = trakt.Tokens(os.path.join(self.folder, "trakt.json"))
        tokens.save(access_token="acc-1", refresh_token="ref-1", expires_at=time.time() + 86400)
        self.tc = trakt.Trakt(tokens)
        self.silo = Silo()
        self.logs = []
        self.s = scrobble.Scrobbler(client_factory=lambda: self.tc, silo_factory=lambda: self.silo,
                                    folder=self.folder, log=self.logs.append)


class Naming(unittest.TestCase):
    def test_film_by_ids_title_and_year(self):
        info = scrobble.info_from_detail(FILM)
        self.assertEqual(scrobble.media_of(info), {"movie": {"ids": {"tmdb": 1368337, "imdb": "tt33764258"},
                                                             "title": "The Odyssey", "year": 2026}})

    def test_film_without_ids(self):
        info = scrobble.info_from_detail({"type": "movie", "title": "Home Video", "year": 1999})
        self.assertEqual(scrobble.media_of(info), {"movie": {"title": "Home Video", "year": 1999}})

    def test_episode_by_its_series_ids(self):
        silo, cache = Silo(), {}
        info = scrobble.info_from_detail(EPISODE)
        body = scrobble.media_of(info, silo, cache)
        self.assertEqual(body["show"]["ids"], {"tvdb": 395843, "tmdb": 95480, "imdb": "tt5875444"})
        self.assertEqual(body["episode"], {"season": 2, "number": 3})
        scrobble.media_of(info, silo, cache)
        self.assertEqual(silo.asked, ["series-1"])            # the series is read once

    def test_episode_offline_named_by_series_title(self):
        body = scrobble.media_of(scrobble.info_from_detail(EPISODE), Silo(up=False), {})
        self.assertEqual(body["show"], {"title": "Slow Horses"})

    def test_other_types_are_not_scrobbled(self):
        self.assertIsNone(scrobble.info_from_detail({"type": "extra"}))
        self.assertIsNone(scrobble.media_of({"media_type": "episode", "series_id": "x"}))


class Sending(Base):
    def test_start_pause_stop(self):
        info = scrobble.info_from_detail(FILM)
        self.s.start(info, 12.5)
        self.s.pause(info, 20.0)
        self.s.start(info, 20.0)
        self.s.stop(info, 43.0)
        self.s.wait()
        self.assertEqual([a for a, _ in fake_trakt.STATE.scrobbles], ["start", "pause", "start", "stop"])
        self.assertEqual(fake_trakt.STATE.scrobbles[0][1]["movie"]["ids"]["tmdb"], 1368337)
        self.assertEqual(fake_trakt.STATE.scrobbles[3][1]["progress"], 43.0)
        self.assertTrue(any("stop: 'The Odyssey' (2026) at 43% (pause)" in m for m in self.logs))

    def test_finished_counts_as_watched_and_refreshes_the_tick(self):
        from granary import traktwatched
        path = os.path.join(os.environ["GRANARY_TEST_PROFILE"], "trakt_watched.json")
        with open(path, "w") as fh:
            fh.write("{}")
        self.s.stop(scrobble.info_from_detail(FILM), 100.0)
        self.s.wait()
        self.assertTrue(any("(scrobble)" in m for m in self.logs))
        self.assertFalse(os.path.exists(path))
        del traktwatched

    def test_notifications_when_switched_on(self):
        import xbmcgui
        del xbmcgui.NOTIFICATIONS[:]
        info = scrobble.info_from_detail(FILM)
        self.s.start(info, 10.0)
        self.s.wait()
        self.assertEqual(xbmcgui.NOTIFICATIONS, [])                     # off by default
        xbmcaddon.SETTINGS["trakt_scrobble_notify"] = "true"
        try:
            self.s.start(info, 10.0)
            self.s.pause(info, 20.0)
            self.s.stop(info, 43.0)
            self.s.stop(info, 100.0)
            self.s.wait()
            fake_trakt.STATE.fail_with = 503
            self.s.stop(info, 50.0)
            self.s.wait()
        finally:
            xbmcaddon.SETTINGS.pop("trakt_scrobble_notify", None)
        self.assertEqual([m for _, m in xbmcgui.NOTIFICATIONS],
                         ["Trakt: Watching The Odyssey", "Trakt: The Odyssey saved at 43%",
                          "Trakt: The Odyssey watched", "Trakt: Couldn't reach Trakt: kept to send later"])
        icon = os.path.join(HERE, "..", "plugin.video.granary", "resources", "media", "trakt.png")
        self.assertEqual({os.path.normpath(i) for i, _ in xbmcgui.NOTIFICATIONS}, {os.path.normpath(icon)})
        with open(icon, "rb") as fh:                                     # Trakt's logo, as shipped
            self.assertEqual(fh.read(8), b"\x89PNG\r\n\x1a\n")

    def test_other_toasts_carry_granarys_icon(self):
        import xbmcgui
        from granary import kodiutils as ku
        del xbmcgui.NOTIFICATIONS[:]
        ku.notify("Signed out")
        ku.error("Something went wrong")
        icon = os.path.join(HERE, "..", "plugin.video.granary", "resources", "media", "icon.png")
        self.assertEqual(os.path.normpath(xbmcgui.NOTIFICATIONS[0][0]), os.path.normpath(icon))
        self.assertEqual(xbmcgui.NOTIFICATIONS[1][0], xbmcgui.NOTIFICATION_ERROR)

    def test_already_scrobbled_is_fine(self):
        fake_trakt.STATE.conflict = True
        self.s.stop(scrobble.info_from_detail(FILM), 95.0)
        self.s.wait()
        self.assertTrue(any("already scrobbled" in m for m in self.logs))
        self.assertFalse(os.path.exists(os.path.join(self.folder, scrobble.QUEUE_FILE)))

    def test_trakt_down_keeps_the_stop_and_sends_it_later(self):
        fake_trakt.STATE.fail_with = 503
        info = scrobble.info_from_detail(FILM)
        self.s.start(info, 10.0)
        self.s.stop(info, 43.0)
        self.s.stop(scrobble.info_from_detail(EPISODE), 100.0)
        self.s.wait()
        self.assertEqual(len(self.s._saved()), 2)                  # the stops, not the start
        self.s.retry_saved()
        self.s.wait()
        self.assertEqual(len(self.s._saved()), 2)                  # still down
        fake_trakt.STATE.fail_with = None
        self.s.last_retry = 0
        self.s.retry_saved()
        self.s.wait()
        self.assertEqual(self.s._saved(), [])
        self.assertEqual([(a, b["progress"]) for a, b in fake_trakt.STATE.scrobbles], [("stop", 43.0)])
        hist = fake_trakt.STATE.history[0]["shows"][0]                # watched: into the history, at its time
        self.assertEqual(hist["ids"]["tvdb"], 395843)
        self.assertEqual(hist["seasons"][0]["episodes"][0]["number"], 3)
        self.assertTrue(hist["seasons"][0]["episodes"][0]["watched_at"].endswith("Z"))

    def test_unsent_stops_expire_after_a_week(self):
        self.s._write([{"info": scrobble.info_from_detail(FILM), "progress": 50.0, "at": "x",
                        "saved": time.time() - scrobble.KEEP_FOR - 1}])
        self.s.retry_saved()
        self.s.wait()
        self.assertEqual(self.s._saved(), [])
        self.assertEqual(fake_trakt.STATE.scrobbles, [])

    def test_unknown_title_is_dropped_not_kept(self):
        self.s.stop({"media_type": "movie"}, 50.0)
        self.s.wait()
        self.assertTrue(any("can't name" in m for m in self.logs))
        self.assertEqual(self.s._saved(), [])


class FromThePlayer(Base):
    """The service's playback events."""

    def setUp(self):
        Base.setUp(self)
        self.player = service.GranaryPlayer()
        self.player.scrobbler = self.s
        self.player.client = type("C", (), {"playback_stop": lambda *a: None, "playback_progress": lambda *a: None,
                                            "state": type("S", (), {"load": lambda self: self})()})()
        self.old = scrobble.enabled
        scrobble.enabled = lambda: True

    def tearDown(self):
        scrobble.enabled = self.old
        xbmcaddon.SETTINGS.pop("credits_watched", None)

    def session(self, pos, detail=FILM, total=10000.0):
        s = service.Session({"session_id": "x", "content_id": "c", "duration": total, "media_type": detail["type"],
                             "trakt": scrobble.info_from_detail(detail)})
        s.position = pos
        s.kodi_total = total
        return s

    def test_stop_part_way_end_and_credits(self):
        self.player.session = self.session(4300.0)
        self.player.onPlayBackStopped()
        self.player.session = self.session(9990.0)
        self.player.onPlayBackEnded()
        self.player.session = self.session(9600.0)                  # in the last 5%: the credits rule
        self.player.onPlayBackStopped()
        self.s.wait()
        self.assertEqual([(a, b["progress"]) for a, b in fake_trakt.STATE.scrobbles],
                         [("stop", 43.0), ("stop", 100.0), ("stop", 100.0)])

    def test_pause_and_resume(self):
        self.player.session = self.session(1000.0, EPISODE, 3000.0)
        self.player.onPlayBackPaused()
        self.player.onPlayBackResumed()
        self.s.wait()
        self.assertEqual([(a, round(b["progress"], 1)) for a, b in fake_trakt.STATE.scrobbles],
                         [("pause", 33.3), ("start", 33.3)])
        self.assertEqual(fake_trakt.STATE.scrobbles[0][1]["episode"], {"season": 2, "number": 3})

    def test_off_in_settings(self):
        scrobble.enabled = self.old
        xbmcaddon.SETTINGS["trakt_scrobble"] = "false"
        try:
            self.player.session = self.session(4300.0)
            self.player.onPlayBackStopped()
            self.s.wait()
        finally:
            xbmcaddon.SETTINGS.pop("trakt_scrobble", None)
        self.assertEqual(fake_trakt.STATE.scrobbles, [])


class OtherScrobbler(unittest.TestCase):
    """script.trakt scrobbling too: warned once."""

    def setUp(self):
        import xbmcgui
        self.gui = xbmcgui
        del xbmcgui.NOTIFICATIONS[:]
        del xbmcgui.SHOWN[:]
        for k in ("trakt_double_warned", "scrobble_movie", "scrobble_episode"):
            xbmcaddon.SETTINGS.pop(k, None)
        self.real = xbmcaddon.Addon

    def tearDown(self):
        xbmcaddon.Addon = self.real
        for k in ("trakt_double_warned", "scrobble_movie", "scrobble_episode"):
            xbmcaddon.SETTINGS.pop(k, None)

    def test_installed_with_scrobbling_on_by_default(self):
        self.assertEqual(scrobble.other_scrobbler(), {"movies": True, "episodes": True})
        scrobble.warn_other_scrobbler(during_playback=True)
        self.assertTrue(any("Trakt add-on scrobbles too" in m for _, m in self.gui.NOTIFICATIONS))
        del self.gui.NOTIFICATIONS[:]
        scrobble.warn_other_scrobbler(during_playback=True)
        scrobble.warn_other_scrobbler()
        self.assertEqual(self.gui.NOTIFICATIONS, [])                  # once only
        self.assertFalse([k for k, _ in self.gui.SHOWN if k == "ok"])

    def test_from_the_trakt_menu_a_dialog(self):
        scrobble.warn_other_scrobbler()
        self.assertEqual([m for k, m in self.gui.SHOWN if k == "ok"], [scrobble.MESSAGE])

    def test_its_scrobbling_off_or_not_installed(self):
        xbmcaddon.SETTINGS.update(scrobble_movie="false", scrobble_episode="false")
        self.assertEqual(scrobble.other_scrobbler(), {"movies": False, "episodes": False})
        scrobble.warn_other_scrobbler(during_playback=True)
        self.assertEqual(self.gui.NOTIFICATIONS, [])

        def missing(addon_id=None):
            if addon_id == "script.trakt":
                raise RuntimeError("Unknown addon id")
            return self.real(addon_id)
        xbmcaddon.Addon = missing
        self.assertIsNone(scrobble.other_scrobbler())


if __name__ == "__main__":
    unittest.main()
