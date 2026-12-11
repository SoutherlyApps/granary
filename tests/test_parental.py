"""Parental controls: the parental PIN, the profile switcher's check and
setting a profile's limits as the household manager. No Silo server needed
(tests/test_integration.py checks them against a real one).

    python3 -m unittest tests/test_parental.py -v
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

import xbmcgui  # noqa: E402

from granary import kodiutils as ku  # noqa: E402
from granary import parental, signin  # noqa: E402

ADULT = {"id": "p1", "name": "Mum", "is_primary": True, "has_pin": False}
KIDS = {"id": "p2", "name": "Kids", "is_child": True, "max_content_rating": "PG"}
TEEN = {"id": "p3", "name": "Teen", "has_pin": True}


def answer(*values):
    xbmcgui.RESPONSES[:] = list(values)
    del xbmcgui.SHOWN[:]
    del xbmcgui.NOTIFICATIONS[:]


class FakeState(dict):
    def update(self, **kw):  # noqa: D401 - dict-like, as api.State
        dict.update(self, kw)

    signed_in = True


class FakeClient(object):
    def __init__(self, profiles, primary_pin=None, **support):
        self.profiles_ = [dict(p) for p in profiles]
        self.primary_pin = primary_pin
        self.support = support
        self.state = FakeState(server_url="http://silo", profile_id="p2")
        self.patches = []

    def profiles(self):
        return self.profiles_

    def profile_list(self):
        return dict(items=self.profiles_, **self.support)

    def verify_pin(self, profile_id, pin):
        return {"valid": pin == self.primary_pin, "profile_token": "tok-" + profile_id}

    def select_profile(self, prof, token=None):
        self.state.update(profile_id=prof["id"], profile_name=prof.get("name"), profile_token=token)

    def update_profile(self, profile_id, changes, manager_id, manager_token=None):
        self.patches.append((profile_id, changes, manager_id, manager_token))


class Base(unittest.TestCase):
    def setUp(self):
        parental.clear_pin()
        parental.set_home(None)

    tearDown = setUp


class ParentalPin(Base):
    def test_stored_only_as_a_hash(self):
        parental.store_pin("4826")
        with open(os.path.join(ku.profile_dir(), parental.PIN_FILE)) as fh:
            raw = fh.read()
        self.assertNotIn("4826", raw)
        self.assertTrue(parental.pin_set())
        self.assertIs(parental.pin_matches("4826"), True)
        self.assertIs(parental.pin_matches("1111"), False)

    def test_pause_after_five_wrong(self):
        parental.store_pin("4826")
        for _ in range(parental.TRIES):
            self.assertIs(parental.pin_matches("0000"), False)
        self.assertEqual(parental.pin_matches("4826"), "locked")      # even the right one, for now
        answer()
        self.assertFalse(parental.check_pin("open Mum"))
        self.assertEqual(xbmcgui.SHOWN, [])                           # not even asked
        path = os.path.join(ku.profile_dir(), parental.PIN_FILE)
        with open(path) as fh:
            data = json.load(fh)
        data["locked_until"] = time.time() - 1
        with open(path, "w") as fh:
            json.dump(data, fh)
        self.assertIs(parental.pin_matches("4826"), True)

    def test_no_pin_asks_nothing(self):
        answer()
        self.assertTrue(parental.check_pin("sign out"))
        self.assertEqual(xbmcgui.SHOWN, [])

    def test_set_change_and_turn_off(self):
        answer("12", )                                                  # too short
        parental.manage_pin()
        self.assertFalse(parental.pin_set())
        answer("4826", "4827")                                          # didn't match
        parental.manage_pin()
        self.assertFalse(parental.pin_set())
        answer("4826", "4826")
        parental.manage_pin()
        self.assertTrue(parental.pin_set())
        answer("4826", 0, "9999", "9999")                               # change it
        parental.manage_pin()
        self.assertIs(parental.pin_matches("9999"), True)
        answer("0000")                                                  # wrong: nothing changes
        parental.manage_pin()
        self.assertTrue(parental.pin_set())
        answer("9999", 1)                                               # turn it off
        parental.manage_pin()
        self.assertFalse(parental.pin_set())


class ProfileSwitcher(Base):
    def switch(self, *responses):
        client = FakeClient([ADULT, KIDS, TEEN])
        answer(*responses)
        return signin.choose_profile(client, force=True), client

    def test_without_a_pin_nothing_changes(self):
        ok, client = self.switch(0)
        self.assertTrue(ok)
        self.assertEqual(client.state["profile_id"], "p1")

    def test_full_profile_needs_the_parental_pin(self):
        parental.store_pin("4826")
        ok, client = self.switch(0, "0000")
        self.assertFalse(ok)
        self.assertEqual(client.state["profile_id"], "p2")              # still Kids
        ok, client = self.switch(0, "4826")
        self.assertTrue(ok)
        self.assertEqual(client.state["profile_id"], "p1")

    def test_limited_profile_needs_no_pin(self):
        parental.store_pin("4826")
        ok, client = self.switch(1)
        self.assertTrue(ok)
        self.assertEqual([k for k, _ in xbmcgui.SHOWN], ["select"])
        labels = dict(xbmcgui.SHOWN[0][1][1])
        self.assertIn("limited: PG", labels["Kids"])

    def test_profile_with_its_own_silo_pin_asks_that_one(self):
        parental.store_pin("4826")
        client = FakeClient([ADULT, KIDS, TEEN])
        client.verify_pin = lambda pid, pin: {"valid": pin == "5555", "profile_token": "t3"}
        answer(2, "5555")
        self.assertTrue(signin.choose_profile(client, force=True))
        self.assertEqual(client.state["profile_token"], "t3")
        self.assertEqual([h for k, h in xbmcgui.SHOWN if k == "input"], ["PIN for Teen"])


class ProfileLimits(Base):
    def setUp(self):
        Base.setUp(self)
        self._client = ku.client
        self.client = FakeClient([ADULT, KIDS, TEEN], max_advisory_age_supported=True,
                                 require_advisory_age_supported=True)
        ku.client = lambda st=None: self.client

    def tearDown(self):
        ku.client = self._client
        Base.tearDown(self)

    def test_sets_a_rating_as_the_main_profile(self):
        answer(2, 4, 0)                    # Teen, "Up to 13", no advisory-age limit
        parental.set_limits()
        self.assertEqual(self.client.patches, [("p3", {"max_content_rating": "PG-13", "max_advisory_age": None,
                                                       "require_advisory_age": False}, "p1", None)])

    def test_advisory_age_and_strict(self):
        answer(1, 3, 3, True)              # Kids, PG, "Up to age 9", hide unrated by the advice services
        parental.set_limits()
        self.assertEqual(self.client.patches[0][1], {"max_content_rating": "PG", "max_advisory_age": 9,
                                                     "require_advisory_age": True})

    def test_main_profile_with_a_silo_pin(self):
        self.client.profiles_[0]["has_pin"] = True
        self.client.primary_pin = "2468"
        answer(1, 0, 0, "1357")            # wrong main-profile PIN: nothing sent
        parental.set_limits()
        self.assertEqual(self.client.patches, [])
        answer(1, 0, 0, "2468")
        parental.set_limits()
        self.assertEqual(self.client.patches[0][2:], ("p1", "tok-p1"))
        self.assertEqual(self.client.patches[0][1]["max_content_rating"], None)    # "No limit"

    def test_older_server_without_advisory_ages(self):
        self.client.support = {}
        answer(1, 5)
        parental.set_limits()
        self.assertEqual(self.client.patches[0][1], {"max_content_rating": "MA15+"})

    def test_needs_the_parental_pin(self):
        parental.store_pin("4826")
        answer("0000")
        parental.set_limits()
        self.assertEqual(self.client.patches, [])

    def test_keeps_a_rating_set_elsewhere(self):
        self.client.profiles_[1]["max_content_rating"] = "FSK 12"
        answer(1, len(parental.RATINGS), 0)
        parental.set_limits()
        self.assertEqual(self.client.patches[0][1]["max_content_rating"], "FSK 12")


class StartUpProfile(Base):
    def test_back_to_the_chosen_profile(self):
        st = ku.state()
        st.update(server_url="http://silo", refresh_token="r", profile_id="p1", profile_name="Mum",
                  profile_token=None)
        parental.set_home({"server_url": "http://silo", "id": "p2", "name": "Kids"})
        self.assertFalse(parental.apply_home())                         # no parental PIN: left alone
        parental.store_pin("4826")
        self.assertTrue(parental.apply_home())
        self.assertEqual(ku.state().get("profile_id"), "p2")
        self.assertFalse(parental.apply_home())                         # already there
        st = ku.state()
        st.update(server_url="http://other", profile_id="p1")
        self.assertFalse(parental.apply_home())                         # another server: left alone


if __name__ == "__main__":
    unittest.main()
