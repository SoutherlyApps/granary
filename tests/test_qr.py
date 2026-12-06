"""QR codes drawn on the device, and the sign-in screen that shows them.

    python3 -m unittest tests/test_qr.py -v
"""

import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
os.environ.setdefault("GRANARY_TEST_PROFILE", tempfile.mkdtemp(prefix="granary-"))
sys.path.insert(0, os.path.join(HERE, "kodistub"))
sys.path.insert(0, os.path.join(HERE, "..", "plugin.video.granary", "resources", "lib"))

import xbmcgui  # noqa: E402

from granary import qr, qrwindow  # noqa: E402

try:
    import cv2  # noqa: E402 - optional: decodes the codes like a phone camera would
except ImportError:
    cv2 = None


class Codes(unittest.TestCase):
    def test_png_header_and_size(self):
        path = os.path.join(tempfile.mkdtemp(), "q.png")
        qr.png("https://silo.example.com/activate?code=98559009", path, scale=10, border=4)
        with open(path, "rb") as fh:
            data = fh.read()
        self.assertTrue(data.startswith(b"\x89PNG\r\n\x1a\n"))
        side = int.from_bytes(data[16:20], "big")
        self.assertEqual(side % 10, 0)
        self.assertGreaterEqual(side, (21 + 8) * 10)

    @unittest.skipUnless(cv2, "pip install opencv-python-headless to decode the codes")
    def test_a_phone_reads_the_link(self):
        for link in ("https://silo.example.com/activate?code=98559009", "https://auth.trakt.tv/activate",
                     "http://192.168.1.20:8080/activate?code=12345678&x=" + "y" * 120):
            path = os.path.join(tempfile.mkdtemp(), "q.png")
            qr.png(link, path)
            self.assertEqual(cv2.QRCodeDetector().detectAndDecode(cv2.imread(path))[0], link)


class Screen(unittest.TestCase):
    def test_shows_the_code_and_cleans_up(self):
        win, path = qrwindow.show("Sign in to Silo", "https://silo.example.com/activate?code=1", "lines")
        self.assertTrue(win.shown)
        self.assertTrue(os.path.exists(path))
        self.assertTrue(any(isinstance(c, xbmcgui.ControlImage) and path in c.args for c in win.controls))
        qrwindow.close(win, path)
        self.assertFalse(win.shown)
        self.assertFalse(os.path.exists(path))

    def test_back_cancels_the_wait(self):
        win, path = qrwindow.show("Sign in", "x", "lines")

        class Back(object):
            def getId(self):
                return 10
        win.onAction(Back())
        self.assertFalse(qrwindow.wait(win, 5))
        qrwindow.close(win, path)


if __name__ == "__main__":
    unittest.main()
