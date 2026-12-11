import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "resources", "lib"))

try:
    from granary import service  # noqa: E402
except RuntimeError as exc:
    # Kodi can start the old service while it is installing an update of
    # Granary: for that moment Kodi doesn't know the add-on, and the old
    # code fails when it asks for itself. Leave quietly; Kodi starts the
    # new version's service once the update is in (#9).
    if "Unknown addon id" not in str(exc):
        raise
    import xbmc
    xbmc.log("[plugin.video.granary] service not started: Granary is being updated (%s)" % exc, xbmc.LOGINFO)
    service = None

if __name__ == "__main__" and service is not None:
    service.run()
