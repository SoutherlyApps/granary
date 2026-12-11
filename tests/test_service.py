"""Playback that Kodi ends early (a lost connection), and the Silo library
index's background upkeep. No Silo server needed.

    python3 -m unittest tests/test_service.py -v
"""

import json
import os
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
os.environ.setdefault("GRANARY_TEST_PROFILE", tempfile.mkdtemp(prefix="granary-"))
sys.path.insert(0, os.path.join(HERE, "kodistub"))
sys.path.insert(0, os.path.join(HERE, "..", "plugin.video.granary", "resources", "lib"))

import xbmc  # noqa: E402
import xbmcgui  # noqa: E402

from granary import library, service  # noqa: E402
from granary.api import SiloError  # noqa: E402


class FakeSilo(object):
    def __init__(self, down_for=0):
        self.stops = []
        self.down_until = time.time() + down_for
        self.state = type("S", (), {"get": lambda self, k, d=None: {"server_url": "http://silo", "profile_id": "1"}
                                    .get(k, d), "load": lambda self: self})()

    def _up(self):
        if time.time() < self.down_until:
            raise SiloError(0, "network", "unreachable")

    def playback_stop(self, sid, stop_id, seq, pos, paused):
        self._up()
        self.stops.append((sid, pos))

    def _raw(self, method, path):
        self._up()
        return {"server_id": "x"}


def session(position, total=9000.0, local=False):
    s = service.Session({"session_id": "sess-1", "content_id": "movie-1", "duration": total, "file_id": 42,
                         "local": local})
    s.position = position
    s.kodi_total = total
    return s


class LostConnection(unittest.TestCase):
    def setUp(self):
        self.player = service.GranaryPlayer()
        del xbmc.BUILTINS[:]
        del xbmcgui.SHOWN[:]
        del xbmcgui.NOTIFICATIONS[:]
        xbmc.CONDITIONS.clear()
        xbmc.Player.playing = False
        self.old = (service.RECOVER_EVERY, service.RECOVER_FOR, service.STEADY_CHECK, service.SETTLE)
        service.RECOVER_EVERY, service.RECOVER_FOR, service.STEADY_CHECK, service.SETTLE = 0.2, 2, 0.1, 0.3

    def tearDown(self):
        service.RECOVER_EVERY, service.RECOVER_FOR, service.STEADY_CHECK, service.SETTLE = self.old
        xbmc.CONDITIONS.clear()

    def run_loop(self, seconds=3.0, each=None):
        """The service loop: one tick at a time until the recovery is over."""
        end = time.time() + seconds
        while self.player.recovery and time.time() < end:
            if each:
                each()
            self.player.recovery_tick()
            time.sleep(0.02)
        self.assertIsNone(self.player.recovery, "still reconnecting")

    def plays(self):
        return [b for b in xbmc.BUILTINS if b.startswith("PlayMedia(")]

    def test_real_end_reports_finished(self):
        self.player.client = FakeSilo()
        self.player.session = session(8990.0)
        self.player.onPlayBackEnded()
        self.assertEqual(self.player.client.stops, [("sess-1", 9000.0)])
        self.assertIsNone(self.player.recovery)

    def test_cut_short_reports_where_it_stopped_and_carries_on(self):
        self.player.client = FakeSilo()
        self.player.session = session(2400.0)
        self.player.onPlayBackEnded()
        self.assertIsNone(self.player.session)
        self.assertEqual(self.player.client.stops, [])              # nothing sent from Kodi's callback
        self.run_loop()
        self.assertEqual(self.player.client.stops, [("sess-1", 2400.0)])     # not "finished"
        self.assertEqual(len(self.plays()), 1)
        for part in ("action=play", "start=2390", "auto=1", "file=42"):
            self.assertIn(part, self.plays()[0])
        self.assertTrue(any("Stopped at 40:00" in m for k, m in xbmcgui.SHOWN if k == "progressbg"))
        self.assertFalse([k for k, _ in xbmcgui.SHOWN if k == "progress"])   # no full-screen dialog
        self.assertEqual(xbmcgui.DialogProgressBG.OPEN, [])

    def test_waits_for_silo_then_sends_the_stop_it_missed(self):
        self.player.client = FakeSilo(down_for=0.8)
        self.player.session = session(2400.0)
        self.player.onPlayBackEnded()
        self.run_loop()
        self.assertEqual(self.player.client.stops, [("sess-1", 2400.0)])     # sent once Silo answered
        self.assertIsNone(self.player.failed_stop)
        self.assertEqual(len(self.plays()), 1)

    def test_a_flapping_connection_needs_two_answers(self):
        silo = FakeSilo()
        answers = iter([True, False, True, True] + [True] * 50)
        silo._raw = lambda method, path: {} if next(answers) else (_ for _ in ()).throw(SiloError(0, "x", "down"))
        self.player.client = silo
        self.player.session = session(2400.0)
        self.player.onPlayBackEnded()
        self.run_loop()
        self.assertEqual(len(self.plays()), 1)

    def test_never_restarts_straight_after_the_end(self):
        service.SETTLE = 0.6
        self.player.client = FakeSilo()
        self.player.session = session(2400.0)
        started = time.time()
        self.player.onPlayBackEnded()
        self.run_loop()
        self.assertEqual(len(self.plays()), 1)
        self.assertGreaterEqual(time.time() - started, 0.6)

    def test_waits_until_kodi_is_idle(self):
        self.player.client = FakeSilo()
        self.player.session = session(2400.0)
        self.player.onPlayBackEnded()
        xbmc.CONDITIONS["System.HasActiveModalDialog"] = True
        for _ in range(30):
            self.player.recovery_tick()
            time.sleep(0.02)
        self.assertEqual(self.plays(), [])
        xbmc.CONDITIONS.clear()
        self.run_loop()
        self.assertEqual(len(self.plays()), 1)

    def test_gives_up_when_silo_stays_away(self):
        self.player.client = FakeSilo(down_for=60)
        self.player.session = session(2400.0)
        self.player.onPlayBackEnded()
        self.run_loop(4.0)
        self.assertEqual(self.plays(), [])
        self.assertTrue(any("still not reachable" in m for _, m in xbmcgui.NOTIFICATIONS))
        self.assertEqual(xbmcgui.DialogProgressBG.OPEN, [])

    def test_playing_something_else_cancels(self):
        self.player.client = FakeSilo(down_for=60)
        self.player.session = session(2400.0)
        self.player.onPlayBackEnded()
        self.player.recovery_tick()                                   # the stop
        self.player.recovery_tick()                                   # the bar
        xbmc.Player.playing = True
        try:
            self.run_loop()
        finally:
            xbmc.Player.playing = False
        self.assertEqual(self.plays(), [])
        self.assertEqual(xbmcgui.DialogProgressBG.OPEN, [])

    def test_downloads_and_unknown_length_end_normally(self):
        self.assertFalse(service.cut_short(session(100.0, local=True)))
        s = session(100.0, total=0.0)
        s.duration = 0.0
        self.assertFalse(service.cut_short(s))
        self.assertTrue(service.cut_short(session(100.0)))
        self.assertFalse(service.cut_short(session(8950.0)))

    def test_error_mid_film_also_recovers(self):
        self.player.client = FakeSilo()
        self.player.session = session(2400.0)
        self.player.onPlayBackError()
        self.run_loop()
        self.assertEqual(len(self.plays()), 1)


class Ends(FakeSilo):
    """Silo answers progress with an error, as when it has closed the session."""

    def __init__(self, status, code=""):
        super(Ends, self).__init__()
        self.err = (status, code)
        self.progress = []
        self.synced = []
        self.state.signed_in = True

    def playback_progress(self, sid, seq, pos, paused):
        self.progress.append((sid, pos, paused))
        raise SiloError(self.err[0], self.err[1], "gone")

    def sync_progress(self, items):
        self.synced += items
        return {}


class ServerEndsSession(unittest.TestCase):
    """Silo closes a session: paused too long (410), expired (404), or an admin (410)."""

    def setUp(self):
        self.player = service.GranaryPlayer()
        del xbmc.BUILTINS[:]
        del xbmcgui.NOTIFICATIONS[:]
        xbmc.Player.playing = True
        xbmc.Player.position = 1200.0
        xbmc.Player.TOTAL = 9000.0
        self.queue = os.path.join(os.environ["GRANARY_TEST_PROFILE"], "progress-queue.json")
        if os.path.exists(self.queue):
            os.remove(self.queue)

    def tearDown(self):
        xbmc.Player.playing = False

    def plays(self):
        return [b for b in xbmc.BUILTINS if b.startswith("PlayMedia(")]

    def start(self, silo, paused=False):
        self.player.client = silo
        s = self.player.session = session(1200.0)
        s.paused = paused
        self.player.report(force=True)
        return s

    def test_long_pause_then_play_carries_on_in_a_new_session(self):
        from granary import scrobble
        scrobble.enabled = lambda: False
        s = self.start(Ends(410, "playback_session_paused_timeout"), paused=True)
        self.assertTrue(s.paused_out)
        self.assertIs(self.player.session, s)                  # Kodi stays paused, nothing stopped
        self.assertTrue(xbmc.Player.playing)
        self.assertTrue(any("Paused too long: press play" == m for _, m in xbmcgui.NOTIFICATIONS))
        self.assertEqual(self.plays(), [])
        self.player.report(force=True)                        # no more progress for a closed session
        self.assertEqual(len(self.player.client.progress), 1)
        self.player.onPlayBackResumed()
        self.assertIsNone(self.player.session)
        self.assertEqual(len(self.plays()), 1)
        for part in ("action=play", "id=movie-1", "start=1200", "auto=1", "file=42"):
            self.assertIn(part, self.plays()[0])
        self.player.onPlayBackStopped()                       # the old item closing: nothing sent
        self.assertEqual(self.player.client.stops, [])

    def test_long_pause_then_stop_just_lets_go(self):
        s = self.start(Ends(410, "playback_session_paused_timeout"), paused=True)
        self.player.onPlayBackError()                         # Kodi gave up on the closed stream
        self.assertIsNone(self.player.session)
        self.assertIsNone(self.player.recovery)               # not a lost connection
        self.assertEqual(self.plays(), [])
        self.assertEqual(self.player.client.stops, [])
        self.assertTrue(s.stopped)

    def test_administrator_end_leaves_playback(self):
        self.start(Ends(410, "playback_session_ended"))
        self.assertIsNone(self.player.session)
        self.assertFalse(xbmc.Player.playing)
        self.assertTrue(any("ended by the server" in m for _, m in xbmcgui.NOTIFICATIONS))
        self.assertEqual(self.plays(), [])

    def test_expired_session_keeps_following_and_sends_the_end(self):
        s = self.start(Ends(404))
        self.assertIs(self.player.session, s)
        self.assertTrue(s.detached)
        xbmc.Player.position = 3000.0
        self.player.report(force=True)
        self.assertEqual(len(self.player.client.progress), 1)  # not posted to the dead session again
        xbmc.Player.position = 8990.0
        self.player.sample()
        self.player.onPlayBackEnded()
        self.assertEqual(self.player.client.stops, [])
        self.assertEqual([(i["media_item_id"], i["position_ms"], i["duration_ms"]) for i in self.player.client.synced],
                         [("movie-1", 9000000, 9000000)])
        self.assertFalse(os.path.exists(self.queue))

    def test_expired_session_stopped_midway_saves_the_position(self):
        self.start(Ends(404))
        xbmc.Player.position = 3000.0
        self.player.sample()
        self.player.onPlayBackStopped()
        self.assertEqual([i["position_ms"] for i in self.player.client.synced], [3000000])


class StartedMidUpdate(unittest.TestCase):
    """Kodi can start the old service while installing a Granary update; for
    that moment it doesn't know the add-on (#9)."""

    def run_entry(self, error):
        import runpy
        import xbmcaddon
        entry = os.path.join(HERE, "..", "plugin.video.granary", "service.py")
        saved = {k: v for k, v in sys.modules.items() if k == "granary" or k.startswith("granary.")}
        for k in saved:
            del sys.modules[k]
        original = xbmcaddon.Addon

        def unknown(*a, **kw):
            raise error
        xbmcaddon.Addon = unknown
        try:
            del xbmc.LOGS[:]
            runpy.run_path(entry, run_name="__main__")
        finally:
            xbmcaddon.Addon = original
            for k in [k for k in sys.modules if k == "granary" or k.startswith("granary.")]:
                del sys.modules[k]
            sys.modules.update(saved)

    def test_leaves_quietly(self):
        self.run_entry(RuntimeError("Unknown addon id 'plugin.video.granary'."))
        self.assertTrue(any(level == xbmc.LOGINFO and "service not started: Granary is being updated" in m
                            for level, m in xbmc.LOGS))

    def test_other_errors_still_show(self):
        with self.assertRaises(RuntimeError):
            self.run_entry(RuntimeError("something else"))


class ListRefreshAfterStop(unittest.TestCase):
    """After a stop, Granary reloads its list only once Kodi's own reload is
    over: two at once can leave the list empty (#10)."""

    def setUp(self):
        self.player = service.GranaryPlayer()
        del xbmc.BUILTINS[:]
        xbmc.CONDITIONS.clear()
        xbmc.Player.playing = False
        self.old_path = xbmc.INFOLABELS.get("Container.FolderPath")
        xbmc.INFOLABELS["Container.FolderPath"] = "plugin://plugin.video.granary/?action=section_type&type=continue_watching"

    def tearDown(self):
        xbmc.CONDITIONS.clear()
        if self.old_path is None:
            xbmc.INFOLABELS.pop("Container.FolderPath", None)
        else:
            xbmc.INFOLABELS["Container.FolderPath"] = self.old_path

    def refreshes(self):
        return [b for b in xbmc.BUILTINS if b == "Container.Refresh"]

    def test_waits_for_kodis_own_reload(self):
        xbmc.CONDITIONS["Container.IsUpdating"] = True
        done = []

        def kodi_finishes():
            time.sleep(0.3)
            done.append(len(self.refreshes()))       # nothing sent while Kodi was loading
            xbmc.CONDITIONS["Container.IsUpdating"] = False
        import threading
        t = threading.Thread(target=kodi_finishes)
        t.start()
        self.player.refresh_list(first_wait=0, step=0.05, give_up=3)
        t.join()
        self.assertEqual(done, [0])
        self.assertEqual(len(self.refreshes()), 1)

    def test_quiet_screen_refreshes_once(self):
        self.player.refresh_list(first_wait=0, step=0.01, give_up=1)
        self.assertEqual(len(self.refreshes()), 1)

    def test_nothing_when_playback_started_again(self):
        xbmc.Player.playing = True                  # Up Next went straight on
        self.player.refresh_list(first_wait=0, step=0.01, give_up=1)
        self.assertEqual(self.refreshes(), [])

    def test_gives_up_when_kodi_stays_busy(self):
        xbmc.CONDITIONS["Container.IsUpdating"] = True
        self.player.refresh_list(first_wait=0, step=0.01, give_up=0.2)
        self.assertEqual(self.refreshes(), [])

    def test_only_granary_lists(self):
        xbmc.INFOLABELS["Container.FolderPath"] = "videodb://movies/titles/"
        self.player.refresh_list(first_wait=0, step=0.01, give_up=1)
        self.assertEqual(self.refreshes(), [])


class Skip(object):
    def __init__(self, segments):
        self.segments = segments

    def close(self):
        pass


class Credits(unittest.TestCase):
    def setUp(self):
        self.player = service.GranaryPlayer()
        self.player.client = FakeSilo()

    def stop_at(self, pos, segments=None, media_type="movie", total=9000.0):
        s = session(pos, total)
        s.media_type = media_type
        if segments is not None:
            s.skip = Skip(segments)
        self.player.client.stops = []
        self.player.session = s
        self.player.onPlayBackStopped()
        return self.player.client.stops[0][1]

    def test_stop_in_the_credits_marker_counts_as_watched(self):
        credits = [{"kind": "intro", "start": 30.0, "end": 90.0}, {"kind": "credits", "start": 8400.0, "end": 9000.0}]
        self.assertEqual(self.stop_at(8500.0, credits), 9000.0)       # 8.3 minutes before the end
        self.assertEqual(self.stop_at(8300.0, credits), 8300.0)       # just before the credits

    def test_no_marker_uses_the_last_part(self):
        self.assertEqual(self.stop_at(8600.0, []), 9000.0)            # film: last 5% (450 s here)
        self.assertEqual(self.stop_at(8500.0, []), 8500.0)
        self.assertEqual(self.stop_at(1450.0, [], "episode", 1500.0), 1500.0)   # episode: last 60 s at least
        self.assertEqual(self.stop_at(1400.0, [], "episode", 1500.0), 1400.0)
        self.assertEqual(self.stop_at(5800.0, None, "movie", 6000.0), 6000.0)   # markers not loaded yet: 3 min

    def test_a_short_film_only_its_last_tenth(self):
        self.assertEqual(self.stop_at(21.5, [], "movie", 30.0), 21.5)
        self.assertEqual(self.stop_at(28.0, [], "movie", 30.0), 30.0)
        # A credits marker in the first half is ignored.
        self.assertEqual(self.stop_at(2000.0, [{"kind": "credits", "start": 1000.0, "end": 1100.0}]), 2000.0)

    def test_setting_off(self):
        import xbmcaddon
        xbmcaddon.SETTINGS["credits_watched"] = "false"
        try:
            self.assertEqual(self.stop_at(8600.0, []), 8600.0)
        finally:
            xbmcaddon.SETTINGS.pop("credits_watched", None)

    def test_a_drop_in_the_credits_is_the_end_not_a_lost_connection(self):
        s = session(8500.0)
        s.skip = Skip([{"kind": "credits", "start": 8400.0, "end": 9000.0}])
        self.assertFalse(service.cut_short(s))
        s.position = 8300.0
        self.assertTrue(service.cut_short(s))


class FakeCatalog(object):
    """Silo's catalog: `titles` cards, paged and sorted like the real one."""

    def __init__(self, titles):
        self.titles = titles
        self.calls = 0
        self.state = type("S", (), {"get": lambda self, k, d=None: {"server_url": "http://silo", "profile_id": "1"}
                                    .get(k, d)})()

    def catalog(self, type=None, limit=50, cursor=None, sort=None, **kw):
        self.calls += 1
        rows = sorted(self.titles, key=lambda c: c["title"]) if sort == "title" else \
            sorted(self.titles, key=lambda c: c["added_at"], reverse=True)
        start = int(cursor or 0)
        page = rows[start:start + limit]
        more = start + limit < len(rows)
        return {"items": page, "total": len(rows), "page": {"has_more": more, "next_cursor": str(start + limit)
                                                            if more else None}}


def card(i, added="2026-01-01"):
    return {"type": "movie" if i % 2 else "series", "title": "Title %05d" % i, "year": 2000 + i % 20,
            "tmdb_id": str(i), "content_id": "c%d" % i, "added_at": "%sT00:00:%02d.000Z" % (added, i % 60),
            "poster_url": "/p/%d.jpg" % i}


class LibraryIndex(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.mkdtemp()
        self.old = (library.PAGE, library.SMALL, library.SAVE_EVERY)
        library.PAGE, library.SMALL, library.SAVE_EVERY = 10, 30, 2

    def tearDown(self):
        library.PAGE, library.SMALL, library.SAVE_EVERY = self.old

    def test_small_library_is_read_on_the_spot(self):
        silo = FakeCatalog([card(i) for i in range(25)])
        idx = library.ensure(silo, self.folder)
        self.assertEqual(len(idx.cards), 25)
        self.assertEqual(idx.match("movie", {"tmdb": 3}, "", 0)["content_id"], "c3")
        self.assertNotIn("poster_url", idx.cards[0])           # only what matching needs is kept
        calls = silo.calls
        self.assertEqual(len(library.ensure(silo, self.folder).cards), 25)
        self.assertEqual(silo.calls, calls)                    # from the device

    def test_big_library_waits_for_the_background_build(self):
        silo = FakeCatalog([card(i) for i in range(45)])
        self.assertIsNone(library.ensure(silo, self.folder))
        self.assertEqual(silo.calls, 1)                        # only the count
        self.assertTrue(library.refresh(silo, self.folder).startswith("built (45 titles"))
        self.assertEqual(len(library.ensure(silo, self.folder).cards), 45)

    def test_build_pauses_for_playback_and_carries_on(self):
        silo = FakeCatalog([card(i) for i in range(45)])
        pages = {"n": 0}

        def stop():
            pages["n"] += 1
            return pages["n"] > 3                              # playback starts after 3 pages
        self.assertEqual(library.refresh(silo, self.folder, stop=stop), "paused for playback, 30 titles read so far")
        with open(os.path.join(self.folder, "library_build.json")) as fh:
            saved = json.load(fh)
        self.assertEqual(len(saved["cards"]), 30)              # what was read before the pause
        calls = silo.calls
        self.assertTrue(library.refresh(silo, self.folder).startswith("built (45 titles"))
        self.assertEqual(silo.calls - calls, 2)                # carried on from page 4
        self.assertFalse(os.path.exists(os.path.join(self.folder, "library_build.json")))
        self.assertEqual(len({c["content_id"] for c in library.ensure(silo, self.folder).cards}), 45)

    def test_new_titles_are_added_hourly_and_rebuild_weekly(self):
        titles = [card(i) for i in range(45)]
        silo = FakeCatalog(titles)
        library.refresh(silo, self.folder)
        self.assertEqual(library.refresh(silo, self.folder), "up to date")
        titles += [card(100, "2026-02-01"), card(101, "2026-02-02")]
        path = os.path.join(self.folder, "library_index.json")
        with open(path) as fh:
            data = json.load(fh)
        data["updated_at"] -= library.UPDATE_EVERY + 1
        with open(path, "w") as fh:
            json.dump(data, fh)
        calls = silo.calls
        self.assertEqual(library.refresh(silo, self.folder), "2 new")
        self.assertEqual(silo.calls - calls, 1)                # newest first: one page
        self.assertEqual(library.ensure(silo, self.folder).match("movie", {"tmdb": 101}, "", 0)["content_id"],
                         "c101")
        with open(path) as fh:
            data = json.load(fh)
        data["built_at"] -= library.REBUILD_EVERY + 1
        with open(path, "w") as fh:
            json.dump(data, fh)
        self.assertTrue(library.refresh(silo, self.folder).startswith("built (47 titles"))

    def test_another_profile_or_server_needs_its_own(self):
        silo = FakeCatalog([card(i) for i in range(5)])
        library.ensure(silo, self.folder)
        other = FakeCatalog([card(i) for i in range(3)])
        other.state = type("S", (), {"get": lambda self, k, d=None: {"server_url": "http://silo",
                                                                     "profile_id": "2"}.get(k, d)})()
        self.assertIsNone(library.load_cached(other, self.folder))
        self.assertEqual(len(library.ensure(other, self.folder).cards), 3)

    def test_reload_keeps_a_big_index(self):
        silo = FakeCatalog([card(i) for i in range(45)])
        library.refresh(silo, self.folder)
        library.forget(self.folder, index=True)
        self.assertIsNotNone(library.load_cached(silo, self.folder))
        self.assertEqual(library.refresh(silo, self.folder), "0 new")     # marked for an update
        small = tempfile.mkdtemp()
        silo = FakeCatalog([card(i) for i in range(5)])
        library.ensure(silo, small)
        library.forget(small, index=True)
        self.assertIsNone(library.load_cached(silo, small))

    def test_search_answers_found_for_a_day_missed_for_an_hour(self):
        c = library.SearchCache(self.folder, "k")
        c.put("a", {"content_id": "c1"})
        c.put("b", None)
        c.save()
        c = library.SearchCache(self.folder, "k")
        self.assertEqual(c.get("a")["content_id"], "c1")
        self.assertIn("b", c)
        self.assertIsNone(c.get("b"))
        c.entries["a"][1] -= library.MISS_TTL + 1
        c.entries["b"][1] -= library.MISS_TTL + 1
        c.save()
        c = library.SearchCache(self.folder, "k")
        self.assertIn("a", c)
        self.assertNotIn("b", c)
        self.assertNotIn("a", library.SearchCache(self.folder, "other server"))


if __name__ == "__main__":
    unittest.main()
