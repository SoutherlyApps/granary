"""The sign-in screen with a QR code: scan it with a phone to open the
approval page (with the code already filled in where the service allows),
or type the address and code shown beside it. Used for Silo and Trakt."""

import os
import time

import xbmc
import xbmcgui

from granary import kodiutils as ku

ACTION_CLOSE = (9, 10, 92, 216, 247, 257, 275, 61467, 61448)   # back, previous menu, nav back, ...


class SignInWindow(xbmcgui.WindowDialog):
    """Full screen: QR code on the left, instructions and status on the right."""

    def __init__(self, heading, qr_path, lines):
        super(SignInWindow, self).__init__()
        self.closed = False
        white = ku.media_path("white.png")
        self.addControl(xbmcgui.ControlImage(0, 0, 1280, 720, white, colorDiffuse="F0101418"))
        self.addControl(xbmcgui.ControlImage(80, 150, 420, 420, white, colorDiffuse="FFFFFFFF"))
        if qr_path:
            self.addControl(xbmcgui.ControlImage(90, 160, 400, 400, qr_path))
        self.addControl(xbmcgui.ControlLabel(560, 120, 660, 50, heading, font="font30_title", textColor="FFFFFFFF"))
        self.text = xbmcgui.ControlTextBox(560, 185, 660, 300, font="font13", textColor="FFDDDDDD")
        self.addControl(self.text)
        self.text.setText(lines)
        self.status = xbmcgui.ControlLabel(560, 500, 660, 60, "Waiting for you to approve...", font="font13",
                                           textColor="FFE0A060")
        self.addControl(self.status)
        self.addControl(xbmcgui.ControlLabel(560, 600, 660, 40, "Press Back to cancel.", font="font12",
                                             textColor="FF999999"))

    def onAction(self, action):
        if action.getId() in ACTION_CLOSE:
            self.closed = True
            self.close()


def show(heading, link, lines):
    """Open the screen with a QR code of `link`. Returns (window, qr_path)."""
    qr_path = None
    if link:
        try:
            from granary import qr
            folder = ku.profile_dir()
            if not os.path.isdir(folder):
                os.makedirs(folder)
            qr_path = qr.png(link, os.path.join(folder, "signin-qr-%d.png" % int(time.time())))
        except Exception as exc:  # noqa: BLE001 - the address and code still work without it
            ku.log("QR code not drawn: %s" % exc)
    win = SignInWindow(heading, qr_path, lines)
    win.show()
    return win, qr_path


def close(win, qr_path):
    try:
        if not win.closed:
            win.close()
    finally:
        if qr_path:
            try:
                os.remove(qr_path)
            except OSError:
                pass


def wait(win, seconds, monitor=None):
    """Wait, but return False at once when the screen was closed (Back)."""
    monitor = monitor or xbmc.Monitor()
    waited = 0.0
    while waited < seconds:
        if win.closed or monitor.abortRequested():
            return False
        monitor.waitForAbort(0.25)
        waited += 0.25
    return not win.closed
