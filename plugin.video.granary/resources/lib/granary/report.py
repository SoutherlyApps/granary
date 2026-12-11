"""Report a problem: debug-logging check, cleaned log upload, QR code for the
phone (where the description is written), then the GitHub issue number."""

import base64
import gzip
import json
import os
import time
from urllib import error as urlerror
from urllib import request

import xbmc
import xbmcgui
import xbmcvfs

from granary import kodiutils as ku
from granary import logclean

DEFAULT_SERVICE = "https://granary-report.vercel.app"
LOG_BYTES = 3 * 1024 * 1024          # newest 3 MB of kodi.log
OLD_LOG_BYTES = 1024 * 1024          # newest 1 MB of the previous session's log
POLL_SECONDS = 5           # each check is a storage read on the report service
WAIT_MINUTES = 15

ACTION_CLOSE = (9, 10, 13, 92, 110, 122)   # parent dir, previous menu, stop, back, ...
ACTION_SELECT = (7, 100)


# ------------------------------------------------------------------ Kodi debug logging
def _jsonrpc(method, **params):
    return ku.jsonrpc(method, **params)


def kodi_debug_on():
    res = _jsonrpc("Settings.GetSettingValue", setting="debug.showloginfo")
    return bool(res and res.get("value"))


def set_kodi_debug(on):
    _jsonrpc("Settings.SetSettingValue", setting="debug.showloginfo", value=bool(on))
    ku.set_setting("debug_log", "true" if on else "false")
    # Kodi saves this setting to disk only on a clean exit; Android often
    # kills Kodi instead, so a "turn off" can come back on the next start.
    # Remember the wish; the service re-applies it at start-up.
    ku.set_setting("debug_off_wanted", "false" if on else "true")


def enforce_debug_off():
    """Called by the service at start-up. Returns True if it had to act."""
    if not ku.setting_bool("debug_off_wanted"):
        return False
    if kodi_debug_on():
        set_kodi_debug(False)
        ku.notify("Kodi's debug logging was back on, so Granary turned it off again")
        return True
    # It stayed off across a restart: Kodi saved it, nothing more to do.
    ku.set_setting("debug_off_wanted", "false")
    return False


def turn_off_debug():
    """Settings > Help > Turn off Kodi debug logging."""
    set_kodi_debug(False)
    ku.set_setting("report_debug_by_us", "false")
    ku.notify("Kodi debug logging is off")


# ------------------------------------------------------------------ gathering the log
def _read_tail(path, max_bytes):
    if not xbmcvfs.exists(path):
        return ""
    with open(path, "rb") as fh:
        fh.seek(0, os.SEEK_END)
        size = fh.tell()
        fh.seek(max(0, size - max_bytes))
        data = fh.read()
    return logclean.tail(data.decode("utf-8", "replace"), max_bytes)


NOTE_MARKERS = ("stream source:", "API reply:", "buffering", "playback summary:", "playing ",
                "speed test:", "switched to server", "trakt list ", "trakt match by", "trakt not on Silo",
                "library index:", "not at the end", "reconnect", "connection back", "Silo still not reachable", "library index upkeep", "trakt scrobble", "trakt: kept",
                "sent late", "added to history",
                "stop failed")
MAX_NOTES = 80


def playback_notes(path):
    """Granary's playback lines from the whole log: the start of a two-hour
    film can fall outside the newest 3 MB, and these are what a streaming
    problem is diagnosed from."""
    if not xbmcvfs.exists(path):
        return ""
    notes = []
    with open(path, "rb") as fh:
        for raw in fh:
            if b"[plugin.video.granary]" not in raw:
                continue
            line = raw.decode("utf-8", "replace").rstrip()
            if any(m in line for m in NOTE_MARKERS):
                notes.append(line)
                del notes[:-MAX_NOTES]
    return "\n".join(notes)


def collect_log(include_previous):
    folder = xbmcvfs.translatePath("special://logpath")
    parts = []
    if include_previous:
        old = _read_tail(os.path.join(folder, "kodi.old.log"), OLD_LOG_BYTES)
        if old:
            parts.append("===== previous Kodi session (kodi.old.log) =====\n" + old)
    notes = playback_notes(os.path.join(folder, "kodi.log"))
    if notes:
        parts.append("===== Granary playback notes (whole session) =====\n" + notes)
    current = _read_tail(os.path.join(folder, "kodi.log"), LOG_BYTES)
    if current:
        parts.append("===== current Kodi session (kodi.log) =====\n" + current)
    st = ku.state()
    names = [st.get("username"), st.get("profile_name")]
    other = []
    try:
        from granary import servers
        other = servers.other_hosts()
        names += servers.names()
    except Exception:  # noqa: BLE001
        pass
    return logclean.clean("\n\n".join(parts), st.get("server_url") or "", names,
                          stream_hosts=list(st.get("stream_hosts") or ()) + other)


def platform_name():
    for cond, name in (("System.Platform.Android", "Android"), ("System.Platform.Linux.RaspberryPi", "Raspberry Pi"),
                       ("System.Platform.Linux", "Linux"), ("System.Platform.Windows", "Windows"),
                       ("System.Platform.OSX", "macOS"), ("System.Platform.IOS", "iOS"), ("System.Platform.TVOS", "tvOS")):
        if xbmc.getCondVisibility(cond):
            return name
    return ""


# ------------------------------------------------------------------ the report service
def service_url():
    return (ku.setting("report_url") or DEFAULT_SERVICE).strip().rstrip("/")


def _post_json(url, payload, timeout=60):
    data = json.dumps(payload).encode("utf-8")
    req = request.Request(url, data=data, method="POST",
                          headers={"Content-Type": "application/json", "User-Agent": "Granary/%s (Kodi)" % ku.version()})
    try:
        with request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urlerror.HTTPError as exc:
        try:
            msg = json.loads(exc.read().decode("utf-8")).get("error")
        except (ValueError, AttributeError):
            msg = None
        raise RuntimeError(msg or "The report service answered %s" % exc.code)
    except (urlerror.URLError, OSError) as exc:
        raise RuntimeError("Cannot reach the report service (%s)" % getattr(exc, "reason", exc))


def _get_json(url, timeout=15):
    req = request.Request(url, headers={"User-Agent": "Granary/%s (Kodi)" % ku.version()})
    with request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _download(url, path, timeout=20):
    req = request.Request(url, headers={"User-Agent": "Granary/%s (Kodi)" % ku.version()})
    with request.urlopen(req, timeout=timeout) as resp, open(path, "wb") as fh:
        fh.write(resp.read())


def ready_label(label, tries=10, wait_ms=300):
    """An info label Kodi works out in the background (System.OSVersionInfo
    on Android): until it's ready Kodi answers "Busy". Ask again for up to
    three seconds; '' if it never comes."""
    busy = ("Busy", xbmc.getLocalizedString(503))
    for attempt in range(tries):
        value = xbmc.getInfoLabel(label) or ""
        if value not in busy:
            return value
        if attempt < tries - 1:
            xbmc.sleep(wait_ms)
    return ""


def upload(log, debug_logging):
    payload = {
        "log": base64.b64encode(gzip.compress(log.encode("utf-8"))).decode("ascii") if log else None,
        "meta": {
            "addon_version": ku.version(),
            "kodi_version": xbmc.getInfoLabel("System.BuildVersion").split(" ")[0],
            "platform": platform_name(),
            "device": ready_label("System.OSVersionInfo")[:100],
            "debug_logging": bool(debug_logging),
        },
    }
    return _post_json(service_url() + "/api/upload", payload)


# ------------------------------------------------------------------ the QR screen
class QRWindow(xbmcgui.WindowDialog):
    """Full-screen panel: QR code on the left, instructions and status on the right."""

    def __init__(self, qr_path, url):
        super(QRWindow, self).__init__()
        self.closed = False
        white = ku.media_path("white.png")
        self.addControl(xbmcgui.ControlImage(0, 0, 1280, 720, white, colorDiffuse="F0101418"))
        self.addControl(xbmcgui.ControlImage(80, 150, 420, 420, white, colorDiffuse="FFFFFFFF"))
        self.addControl(xbmcgui.ControlImage(90, 160, 400, 400, qr_path))
        self.addControl(xbmcgui.ControlLabel(560, 120, 660, 50, "Report a problem", font="font30_title",
                                             textColor="FFFFFFFF"))
        self.text = xbmcgui.ControlTextBox(560, 185, 660, 230, font="font13", textColor="FFDDDDDD")
        self.addControl(self.text)
        self.text.setText(
            "1. Scan the code with your phone's camera.\n"
            "2. Describe what went wrong. A description is required.\n"
            "3. Press Send report. The issue number appears here.\n\n"
            "No QR scanner? On your phone open:\n[B]%s[/B]" % url)
        self.status = xbmcgui.ControlLabel(560, 470, 660, 90, "Waiting for your report...", font="font30_title",
                                           textColor="FFE0A060")
        self.addControl(self.status)
        self.hint = xbmcgui.ControlLabel(560, 590, 660, 40, "Press Back to close. The link works for 48 hours; this screen updates for 15 minutes.",
                                         font="font12", textColor="FF999999")
        self.addControl(self.hint)

    def onAction(self, action):
        if action.getId() in ACTION_CLOSE + ACTION_SELECT:
            self.closed = True
            self.close()


def show_qr(info):
    folder = os.path.join(ku.profile_dir(), "report")
    if not os.path.isdir(folder):
        os.makedirs(folder)
    qr_path = os.path.join(folder, "qr-%s.png" % info["id"])
    _download(info["qr"], qr_path)
    win = QRWindow(qr_path, info["url"])
    win.show()
    monitor = xbmc.Monitor()
    deadline = time.time() + WAIT_MINUTES * 60
    last_poll = 0.0
    issue = None
    try:
        while not win.closed and not monitor.abortRequested() and time.time() < deadline:
            if not issue and time.time() - last_poll >= POLL_SECONDS:
                last_poll = time.time()
                try:
                    st = _get_json(info["status_url"])
                except (urlerror.URLError, OSError, ValueError):
                    st = {}
                if st.get("status") == "submitted":
                    issue = st
                    win.status.setLabel("[COLOR FF7CD992]Thanks! Issue #%s created[/COLOR]" % st["issue_number"])
                    win.hint.setLabel("Quote #%s when we talk about it. Press Back to close." % st["issue_number"])
                elif st.get("status") == "expired":
                    win.status.setLabel("This report link has expired")
            monitor.waitForAbort(0.25)
    finally:
        if not win.closed:
            win.close()
        del win
        try:
            os.remove(qr_path)
        except OSError:
            pass
    return issue


# ------------------------------------------------------------------ the flow
def run():
    dlg = xbmcgui.Dialog()
    debug_on = kodi_debug_on()
    if not debug_on:
        choice = dlg.yesnocustom(
            "Report a problem",
            "Debug logging is off, so the log will have little detail.\n\n"
            "Best: turn it on, do the thing that went wrong again, then come back to "
            "[B]Report a problem[/B]. (Kodi shows some technical text at the top of the "
            "screen while it's on; you can turn it off after reporting.)",
            customlabel="Send now anyway", nolabel="Cancel", yeslabel="Turn on debug logging")
        if choice == 1:
            set_kodi_debug(True)
            ku.set_setting("report_debug_by_us", "true")
            dlg.ok("Debug logging is on",
                   "Now make the problem happen again (for example, play that film).\n\n"
                   "Then go to Granary > [B]Report a problem[/B] to send it.")
            return
        if choice != 2:
            return
    include_old = dlg.yesno("Report a problem",
                            "Did Kodi crash, freeze or restart because of the problem?\n\n"
                            "If so, the log from the previous Kodi session is included too.",
                            nolabel="No", yeslabel="Yes, include it")
    prog = xbmcgui.DialogProgress()
    prog.create("Report a problem", "Collecting and cleaning the log...")
    try:
        log = collect_log(include_old)
        prog.update(40, "Uploading the log (%d KB, private details removed)..." % max(1, len(log) // 1024))
        info = upload(log, debug_on)
    except RuntimeError as exc:
        prog.close()
        dlg.ok("Report a problem", "The log could not be sent.\n\n%s" % exc)
        return
    except (OSError, ValueError) as exc:
        prog.close()
        ku.log("report failed: %s" % exc)
        dlg.ok("Report a problem", "The log could not be read or sent.\n\n%s" % exc)
        return
    prog.close()
    try:
        issue = show_qr(info)
    except (urlerror.URLError, OSError) as exc:
        ku.log("qr failed: %s" % exc)
        dlg.ok("Report a problem", "Open this on your phone to describe the problem:\n\n[B]%s[/B]" % info["url"])
        issue = None
    if issue:
        ku.notify("Issue #%s created. Thanks!" % issue["issue_number"], ms=6000)
    if ku.setting_bool("report_debug_by_us") and kodi_debug_on():
        if dlg.yesno("Report a problem", "Turn debug logging off again?\n\n"
                     "Leave it on if we're still looking into the problem together.",
                     nolabel="Leave on", yeslabel="Turn off"):
            set_kodi_debug(False)
            ku.set_setting("report_debug_by_us", "false")
