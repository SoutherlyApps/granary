"""End-to-end tests for Granary against a running Silo server.

Uses stand-in Kodi modules (tests/kodistub) so the real add-on code runs:
menus are rendered into xbmcplugin.DIR, dialogs answer from xbmcgui.RESPONSES.

    SILO_URL=http://localhost:8080 SILO_USER=tester SILO_PASS=... \
        python3 -m unittest tests/test_integration.py -v

The server needs: a Movies library with "Sample Film" in two editions
(standard 4K + 1080p, and a Director's Cut), and a TV library with
"Sample Show" (see tests/README.md for the sample media script).
"""

import json
import os
import shutil
import sys
import tempfile
import threading
import time
import unittest
import uuid
from urllib import error, request

HERE = os.path.dirname(os.path.abspath(__file__))
os.environ.setdefault("GRANARY_TEST_PROFILE", tempfile.mkdtemp(prefix="granary-"))
sys.path.insert(0, os.path.join(HERE, "kodistub"))
sys.path.insert(0, os.path.join(HERE, "..", "plugin.video.granary", "resources", "lib"))

import xbmc  # noqa: E402
import xbmcaddon  # noqa: E402
import xbmcgui  # noqa: E402
import xbmcplugin  # noqa: E402

from granary import items, router, service  # noqa: E402
from granary import playback as pb  # noqa: E402
from granary import kodiutils as ku  # noqa: E402

URL = os.environ.get("SILO_URL", "http://localhost:8080")
USER = os.environ.get("SILO_USER", "tester")
PASS = os.environ.get("SILO_PASS", "")
PROFILE_DIR = os.environ["GRANARY_TEST_PROFILE"]


def run(action=None, _argv3=None, **params):
    xbmcplugin.reset()
    q = {"action": action} if action else {}
    q.update(params)
    from urllib.parse import urlencode
    argv = ["plugin://plugin.video.granary/", "1", "?" + urlencode(q)]
    if _argv3:
        argv.append(_argv3)   # what Kodi adds after its own resume dialog
    router.run(argv)
    return xbmcplugin.DIR


def labels():
    """Item labels, without the "Sort:" entry at the top of sortable lists."""
    return [li.getLabel() for (_, li, _) in xbmcplugin.DIR["items"] if not li.getLabel().startswith("[B]Sort:")]


def rows():
    """Directory entries without the "Sort:" entry at the top."""
    return [e for e in xbmcplugin.DIR["items"] if not e[1].getLabel().startswith("[B]Sort:")]


def find(label_part):
    for url, li, folder in xbmcplugin.DIR["items"]:
        if label_part in li.getLabel():
            return url, li, folder
    raise AssertionError("%r not in %r" % (label_part, labels()))


def params_of(url):
    from urllib.parse import parse_qsl
    return dict(parse_qsl(url.split("?", 1)[1]))


def discard_pending():
    """A test's prepared-but-not-played session: close it like Granary does."""
    from granary import player
    player.stop_orphan(ku.client())


def answer(*values):
    xbmcgui.RESPONSES[:] = list(values)
    del xbmcgui.SHOWN[:]


def admin_call(method, path, body=None, token=None, profile=None):
    hdrs = {"Authorization": "Bearer " + token, "Content-Type": "application/json"}
    if profile:
        hdrs["X-Profile-Id"] = profile
    req = request.Request(URL + "/api/v2" + path, method=method, headers=hdrs,
                          data=json.dumps(body).encode() if body is not None else None)
    with request.urlopen(req) as r:
        raw = r.read()
        return json.loads(raw) if raw else None


def delete_with_etag(path, token=None, profile=None):
    """DELETE a resource that wants If-Match (collections): read its ETag first."""
    hdrs = {"Authorization": "Bearer " + token}
    if profile:
        hdrs["X-Profile-Id"] = profile
    with request.urlopen(request.Request(URL + "/api/v2" + path, headers=hdrs)) as r:
        etag = r.headers.get("ETag")
    hdrs["If-Match"] = etag
    with request.urlopen(request.Request(URL + "/api/v2" + path, method="DELETE", headers=hdrs)) as r:
        return r.status


def raw_login():
    req = request.Request(URL + "/api/v2/auth/login", method="POST", headers={"Content-Type": "application/json"},
                          data=json.dumps({"username": USER, "password": PASS}).encode())
    with request.urlopen(req) as r:
        return json.loads(r.read())["access_token"]


@unittest.skipUnless(PASS, "set SILO_PASS (and SILO_URL / SILO_USER) to run against a server")
class GranaryEndToEnd(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        shutil.rmtree(PROFILE_DIR, ignore_errors=True)
        xbmcaddon.SETTINGS["server_url"] = URL
        xbmcaddon.SETTINGS["rt_scores"] = "0"      # labels as they were; test_57 turns them on
        cls.token = raw_login()
        cls.profile = admin_call("GET", "/profiles", token=cls.token)["items"][0]["id"]
        # Clean slate for the sample items.
        for cid in ("movie-tmdb-900001", "movie-tmdb-900002", "series-tvdb-900003"):
            for path in ("/favorites/", "/watchlist/"):
                try:
                    admin_call("DELETE", path + cid, token=cls.token, profile=cls.profile)
                except Exception:  # noqa: BLE001
                    pass
        for path in ("/progress/movie-tmdb-900001/position", "/watched/series-tvdb-900003",
                     "/watched/movie-tmdb-900001"):
            try:
                admin_call("DELETE", path, token=cls.token, profile=cls.profile)
            except Exception:  # noqa: BLE001
                pass
        # The sample film's files, looked up so tests do not depend on ids/sizes.
        detail = admin_call("GET", "/catalog/items/movie-tmdb-900001", token=cls.token, profile=cls.profile)
        cls.files = {}
        for v in detail["playback_variants"]:
            for f in v["parts"][0]["versions"]:
                if v.get("edition_key"):
                    cls.files["dc"] = f
                else:
                    cls.files["std_4k" if f["resolution"] == "2160p" else "std_1080"] = f
        # Sign in through the add-on's own dialogs: method 1 = username/password.
        answer(1, USER, PASS)
        run("login")

    # ------------------------------------------------------------ phase 1
    def test_01_signed_in_root_menu(self):
        st = ku.state()
        self.assertTrue(st.signed_in)
        self.assertEqual(st.get("profile_id"), self.profile)
        run()
        self.assertNotIn("Next Up", labels())      # only when Next Up is its own row in Silo (test_61)
        for want in ("Home", "Continue Watching", "Movies", "TV Shows", "Favorites", "Watchlist",
                     "Search"):
            self.assertIn(want, labels())

    def test_02_movies_catalog(self):
        run("catalog", type="movie", sort="title")
        self.assertEqual(labels(), ["Another Film (2019)", "Multi Track Film (2018)", "Pcm Film (2015)",
                                    "Sample Film (2020)"])
        self.assertEqual(xbmcplugin.DIR["content"], "movies")
        url, li, folder = find("Sample Film")
        self.assertFalse(folder)
        self.assertEqual(li.getProperty("IsPlayable"), "true")
        self.assertTrue(li.art.get("poster", "").startswith(URL + "/api/v2/artwork/"))
        self.assertEqual(li.tag.data.get("year"), 2020)
        menu = [m[0] for m in li.menu]
        self.assertIn("Play edition / version...", menu)
        self.assertIn("Add to Silo Favorites", menu)
        self.assertIn("Add to Silo Watchlist", menu)

    def test_03_tv_seasons_and_episodes(self):
        run("catalog", type="series", sort="title")
        url, li, folder = find("Sample Show")
        self.assertTrue(folder)
        run(**params_of(url))
        self.assertEqual(labels(), ["Season 1", "Season 2"])
        url, li, folder = find("Season 1")
        run(**params_of(url))
        self.assertEqual(xbmcplugin.DIR["content"], "episodes")
        self.assertEqual(len(labels()), 2)
        self.assertTrue(labels()[0].startswith("1x01."))

    def test_04_home_sections_and_search_and_genres(self):
        run("home")
        self.assertIn("Recently Added Movies", labels())
        url, li, folder = find("Recently Added Movies")
        run(**params_of(url))
        self.assertIn("Sample Film (2020)", labels())
        run("search", q="sample")
        self.assertIn("Sample Film (2020)", labels())
        self.assertIn("Sample Show", labels())
        # From the menu: the keyboard, then the results under an address
        # with the query, so Mark as watched's refresh reloads them.
        answer("sample")
        del xbmc.BUILTINS[:]
        run("search")
        upd = [b for b in xbmc.BUILTINS if b.startswith("Container.Update(")]
        self.assertEqual(len(upd), 1, xbmc.BUILTINS)
        params = params_of(upd[0][len("Container.Update("):-1])
        self.assertEqual(params, {"action": "search", "q": "sample"})
        run(**params)
        url, li, folder = find("Sample Film (2020)")
        answer()
        del xbmcgui.SHOWN[:]
        run("watched", id=params_of(url)["id"], on="1")
        self.assertIn("Container.Refresh", xbmc.BUILTINS)
        run(**params)                                  # the refresh: no keyboard, same results
        self.assertFalse([x for x in xbmcgui.SHOWN if x[0] == "input"])
        self.assertIn("Sample Film (2020)", labels())
        run("watched", id=params_of(url)["id"], on="0")
        # Cancelling the keyboard opens nothing.
        answer("")
        del xbmc.BUILTINS[:]
        run("search")
        self.assertFalse([b for b in xbmc.BUILTINS if b.startswith("Container.Update(")])
        run("genres", type="movie")
        self.assertIn("Drama", labels())
        run("libraries")
        self.assertEqual(sorted(labels()), ["Movies", "TV Shows"])
        # A library opens on its own menu: the A-Z list first, then the rows of its page in Silo.
        url, _, folder = find("Movies")
        self.assertTrue(folder)
        run(**params_of(url))
        self.assertEqual(xbmcplugin.DIR["category"], "Movies")
        self.assertEqual(labels()[0], "All titles (A-Z)")
        self.assertIn("Recently Added Movies", labels())
        self.assertNotIn("Collections", labels())                    # none on the test server
        row, _, _ = find("Recently Added Movies")
        url, _, _ = find("All titles (A-Z)")
        run(**params_of(url))
        self.assertEqual(labels(), ["Another Film (2019)", "Multi Track Film (2018)", "Pcm Film (2015)",
                                    "Sample Film (2020)"])
        run(**params_of(row))
        self.assertEqual(xbmcplugin.DIR["category"], "Recently Added Movies")
        self.assertIn("Sample Film (2020)", labels())
        self.assertNotIn("Sample Show", labels())

    def test_05_pagination(self):
        xbmcaddon.SETTINGS["page_size"] = "1"
        try:
            run("catalog", type="movie", sort="title")
            self.assertEqual(labels()[0], "Another Film (2019)")
            url, li, folder = find("Next page")
            run(**params_of(url))
            seen = [labels()[0]]
            while any("Next page" in lbl for lbl in labels()):
                url, li, folder = find("Next page")
                run(**params_of(url))
                seen.append(labels()[0])
            self.assertEqual(seen, ["Multi Track Film (2018)", "Pcm Film (2015)", "Sample Film (2020)"])
            self.assertEqual(labels(), ["Sample Film (2020)"])
        finally:
            xbmcaddon.SETTINGS["page_size"] = "50"

    def test_06_cc_mark_on_titles_with_subtitles(self):
        xbmcaddon.SETTINGS["show_cc"] = "true"
        try:
            run("catalog", type="movie", sort="title")
            marked = [lbl for lbl in labels() if lbl.endswith(items.CC_MARK)]
            self.assertEqual(marked, ["Multi Track Film (2018)" + items.CC_MARK])
            # The item handed to the player keeps a clean title.
            answer()
            run("play", id="movie-tmdb-900004", _argv3="resume:false")
            ok, li = xbmcplugin.RESOLVED[-1]
            self.assertTrue(ok)
            self.assertNotIn("CC", li.getLabel())
            discard_pending()
        finally:
            xbmcaddon.SETTINGS["show_cc"] = "false"
        run("catalog", type="movie", sort="title")
        self.assertIn("Multi Track Film (2018)", labels())

    def test_06b_quality_flags_and_studio_options(self):
        run("catalog", type="movie", sort="title")
        tag = find("Sample Film")[1].tag             # best file: 4K H.264, AAC mono
        v, a = tag.streams["video"][0], tag.streams["audio"][0]
        self.assertEqual((v.width, v.height, v.codec), (3840, 2160, "h264"))
        self.assertAlmostEqual(v.aspect, 1.78)
        self.assertEqual((a.codec, a.channels), ("aac", 1))
        multi = find("Multi Track Film")[1].tag
        self.assertEqual((multi.streams["audio"][0].codec, multi.streams["audio"][0].channels), ("ac3", 6))
        xbmcaddon.SETTINGS["show_flags"] = "false"
        try:
            run("catalog", type="movie", sort="title")
            self.assertEqual(find("Sample Film")[1].tag.streams, {"video": [], "audio": []})
        finally:
            xbmcaddon.SETTINGS["show_flags"] = "true"

    def test_07_menu_icons_are_granary_files(self):
        run()
        for url, li, folder in xbmcplugin.DIR["items"]:
            icon = li.art.get("icon", "")
            self.assertIn(os.path.join("resources", "media", "menu"), icon, li.getLabel())
            self.assertTrue(os.path.exists(icon), icon)
        run("shows_menu")
        self.assertTrue(find("Next Up")[1].art["icon"].endswith("nextup.png"))

    def test_08_later_pages_keep_the_first_pages_view(self):
        # Title A-Z: page 1 = Sample Film (movie), page 2 = Sample Show (series).
        for cid in ("movie-tmdb-900001", "series-tvdb-900003"):
            run("watchlist_set", id=cid, on="1")
        xbmcaddon.SETTINGS["page_size"] = "1"
        xbmcaddon.SETTINGS["watchlist_sort"] = "2"
        try:
            run("watchlist")
            self.assertEqual(labels()[0], "Sample Film (2020)")
            self.assertEqual(xbmcplugin.DIR["content"], "movies")
            url, li, folder = find("Next page")
            run(**params_of(url))
            self.assertEqual(labels()[0], "Sample Show")
            self.assertEqual(xbmcplugin.DIR["content"], "movies")     # not "tvshows"
        finally:
            xbmcaddon.SETTINGS["page_size"] = "50"
            xbmcaddon.SETTINGS["watchlist_sort"] = "0"
            for cid in ("movie-tmdb-900001", "series-tvdb-900003"):
                run("watchlist_set", id=cid, on="0")

    # ------------------------------------------------------------ phase 2 + editions/versions
    def test_10_play_choose_edition_and_version(self):
        # Silo lists editions per viewer, the remembered one first: start from
        # Standard remembered (a short play of its 4K file), whatever ran before.
        client = ku.client()
        start = client.playback_start(pb.build_start_request(self.files["std_4k"]["file_id"], self.profile,
                                                             {"max_resolution": "2160p"}))
        client.playback_stop(start["session_id"], str(uuid.uuid4()), 1, 5.0)
        client.clear_resume("movie-tmdb-900001")
        detail = client.item("movie-tmdb-900001")
        # Edition dialog: index 0 = Standard; version dialog: index 0 = 4K.
        answer(0, 0)
        run("play", id="movie-tmdb-900001")
        shown = [s for s in xbmcgui.SHOWN if s[0] == "select"]
        self.assertEqual(shown[0][1][0], "Choose edition")
        # Exactly Silo's order: Granary doesn't re-rank editions.
        self.assertEqual([r[0] for r in shown[0][1][1]],
                         [pb.edition_label(v) for v in detail["playback_variants"]])
        self.assertEqual([r[0] for r in shown[0][1][1]], ["Standard", "Director's Cut"])
        self.assertIn("Standard: choose version", shown[1][1][0])
        self.assertTrue(shown[1][1][1][0][0].startswith("4K"))
        self.assertTrue(shown[1][1][1][1][0].startswith("FHD 1080p"))
        ok, li = xbmcplugin.RESOLVED[-1]
        self.assertTrue(ok)
        self.assertIn("/api/v2/stream/", li.path)
        self.assertIn("st=", li.path)
        # The stream really serves the 4K file.
        r = request.urlopen(request.Request(li.path, headers={"Range": "bytes=0-15"}))
        self.assertEqual(r.getcode(), 206)
        self.assertTrue(r.headers["Content-Range"].endswith("/%d" % self.files["std_4k"]["file_size"]))
        pending = ku.peek_pending()
        self.assertEqual(pending["content_id"], "movie-tmdb-900001")
        type(self).stream_url = li.path
        # Where the stream came from goes to the log (for CDN problems).
        logs = [m for _, m in xbmc.LOGS]
        self.assertTrue(any(m.startswith("[plugin.video.granary] API reply: CDN: none recognised") for m in logs),
                        logs[-10:])
        src = [m for m in logs if "stream source:" in m]
        self.assertTrue(src, logs[-10:])
        self.assertIn("stream source: the Silo server; CDN: none recognised", src[-1])
        self.assertIn("HTTP 206", src[-1])
        self.assertIn("Mbit/s over the first MB", src[-1])

    def test_11_service_reports_progress_and_stop(self):
        player = service.GranaryPlayer()
        xbmc.Player.file = self.stream_url
        xbmc.Player.playing = True
        xbmc.Player.position = 3.0
        player.onAVStarted()
        self.assertIsNotNone(player.session)
        xbmc.Player.position = 18.0
        player.onPlayBackPaused()
        xbmc.Player.position = 21.5
        player.sample()
        # A stall mid-film: logged with its position, and the stream checked.
        player.onPlayBackResumed()
        player.session.started -= 3600
        player.session.position = 4350.0
        xbmc.CONDITIONS["Player.Caching"] = True
        player.watch_buffering()
        player.session.stall_since -= 7
        xbmc.CONDITIONS["Player.Caching"] = False
        player.watch_buffering()
        logs = [m for _, m in xbmc.LOGS]
        self.assertTrue(any("buffering at 1:12:30 for 7 s (stall 1 this playback)" in m for m in logs), logs[-5:])
        for _ in range(100):
            if any("after buffering, stream source: the Silo server" in m for _, m in xbmc.LOGS):
                break
            time.sleep(0.1)
        self.assertTrue(any("after buffering, stream source: the Silo server" in m for _, m in xbmc.LOGS))
        player.session.position = 21.5
        xbmc.Player.playing = False
        player.onPlayBackStopped()
        self.assertTrue(any("playback summary: 1 stall(s), 7 s buffering in total" in m for _, m in xbmc.LOGS))
        self.assertIsNone(player.session)
        detail = admin_call("GET", "/catalog/items/movie-tmdb-900001", token=self.token, profile=self.profile)
        ud = detail["user_data"]
        self.assertAlmostEqual(ud["position_seconds"], 21.5, delta=1)
        self.assertEqual(str(ud["last_file_id"]), self.files["std_4k"]["file_id"])
        self.assertFalse(ud.get("last_edition_key"))

    def test_12_resume_prompt_and_start_offset(self):
        # Edition dialog preselects last watched (Standard); version: 1 = 1080p; resume: 0 = resume.
        answer(0, 1, 0)
        run("play", id="movie-tmdb-900001")
        selects = [s for s in xbmcgui.SHOWN if s[0] == "select"]
        self.assertEqual(selects[0][1][2], 0, "Standard should be preselected as last watched")
        menus = [s for s in xbmcgui.SHOWN if s[0] == "contextmenu"]
        self.assertTrue(menus and menus[0][1][0].startswith("Resume from 0:2"))
        ok, li = xbmcplugin.RESOLVED[-1]
        self.assertTrue(ok)
        self.assertGreater(float(li.getProperty("StartOffset") or 0), 20)
        r = request.urlopen(request.Request(li.path, headers={"Range": "bytes=0-15"}))
        self.assertTrue(r.headers["Content-Range"].endswith("/%d" % self.files["std_1080"]["file_size"]))
        discard_pending()

    def test_13_directors_cut(self):
        answer(1, 1)  # Director's Cut; then "Play from beginning"
        run("play", id="movie-tmdb-900001")
        ok, li = xbmcplugin.RESOLVED[-1]
        self.assertTrue(ok)
        self.assertIn("Director's Cut", li.tag.data.get("title", ""))
        r = request.urlopen(request.Request(li.path, headers={"Range": "bytes=0-15"}))
        self.assertTrue(r.headers["Content-Range"].endswith("/%d" % self.files["dc"]["file_size"]))
        discard_pending()

    def test_14_auto_mode_no_dialogs(self):
        xbmcaddon.SETTINGS.update(edition_mode="1", version_mode="1", max_resolution="1", resume_mode="2")
        try:
            answer()
            run("play", id="movie-tmdb-900001")
            self.assertFalse([s for s in xbmcgui.SHOWN if s[0] in ("select", "contextmenu")])
            ok, li = xbmcplugin.RESOLVED[-1]
            r = request.urlopen(request.Request(li.path, headers={"Range": "bytes=0-15"}))
            # The last edition played (test_13) was the Director's Cut: auto mode
            # keeps to it, and its only file is 1080p.
            self.assertTrue(r.headers["Content-Range"].endswith("/%d" % self.files["dc"]["file_size"]))
        finally:
            xbmcaddon.SETTINGS.update(edition_mode="0", version_mode="0", max_resolution="0", resume_mode="0")
            discard_pending()

    def test_15_cancel_edition_dialog(self):
        answer(-1)
        run("play", id="movie-tmdb-900001")
        ok, li = xbmcplugin.RESOLVED[-1]
        self.assertFalse(ok)

    def test_16_play_episode_and_mark_watched_on_end(self):
        answer()
        run("play", id="series-tvdb-900003")  # a series plays its next episode
        ok, li = xbmcplugin.RESOLVED[-1]
        self.assertTrue(ok)
        pending = ku.peek_pending()
        ep = pending["content_id"]
        player = service.GranaryPlayer()
        xbmc.Player.file, xbmc.Player.playing, xbmc.Player.position = li.path, True, 1.0
        player.onAVStarted()
        xbmc.Player.position = 19.0
        player.sample()
        xbmc.Player.playing = False
        player.onPlayBackEnded()
        d = admin_call("GET", "/catalog/items/" + ep, token=self.token, profile=self.profile)
        self.assertTrue((d.get("user_data") or {}).get("played") or (d.get("user_state") or {}).get("played"))

    def test_17_kodi_resume_dialog_is_respected(self):
        """Issue #2: Kodi asks "Resume from ..." itself for items with a resume
        point and passes resume:true/false; Granary must not ask again, must
        give Kodi the right resume point, and fix the start if Kodi lands elsewhere."""
        from granary.api import SiloClient
        import uuid
        client = SiloClient(ku.state())
        fid = client.item("movie-tmdb-900002")["playback_variants"][0]["default_file_id"]
        from granary import playback as pb
        plan = pb.resolve_plan(client.playback_start(pb.build_start_request(fid, ku.state().get("profile_id"), {},
                                                                            start_position=0)), client.absolute)
        client.playback_progress(plan["session_id"], 1, 15.0, False)
        client.playback_stop(plan["session_id"], str(uuid.uuid4()), 2, 15.0, False)

        answer()
        run("play", _argv3="resume:true", id="movie-tmdb-900002")
        self.assertFalse([s for s in xbmcgui.SHOWN if s[0] == "contextmenu"], "asked to resume twice")
        ok, li = xbmcplugin.RESOLVED[-1]
        self.assertTrue(ok)
        self.assertAlmostEqual(li.tag.data["resumepoint"][0], 15.0, delta=1)
        self.assertAlmostEqual(float(li.getProperty("StartOffset")), 15.0, delta=1)
        pending = ku.peek_pending()
        self.assertAlmostEqual(pending["expected_start"], 15.0, delta=1)

        # Kodi started at 0 anyway (stale bookmark / seek failure): the service corrects it.
        player = service.GranaryPlayer()
        xbmc.Player.file, xbmc.Player.playing, xbmc.Player.position, xbmc.Player.CALLS = li.path, True, 0.4, []
        player.onAVStarted()
        self.assertIsNotNone(player.session.check_start_at)
        player.fix_start(player.session)
        seeks = [c for c in xbmc.Player.CALLS if c[0] == "seekTime"]
        self.assertEqual(len(seeks), 1)
        self.assertAlmostEqual(seeks[0][1], 15.0, delta=1)
        # Already in the right place: no extra seek.
        xbmc.Player.CALLS = []
        player.fix_start(player.session)
        self.assertEqual(xbmc.Player.CALLS, [])
        xbmc.Player.playing = False
        player.onPlayBackStopped()

        answer()
        run("play", _argv3="resume:false", id="movie-tmdb-900002")
        self.assertFalse([s for s in xbmcgui.SHOWN if s[0] == "contextmenu"])
        ok, li = xbmcplugin.RESOLVED[-1]
        self.assertEqual(li.getProperty("StartOffset"), "")
        self.assertEqual(li.tag.data["resumepoint"], (0.0, 0.0))
        self.assertEqual(ku.peek_pending()["expected_start"], 0.0)
        discard_pending()

    def test_18_unplayed_session_closed_before_next_play(self):
        """Kodi never started the stream (failed/cancelled): the next play
        closes that Silo session first, so accounts with a stream limit
        aren't blocked by it."""
        answer()
        run("play", _argv3="resume:false", id="movie-tmdb-900002")
        first = ku.peek_pending()["session_id"]
        answer()
        run("play", _argv3="resume:false", id="movie-tmdb-900002")
        second = ku.peek_pending()["session_id"]
        self.assertNotEqual(first, second)
        self.assertTrue(any("closed unused session %s" % first in m for _, m in xbmc.LOGS))
        discard_pending()

    # ------------------------------------------------------------ phase 3
    def test_20_favorites_add_list_remove(self):
        run("favorite", id="movie-tmdb-900001", on="1")
        self.assertIn("Added to Favorites", [n[1] for n in xbmcgui.NOTIFICATIONS])
        run("favorites")
        self.assertEqual(labels(), ["Sample Film (2020)"])
        url, li, folder = find("Sample Film")
        self.assertIn("Remove from Silo Favorites", [m[0] for m in li.menu])
        run("favorite", id="movie-tmdb-900001", on="0")
        run("favorites")
        self.assertEqual(labels(), ["Your Favorites is empty"])

    def test_21_watchlist_add_list_remove(self):
        run("watchlist_set", id="series-tvdb-900003", on="1")
        run("watchlist_set", id="movie-tmdb-900002", on="1")
        run("watchlist")
        self.assertEqual(sorted(labels()), ["Another Film (2019)", "Sample Show"])
        url, li, folder = find("Sample Show")
        self.assertIn("Remove from Silo Watchlist", [m[0] for m in li.menu])
        run("watchlist_set", id="series-tvdb-900003", on="0")
        run("watchlist_set", id="movie-tmdb-900002", on="0")
        run("watchlist")
        self.assertEqual(labels(), ["Your Watchlist is empty"])

    def test_22_mark_watched_unwatched(self):
        run("watched", id="movie-tmdb-900002", on="1")
        run("catalog", type="movie", sort="title")
        url, li, folder = find("Another Film")
        self.assertEqual(li.tag.data.get("playcount"), 1)
        self.assertIn("Mark as unwatched", [m[0] for m in li.menu])
        run("watched", id="movie-tmdb-900002", on="0")
        run("catalog", type="movie", sort="title")
        url, li, folder = find("Another Film")
        self.assertIsNone(li.tag.data.get("playcount"))

    # ------------------------------------------------------------ phase 4
    def test_30_continue_watching(self):
        run("section_type", type="continue_watching")
        self.assertIn("Sample Film (2020)", labels())
        url, li, folder = find("Sample Film")
        self.assertIn("Play from beginning", [m[0] for m in li.menu])

    def test_31_next_up(self):
        run("section_type", type="next_up")
        self.assertTrue(all(lbl.startswith("Sample Show") or "x0" in lbl for lbl in labels()), labels())

    def test_32_choose_audio_and_subtitles(self):
        # ask=1: edition 1 (Standard), version 1 (1080p); one audio track -> no audio
        # dialog; no subtitles -> no subtitle dialog; resume -> from beginning.
        answer(0, 1, 1)
        run("play", id="movie-tmdb-900001", ask="1")
        ok, li = xbmcplugin.RESOLVED[-1]
        self.assertTrue(ok)
        discard_pending()

    def test_35_track_choice_on_direct_play(self):
        # One edition, one file -> straight to Audio (1 = French) and
        # Subtitles (2 = the external .srt; 0 = Off, 1 = embedded).
        answer(1, 2)
        run("play", id="movie-tmdb-900004", ask="1")
        selects = [s for s in xbmcgui.SHOWN if s[0] == "select"]
        self.assertEqual([s[1][0] for s in selects], ["Audio language", "Subtitles"])
        audio_rows = selects[0][1][1]
        self.assertTrue(audio_rows[0][0].startswith("English"))
        self.assertIn("file default", audio_rows[0][1])
        self.assertTrue(audio_rows[1][0].startswith("French"))
        self.assertEqual(selects[0][1][2], 0)               # preselects the profile's track
        self.assertEqual(selects[1][1][1][0][0], "Off")
        ok, li = xbmcplugin.RESOLVED[-1]
        self.assertTrue(ok)
        self.assertIn("/api/v2/stream/", li.path)          # still direct play
        self.assertEqual(len(li.subs), 1)                   # only the external file is added
        # subrip_sidecar_v1: the original .srt, not WebVTT, so Kodi's
        # subtitle position adjustment applies to it.
        self.assertTrue(li.subs[0].endswith(".en.srt"), li.subs[0])
        with open(li.subs[0]) as fh:
            text = fh.read()
        self.assertIn("Hello from an external subtitle", text)
        self.assertNotIn("WEBVTT", text)
        pending = ku.peek_pending()
        self.assertEqual(pending["audio_index"], 1)
        self.assertEqual(pending["subtitle"], {"mode": "added", "ord": 0})
        player = service.GranaryPlayer()
        xbmc.Player.file, xbmc.Player.playing, xbmc.Player.position = li.path, True, 0.0
        xbmc.Player.AUDIO, xbmc.Player.CALLS = ["eng", "fra"], []
        # Kodi lists the added file first, then the file's own stream.
        xbmc.KODI_SUBTITLES[:] = [{"index": 0, "language": "eng", "name": "granary 0 (External)"},
                                  {"index": 1, "language": "eng", "name": "SUBRIP"}]
        player.onAVStarted()
        self.assertIn(("setAudioStream", 1), xbmc.Player.CALLS)
        self.assertIn(("setSubtitleStream", 0), xbmc.Player.CALLS)
        xbmc.Player.playing = False
        player.onPlayBackStopped()

    def test_36_converted_stream_when_over_max_resolution(self):
        xbmcaddon.SETTINGS.update(edition_mode="1", version_mode="1", max_resolution="2", resume_mode="2")
        try:
            answer()
            run("play", id="movie-tmdb-900002")  # a single 720p file plays directly
            ok, li = xbmcplugin.RESOLVED[-1]
            self.assertIn("/api/v2/stream/", li.path)
            discard_pending()
            answer(0)  # Sample Film, Standard: no file is <=720p, so the server converts the 4K one
            xbmcaddon.SETTINGS.update(edition_mode="0")
            run("play", id="movie-tmdb-900001")
            ok, li = xbmcplugin.RESOLVED[-1]
            self.assertTrue(ok)
            self.assertIn("master.m3u8", li.path)
            self.assertTrue(li.mime and "mpegurl" in li.mime)
            player = service.GranaryPlayer()
            xbmc.Player.file, xbmc.Player.playing, xbmc.Player.position = li.path, True, 2.0
            player.onAVStarted()
            self.assertIsNotNone(player.session)
            xbmc.Player.playing = False
            player.onPlayBackStopped()
        finally:
            xbmcaddon.SETTINGS.update(edition_mode="0", version_mode="0", max_resolution="0", resume_mode="0")

    def test_37_direct_play_lpcm_and_non_default_audio_without_conversion(self):
        # Silo used to refuse direct play for LPCM audio and for a non-default
        # audio track, then fail with client_hls_unsupported when conversion
        # was off. Both must play the original file now.
        xbmcaddon.SETTINGS.update(allow_transcode="false", resume_mode="2")
        try:
            answer()
            run("play", id="movie-tmdb-900005")          # LPCM 24-bit audio
            ok, li = xbmcplugin.RESOLVED[-1]
            self.assertTrue(ok)
            self.assertIn("/api/v2/stream/", li.path)
            discard_pending()
            answer(1, 0)                                  # French audio, subtitles off
            run("play", id="movie-tmdb-900004", ask="1")
            ok, li = xbmcplugin.RESOLVED[-1]
            self.assertTrue(ok)
            self.assertIn("/api/v2/stream/", li.path)
            self.assertEqual(ku.peek_pending()["audio_index"], 1)
            discard_pending()
        finally:
            xbmcaddon.SETTINGS.update(allow_transcode="true", resume_mode="0")

    def test_38_ask_language_and_subtitles_from_settings(self):
        xbmcaddon.SETTINGS.update(audio_mode="1", subtitle_mode="1", resume_mode="2")
        try:
            answer(1, 1)                                   # French, embedded English subtitles
            run("play", id="movie-tmdb-900004")
            heads = [s[1][0] for s in xbmcgui.SHOWN if s[0] == "select"]
            self.assertEqual(heads, ["Audio language", "Subtitles"])
            pending = ku.peek_pending()
            self.assertEqual(pending["audio_index"], 1)
            self.assertEqual(pending["subtitle"], {"mode": "embedded", "ord": 0})
            discard_pending()
            answer()                                       # single track, no subtitles: no questions
            run("play", id="movie-tmdb-900002")
            self.assertFalse([s for s in xbmcgui.SHOWN if s[0] == "select"])
            discard_pending()
        finally:
            xbmcaddon.SETTINGS.update(audio_mode="0", subtitle_mode="0", resume_mode="0")

    def test_39_sort_watchlist_and_catalog(self):
        for cid in ("movie-tmdb-900001", "movie-tmdb-900002", "movie-tmdb-900004"):
            run("watchlist_set", id=cid, on="1")
        try:
            run("watchlist")
            url, li, folder = xbmcplugin.DIR["items"][0]
            self.assertEqual(li.getLabel(), "[B]Sort:[/B] Date added (newest first)")
            self.assertEqual(labels(), ["Multi Track Film (2018)", "Another Film (2019)", "Sample Film (2020)"])
            answer(2)                                      # Title A-Z
            run(**params_of(url))
            self.assertEqual(xbmcaddon.SETTINGS["watchlist_sort"], "2")
            self.assertIn("Container.Update(plugin://plugin.video.granary/?action=watchlist,replace)", xbmc.BUILTINS)
            run("watchlist")
            self.assertEqual(labels(), ["Another Film (2019)", "Multi Track Film (2018)", "Sample Film (2020)"])
            url, li, folder = find("Sample Film")
            self.assertIn("Remove from Silo Watchlist", [m[0] for m in li.menu])
            xbmcaddon.SETTINGS["watchlist_sort"] = "4"     # release date, newest first
            run("watchlist")
            self.assertEqual(labels(), ["Sample Film (2020)", "Another Film (2019)", "Multi Track Film (2018)"])
            # Catalog lists re-open with the new sort in their address.
            run("catalog", type="movie", sort="title")
            url, li, folder = xbmcplugin.DIR["items"][0]
            self.assertEqual(li.getLabel(), "[B]Sort:[/B] Title A-Z")
            answer(3)                                      # Title Z-A
            run(**params_of(url))
            new = [b for b in xbmc.BUILTINS if b.startswith("Container.Update(") and "action=catalog" in b][-1]
            self.assertIn("sort=-title", new)
            run(**params_of(new[len("Container.Update("):-len(",replace)")]))
            self.assertEqual(labels()[0], "Sample Film (2020)")
        finally:
            xbmcaddon.SETTINGS["watchlist_sort"] = "0"
            for cid in ("movie-tmdb-900001", "movie-tmdb-900002", "movie-tmdb-900004"):
                run("watchlist_set", id=cid, on="0")

    def test_33_device_code_sign_in(self):
        st = ku.state()
        saved = dict(st.data)
        st.clear_session()

        seen = {}

        def approve():
            # Wait for the sign-in screen, read its QR code like a phone would,
            # then approve as the user.
            for _ in range(100):
                wins = [w for w in xbmcgui.WindowDialog.INSTANCES if w.shown and getattr(w, "text", None)]
                if wins:
                    win = wins[-1]
                    text = win.text.text
                    code = text.split("enter the code")[1].split("[B]")[1].split("[/B]")[0]
                    seen["text"] = text
                    admin_call("POST", "/auth/device/approve", {"code": code.replace("-", "")}, token=self.token)
                    return
                time.sleep(0.2)

        answer(0)  # method 0 = code
        t = threading.Thread(target=approve)
        t.start()
        try:
            ok = __import__("granary.signin", fromlist=["x"]).login()
        finally:
            t.join()
        self.assertTrue(ok)
        self.assertIn("Scan the code", seen["text"])
        self.assertFalse(any(w.shown for w in xbmcgui.WindowDialog.INSTANCES))     # closed afterwards
        st = ku.state()
        self.assertTrue(st.signed_in)
        self.assertTrue(st.get("profile_id"))
        run("catalog", type="movie", sort="title")
        self.assertIn("Sample Film (2020)", labels())
        if not st.get("profile_id"):
            st.update(**saved)

    def test_34_pin_profile(self):
        try:
            prof = admin_call("POST", "/profiles", {"name": "Locked", "pin": "4321"}, token=self.token)
        except Exception as exc:  # noqa: BLE001
            if getattr(exc, "code", None) == 403:
                self.skipTest("this account may not create profiles (not an admin)")
            # already exists from an earlier run
            prof = [p for p in admin_call("GET", "/profiles", token=self.token)["items"] if p["name"] == "Locked"][0]
        try:
            client = ku.client()
            profiles = client.profiles()
            idx = [p["id"] for p in profiles].index(prof["id"])
            answer(idx, "4321")
            ok = __import__("granary.signin", fromlist=["x"]).choose_profile(client, force=True)
            self.assertTrue(ok)
            st = ku.state()
            self.assertEqual(st.get("profile_id"), prof["id"])
            self.assertTrue(st.get("profile_token"))
            run("catalog", type="movie", sort="title")
            self.assertIn("Sample Film (2020)", labels())
            # Wrong PIN is refused.
            answer(idx, "0000")
            self.assertFalse(__import__("granary.signin", fromlist=["x"]).choose_profile(client, force=True))
        finally:
            admin_call("DELETE", "/profiles/" + prof["id"], token=self.token, profile=self.profile)
            st = ku.state()
            st.update(profile_id=self.profile, profile_name="Tester", profile_token=None)

    # ------------------------------------------------------------ calendar
    def test_41_calendar(self):
        run("calendar", start="2021-01-05")
        lbls = labels()
        self.assertTrue(lbls[0].startswith("[B]Show:[/B] Everything"), lbls)
        self.assertIn("Earlier", lbls[1])
        ep = [lbl for lbl in lbls if "S01E01" in lbl]
        self.assertEqual(len(ep), 1, lbls)
        self.assertIn("Sample Show · S01E01 · Episode 1 of Season 1", ep[0])
        self.assertIn("Series premiere", ep[0])
        self.assertIn("Mon 11 Jan", ep[0])
        url, li, folder = find("S01E01")
        self.assertTrue(folder)
        self.assertEqual(params_of(url), {"action": "seasons", "id": "series-tvdb-900003"})
        # The library details are there for the info panel, not just the date.
        tag = li.getVideoInfoTag()
        self.assertTrue(tag.streams["video"], "quality flags missing")
        self.assertEqual(tag.data.get("tvshowtitle"), "Sample Show")
        self.assertIn("S01E01", tag.data.get("title"))          # still the calendar's line
        self.assertNotEqual(li.getProperty("IsPlayable"), "true")
        self.assertIn("start=2021-01-19", find("Later")[0])
        # The filter is remembered: My Watchlist is empty here.
        answer(3)
        run("calendar_filter")
        self.assertEqual(xbmcaddon.SETTINGS["calendar_filter"], "3")
        try:
            run("calendar", start="2021-01-05")
            self.assertTrue(labels()[0].endswith("My Watchlist"))
            self.assertTrue(any(lbl.startswith("Nothing on the calendar") for lbl in labels()))
        finally:
            xbmcaddon.SETTINGS["calendar_filter"] = "0"

    def test_42_calendar_odd_replies(self):
        """Odd events are shown or skipped, and a failing list keeps the
        Show: line so another one can be chosen."""
        from granary import api
        odd = {"events": [
            {"date": "2026-12-05", "items": [
                {"type": "movie", "title": "Film Without Id", "content_id": None, "air_date": None,
                 "local_air_date": None, "air_at": "2026-12-05T08:00:00+11:00", "badges": ["digital"]},
                {"type": "movie", "title": "A Film", "content_id": "movie-x", "air_date": "2026-12-05T00:00:00Z",
                 "badges": None, "watched": True},
                {"type": "episode", "title": "Show", "season_number": "2", "episode_number": None,
                 "series_id": None, "content_id": None, "air_at": "garbage"},
                {"type": "season_premiere", "title": "Other", "season_number": 3, "episode_number": 1,
                 "series_id": "series-y", "air_at": "2026-12-05T10:30:00Z", "badges": ["season_premiere"]},
                "not an event", None]},
            {"date": None, "items": None}, "junk"]}
        real = api.SiloClient.calendar
        try:
            api.SiloClient.calendar = lambda *a, **k: odd
            run("calendar", start="2026-12-04")
            lbls = labels()
            self.assertTrue(lbls[0].startswith("[B]Show:[/B]"), lbls)
            self.assertTrue(any("Film Without Id" in lbl and "Digital release" in lbl for lbl in lbls), lbls)
            self.assertTrue(any("A Film" in lbl for lbl in lbls), lbls)
            self.assertTrue(any(lbl.split("   ")[-1] == "Show" for lbl in lbls), lbls)
            self.assertTrue(any("Other · S03E01" in lbl for lbl in lbls), lbls)
            self.assertEqual(params_of(find("Other")[0]), {"action": "seasons", "id": "series-y"})

            def boom(*a, **k):
                raise api.SiloError(500, "internal", "The server had a problem")
            api.SiloClient.calendar = boom
            run("calendar")
            lbls = labels()
            self.assertTrue(lbls[0].startswith("[B]Show:[/B]"), lbls)
            self.assertTrue(any(lbl.startswith("Couldn't load this list") for lbl in lbls), lbls)
            self.assertIn("Later", lbls[-1])

            api.SiloClient.calendar = lambda *a, **k: None
            run("calendar")
            self.assertTrue(any(lbl.startswith("Nothing on the calendar") for lbl in labels()))
        finally:
            api.SiloClient.calendar = real

    def test_45_saved_servers(self):
        """A second address of the same server shares the sign-in; switching
        needs no new sign-in; speeds are compared; switching back works."""
        from granary import servers
        first = ku.state().get("server_url")
        second = first.replace("localhost", "127.0.0.1")
        self.assertNotEqual(first, second)
        try:
            run()
            self.assertFalse(any(lbl.startswith("Switch server") for lbl in labels()))
            # Servers dialog: "Add a server..." comes after the one saved server.
            answer(1, second, "Second", True, True)
            run("server")
            st = ku.state()
            self.assertEqual(st.get("server_url"), second)
            self.assertEqual(xbmcaddon.SETTINGS["server_url"], second)
            self.assertTrue(st.signed_in)
            self.assertTrue(any("same Silo server" in str(x[1]) for x in xbmcgui.SHOWN if x[0] == "yesno"))
            data = servers.load()
            self.assertEqual([s["key"] for s in data["servers"]][0], data["servers"][1]["key"])
            self.assertTrue(data["servers"][1]["key"].startswith("id:"))
            run()
            self.assertIn("Switch server (Second)", labels())
            run("watchlist")   # signed in through the second address
            # Compare speeds: third extra row after two servers.
            answer(3)
            run("server")
            view = [x[1] for x in xbmcgui.SHOWN if x[0] == "textviewer"]
            self.assertTrue(view, xbmcgui.SHOWN)
            self.assertEqual(view[0][1].count("Mbit/s"), 2, view[0][1])
            self.assertTrue(any("speed test: server Second" in m for _, m in xbmc.LOGS))
            # Back to the first address.
            answer(0)
            run("server")
            self.assertEqual(ku.state().get("server_url"), first)
            self.assertTrue(ku.state().signed_in)
            run("watchlist")
        finally:
            st = ku.state()
            if st.get("server_url") != first:
                servers.switch_to(first)
            data = servers.load()
            data["servers"] = [s for s in data["servers"] if s["url"] != second]
            save_key = data["servers"][0]["key"] if data["servers"] else None
            if save_key:
                data["servers"][0]["key"] = "url:" + first
                data["sessions"]["url:" + first] = data["sessions"].pop(save_key, {})
            servers.save(data)
            xbmcaddon.SETTINGS["server_url"] = first

    def test_46_address_changed_in_settings_keeps_sign_in(self):
        from granary import servers
        first = ku.state().get("server_url")
        other = first.replace("localhost", "127.0.0.1")
        try:
            xbmcaddon.SETTINGS["server_url"] = other
            client = ku.client()
            self.assertEqual(client.state.get("server_url"), other)
            self.assertFalse(client.state.signed_in)    # a new address signs in on its own
            xbmcaddon.SETTINGS["server_url"] = first
            client = ku.client()
            self.assertTrue(client.state.signed_in)     # the old sign-in came back
            run("watchlist")
        finally:
            xbmcaddon.SETTINGS["server_url"] = first
            ku.client()
            data = servers.load()
            data["servers"] = [s for s in data["servers"] if s["url"] != other]
            data["sessions"].pop("url:" + other, None)
            servers.save(data)

    def _start_episode(self, cid, **params):
        from granary import service as svc
        answer()
        run("play", id=cid, start="0", **params)
        ok, li = xbmcplugin.RESOLVED[-1]
        self.assertTrue(ok)
        player = svc.GranaryPlayer()
        xbmc.Player.file, xbmc.Player.playing, xbmc.Player.position = li.path, True, 1.0
        xbmc.Player.TOTAL = 20.0
        player.onAVStarted()
        skip = player.session.skip
        for _ in range(100):
            if skip.loaded:
                break
            time.sleep(0.05)
        self.assertTrue(skip.loaded)
        return player, skip

    def _tick(self, player, pos):
        xbmc.Player.position = pos
        player.sample()
        player.watch_skips()

    def test_47_skip_intro_and_up_next(self):
        ep1, ep2 = "episode-tvdb-900003-1-1", "episode-tvdb-900003-1-2"
        file_id = admin_call("GET", "/catalog/items/" + ep1, token=self.token,
                             profile=self.profile)["versions"][0]["file_id"]
        admin_call("PUT", "/markers/files/%s" % file_id, {"intro": {"start_seconds": 0, "end_seconds": 6}},
                   token=self.token, profile=self.profile)
        saved = {k: xbmcaddon.SETTINGS.get(k) for k in ("skip_intro", "skip_credits", "up_next", "up_next_seconds")}
        xbmcaddon.SETTINGS.update(skip_intro="0", skip_credits="0", up_next="true", up_next_seconds="10")
        try:
            # Button mode: "Skip intro" appears inside the intro and seeks past it.
            player, skip = self._start_episode(ep1)
            self.assertEqual([(m["kind"], m["end"]) for m in skip.segments], [("intro", 6.0)])
            self.assertEqual(skip.next_ep["content_id"], ep2)
            self._tick(player, 2.0)
            self.assertEqual(len(xbmcgui.OPEN_DIALOGS), 1)
            dlg = xbmcgui.OPEN_DIALOGS[0]
            self.assertEqual(dlg.getControl(3001).label, "Skip intro")
            del xbmc.Player.CALLS[:]
            dlg.onClick(3001)
            self._tick(player, 2.5)
            self.assertIn(("seekTime", 6.0), xbmc.Player.CALLS)
            self.assertEqual(xbmcgui.OPEN_DIALOGS, [])
            self._tick(player, 3.0)                       # not offered again
            self.assertEqual(xbmcgui.OPEN_DIALOGS, [])

            # Up Next: 10 s before the end the card counts down; Play now goes on.
            self._tick(player, 9.0)
            self.assertEqual(xbmcgui.OPEN_DIALOGS, [])
            self._tick(player, 10.5)
            card = xbmcgui.OPEN_DIALOGS[-1]
            self.assertEqual(card.xml_file, "granary-upnext.xml")
            self.assertEqual(card.getControl(3016).label, "S01E02 · Episode 2 of Season 1")
            self.assertTrue(card.getControl(3017).label.startswith("Starts in"))
            del xbmc.BUILTINS[:]
            card.onClick(3013)
            self._tick(player, 11.0)
            self.assertIsNone(player.session)              # this episode's session closed
            d = admin_call("GET", "/catalog/items/" + ep1, token=self.token, profile=self.profile)
            self.assertTrue((d.get("user_data") or {}).get("played"), d.get("user_data"))   # counted as watched
            self.assertTrue(any("PlayMedia(plugin://plugin.video.granary/?action=play&auto=1&id=" + ep2 in b
                                for b in xbmc.BUILTINS), xbmc.BUILTINS)

            # The next episode starts with no questions asked.
            answer()
            run("play", id=ep2, auto="1")
            self.assertTrue(xbmcplugin.RESOLVED[-1][0])
            self.assertFalse([x for x in xbmcgui.SHOWN if x[0] in ("select", "contextmenu")], xbmcgui.SHOWN)
            discard_pending()

            # Automatic mode skips without a button; Cancel on Up Next stays on the episode.
            xbmcaddon.SETTINGS["skip_intro"] = "1"
            player, skip = self._start_episode(ep1)
            del xbmc.Player.CALLS[:]
            self._tick(player, 2.0)
            self.assertIn(("seekTime", 6.0), xbmc.Player.CALLS)
            self.assertEqual(xbmcgui.OPEN_DIALOGS, [])
            self._tick(player, 12.0)
            card = xbmcgui.OPEN_DIALOGS[-1]
            # The countdown runs on playback time: ten paused seconds don't count.
            player.session.paused = True
            skip.upnext_last -= 10
            player.watch_skips()
            player.session.paused = False
            skip.upnext_last -= 0.5
            self._tick(player, 12.5)
            self.assertLess(skip.upnext_elapsed, 2.5)
            self.assertIn(card, xbmcgui.OPEN_DIALOGS)
            card.onClick(3014)
            del xbmc.BUILTINS[:]
            self._tick(player, 13.0)
            self._tick(player, 19.0)
            self.assertFalse(any(b.startswith("PlayMedia") for b in xbmc.BUILTINS))
            self.assertIsNotNone(player.session)

            # Credits on a film: a Skip credits button that goes to the end.
            skip.is_episode, skip.next_ep = False, None
            skip.segments = [{"kind": "credits", "start": 14.0, "end": 20.0}]
            xbmc.Player.playing = True
            self._tick(player, 15.0)
            dlg = xbmcgui.OPEN_DIALOGS[-1]
            self.assertEqual(dlg.getControl(3001).label, "Skip credits")
            del xbmc.Player.CALLS[:]
            dlg.onClick(3001)
            self._tick(player, 15.5)
            self.assertIn(("seekTime", 18.0), xbmc.Player.CALLS)
            xbmc.Player.playing = False
            player.onPlayBackStopped()

            # Off: nothing is shown (the markers are still read: the end
            # credits tell where "the end" starts).
            xbmcaddon.SETTINGS.update(skip_intro="2", skip_credits="2", up_next="false")
            player, skip = self._start_episode(ep1)
            self.assertIsNone(skip.next_ep)
            self._tick(player, 2.0)
            self._tick(player, 15.0)
            self.assertEqual(xbmcgui.OPEN_DIALOGS, [])
            xbmc.Player.playing = False
            player.onPlayBackStopped()
        finally:
            xbmcaddon.SETTINGS.update({k: v for k, v in saved.items() if v is not None})
            for k, v in saved.items():
                if v is None:
                    xbmcaddon.SETTINGS.pop(k, None)
            admin_call("PUT", "/markers/files/%s" % file_id, {"intro": None}, token=self.token, profile=self.profile)
            del xbmcgui.OPEN_DIALOGS[:]
            xbmc.Player.playing = False

    def test_48_hide_and_restore_main_menu_entries(self):
        keys = [k for k in xbmcaddon.SETTINGS if k.startswith("menu_")]
        try:
            run()
            self.assertIn("Calendar", labels())
            url, li, folder = find("Calendar")
            menu = dict(li.menu)
            self.assertIn("Hide from this menu", menu)
            self.assertNotIn("Show hidden items...", menu)      # nothing hidden yet
            hide = menu["Hide from this menu"][len("RunPlugin("):-1]
            self.assertEqual(params_of(hide), {"action": "menu_hide", "key": "calendar"})
            # Settings can't be hidden: it's the way back.
            self.assertNotIn("Hide from this menu", dict(find("Settings")[1].menu))

            run(**params_of(hide))
            self.assertEqual(xbmcaddon.SETTINGS["menu_calendar"], "false")
            self.assertTrue(any("Settings > Main menu" in m for _, m in xbmcgui.NOTIFICATIONS))
            run()
            self.assertNotIn("Calendar", labels())
            menu = dict(find("Search")[1].menu)
            self.assertIn("Show hidden items...", menu)
            self.assertIn("Show hidden items...", dict(find("Settings")[1].menu))

            # The same switch as Settings > Main menu.
            xbmcaddon.SETTINGS["menu_search"] = "false"
            run()
            self.assertNotIn("Search", labels())

            # Show hidden items: a tick list of what's hidden.
            answer([1])                                   # [Calendar, Search] -> Search
            run(**params_of(menu["Show hidden items..."][len("RunPlugin("):-1]))
            shown = [x[1] for x in xbmcgui.SHOWN if x[0] == "multiselect"][0]
            self.assertEqual(shown[1], ["Calendar", "Search"])
            run()
            self.assertIn("Search", labels())
            self.assertNotIn("Calendar", labels())
            answer([0])
            run("menu_restore")
            run()
            self.assertIn("Calendar", labels())
            self.assertNotIn("Show hidden items...", dict(find("Calendar")[1].menu))
        finally:
            for k in [k for k in xbmcaddon.SETTINGS if k.startswith("menu_")]:
                if k not in keys:
                    del xbmcaddon.SETTINGS[k]

    # ------------------------------------------------------------ downloads
    def _downloads_on(self):
        from granary import downloads
        client = ku.client()
        cap = downloads.capability(client, refresh=True)
        if not cap.get("allowed"):
            self.skipTest("downloads are not enabled on the test server (tools/silo-test-server.sh enables them)")
        # Start clean: no entries for this test device, here or on the server.
        for row in client.list_downloads():
            client.delete_download(row["id"])
        downloads.Index().change(lambda entries: entries.clear())
        return downloads

    def _worker(self, downloads, rounds=1):
        xbmc.Player.playing = False
        w = downloads.Worker(xbmc.Monitor(), xbmc.Player())
        for _ in range(rounds):
            w.step()
        return w

    def test_50_download_play_and_delete(self):
        downloads = self._downloads_on()
        folder = tempfile.mkdtemp(prefix="granary-dl-")
        xbmcaddon.SETTINGS["download_path"] = folder
        try:
            run()
            self.assertIn("Downloads", labels())
            # The context menu offers it; one version, so only the quality is asked.
            run("catalog", type="movie", sort="title")
            menu = [m[0] for m in find("Multi Track Film")[1].menu]
            self.assertIn("Download...", menu)
            answer(0)                                  # Original quality
            run("download", id="movie-tmdb-900004")
            entries = downloads.Index().read()
            self.assertEqual(len(entries), 1)
            entry = list(entries.values())[0]
            self.assertEqual(entry["play_id"], "movie-tmdb-900004")
            self.assertEqual(entry["quality"], "original")
            run("downloads")
            self.assertIn("Multi Track Film (2018)", labels()[0])

            self._worker(downloads)
            entry = downloads.Index().read()[entry["id"]]
            self.assertEqual(entry["status"], "completed", entry)
            self.assertTrue(os.path.exists(entry["path"]), entry)
            self.assertTrue(entry["path"].endswith(".mkv"))
            self.assertEqual(os.path.getsize(entry["path"]), entry["size"])
            self.assertFalse(os.path.exists(entry["path"] + ".part"))
            # The external subtitle sits next to the file, named for Kodi to find.
            self.assertEqual(len(entry["subtitles"]), 1, entry)
            self.assertTrue(entry["subtitles"][0].endswith(".en.srt"), entry["subtitles"])
            with open(entry["subtitles"][0]) as fh:
                self.assertIn("Hello from an external subtitle", fh.read())
            # Silo knows this Kodi has it.
            remote = {r["id"]: r for r in ku.client().list_downloads()}
            self.assertEqual(remote[entry["id"]]["status"], "completed")

            # Listed as playable; plays the local file and reports progress afterwards.
            run("downloads")
            url, li, folder_ = find("Multi Track Film")
            self.assertEqual(li.getProperty("IsPlayable"), "true")
            answer(1)                                  # play from beginning, if asked
            run(**params_of(url))
            ok, li = xbmcplugin.RESOLVED[-1]
            self.assertTrue(ok)
            self.assertEqual(li.path, entry["path"])
            player = service.GranaryPlayer()
            xbmc.Player.file, xbmc.Player.playing, xbmc.Player.position, xbmc.Player.TOTAL = \
                entry["path"], True, 12.0, 30.0
            player.onAVStarted()
            self.assertTrue(player.session and player.session.local)
            player.sample()
            xbmc.Player.playing = False
            player.onPlayBackStopped()
            detail = admin_call("GET", "/catalog/items/movie-tmdb-900004", token=self.token, profile=self.profile)
            pos = (detail.get("user_data") or {}).get("position_seconds") or detail.get("position_seconds")
            self.assertAlmostEqual(float(pos or 0), 12.0, delta=1.5)

            answer(True)
            run("download_delete", id=entry["id"])
            self.assertEqual(downloads.Index().read(), {})
            self.assertFalse(os.path.exists(entry["path"]))
            self.assertFalse(os.path.exists(entry["subtitles"][0]))
            self.assertNotIn(entry["id"], {r["id"] for r in ku.client().list_downloads()})
        finally:
            xbmcaddon.SETTINGS["download_path"] = ""
            shutil.rmtree(folder, ignore_errors=True)
            for cid in ("movie-tmdb-900004",):
                try:
                    admin_call("DELETE", "/progress/%s/position" % cid, token=self.token, profile=self.profile)
                except Exception:  # noqa: BLE001
                    pass

    def test_51_download_resumes_and_waits_while_watching(self):
        downloads = self._downloads_on()
        folder = tempfile.mkdtemp(prefix="granary-dl-")
        xbmcaddon.SETTINGS["download_path"] = folder
        try:
            answer(1, 0)                               # 1080p version of the Standard edition, original
            run("download", id="movie-tmdb-900001")
            entry = list(downloads.Index().read().values())[0]
            # While a video plays, nothing is fetched.
            xbmc.Player.playing = True
            w = downloads.Worker(xbmc.Monitor(), xbmc.Player())
            w.step()
            xbmc.Player.playing = False
            entry = downloads.Index().read()[entry["id"]]
            self.assertTrue(entry.get("paused"))
            self.assertFalse(entry.get("bytes"))
            # An interrupted transfer continues from where it stopped.
            client = ku.client()
            resp = client.open_download(entry["id"])
            name = downloads.filename_from_headers(resp.headers, "x")
            full = resp.read()
            resp.close()
            path = os.path.join(folder, name)
            with open(path + ".part", "wb") as fh:
                fh.write(full[:1000])
            downloads.Index().update(entry["id"], path=path, status="ready")
            self._worker(downloads)
            entry = downloads.Index().read()[entry["id"]]
            self.assertEqual(entry["status"], "completed")
            with open(entry["path"], "rb") as fh:
                self.assertEqual(fh.read(), full)
            downloads.delete(client, entry["id"], ask=False)
        finally:
            xbmcaddon.SETTINGS["download_path"] = ""
            shutil.rmtree(folder, ignore_errors=True)

    def test_52_converted_download(self):
        downloads = self._downloads_on()
        folder = tempfile.mkdtemp(prefix="granary-dl-")
        xbmcaddon.SETTINGS["download_path"] = folder
        try:
            presets = [o["preset"] for o in downloads.capability(ku.client())["options"]]
            if "2mbps" not in presets:
                self.skipTest("the server offers no 2 Mbps conversion")
            answer(presets.index("2mbps"))
            run("download", id="movie-tmdb-900002")
            entry = list(downloads.Index().read().values())[0]
            self.assertEqual(entry["quality"], "2mbps")
            # Converting takes a while (unless the server kept an earlier conversion).
            self.assertIn(entry["status"], ("preparing", "ready"))
            run("downloads")
            if entry["status"] == "preparing":
                self.assertIn("Silo is", labels()[0])
            self.assertEqual(find("Another Film")[1].getProperty("IsPlayable"), "false")
            deadline = time.time() + 120
            while time.time() < deadline:
                self._worker(downloads)
                entry = downloads.Index().read()[entry["id"]]
                if entry["status"] == "completed":
                    break
                time.sleep(3)
            self.assertEqual(entry["status"], "completed", entry)
            self.assertTrue(os.path.getsize(entry["path"]) > 0)
            downloads.delete(ku.client(), entry["id"], ask=False)
        finally:
            xbmcaddon.SETTINGS["download_path"] = ""
            shutil.rmtree(folder, ignore_errors=True)

    def test_40_token_refresh(self):
        st = ku.state()
        st.update(access_token="expired-garbage")
        run("favorites")
        self.assertTrue(xbmcplugin.DIR["ended"])
        self.assertNotEqual(ku.state().get("access_token"), "expired-garbage")

    def test_55_trakt_lists_matched_against_silo(self):
        sys.path.insert(0, HERE)
        import fake_trakt
        from granary import trakt
        env = {"GRANARY_TRAKT_API": fake_trakt.start(), "GRANARY_TRAKT_CLIENT_ID": fake_trakt.CLIENT_ID,
               "GRANARY_TRAKT_CLIENT_SECRET": fake_trakt.CLIENT_SECRET}
        os.environ.update(env)
        fake_trakt.STATE.reset()
        page_size = xbmcaddon.SETTINGS.get("page_size")
        try:
            # Main menu entry; Trakt asks for a sign-in first.
            run()
            self.assertIn("Trakt", labels())
            run("trakt")
            self.assertEqual(labels(), ["[B]Sign in to Trakt[/B]"])
            from granary import qr
            drawn, real_png = [], qr.png
            qr.png = lambda text, path, *a, **k: (drawn.append(text), real_png(text, path, *a, **k))[1]
            try:
                run(**params_of(xbmcplugin.DIR["items"][0][0]))
            finally:
                qr.png = real_png
            self.assertEqual(drawn, ["https://trakt.tv/activate?code=ABCD1234"])    # the code on the link
            win = [w for w in xbmcgui.WindowDialog.INSTANCES if getattr(w, "text", None)][-1]
            self.assertIn("ABCD1234", win.text.text)
            self.assertFalse(win.shown)
            self.assertEqual(xbmcaddon.SETTINGS["trakt_user"], "tester")
            self.assertIn("Container.Refresh", xbmc.BUILTINS[-1])

            run("trakt")
            self.assertEqual(labels()[:4], ["Watchlist", "Calendar", "My lists", "Liked lists"])
            self.assertEqual(xbmcplugin.DIR["category"], "Trakt - tester")

            # Trakt's own calendar: every episode, and films, matched against Silo.
            run("trakt_calendar", start="2026-03-09")
            lbls = [l.getLabel() for _, l, _ in xbmcplugin.DIR["items"]]
            self.assertEqual(len(lbls), 8, lbls)
            self.assertEqual(lbls[0], "[B]Show:[/B] Everything")
            self.assertIn("Sample Show \u00b7 S01E02 \u00b7 Second", lbls[2])
            self.assertIn("Sample Show \u00b7 S02E01 \u00b7 Third", lbls[3])
            self.assertIn("Season premiere", lbls[3])
            self.assertIn("Sample Film", lbls[4])
            self.assertIn("In cinemas", lbls[4])
            self.assertTrue(lbls[5].startswith("[COLOR FF8A8A8A]") and "Elsewhere Show" in lbls[5], lbls)
            self.assertTrue(lbls[6].startswith("[COLOR FF8A8A8A]") and "Digital release" in lbls[6], lbls)
            from granary import traktwatched
            self.assertTrue(lbls[2].endswith(traktwatched.mark()))           # that episode is watched, not the next
            self.assertFalse(lbls[3].endswith(traktwatched.mark()))
            dirs = xbmcplugin.DIR["items"]
            self.assertEqual(params_of(dirs[2][0]), {"action": "seasons", "id": "series-tvdb-900003"})
            self.assertEqual(params_of(dirs[4][0]), {"action": "play", "id": "movie-tmdb-900001"})
            self.assertEqual(dirs[4][1].getProperty("IsPlayable"), "true")
            self.assertEqual(params_of(dirs[5][0])["action"], "trakt_missing")
            self.assertIn("start=2026-02-23", dirs[1][0])
            self.assertIn("start=2026-03-23", dirs[7][0])
            answer(3)
            run("trakt_calendar_filter")
            run("trakt_calendar", start="2026-03-09")
            self.assertEqual(len(xbmcplugin.DIR["items"]), 4)                # the finale only
            xbmcaddon.SETTINGS["trakt_calendar_filter"] = "0"
            run("trakt_calendar", start="2025-01-01")
            self.assertIn("Nothing on your Trakt calendar from 01 Jan to 14 Jan", xbmcplugin.DIR["items"][2][1].getLabel())

            # The watchlist, in the owner's order (title here), matched against Silo.
            run("trakt_list", kind="watchlist")
            self.assertEqual(xbmcplugin.DIR["category"], "Trakt Watchlist - 4 of 6 on Silo")
            got = labels()
            self.assertEqual(len(got), 6)                              # the season row is left out
            self.assertTrue(got[0].startswith("Another Film (2019)"))  # title + year
            self.assertIn("Future Film (2099)  -  out 14 Mar 2099", got[1])
            self.assertTrue(got[1].startswith("[COLOR"))
            self.assertTrue(got[2].startswith("[COLOR") and "Missing Classic (1999)" in got[2])
            from granary import traktwatched
            tick = traktwatched.mark()
            self.assertEqual(tick, "  [COLOR FF6FD08C]\u2022[/COLOR]")      # a dot: in every skin's font
            self.assertTrue(got[2].endswith(tick))                  # watched on Trakt, not on Silo
            self.assertTrue(got[3].startswith("Pcm Film (2015)"))     # a year off
            self.assertTrue(got[4].startswith("Sample Film (2020)" + tick))   # watched on Trakt
            self.assertFalse(got[0].endswith(tick))
            self.assertEqual(got[5], "Sample Show")                  # 2 of 3 episodes watched: no tick
            self.assertTrue(xbmcplugin.DIR["items"][0][1].getLabel().startswith("[B]Sort:[/B] List order"))
            entries = rows()
            self.assertEqual(params_of(entries[0][0]), {"action": "play", "id": "movie-tmdb-900002"})
            self.assertEqual(entries[0][1].getProperty("IsPlayable"), "true")
            self.assertEqual(params_of(entries[5][0]), {"action": "seasons", "id": "series-tvdb-900003"})
            self.assertTrue(entries[4][1].tag.data.get("plot"))       # Silo's full details
            grey_url, grey, folder = entries[1]
            self.assertFalse(folder)             # chosen without the list loading again
            self.assertEqual(grey.getProperty("granary.on_silo"), "false")
            self.assertIn("Out 14 Mar 2099", grey.tag.data["plot"])
            self.assertEqual(grey.art.get("poster"), "https://media.example/FutureFilm-poster.jpg")
            self.assertIn("Reload from Trakt", dict(grey.menu))
            self.assertNotIn("Request on Silo", dict(grey.menu))     # the test server takes no requests

            self.assertEqual(grey.tag.data["title"], "[COLOR FF8A8A8A]Future Film  -  out 14 Mar 2099[/COLOR]")
            # Choosing a grey title: no requests on this server, so straight to its details.
            answer()
            run(**params_of(grey_url))
            self.assertFalse([x for x in xbmcgui.SHOWN if x[0] == "select"])
            self.assertEqual(xbmc.BUILTINS[-1], "Action(Info)")
            # A server that takes requests: a choice.
            xbmcgui.Window(10000).setProperty("granary.requests_status", json.dumps(
                {"at": time.time(), "status": {"requests_enabled": True, "allowed": True}}))
            answer(1)
            run(**params_of(grey_url))
            shown = [x[1] for x in xbmcgui.SHOWN if x[0] == "select"][0]
            self.assertEqual(shown[0], "Future Film - out 14 Mar 2099, not on Silo")
            self.assertEqual([l for l, _ in shown[1]], ["Request on Silo", "Show details"])
            self.assertEqual(xbmc.BUILTINS[-1], "Action(Info)")
            xbmcgui.Window(10000).clearProperty("granary.requests_status")

            # A library index that can't place titles (cards without ids or
            # years, or missing outright): Silo's search finds them.
            from granary import library
            real_fetch = library.fetch_cards

            def poor_fetch(client, log=None, *a, **k):
                cards = [dict((k2, v) for k2, v in c.items() if k2 not in ("tmdb_id", "tvdb_id", "imdb_id", "year",
                                                                           "release_date"))
                         for c in real_fetch(client, log)]
                return [c for c in cards if c["title"] not in ("Sample Show", "Pcm Film")]
            library.fetch_cards = poor_fetch
            try:
                run("trakt_reload")
                del xbmc.LOGS[:]
                run("trakt_list", kind="watchlist")
                self.assertEqual(xbmcplugin.DIR["category"], "Trakt Watchlist - 4 of 6 on Silo")
                self.assertEqual(params_of(rows()[5][0]), {"action": "seasons", "id": "series-tvdb-900003"})
                log = "\n".join(m for _, m in xbmc.LOGS)
                self.assertIn("trakt match by Silo search", log)
                self.assertIn("-> Silo 'Sample Show'", log)
                self.assertIn("trakt not on Silo: movie 'Missing Classic' (1999)", log)
                self.assertRegex(log, r"trakt list Trakt Watchlist: 6 titles, 2 by the library index, 2 by Silo search")
                searches = len([m for _, m in xbmc.LOGS if "trakt match by" in m])
                # Searched once an hour, misses too.
                del xbmc.LOGS[:]
                run("trakt_list", kind="watchlist", fresh="1")
                self.assertEqual(xbmcplugin.DIR["category"], "Trakt Watchlist - 4 of 6 on Silo")
                self.assertRegex("\n".join(m for _, m in xbmc.LOGS), r"0 by Silo search, 0 searched")
                self.assertEqual(searches, 2)
            finally:
                library.fetch_cards = real_fetch
                run("trakt_reload")
                run("trakt_list", kind="watchlist")

            # Read once, then from the device for 10 minutes.
            calls = len(fake_trakt.STATE.calls)
            run("trakt_list", kind="watchlist")
            self.assertEqual(len(fake_trakt.STATE.calls), calls)

            # Pages of the list.
            xbmcaddon.SETTINGS["page_size"] = "4"
            run("trakt_list", kind="watchlist")
            self.assertEqual(len(rows()), 5)
            nxt = params_of(xbmcplugin.DIR["items"][-1][0])
            self.assertEqual((nxt["start"], nxt["kind"]), ("4", "watchlist"))
            run(**nxt)
            self.assertEqual([l.split(" (")[0] for l in labels()], ["Sample Film", "Sample Show"])
            xbmcaddon.SETTINGS["page_size"] = page_size

            # Sort, like Granary's other lists; each section keeps its own order.
            run("trakt_list", kind="watchlist")
            sort_url = xbmcplugin.DIR["items"][0][0]
            answer(7)                                       # Release date (newest first)
            run(**params_of(sort_url))
            self.assertEqual(xbmcaddon.SETTINGS["trakt_sort_watchlist"], "-released")
            self.assertIn("kind=watchlist", xbmc.BUILTINS[-1])
            run("trakt_list", kind="watchlist")
            self.assertEqual([l.split(" (")[0] for l in labels()][:3], ["[COLOR FF8A8A8A]Future Film", "Sample Show",
                                                                          "Sample Film"])
            self.assertIn("Release date (newest first)", xbmcplugin.DIR["items"][0][1].getLabel())
            xbmcaddon.SETTINGS["trakt_sort_watchlist"] = "on_silo"
            run("trakt_list", kind="watchlist")
            self.assertEqual([l.startswith("[COLOR") for l in labels()], [False] * 4 + [True] * 2)
            xbmcaddon.SETTINGS["trakt_sort_watchlist"] = "-silo_added"
            run("trakt_list", kind="watchlist")
            self.assertEqual(len(labels()), 6)
            xbmcaddon.SETTINGS["trakt_sort_watchlist"] = "list"
            run("trakt_list", kind="collection")
            self.assertIn("List order", xbmcplugin.DIR["items"][0][1].getLabel())

            # The tick in Silo's own views: seasons and episodes of a show.
            run("seasons", id="series-tvdb-900003")
            self.assertEqual(labels(), ["Season 1" + tick, "Season 2"])
            run("episodes", series="series-tvdb-900003", season="1")
            self.assertTrue(all(l.endswith(tick) for l in labels()))
            run("episodes", series="series-tvdb-900003", season="2")
            self.assertFalse(labels()[0].endswith(tick))
            run("catalog", type="movie")
            self.assertTrue(find("Sample Film")[1].getLabel().startswith("Sample Film (2020)" + tick))
            # Watched since: the history is read again once Trakt's activity time moves.
            from granary import traktwatched
            fake_trakt.STATE.watched_episodes = {1: [1, 2], 2: [1]}
            fake_trakt.STATE.watched_stamp = "2026-12-02T00:00:00.000Z"
            old_every, traktwatched.CHECK_EVERY = traktwatched.CHECK_EVERY, 0
            try:
                run("seasons", id="series-tvdb-900003")
                self.assertEqual(labels(), ["Season 1" + tick, "Season 2" + tick])
                run("catalog", type="series")
                self.assertTrue(find("Sample Show")[1].getLabel().endswith(tick))       # every aired episode
                calls = len([c for c in fake_trakt.STATE.calls if c[1] == "/sync/watched/shows"])
                run("catalog", type="series")
                self.assertEqual(len([c for c in fake_trakt.STATE.calls if c[1] == "/sync/watched/shows"]), calls)
            finally:
                traktwatched.CHECK_EVERY = old_every
                fake_trakt.STATE.watched_episodes = {1: [1, 2]}
                traktwatched.forget()
            # Switched off in Settings.
            xbmcaddon.SETTINGS["trakt_watched_mark"] = "false"
            run("catalog", type="movie")
            self.assertEqual(find("Sample Film")[1].getLabel().split("  ")[0], "Sample Film (2020)")
            self.assertNotIn("\u2022", find("Sample Film")[1].getLabel())
            # The tick, or text, instead of the dot.
            xbmcaddon.SETTINGS["trakt_watched_mark"] = "true"
            xbmcaddon.SETTINGS["trakt_mark_style"] = "1"
            run("catalog", type="movie")
            self.assertTrue(find("Sample Film")[1].getLabel().endswith("[COLOR FF6FD08C]\u2713[/COLOR]"))
            xbmcaddon.SETTINGS["trakt_mark_style"] = "2"
            run("catalog", type="movie")
            self.assertIn("[Seen]", find("Sample Film")[1].getLabel())
            xbmcaddon.SETTINGS.pop("trakt_mark_style")
            xbmcaddon.SETTINGS["trakt_watched_mark"] = "true"

            # Trakt switched off: no menu entry, no marks, no scrobbling; the sign-in stays.
            from granary import scrobble
            xbmcaddon.SETTINGS["trakt_enabled"] = "false"
            try:
                run()
                self.assertNotIn("Trakt", labels())
                run("trakt")
                self.assertEqual(labels(), ["Trakt is switched off (Settings > Trakt > Use Trakt)"])
                run("catalog", type="movie")
                self.assertNotIn(tick, find("Sample Film")[1].getLabel())
                self.assertFalse(scrobble.enabled())
            finally:
                xbmcaddon.SETTINGS["trakt_enabled"] = "true"
            run()
            self.assertIn("Trakt", labels())
            self.assertTrue(scrobble.enabled())

            # My lists and liked lists.
            run("trakt_lists", kind="mine")
            self.assertEqual(labels(), ["Weekend"])
            run(**params_of(xbmcplugin.DIR["items"][0][0]))
            self.assertEqual(xbmcplugin.DIR["category"], "Weekend - 1 of 2 on Silo")
            self.assertTrue(labels()[0].startswith("Multi Track Film (2018)"))
            run("trakt_lists", kind="liked")
            self.assertEqual(labels(), ["Friends picks  [COLOR FF8A8A8A]by pal[/COLOR]"])
            run(**params_of(xbmcplugin.DIR["items"][0][0]))
            self.assertEqual(labels(), ["Sample Show"])

            # Search by name, or paste a list link.
            answer("friends")
            run("trakt_lists", kind="search")
            self.assertIn("q=friends", xbmc.BUILTINS[-1])
            run("trakt_lists", kind="search", q="friends")
            self.assertEqual(len(labels()), 1)
            run("trakt_lists", kind="search", q="https://trakt.tv/users/pal/lists/friends-picks")
            update = params_of(xbmc.BUILTINS[-1][len("Container.Update("):-1])
            self.assertEqual((update["action"], update["user"], update["id"]), ("trakt_list", "pal", "friends-picks"))
            run(**update)
            self.assertEqual(labels(), ["Sample Show"])

            # Reload reads Trakt again.
            run("trakt_reload")
            self.assertEqual(xbmc.BUILTINS[-1], "Container.Refresh")
            calls = len(fake_trakt.STATE.calls)
            run("trakt_list", kind="watchlist")
            self.assertGreater(len(fake_trakt.STATE.calls), calls)

            # Trakt down: an error, not a crash.
            os.environ["GRANARY_TRAKT_API"] = "http://127.0.0.1:9"
            run("trakt_lists", kind="mine")
            self.assertFalse(xbmcplugin.DIR["ended"])
            self.assertTrue(any("Can't reach Trakt" in m for _, m in xbmcgui.NOTIFICATIONS))
            os.environ["GRANARY_TRAKT_API"] = env["GRANARY_TRAKT_API"]

            # Sign out.
            answer(True)
            run("trakt_signout")
            self.assertEqual(fake_trakt.STATE.revoked, ["acc-1"])
            self.assertEqual(xbmcaddon.SETTINGS["trakt_user"], "")
            run("trakt")
            self.assertEqual(labels(), ["[B]Sign in to Trakt[/B]"])
        finally:
            xbmcaddon.SETTINGS["page_size"] = page_size
            for k in env:
                os.environ.pop(k, None)
        import types
        real = sys.modules.get("granary.trakt_app")
        sys.modules["granary.trakt_app"] = types.ModuleType("granary.trakt_app")   # a build without an app
        try:
            self.assertFalse(trakt.configured())
            run()
            self.assertNotIn("Trakt", labels())     # no Trakt app in this build: no menu entry
        finally:
            if real:
                sys.modules["granary.trakt_app"] = real
            else:
                sys.modules.pop("granary.trakt_app", None)

    def test_56_playback_record_names_the_title_for_trakt(self):
        run("play", id="movie-tmdb-900001", start="0")
        pending = ku.peek_pending()
        self.assertEqual(pending["trakt"], {"media_type": "movie", "ids": {"tmdb": 900001}, "title": "Sample Film",
                                            "year": 2020})
        discard_pending()
        ku.take_pending()
        run("play", id="episode-tvdb-900003-1-2", start="0")
        pending = ku.peek_pending()
        self.assertEqual(pending["trakt"], {"media_type": "episode", "series_id": "series-tvdb-900003",
                                            "series_title": "Sample Show", "season": 1, "episode": 2})
        discard_pending()
        ku.take_pending()

    def test_57_rotten_tomatoes_scores(self):
        # The test server shows Rotten Tomatoes (Sample Film 87/92, Another Film 45/30).
        fresh, rotten, liked, disliked = "FFFA4B2A", "FF6DBE45", "FFF5B819", "FF9AA0A6"
        try:
            # Untouched settings: all three sources show.
            xbmcaddon.SETTINGS["rt_scores"] = "1"
            run("catalog", type="movie")
            self.assertIn("92%[/COLOR] [COLOR FFF5C518]7.8[/COLOR] [COLOR FF01B4E4]7.3[/COLOR]",
                          find("Sample Film")[1].getLabel())
            xbmcaddon.SETTINGS.update(rating_show_imdb="false", rating_show_tmdb="false")
            run("catalog", type="movie")
            sample = find("Sample Film")[1]
            self.assertEqual(sample.getLabel(), "Sample Film (2020)  [LIGHT][COLOR %s]87%%[/COLOR] [COLOR %s]92%%[/COLOR]"
                             "[/LIGHT]" % (fresh, liked))
            self.assertIn("[COLOR %s]45%%[/COLOR] [COLOR %s]30%%[/COLOR]" % (rotten, disliked),
                          find("Another Film")[1].getLabel())
            self.assertEqual(find("Pcm Film")[1].getLabel(), "Pcm Film (2015)")          # no scores
            self.assertIn("87%", sample.tag.data["title"])
            self.assertEqual(sample.tag.data["ratings"], [(7.8, 0, "imdb", True),
                                                          (8.7, 0, "tomatometerallcritics", False),
                                                          (9.2, 0, "tomatometerallaudience", False)])
            self.assertNotIn("RT ", sample.tag.data.get("plot", ""))

            xbmcaddon.SETTINGS["rt_scores"] = "2"
            run("catalog", type="movie")
            sample = find("Sample Film")[1]
            self.assertEqual(sample.getLabel(), "Sample Film (2020)")
            self.assertTrue(sample.tag.data["plot"].startswith(
                "[COLOR %s]RT 87%%[/COLOR]  \u00b7  [COLOR %s]RT Audience 92%%[/COLOR]\n\n" % (fresh, liked)))

            xbmcaddon.SETTINGS["rt_scores"] = "3"
            run("catalog", type="movie")
            sample = find("Sample Film")[1]
            self.assertIn("87%", sample.getLabel())
            self.assertIn("RT Audience 92%", sample.tag.data["plot"])

            # IMDb and TMDB too (out of 10, one decimal, halves up), each switched on alone.
            imdb, tmdb = "FFF5C518", "FF01B4E4"
            xbmcaddon.SETTINGS.update(rt_scores="1", rating_show_imdb="true", rating_show_tmdb="true")
            run("catalog", type="movie")
            self.assertEqual(find("Sample Film")[1].getLabel(),
                             "Sample Film (2020)  [LIGHT][COLOR %s]87%%[/COLOR] [COLOR %s]92%%[/COLOR] "
                             "[COLOR %s]7.8[/COLOR] [COLOR %s]7.3[/COLOR][/LIGHT]" % (fresh, liked, imdb, tmdb))
            self.assertIn("[COLOR %s]5.1[/COLOR] [COLOR %s]5.0[/COLOR]" % (imdb, tmdb), find("Another Film")[1].getLabel())
            xbmcaddon.SETTINGS.update(rt_scores="2", rating_show_rt="false", rating_show_tmdb="false")
            run("catalog", type="movie")
            self.assertTrue(find("Sample Film")[1].tag.data["plot"].startswith("[COLOR %s]IMDb 7.8[/COLOR]\n\n" % imdb))
            xbmcaddon.SETTINGS.update(rt_scores="1")
            run("catalog", type="movie")
            self.assertEqual(find("Sample Film")[1].getLabel(),
                             "Sample Film (2020)  [LIGHT][COLOR %s]7.8[/COLOR][/LIGHT]" % imdb)

            # Series, seasons (the average of their episodes) and episodes.
            xbmcaddon.SETTINGS.update(rt_scores="3", rating_show_imdb="true", rating_show_tmdb="true")
            run("catalog", type="series")
            self.assertIn("[COLOR %s]8.4[/COLOR]" % imdb, find("Sample Show")[1].getLabel())
            run("seasons", id="series-tvdb-900003")
            s1, s2 = [e[1] for e in rows()]
            # Season 1: IMDb (8.1 + 7.6) / 2 = 7.85, TMDB (7.95 + 7.25) / 2 = 7.6; season 2: TMDB 6.9 only.
            self.assertEqual(s1.getLabel(), "Season 1  [LIGHT][COLOR %s]7.9[/COLOR] [COLOR %s]7.6[/COLOR][/LIGHT]"
                             % (imdb, tmdb))
            self.assertEqual(s2.getLabel(), "Season 2  [LIGHT][COLOR %s]6.9[/COLOR][/LIGHT]" % tmdb)
            self.assertTrue(s1.tag.data["plot"].startswith(
                "[COLOR %s]IMDb 7.9[/COLOR]  \u00b7  [COLOR %s]TMDB 7.6[/COLOR]  (season average)" % (imdb, tmdb)))
            self.assertEqual(s1.tag.data["rating"], (7.85, 0, "imdb", True))
            self.assertEqual(s2.tag.data["rating"], (6.9, 0, "tmdb", True))
            run("episodes", series="series-tvdb-900003", season="1")
            e1, e2 = [e[1] for e in rows()]
            self.assertIn("[COLOR %s]8.1[/COLOR] [COLOR %s]8.0[/COLOR]" % (imdb, tmdb), e1.getLabel())
            self.assertIn("[COLOR %s]7.6[/COLOR] [COLOR %s]7.3[/COLOR]" % (imdb, tmdb), e2.getLabel())
            self.assertEqual(e1.tag.data["rating"], (8.1, 0, "imdb", True))
            self.assertNotIn("season average", e1.tag.data["plot"])
            # Kodi's own rating field (what skins show) even with Granary's ratings off.
            xbmcaddon.SETTINGS["rt_scores"] = "0"
            run("episodes", series="series-tvdb-900003", season="2")
            self.assertEqual(rows()[0][1].tag.data["rating"], (6.9, 0, "tmdb", True))
            self.assertEqual(rows()[0][1].getLabel(), "2x01. Episode 1 of Season 2")

            xbmcaddon.SETTINGS["rt_scores"] = "0"
            run("catalog", type="movie")
            self.assertEqual(find("Sample Film")[1].getLabel(), "Sample Film (2020)")
            self.assertNotIn("RT ", find("Sample Film")[1].tag.data.get("plot", ""))
        finally:
            xbmcaddon.SETTINGS["rt_scores"] = "0"
            for k in ("rating_show_rt", "rating_show_imdb", "rating_show_tmdb"):
                xbmcaddon.SETTINGS.pop(k, None)

    def test_58_settings_buttons_come_back_to_settings(self):
        xbmc.CONDITIONS["Window.IsActive(addonsettings)"] = True
        try:
            # Switch profile from Settings > Server, cancelled: Settings opens again on Server.
            del xbmc.BUILTINS[:]
            answer(-1)
            run("profile", back="0")
            self.assertEqual(xbmc.BUILTINS[-1], "Addon.OpenSettings(plugin.video.granary)")
            # A Trakt button: back on the Trakt section (the 4th).
            del xbmc.BUILTINS[:]
            answer(False)
            run("trakt_signout", back="3")
            self.assertEqual(xbmc.BUILTINS[-2:], ["Addon.OpenSettings(plugin.video.granary)", "SetFocus(-97)"])
            # From the main menu (no back=): Settings doesn't open.
            del xbmc.BUILTINS[:]
            answer(-1)
            run("profile")
            self.assertNotIn("Addon.OpenSettings(plugin.video.granary)", xbmc.BUILTINS)
        finally:
            xbmc.CONDITIONS.pop("Window.IsActive(addonsettings)", None)

    def test_60_parental_controls(self):
        from granary import parental
        prim = self.profile
        kid = admin_call("POST", "/profiles", {"name": "Kids", "is_child": True}, token=self.token, profile=prim)["id"]
        try:
            names = [p["name"] for p in admin_call("GET", "/profiles", token=self.token)["items"]]
            k, m = names.index("Kids"), names.index(next(n for n in names if n != "Kids"))
            # 1. Limits, sent as the main profile: Silo then hides the unrated sample titles.
            answer(k, 4, 0)                                  # Kids, "Up to 13", no advisory limit
            run("parental_limits")
            p = [x for x in admin_call("GET", "/profiles", token=self.token)["items"] if x["id"] == kid][0]
            self.assertEqual((p["max_content_rating"], p["max_advisory_age"]), ("PG-13", None))
            def ids(profile):
                return sorted(i["content_id"] for i in
                              admin_call("GET", "/catalog?limit=50", token=self.token, profile=profile)["items"])
            self.assertIn("series-tvdb-900003", ids(prim))
            self.assertEqual(ids(kid), [i for i in ids(prim) if i != "series-tvdb-900003"])  # unrated show hidden
            # 2. A parental PIN: Kids opens freely, the full profile needs the PIN.
            answer("4826", "4826")
            run("parental_pin")
            self.assertTrue(parental.pin_set())
            answer(k)
            run("profile")
            self.assertEqual(ku.state().get("profile_id"), kid)
            run("catalog", type="series")
            self.assertEqual(labels(), [])                    # Silo hides it in Granary too
            answer("4826", k, 3, 0)                           # PG: with the PIN set, it's asked first
            run("parental_limits")
            self.assertEqual(ids(kid), [])                    # the PG-13 films are hidden now
            answer("0000")
            run("parental_limits")
            self.assertEqual([kind for kind, _ in xbmcgui.SHOWN], ["input"])   # wrong PIN: nothing more
            answer(m, "0000")
            run("profile")
            self.assertEqual(ku.state().get("profile_id"), kid)
            answer("0000")
            run("logout")
            self.assertTrue(ku.state().signed_in)             # sign out is guarded too
            # 3. Back to Kids when Kodi starts.
            answer("4826", 1)
            run("parental_home")
            answer(m, "4826")
            run("profile")
            self.assertEqual(ku.state().get("profile_id"), prim)
            self.assertTrue(parental.apply_home())
            self.assertEqual(ku.state().get("profile_id"), kid)
            answer(m, "4826")
            run("profile")
            self.assertEqual(ku.state().get("profile_id"), prim)
        finally:
            parental.clear_pin()
            parental.set_home(None)
            ku.state().update(profile_id=prim)
            admin_call("DELETE", "/profiles/" + kid, token=self.token, profile=prim)

    def test_61_next_up_as_its_own_row(self):
        mode = "/settings/values/ui.next_up_mode?scope=profile"
        admin_call("PUT", mode, {"value": "separate"}, token=self.token, profile=self.profile)
        try:
            run("home")
            self.assertIn("Next Up", labels())
            url, _, _ = find("Next Up")
            self.assertEqual(params_of(url)["id"], "system-next-up")
            run()
            self.assertIn("Next Up", labels())                       # main menu entry
            run("section_type", type="next_up")
            nxt = labels()
            run("section_type", type="continue_watching")
            cw = labels()
            self.assertTrue(nxt)
            self.assertFalse(set(nxt) & set(cw))                    # each episode in one row only
        finally:
            admin_call("DELETE", mode, token=self.token, profile=self.profile)
        run("home")
        self.assertNotIn("Next Up", labels())                       # back with Continue Watching
        run()
        self.assertNotIn("Next Up", labels())                       # and gone from the main menu
        run("section_type", type="next_up")                         # TV Shows > Next Up still works:
        self.assertTrue(set(labels()) <= set(nxt))                  # never a half-watched episode

    def test_62_custom_home_rows(self):
        """Rows a profile adds in Silo (Settings > Home Screen): a filter row and a row of collections."""
        import uuid
        kw = dict(token=self.token, profile=self.profile)
        coll = admin_call("POST", "/collections", {"name": "Granary Picks", "collection_type": "manual"}, **kw)
        try:
            for n, item in enumerate(("movie-tmdb-900002", "movie-tmdb-900004")):
                admin_call("PUT", "/collections/%s/items/%s" % (coll["id"], item), {"position": n}, **kw)
            admin_call("PUT", "/profile/sections?scope=home", {"overrides": [
                {"id": str(uuid.uuid4()), "is_user_added": True, "user_section_type": "custom_filter",
                 "user_title": "Drama picks", "user_config": {"filter": {"groups": [
                     {"match": "all", "rules": [{"field": "genre", "op": "contains", "value": "Drama"}]}]}}},
                {"id": str(uuid.uuid4()), "is_user_added": True, "user_section_type": "collection_posters",
                 "user_title": "My collections",
                 "user_config": {"collections": [{"user_collection_id": coll["id"]}]}},
            ]}, **kw)
            run("home")
            self.assertIn("Drama picks", labels())
            self.assertIn("My collections", labels())
            url, _, _ = find("Drama picks")
            run(**params_of(url))
            self.assertTrue(labels())                                # titles, straight away
            run("home")
            url, _, _ = find("My collections")
            run(**params_of(url))
            self.assertEqual(labels(), ["Granary Picks"])             # one folder per collection
            url, li, folder = find("Granary Picks")
            self.assertTrue(folder)
            self.assertEqual(li.tag.data.get("plot"), "2 titles")
            # Silo's poster collage once it has made one, Granary's collections icon until then.
            thumb = li.art["thumb"]
            self.assertTrue(thumb.endswith("collections.png") or "/api/v2/artwork/" in thumb, thumb)
            run(**params_of(url))
            self.assertEqual(sorted(labels()), ["Another Film (2019)", "Multi Track Film (2018)"])
        finally:
            admin_call("PUT", "/profile/sections?scope=home", {"overrides": []}, **kw)
            delete_with_etag("/collections/" + coll["id"], **kw)
        run("home")
        self.assertNotIn("My collections", labels())

    def test_63_library_collections(self):
        """A library's Collections tab: the server's own (grouped or not) and people's own, in Silo's order."""
        kw = dict(token=self.token, profile=self.profile)
        libs = admin_call("GET", "/user/libraries", **kw)["items"]
        movies = next(lib["id"] for lib in libs if lib["name"] == "Movies")
        made = []

        def make(base, body, *titles):
            coll = admin_call("POST", base, dict(body, collection_type="manual"), **kw)
            made.append(base + "/" + coll["id"])
            for n, item in enumerate(titles):
                admin_call("PUT", "%s/%s/items/%s" % (base, coll["id"], item), {"position": n}, **kw)

        try:
            make("/collections", {"name": "Granary Mine", "include_in_server_collections": True}, "movie-tmdb-900004")
            expected = ["Granary Mine"]
            try:
                group = admin_call("POST", "/admin/libraries/%s/collection-groups" % movies,
                                   {"name": "Granary Group"}, **kw)
            except error.HTTPError as exc:
                self.assertEqual(exc.code, 403)                      # not an admin: only their own collection
                group = None
            if group:
                made.append("/admin/collection-groups/" + group["id"])
                make("/admin/collections", {"title": "Granary Loose", "library_id": movies}, "movie-tmdb-900001")
                make("/admin/collections", {"title": "Granary Grouped", "library_id": movies, "group_id": group["id"]},
                     "movie-tmdb-900001", "movie-tmdb-900002")
                expected += ["Granary Grouped", "Granary Loose"]
            run("libraries")
            url, _, _ = find("Movies")
            run(**params_of(url))
            self.assertEqual(labels()[:2], ["All titles (A-Z)", "Collections"])
            self.assertTrue(find("Collections")[1].art["icon"].endswith(os.path.join("menu", "collections.png")))
            tab, _, _ = find("Collections")
            run(**params_of(tab))
            self.assertEqual(labels(), expected)
            url, li, _ = find("Granary Mine")
            self.assertEqual(li.tag.data.get("plot"), "1 title")
            run(**params_of(url))
            self.assertEqual(labels(), ["Multi Track Film (2018)"])
            if group:
                run(**params_of(tab))
                url, li, _ = find("Granary Grouped")
                self.assertEqual(li.tag.data.get("plot"), "2 titles")
                run(**params_of(url))
                self.assertEqual(sorted(labels()), ["Another Film (2019)", "Sample Film (2020)"])
        finally:
            for path in reversed(made):
                delete_with_etag(path, **kw)

    def test_64_sort_a_home_row(self):
        from granary import mainmenu
        run("home")
        row, _, _ = find("Recently Added Movies")
        try:
            run(**params_of(row))
            usual = labels()
            self.assertGreater(len(usual), 2)
            url, li, _ = xbmcplugin.DIR["items"][0]
            self.assertEqual(li.getLabel(), "[B]Sort:[/B] Default order")
            answer(3)                                                # Title A-Z
            del xbmc.BUILTINS[:]
            run(**params_of(url))
            offered = [o[0] for o in xbmcgui.SHOWN[0][1][1]]
            self.assertEqual(offered[0], "Default order")
            self.assertEqual(offered[3], "Title A-Z")
            self.assertIn("Container.Refresh", xbmc.BUILTINS)
            run(**params_of(row))                                    # remembered for this row
            self.assertEqual(xbmcplugin.DIR["items"][0][1].getLabel(), "[B]Sort:[/B] Title A-Z")
            self.assertEqual(labels(), sorted(usual))
            # Date added isn't on a row's cards; it is read for this. On a library's page too.
            added = {"%s (%s)" % (i["title"], i["year"]): i["added_at"]
                     for i in ku.client().catalog(type="movie")["items"]}
            run("libraries")
            run(**params_of(find("Movies")[0]))
            for a_row in (row, find("Recently Added Movies")[0]):
                run(**params_of(a_row))
                answer(2)                                            # Date added (oldest first)
                run(**params_of(xbmcplugin.DIR["items"][0][0]))
                run(**params_of(a_row))
                self.assertEqual(sorted(labels()), sorted(usual))
                dates = [added[t] for t in labels()]                 # some were added at the same moment
                self.assertEqual(dates, sorted(dates))
                self.assertLess(dates[0], dates[-1])
            run(**params_of(row))
            answer(0)
            run(**params_of(xbmcplugin.DIR["items"][0][0]))
            run(**params_of(row))
            self.assertEqual(labels(), usual)
        finally:
            for key in list(mainmenu.load()["sorts"]):
                mainmenu.set_row_sort(key, "")
        # The main menu's own Continue Watching stays in Silo's order.
        run("section_type", type="continue_watching")
        self.assertFalse([e for e in xbmcplugin.DIR["items"] if e[1].getLabel().startswith("[B]Sort:")])

    def test_65_home_row_in_the_main_menu_and_its_order(self):
        from granary import mainmenu

        def pick(li, name):
            run(**params_of(dict(li.menu)[name][len("RunPlugin("):-1]))
        kw = dict(token=self.token, profile=self.profile)

        def custom_row(title, rid=str(uuid.uuid4())):
            admin_call("PUT", "/profile/sections?scope=home", {"overrides": [
                {"id": rid, "is_user_added": True, "user_section_type": "custom_filter", "user_title": title,
                 "user_config": {"filter": {"groups": [
                     {"match": "all", "rules": [{"field": "genre", "op": "contains", "value": "Drama"}]}]}}}]}, **kw)
        try:
            custom_row("Drama, picks")
            run("home")
            self.assertTrue(find("Drama, picks")[1].art["icon"].endswith(os.path.join("menu", "row.png")))
            self.assertFalse([m for m in dict(find("Continue Watching")[1].menu)] if "Continue Watching" in labels()
                             else [])                                # it has a main menu entry already
            pick(find("Drama, picks")[1], "Add to main menu")
            run("home")
            self.assertIn("Remove from main menu", dict(find("Drama, picks")[1].menu))
            run()
            self.assertEqual(labels()[:2], ["Home", "Drama, picks"])
            url, li, _ = find("Drama, picks")
            self.assertNotIn("Hide from this menu", dict(li.menu))
            run(**params_of(url))
            self.assertIn("Sample Film (2020)", labels())

            # Move the Watchlist to the top, then the row below it.
            run()
            answer(0)
            pick(find("Watchlist")[1], "Move...")
            run()
            self.assertEqual(labels()[:3], ["Watchlist", "Home", "Drama, picks"])
            answer(1)
            pick(find("Drama, picks")[1], "Move...")
            run()
            self.assertEqual(labels()[:3], ["Watchlist", "Drama, picks", "Home"])

            # Renamed in Silo: the menu follows once Home has been opened.
            custom_row("Dramas")
            run("home")
            run()
            self.assertEqual(labels()[1], "Dramas")

            # Settings > Main menu > Change the order: back to the usual one.
            count = len(labels())
            answer(count, -1)
            run("menu_order")
            run()
            self.assertEqual(labels()[:2], ["Home", "Dramas"])

            # Deleted in Silo: opening it says so, and it can be removed.
            admin_call("PUT", "/profile/sections?scope=home", {"overrides": []}, **kw)
            run(**params_of(url))
            self.assertIn("no longer on your Home screen", xbmcgui.NOTIFICATIONS[-1][1])
            run()
            pick(find("Dramas")[1], "Remove from this menu")
            run()
            self.assertNotIn("Dramas", labels())
        finally:
            admin_call("PUT", "/profile/sections?scope=home", {"overrides": []}, **kw)
            if os.path.exists(mainmenu._path()):
                os.remove(mainmenu._path())

    def test_99_sign_out(self):
        answer(True)
        run("logout")
        self.assertFalse(ku.state().signed_in)
        run()
        self.assertEqual(labels()[0], "[B]Sign in to Silo[/B]")


if __name__ == "__main__":
    unittest.main()
