"""CDN detection from response headers, and stream hosts hidden in reports."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "plugin.video.granary", "resources", "lib"))

from granary import cdn, logclean  # noqa: E402


class Identify(unittest.TestCase):
    def test_cloudflare(self):
        h = {"Server": "cloudflare", "CF-RAY": "8f1c2d3e4f5a6b7c-SYD", "CF-Cache-Status": "MISS"}
        self.assertEqual(cdn.identify(h), ("Cloudflare", "SYD", "MISS"))
        line = cdn.describe(h, 206)
        self.assertIn("CDN: Cloudflare; POP SYD; cache MISS; HTTP 206", line)
        self.assertIn("cf-ray=8f1c2d3e4f5a6b7c-SYD", line)

    def test_cloudfront(self):
        h = {"X-Cache": "Hit from cloudfront", "X-Amz-Cf-Pop": "SYD62-P1", "Via": "1.1 abc.cloudfront.net (CloudFront)"}
        self.assertEqual(cdn.identify(h), ("Amazon CloudFront", "SYD62-P1", "Hit"))

    def test_fastly(self):
        h = {"X-Served-By": "cache-syd10120-SYD, cache-lax123-LAX", "X-Cache": "MISS, HIT", "Via": "1.1 varnish"}
        self.assertEqual(cdn.identify(h), ("Fastly", "SYD-LAX", "MISS, HIT"))

    def test_bunny(self):
        h = {"Server": "BunnyCDN-SG1-1040", "CDN-Cache": "HIT", "CDN-PullZone": "123"}
        self.assertEqual(cdn.identify(h), ("Bunny CDN", "SG1-1040", "HIT"))

    def test_plain_server(self):
        h = {"Server": "nginx/1.25", "Content-Type": "video/x-matroska"}
        self.assertEqual(cdn.identify(h)[0], "")
        self.assertIn("CDN: none recognised; HTTP 200 [server=nginx/1.25]", cdn.describe(h, 200))

    def test_summary(self):
        r = {"host": "media.example.net", "status": 206, "headers": {"server": "cloudflare", "cf-ray": "x-MEL"},
             "ttfb_ms": 85, "kbps": 48200}
        line = cdn.summary(r, "https://silo.example.net")
        self.assertIn("a separate host media.example.net", line)
        self.assertIn("POP MEL", line)
        self.assertIn("first byte 85 ms; 48.2 Mbit/s", line)
        self.assertIn("the Silo server", cdn.summary(dict(r, host="silo.example.net"), "https://silo.example.net:443"))
        self.assertIn("error: timed out", cdn.summary({"host": "a", "error": "timed out"}))


class Clean(unittest.TestCase):
    def test_stream_hosts_hidden(self):
        text = ("GET https://silo.example.net/api/v2/x\nstream source: a separate host media.example.net; "
                "opening https://media.example.net/stream/1?st=abc and https://edge2.example.org:8443/x")
        out = logclean.clean(text, "https://silo.example.net", (), ["media.example.net", "edge2.example.org"])
        self.assertNotIn("example", out)
        self.assertIn("<stream-host-1>", out)
        self.assertIn("<stream-host-2>:8443", out)
        self.assertIn("<silo-server>", out)


if __name__ == "__main__":
    unittest.main()


class Notes(unittest.TestCase):
    def test_playback_notes_from_whole_log(self):
        import tempfile
        sys.path.insert(0, os.path.join(os.path.dirname(__file__), "kodistub"))
        from granary import report
        lines = ["00:00 info <general>: [plugin.video.granary] playing movie-1 file 5 (Standard) via original",
                 "00:00 info <general>: [plugin.video.granary] stream source: the Silo server; CDN: none recognised"]
        lines += ["00:%02d debug <general>: noise %d" % (i % 60, i) for i in range(5000)]
        lines += ["01:12 info <general>: [plugin.video.granary] buffering at 1:12:30 for 7 s (stall 1 this playback)",
                  "01:12 info <general>: [plugin.video.granary] route calendar {}"]
        with tempfile.NamedTemporaryFile("w", suffix=".log", delete=False) as fh:
            fh.write("\n".join(lines))
        try:
            notes = report.playback_notes(fh.name).splitlines()
        finally:
            os.unlink(fh.name)
        self.assertEqual(len(notes), 3, notes)
        self.assertIn("stream source:", notes[1])
        self.assertIn("buffering at 1:12:30", notes[2])
