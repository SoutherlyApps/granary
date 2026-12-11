"""Offline unit tests for edition/version handling and the playback request.

    python3 -m unittest tests/test_playback.py -v

Set SILO_SERVER_SRC to a silo-server checkout to also validate the start
request against Silo's published JSON schema.
"""

import json
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "plugin.video.granary", "resources", "lib"))

from granary import playback as pb  # noqa: E402


def f(file_id, res, size, hdr=False, edition=None, duration=7200, audio=None):
    return {"file_id": str(file_id), "resolution": res, "file_size": size, "hdr": hdr,
            "codec_video": "hevc", "duration": duration, "edition_key": edition,
            "audio_tracks": audio or [{"codec": "eac3", "channels": 6, "language": "en"}],
            "effective_audio_track_index": 0}


# As Silo sends it for a viewer with no history: the standard edition first,
# then the other cuts; each edition's versions best first.
DETAIL = {
    "title": "Blade Runner", "type": "movie",
    "playback_variants": [
        {"variant_id": "default", "edition_key": None, "edition_raw": None, "part_count": 1, "total_duration": 7020,
         "parts": [{"part_index": 0, "default_file_id": "21", "versions": [f(21, "1080p", 12e9)]}]},
        {"variant_id": "final", "edition_key": "final_cut", "edition_raw": "Final Cut", "part_count": 1,
         "total_duration": 7020,
         "parts": [{"part_index": 0, "default_file_id": "11",
                    "versions": [f(11, "2160p", 60e9, True, "final_cut", 7020), f(12, "1080p", 15e9, False, "final_cut", 7020)]}]},
        {"variant_id": "dc", "edition_key": "director_cut", "edition_raw": "Director's Cut", "part_count": 1,
         "parts": [{"part_index": 0, "default_file_id": "31", "versions": [f(31, "720p", 4e9, duration=6960)]}]},
    ],
}


class Editions(unittest.TestCase):
    def test_editions_and_labels(self):
        eds = pb.editions(DETAIL)
        self.assertEqual([e["label"] for e in eds], ["Standard", "Final Cut", "Director's Cut"])
        self.assertEqual([x["file_id"] for x in eds[1]["files"]], ["11", "12"])
        self.assertEqual(pb.version_label(eds[1]["files"][0]), "4K · HDR · HEVC · DD+ 5.1 · 55.9 GB")

    def test_keeps_silos_order(self):
        # Silo puts the remembered edition first for this viewer: Granary
        # opens on it and doesn't move the standard edition back to the top.
        variants = DETAIL["playback_variants"]
        d = dict(DETAIL, playback_variants=[variants[2], variants[0], variants[1]],
                 user_data={"last_edition_key": "director_cut"})
        eds = pb.editions(d)
        self.assertEqual([e["label"] for e in eds], ["Director's Cut", "Standard", "Final Cut"])
        self.assertEqual(eds[pb.preferred_edition_index(d, eds)]["label"], "Director's Cut")
        self.assertEqual(pb.preferred_edition_index(DETAIL, pb.editions(DETAIL)), 0)

    def test_pick_file_respects_cap(self):
        files = pb.editions(DETAIL)[1]["files"]
        self.assertEqual(pb.pick_file(files, "2160p")["file_id"], "11")
        self.assertEqual(pb.pick_file(files, "1080p")["file_id"], "12")
        # Nothing under the cap: Silo's first, which the server converts down.
        self.assertEqual(pb.pick_file(files, "720p")["file_id"], "11")

    def test_pick_file_follows_silos_order(self):
        # Silo's order decides between versions of the same resolution.
        files = [f(41, "1080p", 8e9), f(42, "1080p", 20e9)]
        self.assertEqual(pb.pick_file(files, None)["file_id"], "41")

    def test_summary(self):
        self.assertEqual(pb.edition_summary(DETAIL),
                         "Editions: Standard, Final Cut, Director's Cut · Versions: FHD 1080p, 4K, HD 720p")

    def test_legacy_versions_only(self):
        d = {"versions": [f(1, "1080p", 1e9)]}
        self.assertEqual(pb.editions(d)[0]["label"], "Standard")


class StartRequest(unittest.TestCase):
    def body(self, **kw):
        return pb.build_start_request("42", "profile-1", {"max_resolution": "2160p", "dolby_vision": True}, **kw)

    def test_shape(self):
        b = self.body(start_position=12.5)
        self.assertEqual(b["protocol_version"], 3)
        self.assertEqual(b["file_id"], "42")
        self.assertFalse(b["allow_alternate_versions"])
        self.assertIn("original_http", b["client_playback_context"]["deliveries"])
        self.assertIn("hls", b["client_playback_context"]["deliveries"])
        self.assertEqual(b["start_position"], 12.5)
        self.assertNotIn("audio_track_index", b)
        # External .srt files arrive as is, so Kodi can move them (position adjustment).
        self.assertIn("subrip_sidecar_v1", b["client_features"])
        no_hls = pb.build_start_request("42", "p", {"allow_transcode": False})
        self.assertNotIn("hls", no_hls["client_playback_context"]["deliveries"])

    @unittest.skipUnless(os.environ.get("SILO_SERVER_SRC"), "set SILO_SERVER_SRC to validate against the schema")
    def test_matches_silo_schema(self):
        import jsonschema
        path = os.path.join(os.environ["SILO_SERVER_SRC"],
                            "docs/design/schemas/playback-v3/v3/start-request.schema.json")
        with open(path) as fh:
            schema = json.load(fh)
        body = self.body(start_position=0, audio_index=1)
        # The engine-neutral v3 schema types file_id as an integer; the
        # /api/v2 wrapper (PlaybackStartBody) takes it as a string, which is
        # what the live server insists on. Validate the rest as-is.
        body["file_id"] = int(body["file_id"])
        jsonschema.validate(body, schema)


class Plan(unittest.TestCase):
    def test_direct_plan(self):
        dec = {"outcome": "playable", "session_id": "s1", "playback_plan": {
            "delivery": "original_http",
            "stream": {"url": "/api/v2/stream/s1?st=abc", "protocol": "http_progressive", "mime_type": "video/x-matroska"},
            "timeline": {"stream_origin_seconds": 0, "player_start_seconds": 125.0, "timeline_offset_seconds": 0},
            "subtitle": {"inventory": [
                {"source": "external", "delivery": "sidecar", "url": "/api/v2/stream/s1/subtitles/0.vtt?file_id=1", "language": "en", "label": "English"},
                {"source": "embedded", "delivery": "sidecar", "url": "/api/v2/stream/s1/subtitles/1.vtt?file_id=1", "language": "en"}]}}}
        plan = pb.resolve_plan(dec, lambda u: "http://srv" + u)
        self.assertEqual(plan["url"], "http://srv/api/v2/stream/s1?st=abc")
        self.assertEqual(plan["start_offset"], 125.0)
        self.assertEqual([s["source"] for s in plan["subtitles"]], ["external"])  # embedded is in the file

    def test_hls_plan_offsets(self):
        dec = {"outcome": "playable", "session_id": "s2", "playback_plan": {
            "delivery": "server_transcode_hls",
            "stream": {"url": "/playback/transcode/s2/master.m3u8", "protocol": "hls"},
            "timeline": {"stream_origin_seconds": 600, "player_start_seconds": 600, "timeline_offset_seconds": 600},
            "subtitle": {"inventory": [{"source": "embedded", "delivery": "sidecar", "url": "/x.vtt"}]}}}
        plan = pb.resolve_plan(dec, lambda u: u)
        self.assertEqual(plan["start_offset"], 0.0)
        self.assertEqual(plan["timeline_offset"], 600.0)
        self.assertEqual(len(plan["subtitles"]), 1)  # converted streams need embedded subs as files

    def test_terminal(self):
        with self.assertRaises(pb.PlanError) as cm:
            pb.resolve_plan({"outcome": "adaptation_unavailable", "terminal": {"reason": "source_unreadable"}}, str)
        self.assertIn("cannot read this file", str(cm.exception))


if __name__ == "__main__":
    unittest.main()
