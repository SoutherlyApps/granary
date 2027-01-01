"""Trakt client, library matching and Request on Silo, without a Silo server.

    python3 -m unittest tests/test_trakt.py -v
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

import xbmcgui  # noqa: E402

import fake_trakt  # noqa: E402
from granary import library, trakt, traktcalendar, traktui  # noqa: E402
from granary.api import SiloError  # noqa: E402

CARDS = [
    {"type": "movie", "title": "Sample Film", "year": 2020, "tmdb_id": "900001", "content_id": "m1"},
    {"type": "movie", "title": "Another Film", "year": 2019, "tmdb_id": "900002", "content_id": "m2"},
    {"type": "movie", "title": "Pcm Film", "year": 2015, "tmdb_id": "900005", "content_id": "m5"},
    {"type": "series", "title": "Sample Show", "year": 2021, "tmdb_id": "900003", "tvdb_id": "900003",
     "content_id": "s3"},
    {"type": "movie", "title": "The Thing", "year": 1982, "imdb_id": "tt0084787", "content_id": "m6"},
    {"type": "movie", "title": "The Thing", "year": 2011, "content_id": "m7"},
    {"type": "movie", "title": "Amélie & Friends", "year": 2001, "content_id": "m8"},
    {"type": "series", "title": "Same Id Show", "year": 2010, "tmdb_id": "900001", "content_id": "s9"},
]


class Matching(unittest.TestCase):
    def setUp(self):
        self.idx = library.Index(CARDS)

    def cid(self, *a):
        m = self.idx.match(*a)
        return m and m["content_id"]

    def test_films_by_tmdb_then_imdb_then_title_and_year(self):
        self.assertEqual(self.cid("movie", {"tmdb": 900001}, "Wrong title", 1900), "m1")
        self.assertEqual(self.cid("movie", {"tmdb": 1, "imdb": "TT0084787"}, "x", 0), "m6")
        self.assertEqual(self.cid("movie", {"tmdb": 1}, "Another Film", 2019), "m2")

    def test_title_and_year_picks_the_right_remake(self):
        self.assertEqual(self.cid("movie", {}, "The Thing", 2011), "m7")
        self.assertEqual(self.cid("movie", {}, "Thing", 1982), "m6")       # "The" ignored
        self.assertIsNone(self.cid("movie", {}, "The Thing", 1995))

    def test_year_off_by_one_only_when_unique(self):
        self.assertEqual(self.cid("movie", {}, "PCM Film", 2016), "m5")
        self.assertIsNone(self.cid("movie", {}, "The Thing", 1990))

    def test_accents_and_ampersand(self):
        self.assertEqual(self.cid("movie", {}, "Amelie and Friends", 2001), "m8")

    def test_shows_by_tvdb_first_and_kinds_kept_apart(self):
        self.assertEqual(self.cid("show", {"tvdb": 900003, "tmdb": 900001}, "x", 0), "s3")
        # tmdb 900001 is a film and a series: a show matches the series.
        self.assertEqual(self.cid("show", {"tmdb": 900001}, "x", 0), "s9")
        self.assertIsNone(self.cid("show", {}, "Sample Film", 2020))

    def test_the_beast_is_not_beast(self):
        idx = library.Index([{"type": "movie", "title": "Beast", "year": 2026, "content_id": "b1"},
                             {"type": "movie", "title": "The Beast", "year": 2026, "content_id": "b2"}])
        self.assertEqual(idx.match("movie", {}, "The Beast", 2026)["content_id"], "b2")
        self.assertEqual(idx.match("movie", {}, "Beast", 2026)["content_id"], "b1")
        idx = library.Index([{"type": "movie", "title": "The Beast", "year": 2026, "content_id": "b2"},
                             {"type": "movie", "title": "Beast", "year": 2026, "content_id": "b1"}])
        self.assertEqual(idx.match("movie", {}, "Beast", 2026)["content_id"], "b1")

    def test_cards_without_ids_or_years(self):
        idx = library.Index([{"type": "series", "title": "Slow Horses", "content_id": "s1"},
                             {"type": "movie", "title": "A House of Dynamite", "year": 2025, "content_id": "m1"},
                             {"type": "series", "title": "Shogun", "original_title": "Shōgun", "year": 2024,
                              "content_id": "s2"}])
        self.assertEqual(idx.match("show", {"tvdb": 1, "tmdb": 2}, "Slow Horses", 2022)["content_id"], "s1")
        self.assertEqual(idx.match_how("movie", {"tmdb": 1}, "A House of Dynamite", 2025)[1], "title+year")
        self.assertEqual(idx.match("show", {}, "Shōgun", 2024)["content_id"], "s2")
        stats = idx.stats()
        self.assertEqual(stats["show"], {"count": 2, "tmdb": 0, "tvdb": 0, "imdb": 0, "year": 1})

    def test_search_match(self):
        class Silo(object):
            def __init__(self, answers):
                self.answers, self.asked = answers, []

            def catalog(self, **p):
                self.asked.append(p["q"])
                return {"items": self.answers.get(p["q"], [])}
        silo = Silo({"Dune Part Two 2024": [{"type": "movie", "title": "Dune: Part Two", "year": 2024,
                                             "content_id": "d2"}]})
        card, how, seen = library.search_match(silo, "movie", {}, "Dune Part Two", 2024)
        self.assertEqual((card["content_id"], how), ("d2", "Silo search (title+year)"))
        self.assertEqual(silo.asked, ["Dune Part Two", "Dune Part Two 2024"])
        silo = Silo({"Heat": [{"type": "movie", "title": "Heat", "year": 1972, "content_id": "h1"},
                              {"type": "series", "title": "Heat", "year": 1995, "content_id": "h2"}]})
        card, how, seen = library.search_match(silo, "movie", {}, "Heat", 1995)
        self.assertIsNone(card)
        self.assertEqual([c["content_id"] for c in seen], ["h1"])

    def test_no_match(self):
        self.assertIsNone(self.cid("movie", {"tmdb": 555}, "Future Film", 2099))
        self.assertIsNone(self.cid("movie", {}, "", 0))


class ListRows(unittest.TestCase):
    def test_parse_list_link(self):
        p = trakt.parse_list_link
        self.assertEqual(p("https://trakt.tv/users/pal/lists/friends-picks?sort=rank,asc"), ("pal", "friends-picks"))
        self.assertEqual(p("trakt.tv/users/pal/lists/22"), ("pal", "22"))
        self.assertEqual(p("pal/friends-picks"), ("pal", "friends-picks"))
        self.assertEqual(p("123"), ("", "123"))
        self.assertEqual(p("https://trakt.tv/lists/22"), ("", "22"))
        self.assertIsNone(p("just words"))

    def test_sort_rows(self):
        rows = fake_trakt.WATCHLIST
        titles = lambda rs: [trakt.media_of(r)[1]["title"] for r in rs if trakt.media_of(r)[0]]  # noqa: E731
        self.assertEqual(titles(trakt.sort_rows(rows, "rank", "asc"))[:2], ["Sample Film", "Another Film"])
        self.assertEqual(titles(trakt.sort_rows(rows, "title", "asc"))[:2], ["Another Film", "Future Film"])
        self.assertEqual(titles(trakt.sort_rows(rows, "released", "desc"))[0], "Future Film")
        self.assertEqual(len(trakt.sort_rows(rows, "something-new", "asc")), len(rows))

    def test_collapse_seasons_and_episodes_into_their_show(self):
        loki = {"title": "Loki", "ids": {"trakt": 1}}
        rows = [{"type": "episode", "episode": {}, "show": loki}, {"type": "movie", "movie": {"title": "X", "ids": {"trakt": 2}}},
                {"type": "season", "season": {}, "show": loki}, {"type": "show", "show": loki},
                {"type": "person", "person": {}}]
        out = trakt.collapse(rows)
        self.assertEqual([(r["type"], trakt.media_of(r)[1]["title"]) for r in out], [("show", "Loki"), ("movie", "X")])
        self.assertEqual(rows[0]["type"], "episode")          # the cached rows aren't changed

    def test_media_of_skips_seasons(self):
        self.assertEqual(trakt.media_of({"type": "season", "season": {}, "show": {"title": "x"}})[0], None)
        self.assertEqual(trakt.media_of({"type": "person", "person": {}})[0], None)

    def test_image_urls_get_a_scheme(self):
        self.assertEqual(trakt.image({"images": {"poster": ["media.example/p.jpg"]}}, "poster"),
                         "https://media.example/p.jpg")
        self.assertEqual(trakt.image({}, "poster"), "")


class Client(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ["GRANARY_TRAKT_API"] = fake_trakt.start()
        os.environ["GRANARY_TRAKT_CLIENT_ID"] = fake_trakt.CLIENT_ID
        os.environ["GRANARY_TRAKT_CLIENT_SECRET"] = fake_trakt.CLIENT_SECRET

    def setUp(self):
        fake_trakt.STATE.reset()
        self.path = os.path.join(tempfile.mkdtemp(), "trakt.json")
        self.tc = trakt.Trakt(trakt.Tokens(self.path))

    def sign_in(self):
        start = self.tc.device_start()
        self.assertEqual(start["user_code"], "ABCD1234")
        self.assertEqual(self.tc.device_poll(start["device_code"]), "pending")
        self.assertEqual(self.tc.device_poll(start["device_code"]), "approved")

    def test_not_configured_without_credentials(self):
        import types
        saved = os.environ.pop("GRANARY_TRAKT_CLIENT_ID")
        real = sys.modules.get("granary.trakt_app")
        sys.modules["granary.trakt_app"] = types.ModuleType("granary.trakt_app")   # a build without the file's values
        try:
            self.assertFalse(trakt.configured())
        finally:
            os.environ["GRANARY_TRAKT_CLIENT_ID"] = saved
            if real:
                sys.modules["granary.trakt_app"] = real
            else:
                sys.modules.pop("granary.trakt_app", None)
        self.assertTrue(trakt.configured())
        saved = os.environ["GRANARY_TRAKT_CLIENT_ID"]
        os.environ["GRANARY_TRAKT_CLIENT_ID"] = "your client id"
        try:
            self.assertFalse(trakt.configured())
        finally:
            os.environ["GRANARY_TRAKT_CLIENT_ID"] = saved

    def test_app_without_a_secret(self):
        saved = os.environ.pop("GRANARY_TRAKT_CLIENT_SECRET")
        os.environ["GRANARY_TRAKT_CLIENT_SECRET"] = "your client secret"     # the README's example
        fake_trakt.STATE.secret = None
        try:
            self.assertTrue(trakt.configured())
            self.assertEqual(trakt.app_credentials()[1], "")
            self.sign_in()
            fake_trakt.STATE.expire_next = True
            self.assertEqual(self.tc.my_lists()[0]["name"], "Weekend")      # refreshed without a secret
            self.tc.sign_out()
            self.assertEqual(fake_trakt.STATE.revoked, ["acc-1x"])
        finally:
            os.environ["GRANARY_TRAKT_CLIENT_SECRET"] = saved

    def test_a_sign_in_from_another_trakt_app_is_cleared(self):
        from granary import kodiutils as ku
        path = os.path.join(ku.profile_dir(), "trakt.json")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        del xbmcgui.NOTIFICATIONS[:]
        trakt.Tokens(path).save(access_token="old", refresh_token="old-r", expires_at=time.time() + 999)
        self.assertFalse(traktui.tokens().signed_in)                         # no app id: the Development app's
        self.assertTrue(any("sign in to Trakt again" in m for _, m in xbmcgui.NOTIFICATIONS))
        trakt.Tokens(path).save(access_token="new", refresh_token="r", expires_at=time.time() + 999,
                                client_id=fake_trakt.CLIENT_ID)
        self.assertTrue(traktui.tokens().signed_in)
        trakt.Tokens(path).clear()

    def test_device_sign_in_saves_tokens_and_user(self):
        self.sign_in()
        tk = trakt.Tokens(self.path)
        self.assertEqual(tk.get("access_token"), "acc-1")
        self.assertEqual(tk.get("client_id"), fake_trakt.CLIENT_ID)
        self.assertEqual(tk.get("username"), "tester")
        self.assertTrue(tk.get("vip"))
        self.assertEqual(oct(os.stat(self.path).st_mode & 0o777), "0o600")

    def test_refresh_on_401_and_sign_out_revokes(self):
        self.sign_in()
        fake_trakt.STATE.expire_next = True
        self.assertEqual(self.tc.my_lists()[0]["name"], "Weekend")
        self.assertEqual(trakt.Tokens(self.path).get("refresh_token"), "ref-1x")
        self.tc.sign_out()
        self.assertEqual(fake_trakt.STATE.revoked, ["acc-1x"])
        self.assertFalse(trakt.Tokens(self.path).signed_in)

    def test_refused_refresh_signs_out(self):
        self.sign_in()
        fake_trakt.STATE.expire_next = True
        fake_trakt.STATE.refresh_token = "something-else"
        with self.assertRaises(trakt.TraktError) as cm:
            self.tc.my_lists()
        self.assertEqual(cm.exception.status, 401)
        self.assertFalse(trakt.Tokens(self.path).signed_in)

    def test_watchlist_reads_every_page_with_the_owners_sort(self):
        self.sign_in()
        old = trakt.PAGE_LIMIT
        trakt.PAGE_LIMIT = 3
        try:
            rows, sort = self.tc.watchlist()
        finally:
            trakt.PAGE_LIMIT = old
        self.assertEqual(len(rows), len(fake_trakt.WATCHLIST))
        self.assertEqual(sort, ("title", "asc"))
        pages = [c for c in fake_trakt.STATE.calls if c[1] == "/sync/watchlist"]
        self.assertEqual(len(pages), 3)

    def test_list_items_by_user_and_by_id(self):
        self.sign_in()
        self.assertEqual(len(self.tc.list_items("tester", "weekend")[0]), 2)
        self.assertEqual(len(trakt.collapse(self.tc.list_items("", "22")[0])), 1)   # episode + season -> the show
        with self.assertRaises(trakt.TraktError) as cm:
            self.tc.list_items("", "404")
        self.assertEqual(cm.exception.status, 404)

    def test_calendar_with_and_without_disc_releases(self):
        self.sign_in()
        rows = self.tc.calendar("2026-03-09", 16)
        self.assertEqual([r.get("release") for r in rows], [None] * 3 + ["cinema", "digital"])
        fake_trakt.STATE.calendar_fails = {"streaming": 500}
        self.assertEqual([r.get("release") for r in self.tc.calendar("2026-03-09", 16)], [None] * 3 + ["cinema"])
        fake_trakt.STATE.calendar_fails = {"shows": 503}
        with self.assertRaises(trakt.TraktError):
            self.tc.calendar("2026-03-09", 16)

    def test_friendly_errors(self):
        self.assertIn("Sign in again", trakt.TraktError(401).friendly)
        self.assertIn("Can't reach Trakt", trakt.TraktError(0, "timed out").friendly)


class Calendar(unittest.TestCase):
    """Trakt's calendar on this device's days (the client is in Client)."""

    def setUp(self):
        self.tz = os.environ.get("TZ")
        self.zone("Australia/Sydney")

    def tearDown(self):
        if self.tz is None:
            os.environ.pop("TZ", None)
            time.tzset()
        else:
            self.zone(self.tz)

    @staticmethod
    def zone(name):
        os.environ["TZ"] = name
        time.tzset()

    @staticmethod
    def airing(at, number, season=1, **ep):
        return {"first_aired": at, "show": {"title": "Loki", "ids": {"trakt": 1}},
                "episode": dict({"season": season, "number": number, "title": "E%d" % number}, **ep)}

    def listed(self, rows, first, last):
        import datetime
        return traktcalendar.events(rows, datetime.date(*first), datetime.date(*last))

    def test_days_are_this_devices(self):
        rows = [self.airing("2026-12-31T12:59:00.000Z", 1), self.airing("2026-12-31T13:00:00.000Z", 2),
                self.airing("2027-01-02T12:59:00.000Z", 3), self.airing("2027-01-02T13:00:00.000Z", 4)]
        got = self.listed(rows, (2027, 1, 1), (2027, 1, 2))
        self.assertEqual([(e["local_air_date"], e["episode_number"]) for e in got],
                         [("2027-01-01", 2), ("2027-01-02", 3)])
        self.zone("America/Los_Angeles")
        got = self.listed(rows, (2027, 1, 1), (2027, 1, 2))
        self.assertEqual([e["episode_number"] for e in got], [3, 4])

    def test_every_episode_once_in_order_and_films_after(self):
        film = {"released": "2027-01-01", "movie": {"title": "Film", "ids": {"trakt": 1}}, "release": "digital"}
        rows = [film, self.airing("2027-01-01T09:00:00.000Z", 2), self.airing("2027-01-01T08:00:00.000Z", 1),
                self.airing("2027-01-01T08:00:00.000Z", 1)]
        got = self.listed(rows, (2027, 1, 1), (2027, 1, 14))
        self.assertEqual([(e["title"], e.get("episode_number")) for e in got], [("Loki", 1), ("Loki", 2), ("Film", None)])

    def test_badges(self):
        badge = lambda *a, **k: traktcalendar.event(self.airing("2027-01-01T09:00:00.000Z", *a, **k))["badges"]  # noqa: E731
        self.assertEqual(badge(1), ["series_premiere"])
        self.assertEqual(badge(1, season=3), ["season_premiere"])
        self.assertEqual(badge(1, season=0), [])                     # a special
        self.assertEqual(badge(8, episode_type="season_finale"), ["finale"])
        self.assertEqual(badge(8, episode_type="standard"), [])

    def test_times_without_strptime(self):
        """Kodi breaks strptime from an add-on's second run on."""
        from granary import agenda
        self.assertEqual(agenda.local_time({"air_at": "2027-01-01T09:05:00.000Z"}), "20:05")
        self.assertEqual(agenda.local_time({"air_at": "2027-01-01T20:05:00+11:00"}), "20:05")
        for odd in ("garbage", "2027-01-01", "", None, 5):
            self.assertEqual(agenda.local_time({"air_at": odd}), "")
        lib = os.path.join(HERE, "..", "plugin.video.granary", "resources", "lib", "granary")
        for name in os.listdir(lib):
            if name.endswith(".py"):
                with open(os.path.join(lib, name), encoding="utf-8") as fh:
                    self.assertNotIn(".strptime(", fh.read(), name)

    def test_odd_rows_are_left_out(self):
        rows = [None, {}, {"show": {"title": "x"}}, {"movie": {"title": "x"}, "released": None},
                self.airing("soon", 1), self.airing(None, 2)]
        self.assertEqual(self.listed(rows, (2027, 1, 1), (2027, 1, 14)), [])


class WatchedHistory(unittest.TestCase):
    def setUp(self):
        from granary import traktwatched
        self.tw = traktwatched
        raw = {"movies": [{"plays": 1, "movie": {"title": "Heat", "year": 1995, "ids": {"trakt": 1, "tmdb": 949}}}],
               "shows": [{"show": {"title": "Slow Horses", "year": 2022, "aired_episodes": 3,
                                   "ids": {"trakt": 5, "tvdb": 1, "tmdb": 2}},
                          "seasons": [{"number": 0, "episodes": [{"number": 1, "plays": 1}]},
                                      {"number": 1, "episodes": [{"number": 1, "plays": 1}, {"number": 2, "plays": 1}]}]}]}
        self.h = traktwatched.History(traktwatched._slim(raw))

    def test_films_by_id_or_title_and_year(self):
        self.assertTrue(self.h.movie({"tmdb": "949"}, "x", 0))
        self.assertTrue(self.h.movie({}, "Heat", 1995))           # a Silo card without ids
        self.assertFalse(self.h.movie({}, "Heat", 1986))
        self.assertTrue(self.h.movie({"trakt": 1}, "", 0))

    def test_series_seasons_and_episodes(self):
        show = self.h.show({}, "Slow Horses", 0)                  # no year or ids on Silo's side
        self.assertTrue(show)
        self.assertFalse(self.h.show_complete(show))              # specials don't count: 2 of 3
        self.assertTrue(self.h.season_complete(show, 1, 2))
        self.assertFalse(self.h.season_complete(show, 1, 3))
        self.assertFalse(self.h.season_complete(show, 2, 0))      # nothing aired: no tick
        self.assertTrue(self.h.episode(show, 1, 2))
        self.assertFalse(self.h.episode(show, 2, 1))
        show["eps"]["2"] = [1]
        self.assertTrue(self.h.show_complete(show))

    def test_empty_history(self):
        h = self.tw.History(None)
        self.assertFalse(h.movie({}, "Heat", 1995))
        self.assertIsNone(h.show({}, "Slow Horses", 2022))


class FakeSilo(object):
    def __init__(self, status=None, detail=None, fail=None):
        self.status = status if status is not None else {"requests_enabled": True, "allowed": True}
        self.detail = detail or {"availability": "missing", "title": "Future Film", "poster_path": "/p.jpg",
                                 "request": {"requestable": True, "following": False, "requested_by_viewer": False}}
        self.fail = fail
        self.made = []

    def request_status(self):
        return self.status

    def request_detail(self, media_type, tmdb):
        self.asked = (media_type, tmdb)
        return self.detail

    def create_request(self, body):
        if self.fail:
            raise self.fail
        self.made.append(body)
        return {"status": "pending"}


class RequestOnSilo(unittest.TestCase):
    PARAMS = {"kind": "movie", "tmdb": "555001", "imdb": "tt0555001", "title": "Future Film", "year": "2099"}

    def setUp(self):
        traktui.ku.HOME.clearProperty(traktui.REQ_PROP)
        del xbmcgui.NOTIFICATIONS[:]
        xbmcgui.RESPONSES[:] = []
        del xbmcgui.SHOWN[:]

    def test_request_a_film(self):
        silo = FakeSilo()
        xbmcgui.RESPONSES[:] = [True]
        traktui.request_on_silo(silo, self.PARAMS)
        self.assertEqual(silo.asked, ("movie", "555001"))
        self.assertEqual(silo.made, [{"media_type": "movie", "tmdb_id": 555001, "title": "Future Film",
                                      "year": 2099, "imdb_id": "tt0555001", "poster_path": "/p.jpg"}])
        self.assertTrue(any("Requested Future Film (2099)" in m for _, m in xbmcgui.NOTIFICATIONS))

    def test_series_request_and_no_when_declined(self):
        silo = FakeSilo()
        xbmcgui.RESPONSES[:] = [False]
        traktui.request_on_silo(silo, dict(self.PARAMS, kind="show", tvdb="42"))
        self.assertEqual(silo.asked[0], "series")
        self.assertEqual(silo.made, [])
        xbmcgui.RESPONSES[:] = [True]
        traktui.request_on_silo(silo, dict(self.PARAMS, kind="show", tvdb="42"))
        self.assertEqual(silo.made[0]["tvdb_id"], 42)

    def test_already_requested_or_on_silo(self):
        silo = FakeSilo(detail={"availability": "missing", "request": {"request_id": "9", "state": "approved",
                                                                       "requestable": False}})
        traktui.request_on_silo(silo, self.PARAMS)
        self.assertEqual(silo.made, [])
        self.assertTrue(any("already requested (approved)" in m for _, m in xbmcgui.NOTIFICATIONS))
        silo = FakeSilo(detail={"availability": "available", "library_content_id": "m9"})
        traktui.request_on_silo(silo, self.PARAMS)
        self.assertTrue(any("is on Silo now" in m for _, m in xbmcgui.NOTIFICATIONS))

    def test_server_without_requests(self):
        silo = FakeSilo(status={"requests_enabled": False, "allowed": False})
        traktui.request_on_silo(silo, self.PARAMS)
        self.assertEqual(silo.made, [])
        self.assertTrue(any("isn't taking requests" in m for _, m in xbmcgui.NOTIFICATIONS))

    def test_no_tmdb_id(self):
        silo = FakeSilo()
        traktui.request_on_silo(silo, dict(self.PARAMS, tmdb=""))
        self.assertEqual(silo.made, [])

    def test_failure_is_reported(self):
        silo = FakeSilo(fail=SiloError(409, "conflict", "Already in the library"))
        xbmcgui.RESPONSES[:] = [True]
        traktui.request_on_silo(silo, self.PARAMS)
        self.assertTrue(any("Request failed" in m for _, m in xbmcgui.NOTIFICATIONS))


if __name__ == "__main__":
    unittest.main()
