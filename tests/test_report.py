"""End-to-end test of "Report a problem": real add-on code, real relay code
(run locally with a fake GitHub), and a simulated phone filling in the form.

    python3 -m unittest tests/test_report.py -v      (needs node + relay/node_modules)
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from urllib import parse, request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
LOGDIR = tempfile.mkdtemp(prefix="granary-logs-")
os.environ["GRANARY_TEST_LOGPATH"] = LOGDIR
os.environ.setdefault("GRANARY_TEST_PROFILE", tempfile.mkdtemp(prefix="granary-"))
sys.path.insert(0, os.path.join(HERE, "kodistub"))
sys.path.insert(0, os.path.join(ROOT, "plugin.video.granary", "resources", "lib"))

import xbmc  # noqa: E402
import xbmcaddon  # noqa: E402
import xbmcgui  # noqa: E402

from granary import kodiutils as ku  # noqa: E402
from granary import report  # noqa: E402

HAVE_NODE = shutil.which("node") and os.path.isdir(os.path.join(ROOT, "relay", "node_modules"))

KODI_LOG = """2026-12-01 08:15:01.000 T:1 info <general>: Starting Kodi (22.0)
2026-12-01 08:15:02.000 T:1 info <general>: [plugin.video.granary] GET http://silo.home.example:8090/api/v2/catalog/items/movie-1
2026-12-01 08:15:03.000 T:1 info <general>: VideoPlayer::OpenFile: http://silo.home.example:8090/api/v2/stream/x?st=eyJhbGciOiJIUzI1NiJ9.eyJzaWQiOiJ4eHh4eHh4eCJ9.c2lnbmF0dXJlc2ln
2026-12-01 08:15:04.000 T:1 error <general>: CVideoPlayer::OpenInputStream - error opening
2026-12-01 08:15:05.000 T:1 info <general>: [plugin.video.granary] signed in as friendname
"""


@unittest.skipUnless(HAVE_NODE, "needs node and `npm install` in relay/")
class ReportFlow(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.proc = subprocess.Popen(["node", os.path.join(ROOT, "relay", "test", "serve-local.js")],
                                    stdout=subprocess.PIPE, text=True)
        cls.info = json.loads(cls.proc.stdout.readline())
        xbmcaddon.SETTINGS["report_url"] = cls.info["relay"]
        xbmc.CONDITIONS["System.Platform.Android"] = True
        with open(os.path.join(LOGDIR, "kodi.log"), "w") as fh:
            fh.write(KODI_LOG)
        with open(os.path.join(LOGDIR, "kodi.old.log"), "w") as fh:
            fh.write("2026-11-30 22:00:00.000 T:1 fatal <general>: previous session crashed here\n")
        st = ku.state()
        st.update(server_url="http://silo.home.example:8090", username="friendname", profile_name="Friend")

    @classmethod
    def tearDownClass(cls):
        cls.proc.terminate()

    def issues(self):
        with open(os.path.join(self.info["store"], "issues.json")) as fh:
            return json.load(fh)

    def test_1_debug_off_offers_to_turn_it_on(self):
        xbmc.JSONRPC_SETTINGS["debug.showloginfo"] = False
        xbmcgui.RESPONSES[:] = [1]            # "Turn on debug logging"
        report.run()
        self.assertTrue(xbmc.JSONRPC_SETTINGS["debug.showloginfo"])
        self.assertEqual(xbmcaddon.SETTINGS["debug_log"], "true")
        self.assertEqual(xbmcaddon.SETTINGS["report_debug_by_us"], "true")
        self.assertEqual(xbmcgui.WindowDialog.INSTANCES, [])   # nothing uploaded yet

    def test_2_full_report_from_tv_to_issue(self):
        xbmc.JSONRPC_SETTINGS["debug.showloginfo"] = True
        xbmcgui.RESPONSES[:] = [True, True]   # include previous log; then "Turn off" debug afterwards
        result = {}

        def phone():
            # Wait for the QR window, then do what the phone does.
            for _ in range(200):
                if xbmcgui.WindowDialog.INSTANCES:
                    break
                time.sleep(0.05)
            win = xbmcgui.WindowDialog.INSTANCES[-1]
            url = win.text.text.split("[B]")[1].split("[/B]")[0]
            result["url"] = url
            page = request.urlopen(url).read().decode()
            result["page"] = page
            rid = url.rsplit("/", 1)[1]
            short = parse.urlencode({"id": rid, "title": "Film won't play", "description": "short"}).encode()
            try:
                request.urlopen(request.Request(self.info["relay"] + "/api/report", data=short))
            except Exception as exc:  # noqa: BLE001
                result["short_status"] = getattr(exc, "code", None)
            good = parse.urlencode({"id": rid, "title": "4K film won't play",
                                    "description": "I pressed play on the 4K version of Police Story and it spun, then failed."}).encode()
            result["done"] = request.urlopen(request.Request(self.info["relay"] + "/api/report", data=good)).read().decode()
            for _ in range(100):
                if "Issue #" in win.status.label:
                    break
                time.sleep(0.1)
            result["tv_status"] = win.status.label
            win.onAction(xbmcgui.Action(92))   # Back

        t = threading.Thread(target=phone)
        t.start()
        report.run()
        t.join(30)

        self.assertEqual(result["short_status"], 422)          # description is required
        self.assertIn("What happened?", result["page"])
        self.assertIn("Issue <strong>#1</strong>", result["done"])
        self.assertIn("Issue #1 created", result["tv_status"])
        issue = self.issues()[0]
        self.assertEqual(issue["title"], "[Kodi] 4K film won't play")
        body = issue["body"]
        self.assertIn("Police Story", body)
        self.assertIn("| Granary | 1.", body)
        self.assertIn("| Platform | Android |", body)
        self.assertIn("CVideoPlayer::OpenInputStream", body)
        for secret in ("silo.home.example", "eyJhbGci", "friendname"):
            self.assertNotIn(secret, body)
        log = request.urlopen(self.info["relay"] + "/l/" + result["url"].rsplit("/", 1)[1]).read().decode()
        self.assertIn("previous session crashed here", log)
        self.assertIn("<silo-server>", log)
        self.assertNotIn("friendname", log)
        # Debug logging switched back off as asked.
        self.assertFalse(xbmc.JSONRPC_SETTINGS["debug.showloginfo"])
        self.assertEqual(xbmcaddon.SETTINGS["report_debug_by_us"], "false")


class DeviceLabel(unittest.TestCase):
    """System.OSVersionInfo reads "Busy" on Android until Kodi has it (#9)."""

    def answers(self, *values):
        seq = list(values)
        asked = []

        def get(label):
            asked.append(label)
            return seq.pop(0) if len(seq) > 1 else seq[0]
        original = xbmc.getInfoLabel
        xbmc.getInfoLabel = get
        self.addCleanup(setattr, xbmc, "getInfoLabel", original)
        return asked

    def test_waits_until_ready(self):
        asked = self.answers("Busy", "Busy", "Linux-4.9.141-tegra aarch64")
        self.assertEqual(report.ready_label("System.OSVersionInfo"), "Linux-4.9.141-tegra aarch64")
        self.assertEqual(len(asked), 3)

    def test_gives_up_empty(self):
        asked = self.answers("Busy")
        self.assertEqual(report.ready_label("System.OSVersionInfo", tries=4), "")
        self.assertEqual(len(asked), 4)

    def test_ready_at_once(self):
        asked = self.answers("Windows 11")
        self.assertEqual(report.ready_label("System.OSVersionInfo"), "Windows 11")
        self.assertEqual(len(asked), 1)


class SubtitlePick(unittest.TestCase):
    """Issue #3: 8 added subtitle files + 2 embedded German tracks; Kodi lists
    the added files first, so position arithmetic picked German."""

    KODI = ([{"index": i, "language": lang, "name": "granary %d (External)" % i}
             for i, lang in enumerate(["ara", "dan", "ger", "eng", "spa", "fre", "jpn", "dut"])]
            + [{"index": 8, "language": "ger", "name": "PGS"}, {"index": 9, "language": "ger", "name": "VobSub"}])

    def setUp(self):
        from granary import service
        self.player = service.GranaryPlayer()

    def test_added_file_matched_by_name(self):
        t = self.player.pick_subtitle({"mode": "added", "ord": 3}, self.KODI)
        self.assertEqual((t["index"], t["language"]), (3, "eng"))

    def test_order_does_not_matter(self):
        shuffled = list(reversed(self.KODI))
        for i, t in enumerate(shuffled):
            t = dict(t, index=i)
            shuffled[i] = t
        t = self.player.pick_subtitle({"mode": "added", "ord": 3}, shuffled)
        self.assertEqual(t["language"], "eng")
        self.assertEqual(t["name"], "granary 3 (External)")

    def test_embedded_by_position_among_own_streams(self):
        t = self.player.pick_subtitle({"mode": "embedded", "ord": 1}, self.KODI)
        self.assertEqual((t["index"], t["name"]), (9, "VobSub"))

    def test_no_match_leaves_kodi_alone(self):
        self.assertIsNone(self.player.pick_subtitle({"mode": "added", "ord": 12}, self.KODI))


class SubtitleChoiceWithoutTitles(unittest.TestCase):
    """Issue #3, second report: Silo hides file-name titles from non-admin
    profiles, so every external track had an empty title and the choice
    fell back to the first external file (Arabic)."""

    LANGS = ["ar", "da", "de", "en", "es", "fr", "ja", "nl"]

    def version(self):
        own = [{"index": 6, "language": "de", "title": "", "codec": "hdmv_pgs_subtitle", "external": False},
               {"index": 7, "language": "de", "title": "", "codec": "dvd_subtitle", "external": False}]
        ext = [{"index": 10 + i, "language": lang, "title": None, "codec": "srt", "external": True}
               for i, lang in enumerate(self.LANGS)]
        return {"subtitle_tracks": own + ext, "audio_tracks": [{"language": "en"}]}

    def plan(self):
        from granary import playback as pb
        inv = [{"source": "external", "delivery": "sidecar", "combined_index": i, "language": lang,
                "label": lang, "url": "/api/v2/stream/s/subtitles/%d.vtt?file_id=1" % i,
                "track_id": "file:1:subtitle:%d" % i} for i, lang in enumerate(self.LANGS)]
        inv += [{"source": "embedded", "delivery": "sidecar", "combined_index": 8 + k, "language": "de",
                 "url": "/api/v2/stream/s/subtitles/%d.vtt" % (8 + k)} for k in range(2)]
        dec = {"outcome": "playable", "session_id": "s", "playback_plan": {
            "delivery": "original_http", "stream": {"url": "/api/v2/stream/s?st=x", "protocol": "http_progressive"},
            "timeline": {}, "subtitle": {"mode": "off", "inventory": inv}}}
        return pb.resolve_plan(dec, lambda u: "http://srv" + u)

    def choose(self, row):
        from granary import player
        xbmcgui.RESPONSES[:] = [row]
        audio, sub, cancelled = player.choose_tracks(self.version(), {}, ask_audio=False, ask_subs=True)
        self.assertFalse(cancelled)
        return sub

    def test_english_external_without_titles(self):
        from granary import player
        sub = self.choose(1 + 2 + 3)   # Off, 2 embedded, then the 4th external (English)
        self.assertEqual(sub["kind"], "external")
        plan = self.plan()
        target = player.subtitle_target(sub, plan)
        self.assertEqual(target["mode"], "added")
        self.assertEqual(plan["subtitles"][target["ord"]]["language"], "en")

    def test_every_external_maps_to_itself(self):
        from granary import player
        plan = self.plan()
        for k, lang in enumerate(self.LANGS):
            target = player.subtitle_target(self.choose(1 + 2 + k), plan)
            self.assertEqual(plan["subtitles"][target["ord"]]["language"], lang)

    def test_embedded_still_by_position(self):
        from granary import player
        self.assertEqual(player.subtitle_target(self.choose(2), self.plan()), {"mode": "embedded", "ord": 1})


class DebugStaysOff(unittest.TestCase):
    """Kodi only saves settings on a clean exit; on Android it is often killed,
    so a "turn off debug logging" could come back on the next start."""

    def test_turned_off_again_after_restart_then_forgotten(self):
        report.set_kodi_debug(True)
        self.assertEqual(xbmcaddon.SETTINGS["debug_off_wanted"], "false")
        report.set_kodi_debug(False)
        self.assertEqual(xbmcaddon.SETTINGS["debug_off_wanted"], "true")
        # Kodi was killed and came back with the old saved value.
        xbmc.JSONRPC_SETTINGS["debug.showloginfo"] = True
        del xbmcgui.NOTIFICATIONS[:]
        self.assertTrue(report.enforce_debug_off())
        self.assertFalse(xbmc.JSONRPC_SETTINGS["debug.showloginfo"])
        self.assertIn("turned it off again", xbmcgui.NOTIFICATIONS[-1][1])
        # Next start: it stayed off, so Granary stops watching.
        self.assertFalse(report.enforce_debug_off())
        self.assertEqual(xbmcaddon.SETTINGS["debug_off_wanted"], "false")
        # Later turned on on purpose (e.g. in Kodi's own settings): left alone.
        xbmc.JSONRPC_SETTINGS["debug.showloginfo"] = True
        self.assertFalse(report.enforce_debug_off())
        self.assertTrue(xbmc.JSONRPC_SETTINGS["debug.showloginfo"])

    def test_settings_button(self):
        xbmc.JSONRPC_SETTINGS["debug.showloginfo"] = True
        from granary import router
        router.run(["plugin://plugin.video.granary/", "-1", "?action=debug_off"])
        self.assertFalse(xbmc.JSONRPC_SETTINGS["debug.showloginfo"])
        self.assertEqual(xbmcaddon.SETTINGS["debug_off_wanted"], "true")


if __name__ == "__main__":
    unittest.main()
