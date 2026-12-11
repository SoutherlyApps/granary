"""Silo client details that need no server: the installation id retry,
where episode counts are read from, and the sign-in code's deadline.

    python3 -m unittest tests/test_api.py -v
"""

import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
os.environ.setdefault("GRANARY_TEST_PROFILE", tempfile.mkdtemp(prefix="granary-"))
sys.path.insert(0, os.path.join(HERE, "kodistub"))
sys.path.insert(0, os.path.join(HERE, "..", "plugin.video.granary", "resources", "lib"))

from granary import api, items, signin  # noqa: E402


class Reinstalled(api.SiloClient):
    """A server that was reinstalled: its installation id is now "new"."""

    def __init__(self, path, current="new"):
        state = api.State(path)
        state.update(server_url="http://silo", access_token="a", refresh_token="r", expires_at=0,
                     profile_id="1", installation_id="old")
        super(Reinstalled, self).__init__(state)
        self.current = current
        self.calls = []

    def _raw(self, method, path, params=None, body=None, headers=None):
        self.calls.append((method, path, dict(body or {})))
        if path == "/playback/capabilities":
            return {"installation_id": self.current}
        if body and body.get("installation_id") != self.current:
            raise api.SiloError(409, "installation_changed", "installation changed")
        return {"outcome": "applied"}


class InstallationChanged(unittest.TestCase):
    def setUp(self):
        self.path = os.path.join(tempfile.mkdtemp(), "state.json")

    def test_reads_the_new_id_and_retries_once(self):
        c = Reinstalled(self.path)
        self.assertEqual(c.playback_progress("s1", 3, 12.0, False), {"outcome": "applied"})
        self.assertEqual([p for _, p, _ in c.calls], ["/playback/s1/progress", "/playback/capabilities",
                                                     "/playback/s1/progress"])
        self.assertEqual(c.calls[-1][2]["installation_id"], "new")
        self.assertEqual(api.State(self.path).get("installation_id"), "new")      # kept for next time

    def test_start_and_stop_too(self):
        c = Reinstalled(self.path)
        c.playback_start({"file_id": "7"})
        self.assertEqual(c.calls[-1][2], {"file_id": "7", "installation_id": "new"})
        c.calls = []
        c.playback_stop("s1", "stop-1", 4, 20.0)
        self.assertEqual(len(c.calls), 1)                                           # id already fresh
        self.assertEqual(c.calls[0][2]["stop_id"], "stop-1")

    def test_gives_up_after_one_retry(self):
        c = Reinstalled(self.path, current="new")
        c._raw_orig = c._raw

        def always_409(method, path, params=None, body=None, headers=None):
            c.calls.append((method, path, dict(body or {})))
            if path == "/playback/capabilities":
                return {"installation_id": "new"}
            raise api.SiloError(409, "installation_changed", "still changed")
        c._raw = always_409
        with self.assertRaises(api.SiloError):
            c.playback_progress("s1", 1, 0.0, False)
        self.assertEqual(len([p for _, p, _ in c.calls if p.endswith("/progress")]), 2)

    def test_other_conflicts_are_not_retried(self):
        c = Reinstalled(self.path, current="old")

        def conflict(method, path, params=None, body=None, headers=None):
            c.calls.append(path)
            raise api.SiloError(409, "progress_conflict", "conflict")
        c._raw = conflict
        with self.assertRaises(api.SiloError):
            c.playback_progress("s1", 1, 0.0, False)
        self.assertEqual(c.calls, ["/playback/s1/progress"])


class EpisodeCounts(unittest.TestCase):
    def test_browse_cards_carry_them_in_user_state(self):
        st = items._state({"type": "series", "user_state": {"unplayed_count": 5, "watched_count": 3}})
        self.assertEqual((st["unplayed"], st["watched"]), (5, 3))

    def test_detail_and_season_lists_in_user_data(self):
        st = items._state({"type": "season", "user_data": {"unplayed_count": 8, "watched_count": 1}})
        self.assertEqual((st["unplayed"], st["watched"]), (8, 1))

    def test_zero_is_a_count(self):
        st = items._state({"user_state": {"unplayed_count": 0, "watched_count": 10},
                           "user_data": {"unplayed_count": 4}})
        self.assertEqual(st["unplayed"], 0)

    def test_finished_series_has_none(self):
        st = items._state({"type": "series", "user_state": {"played": True}})
        self.assertIsNone(st["unplayed"])


class SignInCodeDeadline(unittest.TestCase):
    def test_counts_down_from_the_start_answer(self):
        d = signin.CodeDeadline(900, now=1000)
        self.assertEqual(d.left(now=1000), 900)
        d.update("2026-01-02T03:14:05.678Z")            # first answer: the same deadline
        self.assertEqual(d.left(now=1100), 800)

    def test_follows_silo_when_the_link_is_opened(self):
        d = signin.CodeDeadline(900, now=1000)
        d.update("2026-01-02T03:14:05.678Z")
        d.update("2026-01-02T03:20:05.000Z")            # opened late: Silo added 6 minutes
        self.assertEqual(d.left(now=1100), 800 + 360)

    def test_a_wrong_clock_on_the_tv_does_not_matter(self):
        # Only the change in Silo's expires_at counts, not its clock.
        d = signin.CodeDeadline(900, now=5)
        d.update("1999-01-01T00:00:00Z")
        d.update("1999-01-01T00:05:00Z")
        self.assertEqual(d.left(now=5), 900 + 300)

    def test_missing_or_odd_values_are_ignored(self):
        d = signin.CodeDeadline(900, now=0)
        d.update(None)
        d.update("soon")
        self.assertEqual(d.left(now=0), 900)
        self.assertEqual(d.left(now=2000), 0)


if __name__ == "__main__":
    unittest.main()
