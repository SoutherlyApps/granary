"""A library's menu: its A-Z list, collections and rows. No Silo server needed
(tests/test_integration.py checks them against a real one).

    python3 -m unittest tests/test_library.py -v
"""

import os
import sys
import tempfile
import unittest
from types import SimpleNamespace
from urllib.parse import parse_qsl

HERE = os.path.dirname(os.path.abspath(__file__))
os.environ.setdefault("GRANARY_TEST_PROFILE", tempfile.mkdtemp(prefix="granary-"))
sys.path.insert(0, os.path.join(HERE, "kodistub"))
sys.path.insert(0, os.path.join(HERE, "..", "plugin.video.granary", "resources", "lib"))

import xbmcplugin  # noqa: E402

from granary import router  # noqa: E402
from granary.api import NotSignedIn, SiloError  # noqa: E402

ROW = {"id": "r1", "section_type": "recently_added", "title": "Recently Added", "total_count": 3}
POSTERS = {"id": "r2", "section_type": "collection_posters", "title": "Picks", "total_count": 1, "items": []}


def card(cid, title):
    return {"id": cid, "title": title, "poster_url": "", "item_count": 2}


class FakeClient(object):
    """Answers with what it is given; raises it when it is an error."""

    def __init__(self, sections=(), tab=None):
        self.sections, self.tab = sections, tab or {"collections": [], "groups": []}
        self.asked = None

    @staticmethod
    def _answer(value):
        if isinstance(value, Exception):
            raise value
        return value

    def library_sections(self, library_id):
        return self._answer(self.sections)

    def library_collections(self, library_id):
        return self._answer(self.tab)

    def library_section_items(self, library_id, section_id, image_size=None):
        self.asked = (library_id, section_id)
        return {"title": "Picks", "items": [], "collections": [dict(card("c1", "Marvel"), source="library")]}


def show(view, client, **params):
    xbmcplugin.reset()
    view(SimpleNamespace(client=client, handle=1, params=params, p=lambda k, d=None: params.get(k, d)))
    return [li.getLabel() for _, li, _ in xbmcplugin.DIR["items"]]


def params_of(n):
    return dict(parse_qsl(xbmcplugin.DIR["items"][n][0].split("?", 1)[1]))


class LibraryMenu(unittest.TestCase):
    def test_a_to_z_first_then_collections_then_rows(self):
        client = FakeClient([ROW, POSTERS, dict(ROW, id="r3", title="Empty", total_count=0)],
                            {"collections": [card("c1", "Marvel")], "groups": []})
        self.assertEqual(show(router.library_menu, client, id="7", title="Films"),
                         ["All titles (A-Z)", "Collections", "Recently Added", "Picks"])
        self.assertEqual(params_of(0), {"action": "catalog", "scope": "library", "library_id": "7", "sort": "title"})
        self.assertEqual(params_of(1), {"action": "library_collections", "id": "7", "title": "Films"})
        self.assertEqual(params_of(2), {"action": "section", "id": "r1", "title": "Recently Added", "library": "7"})

    def test_no_collections_entry_without_collections(self):
        self.assertEqual(show(router.library_menu, FakeClient([ROW]), id="7"), ["All titles (A-Z)", "Recently Added"])

    def test_a_to_z_stays_when_silo_cannot_answer(self):
        down = SiloError(503, "unavailable")
        self.assertEqual(show(router.library_menu, FakeClient(down, down), id="7"), ["All titles (A-Z)"])
        self.assertEqual(show(router.library_menu, FakeClient([ROW], down), id="7"),
                         ["All titles (A-Z)", "Recently Added"])

    def test_signed_out_still_asks_to_sign_in(self):
        with self.assertRaises(NotSignedIn):
            show(router.library_menu, FakeClient([ROW], NotSignedIn()), id="7")

    def test_a_row_of_collections_on_a_library_page(self):
        client = FakeClient()
        self.assertEqual(show(router.section, client, id="r2", title="Picks", library="7"), ["Marvel"])
        self.assertEqual(client.asked, ("7", "r2"))
        self.assertEqual(params_of(0)["source"], "library_collection")


class LibraryCollections(unittest.TestCase):
    def test_silos_order_and_whose_they_are(self):
        client = FakeClient(tab={
            "collections": [card("c1", "Loose"), card("c2", "Grouped")],
            "groups": [
                {"kind": "user_collections", "sort_order": 30, "collections": [card("u1", "Mine")]},
                {"kind": "regular", "sort_order": 10, "collections": [card("c2", "Grouped")]},
            ],
            "ungrouped": {"sort_order": 20, "collections": [card("c1", "Loose")]},
        })
        self.assertEqual(show(router.library_collections, client, id="7", title="Films"), ["Grouped", "Loose", "Mine"])
        self.assertEqual([params_of(n)["source"] for n in range(3)],
                         ["library_collection", "library_collection", "user_collection"])
        self.assertEqual(params_of(2)["collection_id"], "u1")
        self.assertEqual(xbmcplugin.DIR["category"], "Films - Collections")

    def test_a_server_without_groups(self):
        client = FakeClient(tab={"collections": [card("c1", "Marvel")], "groups": []})
        self.assertEqual(show(router.library_collections, client, id="7"), ["Marvel"])
        self.assertEqual(params_of(0)["source"], "library_collection")


if __name__ == "__main__":
    unittest.main()
