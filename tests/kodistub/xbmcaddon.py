"""Minimal stand-in for xbmcaddon with in-memory settings."""
import os

SETTINGS = {
    "server_url": "", "verify_ssl": "true", "edition_mode": "0", "version_mode": "0",
    "max_resolution": "0", "resume_mode": "0", "external_subs": "true", "allow_transcode": "true",
    "hdr": "true", "dolby_vision": "true", "av1": "false", "page_size": "50", "image_size": "1",
    "debug_log": "true", "audio_mode": "0", "subtitle_mode": "0", "watchlist_sort": "0", "favorites_sort": "0", "debug_off_wanted": "false", "report_debug_by_us": "false", "show_cc": "false", "show_flags": "true", "show_studio": "true",
}
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
PROFILE = os.environ.get("GRANARY_TEST_PROFILE", "/tmp/granary-test-profile")


class Addon(object):
    def __init__(self, id=None):
        pass

    def getAddonInfo(self, key):
        return {"version": "1.0.0", "profile": PROFILE, "id": "plugin.video.granary",
                "path": os.path.join(ROOT, "plugin.video.granary"), "name": "Granary"}.get(key, "")

    def getSetting(self, key):
        return SETTINGS.get(key, "")

    def getSettingBool(self, key):
        return SETTINGS.get(key) == "true"

    def getSettingInt(self, key):
        return int(SETTINGS.get(key) or 0)

    def setSetting(self, key, value):
        SETTINGS[key] = value

    def openSettings(self):
        pass
