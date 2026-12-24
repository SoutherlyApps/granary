"""The shortcuts that keep browsing quick must not change any answer. No Silo
server needed.

    python3 -m unittest tests/test_speed.py -v
"""

import gzip
import json
import os
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from types import SimpleNamespace
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
os.environ.setdefault("GRANARY_TEST_PROFILE", tempfile.mkdtemp(prefix="granary-"))
sys.path.insert(0, os.path.join(HERE, "kodistub"))
sys.path.insert(0, os.path.join(HERE, "..", "plugin.video.granary", "resources", "lib"))

import xbmc  # noqa: E402
import xbmcaddon  # noqa: E402

from granary import api, library, router, service  # noqa: E402
from granary import kodiutils as ku  # noqa: E402


class HeldSettings(unittest.TestCase):
    def setUp(self):
        self.made = []
        real = xbmcaddon.Addon

        def counted(*a):
            self.made.append(a)
            return real(*a)
        patch = mock.patch.object(xbmcaddon, "Addon", counted)
        patch.start()
        self.addCleanup(patch.stop)
        self.addCleanup(ku.release_settings)

    def test_a_list_reads_them_once(self):
        def view(ctx):
            for _ in range(50):
                ku.setting_bool("show_cc")
        with mock.patch.dict(router.ROUTES, {None: view}):
            router.run(["plugin://plugin.video.granary/", "1", ""])
        self.assertEqual(len(self.made), 1)
        ku.setting("show_cc")                        # let go afterwards
        self.assertEqual(len(self.made), 2)

    def test_let_go_when_a_list_fails(self):
        def view(ctx):
            raise ValueError("broken")
        with mock.patch.dict(router.ROUTES, {None: view}), self.assertRaises(ValueError):
            router.run(["plugin://plugin.video.granary/", "1", ""])
        self.assertIsNone(ku._held)

    def test_dialogs_and_playback_read_them_fresh(self):
        held = []
        with mock.patch.object(router, "dialog_action", lambda ctx, action: held.append(ku._held)):
            router.run(["plugin://plugin.video.granary/", "-1", "?action=settings"])
        state = SimpleNamespace(signed_in=True, has_profile=True, get=lambda *a: None)
        with mock.patch.dict(router.ROUTES, {"play": lambda ctx: held.append(ku._held)}), \
                mock.patch.object(ku, "client", lambda: SimpleNamespace(state=state)):
            router.run(["plugin://plugin.video.granary/", "1", "?action=play&id=x"])
        self.assertEqual(held, [None, None])


class Together(unittest.TestCase):
    def test_answers_in_order_and_errors_passed_on(self):
        client = SimpleNamespace(_expiring=lambda: False)
        self.assertEqual(router.together(client, lambda: 1, lambda: 2), [1, 2])

        def down():
            raise api.SiloError(503, "unavailable")
        with self.assertRaises(api.SiloError):
            router.together(client, down, lambda: 2)


class SavedCards(unittest.TestCase):
    CARDS = [{"type": "movie", "title": "The Beast", "original_title": "La Bête", "year": 2023, "tmdb_id": "7",
              "content_id": "m1"},
             {"type": "movie", "title": "Beast", "release_date": "2022-08-11", "imdb_id": "TT5", "content_id": "m2"},
             {"type": "series", "title": "Beast", "tvdb_id": 9, "content_id": "s1"},
             {"type": "movie", "title": "Beast", "year": 2022, "content_id": "m3"}]

    def test_saved_rows_answer_like_cards(self):
        saved = library.Index(library.Cards([library._row(c) for c in self.CARDS]))
        plain = library.Index(self.CARDS)
        for args, want in ((("movie", {"tmdb": 7}, "", 0), "m1"),
                           (("movie", {"imdb": "tt5"}, "", 0), "m2"),
                           (("show", {"tvdb": "9"}, "", 0), "s1"),
                           (("movie", {}, "la bete", 2023), "m1"),       # the original title
                           (("movie", {}, "Beast", 2022), "m2"),         # two of that year: the first
                           (("movie", {}, "Beast", 2023), "m1"),         # without the article
                           (("movie", {}, "Beast", 2010), None),
                           (("show", {}, "Beast", None), "s1"),
                           (("movie", {}, "", 2022), None)):
            for idx in (saved, plain):
                self.assertEqual((idx.match(*args) or {}).get("content_id"), want, args)
        self.assertEqual(saved.stats(), plain.stats())
        self.assertEqual(len(saved.cards), 4)

    def test_names_are_only_read_when_ids_dont_answer(self):
        idx = library.Index(self.CARDS)
        idx.match("movie", {"tmdb": 7}, "The Beast", 2023)
        self.assertIsNone(idx._names)

    def test_norm_titles(self):
        for title, want in (("The Beast", ("thebeast", "beast")), ("Amélie & Co.", ("amelieandco",) * 2),
                            ("A", ("a", "a")), ("", ("", "")), (None, ("", ""))):
            self.assertEqual(library.norm_titles(title), want)


class Upkeep(unittest.TestCase):
    """The background check of a big library's index reads and writes the
    file only when there is something to do."""

    def setUp(self):
        self.folder = tempfile.mkdtemp()
        self.items = [{"type": "movie", "title": "Film %d" % i, "content_id": "c%d" % i, "year": 2000,
                       "added_at": "2026-01-%02d" % (i + 1)} for i in range(3)]
        self.asked = 0

        def catalog(**params):
            self.asked += 1
            return {"items": sorted(self.items, key=lambda c: c["added_at"], reverse=True), "page": {}}
        self.silo = SimpleNamespace(state={"server_url": "s", "profile_id": "p"}, catalog=catalog)
        library.refresh(self.silo, self.folder)
        library.refresh(self.silo, self.folder)
        self.file = os.path.join(self.folder, "library_index.json")

    def test_nothing_due_reads_nothing(self):
        with mock.patch.object(library, "_read", side_effect=AssertionError("read the whole index")):
            self.assertEqual(library.refresh(self.silo, self.folder), "up to date")

    def test_nothing_new_writes_nothing(self):
        library._head(self.folder)["updated_at"] -= library.UPDATE_EVERY + 1
        before, asked = os.stat(self.file), self.asked
        self.assertEqual(library.refresh(self.silo, self.folder), "0 new")
        self.assertEqual(library.refresh(self.silo, self.folder), "up to date")
        self.assertEqual(self.asked, asked + 1)
        after = os.stat(self.file)
        self.assertEqual((before.st_mtime_ns, before.st_ino), (after.st_mtime_ns, after.st_ino))

    def test_a_new_title_is_added(self):
        library._head(self.folder)["updated_at"] -= library.UPDATE_EVERY + 1
        self.items.append({"type": "movie", "title": "New", "content_id": "n", "added_at": "2026-02-01"})
        self.assertEqual(library.refresh(self.silo, self.folder), "1 new")
        self.assertEqual(len(library.load_cached(self.silo, self.folder).cards), 4)

    def test_a_file_changed_by_the_menus_is_noticed(self):
        with mock.patch.object(library, "SMALL", 1):
            library.forget(self.folder, index=True)      # Reload from Trakt: asks for an update
        self.assertEqual(library.refresh(self.silo, self.folder), "0 new")


class Handler(BaseHTTPRequestHandler):
    body = b""

    def do_GET(self):
        Handler.accepts = self.headers.get("Accept-Encoding")
        self.send_response(200)
        self.send_header("Content-Length", str(len(self.body)))
        self.end_headers()
        self.wfile.write(self.body)

    def log_message(self, *a):
        pass


class Compressed(unittest.TestCase):
    def setUp(self):
        self.server = HTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        st = api.State(os.path.join(tempfile.mkdtemp(), "state.json"))
        st.update(server_url="http://127.0.0.1:%d" % self.server.server_port)
        self.client = api.SiloClient(st)

    def test_compressed_and_plain_answers(self):
        plain = json.dumps({"title": "Amélie"}).encode("utf-8")
        for body in (plain, gzip.compress(plain)):
            Handler.body = body
            self.assertEqual(self.client._raw("GET", "/x"), {"title": "Amélie"})
        self.assertEqual(Handler.accepts, "gzip")

    def test_a_cut_off_answer_is_a_network_error(self):
        Handler.body = gzip.compress(b'{"a": 1}')[:-6]
        with self.assertRaises(api.SiloError) as got:
            self.client._raw("GET", "/x")
        self.assertEqual(got.exception.status, 0)


class Certificates(unittest.TestCase):
    def client(self, url, **kw):
        return api.SiloClient(SimpleNamespace(get=lambda k, d=None: url if k == "server_url" else d), **kw)

    def test_loaded_once_and_still_checked(self):
        import ssl
        a, b = self.client("https://a.example"), self.client("https://b.example")
        self.assertIs(a._ctx, b._ctx)
        self.assertEqual(a._ctx.verify_mode, ssl.CERT_REQUIRED)
        self.assertTrue(a._ctx.check_hostname)
        self.assertIsNone(self.client("http://a.example")._ctx)
        off = self.client("https://a.example", verify_ssl=False)._ctx
        self.assertEqual(off.verify_mode, ssl.CERT_NONE)
        self.assertEqual(api.default_context().verify_mode, ssl.CERT_REQUIRED)


class SqliteCheck(unittest.TestCase):
    def test_logs_one_line_and_leaves_no_file(self):
        del xbmc.LOGS[:]
        service.check_sqlite()
        self.assertRegex("\n".join(m for _, m in xbmc.LOGS), r"sqlite check: ok, version 3\.")
        self.assertFalse(os.path.exists(os.path.join(ku.profile_dir(), "sqlite_check.db")))


if __name__ == "__main__":
    unittest.main()
