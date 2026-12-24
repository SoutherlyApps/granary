"""Thin wrappers around the Kodi modules shared by the plugin and the service."""

import json
import os

import xbmc
import xbmcaddon
import xbmcgui
import xbmcvfs

from granary.api import SiloClient, State

ADDON_ID = "plugin.video.granary"
ADDON = xbmcaddon.Addon(ADDON_ID)
ADDON_PATH = ADDON.getAddonInfo("path")
NAME = "Granary"
HOME = xbmcgui.Window(10000)
PENDING_PROP = "granary.pending_playback"


_held = None


def addon():
    # Re-read so settings changed in the dialog are seen by the service.
    return _held or xbmcaddon.Addon(ADDON_ID)


def hold_settings():
    """Read the settings once and keep them until release_settings(). Kodi
    parses the whole settings file for every new Addon object, and a list
    asks for a few settings per title. For building one list only: settings
    changed in Kodi's dialog meanwhile aren't seen."""
    global _held
    _held = xbmcaddon.Addon(ADDON_ID)


def release_settings():
    global _held
    _held = None


def version():
    return ADDON.getAddonInfo("version")


def profile_dir():
    return xbmcvfs.translatePath(ADDON.getAddonInfo("profile"))


def media_path(name):
    return os.path.join(xbmcvfs.translatePath(ADDON.getAddonInfo("path")), "resources", "media", name)


VIDEO_NAV_WINDOW = 10025


def current_view_id():
    """The view (control id, e.g. 50 List, 55 Wide list in Estuary) of the
    Videos window as it is now, or None. Read while a plugin builds its next
    listing, this is the view of the page the user is leaving."""
    try:
        import xbmcgui
        if xbmcgui.getCurrentWindowId() != VIDEO_NAV_WINDOW:
            return None
        view = xbmcgui.Window(VIDEO_NAV_WINDOW).getFocusId()
    except Exception:  # noqa: BLE001
        return None
    return view if 50 <= view < 600 else None


def log(msg, level=xbmc.LOGINFO):
    xbmc.log("[%s] %s" % (ADDON_ID, msg), level)


def debug(msg):
    if setting_bool("debug_log"):
        log(msg, xbmc.LOGINFO)


def setting(key):
    return addon().getSetting(key)


def setting_bool(key, default=None):
    """A boolean setting. With `default`, an unset value means the default
    (settings added in a newer version are unset until saved)."""
    if default is not None and setting(key) == "":
        return default
    try:
        return addon().getSettingBool(key)
    except Exception:  # noqa: BLE001 - older/odd setting values
        return setting(key) == "true"


def setting_int(key, default=0):
    try:
        return addon().getSettingInt(key)
    except Exception:  # noqa: BLE001
        try:
            return int(setting(key))
        except ValueError:
            return default


def set_setting(key, value):
    addon().setSetting(key, value)


def image_size():
    return "large" if setting_int("image_size", 1) == 1 else "medium"


def page_size():
    return setting_int("page_size", 50) or 50


def max_resolution():
    return {0: "2160p", 1: "1080p", 2: "720p"}.get(setting_int("max_resolution", 0), "2160p")


def device_name():
    name = xbmc.getInfoLabel("System.FriendlyName") or "Kodi"
    return name if "kodi" in name.lower() else "Kodi (%s)" % name


def device_info():
    model = xbmc.getInfoLabel("System.BuildVersionShort") or ""
    return {
        "platform": "kodi",
        "os_version": (xbmc.getInfoLabel("System.OSVersionInfo") or "")[:120],
        "manufacturer": "Kodi",
        "model": ("Kodi " + model).strip()[:120],
    }


def state():
    return State(os.path.join(profile_dir(), "state.json"))


def client(st=None):
    st = st or state()
    url = setting("server_url")
    if url:
        from granary.api import normalise_server_url
        url = normalise_server_url(url)
        if url != st.get("server_url"):
            if st.get("server_url"):
                # The address was changed in Settings: keep the old server's
                # sign-in in the saved servers, and use the new one's if saved.
                from granary import servers
                try:
                    servers.sync_current()
                    data = servers.load()
                    entry = servers.find(data, url)
                    saved = data["sessions"].get(entry["key"]) if entry else None
                except Exception:  # noqa: BLE001
                    saved = None
                st.clear_session()
                if saved:
                    st.data.update(saved)
            st.update(server_url=url)
    return SiloClient(st, verify_ssl=setting_bool("verify_ssl"), log=debug, device_name=device_name())


def jsonrpc(method, **params):
    """Call Kodi's JSON-RPC interface from Python; returns the result or None."""
    raw = xbmc.executeJSONRPC(json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}))
    try:
        return json.loads(raw).get("result")
    except (TypeError, ValueError, AttributeError):
        return None


def notify(msg, icon=None, ms=4000):
    """A toast with Granary's own icon (errors keep Kodi's error icon: error())."""
    xbmcgui.Dialog().notification(NAME, msg, icon or media_path("icon.png"), ms)


def trakt_notify(msg, ms=4000):
    """A toast about Trakt, with Trakt's own logo as its icon (resources/media/trakt.png,
    their Circle Mark, used unchanged as their brand rules ask; see CONTEXT.md). Only for
    toasts that are about the Trakt service: the toast's heading stays "Granary"."""
    notify(msg, media_path("trakt.png"), ms)


def error(msg):
    log("error: %s" % msg, xbmc.LOGWARNING)
    xbmcgui.Dialog().notification(NAME, msg, xbmcgui.NOTIFICATION_ERROR, 6000)


def set_pending(data):
    HOME.setProperty(PENDING_PROP, json.dumps(data))


def take_pending():
    raw = HOME.getProperty(PENDING_PROP)
    HOME.clearProperty(PENDING_PROP)
    if not raw:
        return None
    try:
        return json.loads(raw)
    except ValueError:
        return None


def peek_pending():
    raw = HOME.getProperty(PENDING_PROP)
    try:
        return json.loads(raw) if raw else None
    except ValueError:
        return None


SETTINGS_WINDOW = "addonsettings"
CATEGORY_BUTTONS = -100      # Kodi's settings dialog: category n is control -100 + n


def reopen_settings(category=0):
    """Open Granary's settings again on the same section, after an action
    button there (which closes the settings while it runs, so the settings
    dialog can't save stale values over what the action stored)."""
    xbmc.executebuiltin("Addon.OpenSettings(%s)" % ADDON_ID)
    monitor = xbmc.Monitor()
    for _ in range(50):
        if xbmc.getCondVisibility("Window.IsActive(%s)" % SETTINGS_WINDOW):
            break
        if monitor.waitForAbort(0.1):
            return
    else:
        return
    if category:
        xbmc.executebuiltin("SetFocus(%d)" % (CATEGORY_BUTTONS + int(category)))
