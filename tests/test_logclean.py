"""Offline tests for the log cleaning done before a problem report leaves Kodi."""

import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "plugin.video.granary",
                                "resources", "lib"))

from granary import logclean  # noqa: E402

LOG = """\
2026-12-01 08:15:01.000 T:1 info <general>: [plugin.video.granary] GET http://192.168.1.20:8090/api/v2/catalog?type=movie
2026-12-01 08:15:02.000 T:1 info <general>: VideoPlayer::OpenFile: https://silo.example.com/api/v2/stream/s1?st=eyJhbGciOiJIUzI1NiJ9.eyJzaWQiOiJ4eHh4eHh4eCJ9.c2lnbmF0dXJlc2ln
2026-12-01 08:15:03.000 T:1 info <general>: Authorization: Bearer abcdefghijklmnop1234
2026-12-01 08:15:04.000 T:1 info <general>: {"access_token": "secretvalue123", "refresh_token": "other-secret"}
2026-12-01 08:15:05.000 T:1 info <general>: Signed in as AndrewF, profile Andrew (andrew@example.com)
2026-12-01 08:15:06.000 T:1 info <general>: Loading skin from /home/andrew/.kodi/addons and C:\\Users\\Andrew\\AppData
2026-12-01 08:15:07.000 T:1 info <general>: Network: 10.1.2.3 mac 00:1a:2b:3c:4d:5e
2026-12-01 08:15:08.000 T:1 info <general>: Kodi 22.0 (22.0.0) Git:20261101 on Android 11
"""


class Clean(unittest.TestCase):
    def setUp(self):
        self.out = logclean.clean(LOG, "https://silo.example.com", ["AndrewF", "Andrew", "me"])

    def test_secrets_gone(self):
        for secret in ("eyJhbGci", "abcdefghijklmnop1234", "secretvalue123", "other-secret", "andrew@example.com",
                       "silo.example.com", "00:1a:2b:3c:4d:5e", "AndrewF", "/home/andrew", "Users\\Andrew"):
            self.assertNotIn(secret, self.out, secret)

    def test_useful_parts_kept(self):
        self.assertIn("[plugin.video.granary] GET http://192.168.x.x:8090/api/v2/catalog?type=movie", self.out)
        self.assertIn("https://<silo-server>/api/v2/stream/s1?st=<token>", self.out)
        self.assertIn("Signed in as <user>, profile <user> (<email>)", self.out)
        self.assertIn("Kodi 22.0 (22.0.0) Git:20261101 on Android 11", self.out)
        self.assertIn("10.1.x.x", self.out)

    def test_names_not_replaced_inside_urls(self):
        out = logclean.clean("GET https://silo.example.com/api/v2/home/sections?x=1 and https://sections.github.io/a "
                             "signed in as Sections", "https://silo.example.com", ["sections"])
        self.assertIn("https://<silo-server>/api/v2/home/sections?x=1", out)
        self.assertIn("https://sections.github.io/a", out)
        self.assertIn("signed in as <user>", out)

    def test_short_names_left_alone(self):
        self.assertIn("message", logclean.clean("a message for me", "", ["me"]))

    def test_tail_starts_on_a_line(self):
        text = "".join("line %05d\n" % i for i in range(1000))
        t = logclean.tail(text, 100)
        self.assertTrue(t.startswith("[... earlier log trimmed ...]\nline "))
        self.assertTrue(t.endswith("line 00999\n"))
        self.assertEqual(logclean.tail("short", 100), "short")


if __name__ == "__main__":
    unittest.main()
