"""The main menu's order, Home rows in it, and sorting a row. No Silo server needed.

    python3 -m unittest tests/test_menu.py -v
"""

import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
os.environ.setdefault("GRANARY_TEST_PROFILE", tempfile.mkdtemp(prefix="granary-"))
sys.path.insert(0, os.path.join(HERE, "kodistub"))
sys.path.insert(0, os.path.join(HERE, "..", "plugin.video.granary", "resources", "lib"))

import xbmc  # noqa: E402
import xbmcgui  # noqa: E402

from granary import items, mainmenu, router  # noqa: E402

NAMES = [("home", "Home"), ("movies", "Movies"), ("watchlist", "Watchlist"), ("settings", "Settings")]


def answer(*values):
    xbmcgui.RESPONSES[:] = list(values)
    del xbmcgui.SHOWN[:]
    del xbmc.BUILTINS[:]


def shown():
    return [k for k, _ in mainmenu.in_order(NAMES, mainmenu.load())]


class MenuCase(unittest.TestCase):
    def setUp(self):
        self.clear()
        self.addCleanup(self.clear)

    def clear(self):
        if os.path.exists(mainmenu._path()):
            os.remove(mainmenu._path())


class Order(MenuCase):
    def test_usual_order_until_something_moves(self):
        self.assertEqual(mainmenu.order(mainmenu.load()), mainmenu.USUAL)
        self.assertEqual([k for k, _ in router.MENU_KEYS], [k for k in mainmenu.USUAL if k != "settings"])

    def test_move_to_the_top_and_below_another(self):
        answer(0)
        mainmenu.move("watchlist", NAMES)
        heading, options, preselect = xbmcgui.SHOWN[0][1]
        self.assertEqual(heading, "Move Watchlist")
        self.assertEqual([o[0] for o in options], ["To the top", "Below Home", "Below Movies", "Below Settings"])
        self.assertEqual(preselect, 2)                       # where it is now: below Movies
        self.assertEqual(shown(), ["watchlist", "home", "movies", "settings"])
        self.assertIn("Container.Refresh", xbmc.BUILTINS)
        answer(3)                                            # [Watchlist, Home, Settings] -> below Settings
        mainmenu.move("movies", mainmenu.in_order(NAMES, mainmenu.load()))
        self.assertEqual(shown(), ["watchlist", "home", "settings", "movies"])

    def test_cancel_changes_nothing(self):
        answer(-1)
        mainmenu.move("watchlist", NAMES)
        self.assertFalse(os.path.exists(mainmenu._path()))
        self.assertEqual(xbmc.BUILTINS, [])

    def test_an_entry_missing_from_the_saved_order_follows_its_usual_neighbour(self):
        keys = [k for k in mainmenu.USUAL if k not in ("nextup", "watchlist")]
        mainmenu.save({"order": keys[::-1] + ["gone"], "rows": {}, "sorts": {}})
        got = mainmenu.order(mainmenu.load())
        self.assertEqual(sorted(got), sorted(mainmenu.USUAL))
        self.assertEqual(got[got.index("nextup") - 1], "continue")
        self.assertEqual(got[got.index("watchlist") - 1], "favorites")

    def test_arrange_several_then_back_to_usual(self):
        answer(2, 0, 3, 1, -1)       # Watchlist to the top; then Settings below Watchlist; done
        mainmenu.arrange(NAMES)
        self.assertEqual(shown(), ["watchlist", "settings", "home", "movies"])
        self.assertEqual(xbmc.BUILTINS, ["Container.Refresh"])
        answer(4, -1)                # the last line
        mainmenu.arrange(NAMES)
        self.assertEqual(shown(), [k for k, _ in NAMES])

    def test_a_damaged_file_is_the_usual_menu(self):
        for text in ("{", "[]", '{"order": 3, "rows": [], "sorts": null}'):
            with open(mainmenu._path(), "w") as fh:
                fh.write(text)
            self.assertEqual(mainmenu.order(mainmenu.load()), mainmenu.USUAL)


class Rows(MenuCase):
    def test_a_row_belongs_to_its_profile_and_starts_below_home(self):
        mainmenu.add_row("p1", "r1", "Drama picks", "custom_filter")
        mainmenu.add_row("p1", "r1", "Drama picks", "custom_filter")      # twice is once
        data = mainmenu.load()
        self.assertEqual([r["title"] for r in mainmenu.rows(data, "p1")], ["Drama picks"])
        self.assertEqual(mainmenu.rows(data, "p2"), [])
        self.assertEqual(mainmenu.order(data)[:3], ["home", "row:r1", "continue"])
        mainmenu.update_titles(data, "p1", [{"id": "r1", "title": "Drama"}, {"id": "x", "title": "X"}])
        self.assertEqual(mainmenu.rows(mainmenu.load(), "p1")[0]["title"], "Drama")
        mainmenu.remove_row("p1", "r1")
        self.assertEqual(mainmenu.order(mainmenu.load()), mainmenu.USUAL)

    def test_icons(self):
        for section, icon in (({"section_type": "recently_added"}, "recent"),
                              ({"section_type": "recently_released"}, "recent"),
                              ({"section_type": "custom_filter", "title": "Recently added in TV Shows"}, "recent"),
                              ({"section_type": "custom_filter", "title": "Drama picks"}, "row"),
                              ({"section_type": "collection_posters", "title": "Sagas"}, "collections"),
                              ({"section_type": "something_new"}, "row")):
            self.assertEqual(router._row_icon(section), icon, section)
            self.assertTrue(os.path.exists(items.menu_icon(icon)), icon)


class RowSort(MenuCase):
    CARDS = [{"title": "The Beta", "release_date": "2020-01-01", "runtime": 90, "added_at": "2026-02-01"},
             {"title": "alpha", "year": 2021, "added_at": "2026-03-01"},
             {"title": "Pilot", "series_title": "Alpha Show", "season_number": 1, "episode_number": 10,
              "air_date": "2019-05-05", "runtime": 45},
             {"title": "Second", "series_title": "Alpha Show", "season_number": 1, "episode_number": 2}]

    def titles(self, sort):
        return [c["title"] for c in router.sort_row(self.CARDS, sort)]

    def test_orders(self):
        self.assertEqual(self.titles(""), ["The Beta", "alpha", "Pilot", "Second"])
        self.assertEqual(self.titles("title"), ["alpha", "Second", "Pilot", "The Beta"])
        self.assertEqual(self.titles("-release_date"), ["alpha", "The Beta", "Pilot", "Second"])
        # No value: last, whichever way round.
        self.assertEqual(self.titles("runtime"), ["Pilot", "The Beta", "alpha", "Second"])
        self.assertEqual(self.titles("-runtime"), ["The Beta", "Pilot", "alpha", "Second"])
        self.assertEqual(self.titles("-added_at"), ["alpha", "The Beta", "Pilot", "Second"])

    def test_each_row_remembers_its_own(self):
        mainmenu.set_row_sort("home|a", "title")
        self.assertEqual((mainmenu.row_sort("home|a"), mainmenu.row_sort("home|b")), ("title", ""))
        mainmenu.set_row_sort("home|a", "")
        self.assertEqual(mainmenu.load()["sorts"], {})


if __name__ == "__main__":
    unittest.main()
