"""Saved servers: several Silo addresses, switched like profiles.

Each saved server keeps its own sign-in, so switching needs no new sign-in.
Two addresses of the same Silo server (same server_id, e.g. a home address
and a public or CDN one) can share one sign-in, if the user agrees when
adding the second.

servers.json in the add-on's profile folder:
  {"servers": [{"name", "url", "server_id", "key"}],
   "sessions": {key: {access_token, refresh_token, ...}}}
`key` is "id:<server_id>" for a shared sign-in, else "url:<url>".
"""

import json
import os
import time
from urllib import request
from urllib.parse import urlsplit

import xbmc
import xbmcgui

from granary import kodiutils as ku
from granary.api import SiloClient, SiloError, State, normalise_server_url

SESSION_FIELDS = ("access_token", "refresh_token", "expires_at", "username", "user_id",
                  "profile_id", "profile_name", "profile_token", "installation_id")
SPEED_BYTES = 10 * 1000 * 1000     # per server; Silo allows 2 GB per 10 minutes


def _path():
    return os.path.join(ku.profile_dir(), "servers.json")


def load():
    try:
        with open(_path(), "r") as fh:
            data = json.load(fh)
    except (IOError, OSError, ValueError):
        data = {}
    data.setdefault("servers", [])
    data.setdefault("sessions", {})
    return data


def save(data):
    folder = os.path.dirname(_path())
    if folder and not os.path.isdir(folder):
        os.makedirs(folder)
    tmp = _path() + ".tmp"
    with open(tmp, "w") as fh:
        json.dump(data, fh, indent=1, sort_keys=True)
    os.replace(tmp, _path())
    try:
        os.chmod(_path(), 0o600)   # holds sign-in tokens
    except OSError:
        pass


def host_name(url):
    parts = urlsplit(url)
    return parts.hostname or url


def server_id(url, timeout=8):
    """The server's public identity (same at every address), or ''."""
    st = MemState({"server_url": url})
    try:
        return (SiloClient(st, verify_ssl=ku.setting_bool("verify_ssl"), timeout=timeout)
                ._raw("GET", "/system/identity") or {}).get("server_id") or ""
    except SiloError:
        return ""


class MemState(State):
    """A State that lives in memory (for servers other than the current one)."""

    def __init__(self, data):
        self.path = ""
        self.data = dict(data)
        if not self.data.get("device_id"):
            self.data["device_id"] = ku.state().get("device_id")

    def load(self):
        return self

    def save(self):
        pass


def find(data, url):
    for s in data["servers"]:
        if s["url"] == url:
            return s
    return None


def sync_current(data=None):
    """Make sure the current server is in the list and its sign-in is saved
    under its key. Returns the data."""
    changed = data is not None      # given by a caller that may have changed it
    data = data or load()
    st = ku.state()
    url = st.get("server_url")
    if not url:
        return data
    entry = find(data, url)
    if not entry:
        entry = {"name": host_name(url), "url": url, "server_id": "", "key": "url:" + url}
        data["servers"].append(entry)
        changed = True
    session = {k: st.get(k) for k in SESSION_FIELDS if st.get(k) is not None}
    if changed or data["sessions"].get(entry["key"]) != session:     # the main menu asks each time it opens
        data["sessions"][entry["key"]] = session
        save(data)
    return data


def current_entry():
    data = load()
    return find(data, ku.state().get("server_url") or ""), data


def current_name():
    entry, _ = current_entry()
    return entry["name"] if entry else ""


def switch_to(url):
    """Make `url` the current server, carrying over its saved sign-in."""
    data = sync_current()
    target = find(data, url)
    if not target:
        return False
    st = ku.state()
    for k in SESSION_FIELDS:
        st.data.pop(k, None)
    st.data.update(data["sessions"].get(target["key"]) or {})
    st.update(server_url=url)
    ku.set_setting("server_url", url)
    ku.log("switched to server %s" % target["name"])
    return True


def add(dlg=None):
    """Ask for an address, check it's a Silo server, save it. Returns the
    new entry's url, or ''."""
    dlg = dlg or xbmcgui.Dialog()
    entered = dlg.input("Silo server address (e.g. https://silo.example.com)", "https://",
                        type=xbmcgui.INPUT_ALPHANUM)
    if not entered:
        return ""
    url = normalise_server_url(entered)
    data = sync_current()
    if find(data, url):
        ku.notify("That server is already in the list")
        return url
    sid = server_id(url)
    if not sid:
        st = MemState({"server_url": url})
        try:
            SiloClient(st, verify_ssl=ku.setting_bool("verify_ssl"), timeout=10).providers()
        except SiloError as exc:
            ku.error("No Silo server at %s: %s" % (url, exc.friendly))
            return ""
    name = dlg.input("Name for this server", host_name(url), type=xbmcgui.INPUT_ALPHANUM) or host_name(url)
    key = "url:" + url
    cur = find(data, ku.state().get("server_url") or "")
    if sid and cur:
        if not cur.get("server_id"):
            cur["server_id"] = server_id(cur["url"])
            save(data)
        if cur.get("server_id") == sid and dlg.yesno(
                ku.NAME, "%s is another address of the same Silo server as %s.\n\n"
                         "Use the same sign-in for both?" % (name, cur["name"])):
            # Move the current sign-in under the shared key.
            shared = "id:" + sid
            data["sessions"][shared] = data["sessions"].pop(cur["key"], {})
            cur["key"] = shared
            key = shared
    data["servers"].append({"name": name, "url": url, "server_id": sid, "key": key})
    save(data)
    ku.notify("Saved server %s" % name)
    return url


def rename_or_remove(dlg=None):
    dlg = dlg or xbmcgui.Dialog()
    data = sync_current()
    if not data["servers"]:
        return
    idx = dlg.select("Rename or remove a server", ["%s  (%s)" % (s["name"], s["url"]) for s in data["servers"]])
    if idx < 0:
        return
    entry = data["servers"][idx]
    current = entry["url"] == ku.state().get("server_url")
    choice = dlg.select(entry["name"], ["Rename", "Remove from the list"])
    if choice == 0:
        name = dlg.input("Name for this server", entry["name"], type=xbmcgui.INPUT_ALPHANUM)
        if name:
            entry["name"] = name
            save(data)
    elif choice == 1:
        if current:
            ku.notify("Switch to another server before removing this one")
            return
        if not dlg.yesno(ku.NAME, "Remove %s from the list? Its sign-in on this device is forgotten."
                         % entry["name"]):
            return
        data["servers"].remove(entry)
        if not any(s["key"] == entry["key"] for s in data["servers"]):
            data["sessions"].pop(entry["key"], None)
        save(data)


def speed_test(entry, data):
    """(seconds to first byte, Mbit/s or None, note) for one server, using
    Silo's bandwidth probe on the media path. Without a sign-in only the
    response time is measured."""
    session = data["sessions"].get(entry["key"]) or {}
    st = MemState(dict(session, server_url=entry["url"]))
    client = SiloClient(st, verify_ssl=ku.setting_bool("verify_ssl"), timeout=15)
    t0 = time.time()
    try:
        client._raw("GET", "/system/identity")
    except SiloError as exc:
        return None, None, "not reachable (%s)" % exc.friendly
    ping = time.time() - t0
    if not st.signed_in:
        return ping, None, "not signed in: response time only"
    try:
        if client._expiring():
            client.refresh()
    except SiloError as exc:
        return ping, None, "sign-in expired (%s)" % exc.friendly
    if st.get("refresh_token") != session.get("refresh_token"):
        # A refresh rotated the tokens: keep the new ones.
        data["sessions"][entry["key"]] = {k: st.get(k) for k in SESSION_FIELDS if st.get(k) is not None}
        save(data)
    url = "%s/api/v2/playback/bandwidth-probe?size=%d&media_path=true" % (entry["url"], SPEED_BYTES)
    hdrs = dict(client.auth_headers(False), **{"User-Agent": "Granary-Kodi",
                                               "X-Silo-Device-Id": ku.state().get("device_id") or ""})
    try:
        start = time.time()
        resp = request.urlopen(request.Request(url, headers=hdrs), timeout=30, context=client._ctx)
        got = len(resp.read(1))
        t1 = time.time()
        while got < SPEED_BYTES and time.time() - t1 < 20:
            chunk = resp.read(262144)
            if not chunk:
                break
            got += len(chunk)
        secs = time.time() - t1
        resp.close()
    except Exception as exc:  # noqa: BLE001
        return ping, None, "speed test failed (%s)" % getattr(exc, "reason", exc)
    mbps = got * 8 / 1e6 / secs if secs > 0 and got > 1000000 else None
    return ping, mbps, "first byte %d ms" % ((t1 - start) * 1000)


def compare():
    data = sync_current()
    if not data["servers"]:
        return
    progress = xbmcgui.DialogProgress()
    progress.create(ku.NAME, "Testing servers...")
    lines = []
    for i, entry in enumerate(data["servers"]):
        if progress.iscanceled():
            break
        progress.update(int(100 * i / len(data["servers"])), "Testing %s..." % entry["name"])
        ping, mbps, note = speed_test(entry, data)
        speed = "%.1f Mbit/s" % mbps if mbps else "-"
        resp = "%d ms" % (ping * 1000) if ping is not None else "-"
        lines.append("[B]%s[/B]\n    speed %s, response %s, %s" % (entry["name"], speed, resp, note))
        ku.log("speed test: server %s: speed %s, response %s, %s" % (entry["name"], speed, resp, note))
    progress.close()
    stamp = time.strftime("%a %d %b %H:%M")
    xbmcgui.Dialog().textviewer("Server speeds (%s)" % stamp, "\n\n".join(lines) + (
        "\n\nSpeeds change with the time of day: test again at the times you usually watch."))


def choose():
    """The server switcher: pick a saved server, add one, compare speeds."""
    dlg = xbmcgui.Dialog()
    data = sync_current()
    current = ku.state().get("server_url")
    rows, urls = [], []
    for s in data["servers"]:
        signed = bool((data["sessions"].get(s["key"]) or {}).get("refresh_token"))
        mark = "[B]%s[/B]  (current)" % s["name"] if s["url"] == current else s["name"]
        rows.append(xbmcgui.ListItem(mark, "%s%s" % (s["url"], "" if signed else "  -  not signed in")))
        urls.append(s["url"])
    extra = ["Add a server...", "Compare speeds...", "Rename or remove..."]
    rows += [xbmcgui.ListItem(x) for x in extra]
    idx = dlg.select("Servers", rows, useDetails=True)
    if idx < 0:
        return
    if idx >= len(urls):
        action = extra[idx - len(urls)]
        if action.startswith("Add"):
            url = add(dlg)
            if url and url != current and dlg.yesno(ku.NAME, "Switch to it now?"):
                _switch(url)
        elif action.startswith("Compare"):
            compare()
        else:
            rename_or_remove(dlg)
        return
    if urls[idx] != current:
        _switch(urls[idx])


def _switch(url):
    from granary import signin
    switch_to(url)
    if not ku.state().signed_in:
        if not signin.login():
            return
    ku.notify("Server: %s" % current_name())
    xbmc.executebuiltin("Container.Update(plugin://plugin.video.granary/,replace)")


def other_hosts():
    """Hosts of saved servers other than the current one (for log cleaning)."""
    current = host_name(ku.state().get("server_url") or "")
    return [h for h in {host_name(s["url"]) for s in load()["servers"]} if h and h != current]


def names():
    return [s["name"] for s in load()["servers"]]
