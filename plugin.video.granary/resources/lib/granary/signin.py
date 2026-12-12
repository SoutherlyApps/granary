"""Sign-in and profile selection dialogs."""

import calendar
import re
import time

import xbmc
import xbmcgui

from granary import kodiutils as ku
from granary import parental
from granary.api import SiloClient, SiloError, normalise_server_url


def ensure_server(force=False):
    """Make sure a server address is set; returns it or '' when cancelled."""
    current = ku.setting("server_url")
    if current and not force:
        return normalise_server_url(current)
    dlg = xbmcgui.Dialog()
    while True:
        entered = dlg.input("Silo server address (e.g. http://192.168.1.20:8090)",
                            current or "http://", type=xbmcgui.INPUT_ALPHANUM)
        if not entered:
            return ""
        url = normalise_server_url(entered)
        st = ku.state()
        st.update(server_url=url)
        probe = SiloClient(st, verify_ssl=ku.setting_bool("verify_ssl"), timeout=10)
        try:
            probe.providers()
        except SiloError as exc:
            if not dlg.yesno(ku.NAME, "Could not reach a Silo server at\n%s\n\n%s\n\nTry another address?"
                             % (url, exc.friendly)):
                return ""
            current = url
            continue
        ku.set_setting("server_url", url)
        return url


def login():
    """Full sign-in: server address, method, then profile. Returns True when signed in."""
    if not ensure_server():
        return False
    client = ku.client()
    try:
        providers = client.providers() or {}
    except SiloError as exc:
        ku.error(exc.friendly)
        return False
    options = ["Sign in with a code (approve on your phone or computer)"]
    if providers.get("password_login", True):
        options.append("Sign in with username and password")
    options.append("Change server address")
    choice = xbmcgui.Dialog().select("Sign in to Silo", options)
    if choice < 0:
        return False
    if options[choice].startswith("Change server"):
        if ensure_server(force=True):
            return login()
        return False
    ok = device_login(client) if choice == 0 else password_login(client)
    if not ok:
        return False
    if not client.state.has_profile:
        if not choose_profile(client):
            return False
    ku.notify("Signed in as %s" % (client.state.get("profile_name") or client.state.get("username") or "you"))
    xbmc.executebuiltin("Container.Refresh")
    return True


def password_login(client):
    dlg = xbmcgui.Dialog()
    user = dlg.input("Silo username", client.state.get("username") or "")
    if not user:
        return False
    pw = dlg.input("Password for %s" % user, option=xbmcgui.ALPHANUM_HIDE_INPUT)
    if not pw:
        return False
    try:
        client.login(user, pw)
    except SiloError as exc:
        if exc.status in (400, 401, 403, 422):
            ku.error("Sign-in failed: wrong username or password")
        else:
            ku.error("Sign-in failed: %s" % exc.friendly)
        return False
    return True


def _epoch(stamp):
    """Seconds since 1970 from Silo's UTC timestamp ('2026-01-02T03:14:05.678Z');
    None when missing or unreadable. Python 3.8 (older Kodi) safe."""
    m = re.match(r"(\d{4})-(\d\d)-(\d\d)T(\d\d):(\d\d):(\d\d)", stamp or "")
    if not m:
        return None
    return calendar.timegm(tuple(int(x) for x in m.groups()))


class CodeDeadline(object):
    """When the sign-in code stops working, on this device's clock.

    Silo gives a code more time once someone opens the approval link, and
    each pending poll answer carries its current expires_at. Only the change
    in that value is applied, so a TV whose clock is off still counts down
    right."""

    def __init__(self, lifetime, now=None):
        self.at = (time.time() if now is None else now) + lifetime
        self._first = None      # (expires_at seen first, local deadline then)

    def update(self, expires_at):
        e = _epoch(expires_at)
        if e is None:
            return
        if self._first is None:
            self._first = (e, self.at)
        else:
            self.at = self._first[1] + (e - self._first[0])

    def left(self, now=None):
        return max(0, int(self.at - (time.time() if now is None else now)))


def device_login(client):
    """Sign in by code: a QR code to scan with a phone (the approval page
    opens with the code filled in), or the address and code to type."""
    from granary import qrwindow
    try:
        start = client.device_start()
    except SiloError as exc:
        ku.error("Could not start code sign-in: %s" % exc.friendly)
        return False
    code = start.get("user_code") or ""
    pretty = code if "-" in code or len(code) != 8 else code[:4] + "-" + code[4:]
    uri = start.get("verification_uri") or (client.server + "/activate")
    full = start.get("verification_uri_complete") or uri
    interval = max(int(start.get("interval") or 5), 2)
    lifetime = max(int(start.get("expires_in") or 900), 1)
    deadline = CodeDeadline(lifetime)
    opened = False
    match = start.get("match_code") or ""
    lines = ("1. Scan the code with your phone's camera.\n"
             "2. Sign in to Silo there if asked, and approve.%s\n\n"
             "No QR scanner? On your phone or computer open\n[B]%s[/B]\nand enter the code  [B]%s[/B]"
             % ("\n    Your phone should show:  [B]%s[/B]" % match if match else "", uri, pretty))
    win, qr_path = qrwindow.show("Sign in to Silo", full, lines)
    try:
        while deadline.left() > 0:
            left = deadline.left()
            win.status.setLabel("%s   (code valid for %d:%02d)" % (
                "Opened on your phone: approve it there..." if opened else "Waiting for you to approve...",
                left // 60, left % 60))
            if not qrwindow.wait(win, interval):
                client.device_cancel(start["device_code"])
                return False
            try:
                ans = client.device_poll(start["device_code"])
            except SiloError as exc:
                if exc.status == 429:
                    interval += 2
                    continue
                ku.error("Code sign-in failed: %s" % exc.friendly)
                return False
            status = ans.get("status")
            if status == "approved":
                return True
            if status in ("denied", "canceled", "consumed", "expired"):
                ku.error("Code sign-in %s" % status)
                return False
            if ans.get("poll_after"):
                interval = max(int(ans["poll_after"]), 1)
            deadline.update(ans.get("expires_at"))
            opened = opened or bool(ans.get("opened"))
        ku.error("The code expired. Please try again.")
        return False
    finally:
        qrwindow.close(win, qr_path)


def choose_profile(client, force=False):
    """Pick a household profile (asks for a PIN when needed)."""
    try:
        profiles = client.profiles()
    except SiloError as exc:
        ku.error(exc.friendly)
        return False
    if not profiles:
        # Accounts without profiles work without the header.
        return True
    if len(profiles) == 1 and not profiles[0].get("has_pin") and not force:
        client.select_profile(profiles[0])
        return True
    items = []
    for p in profiles:
        li = xbmcgui.ListItem(p.get("name") or "?")
        bits = []
        if p.get("has_pin"):
            bits.append("PIN")
        if parental.is_limited(p):
            bits.append("limited: " + parental.limits_text(p))
        elif p.get("is_child"):
            bits.append("Kids")
        if p.get("id") == client.state.get("profile_id"):
            bits.append("current")
        li.setLabel2(", ".join(bits))
        if p.get("avatar_url"):
            li.setArt({"thumb": client.absolute(p["avatar_url"]), "icon": client.absolute(p["avatar_url"])})
        items.append(li)
    idx = xbmcgui.Dialog().select("Who's watching?", items, useDetails=True)
    if idx < 0:
        return False
    prof = profiles[idx]
    if not parental.may_open(prof):
        return False
    token = None
    if prof.get("has_pin"):
        pin = xbmcgui.Dialog().input("PIN for %s" % prof.get("name"), type=xbmcgui.INPUT_NUMERIC,
                                     option=xbmcgui.ALPHANUM_HIDE_INPUT)
        if not pin:
            return False
        try:
            ans = client.verify_pin(prof["id"], pin)
        except SiloError as exc:
            ku.error("PIN check failed: %s" % exc.friendly)
            return False
        if not ans.get("valid"):
            ku.error("Incorrect PIN")
            return False
        token = ans.get("profile_token")
    client.select_profile(prof, token)
    return True


def switch_profile():
    client = ku.client()
    if not client.state.signed_in:
        return login()
    if choose_profile(client, force=True):
        ku.notify("Profile: %s" % client.state.get("profile_name"))
        xbmc.executebuiltin("Container.Update(%s,replace)" % "plugin://plugin.video.granary/")
        return True
    return False


def logout():
    if not xbmcgui.Dialog().yesno(ku.NAME, "Sign out of Silo on this device?"):
        return
    ku.client().logout()
    ku.notify("Signed out")
    xbmc.executebuiltin("Container.Update(%s,replace)" % "plugin://plugin.video.granary/")
