"""Parental controls (Settings > Parental controls). All off until set up.

1. Profile limits are Silo's own: a profile's content-rating ceiling
   (max_content_rating) and advisory-age limit (max_advisory_age,
   require_advisory_age). Silo applies them everywhere (browse, search, detail,
   home sections, Continue Watching, recommendations, other apps), so Granary
   only sets them. Only the household manager (the account's primary profile,
   with its PIN when it has one) may change them. Under a rating limit Silo
   hides unrated titles too (NR, Not Rated) unless the server's administrator
   allows them (access.unrated_content).

2. The parental PIN is Granary's, on this device: asked before opening a
   profile without limits (a profile with its own Silo PIN asks that instead),
   before signing in or out, switching servers, and changing these controls.
   Stored only as a salted PBKDF2 hash in addon_data/.../parental.json.

3. Optionally Granary goes back to a chosen limited profile whenever Kodi starts.
"""

import hashlib
import hmac
import json
import os
import time

import xbmc
import xbmcgui

from granary import kodiutils as ku
from granary.api import SiloError

PIN_FILE = "parental.json"
ITERATIONS = 120000
TRIES = 5                  # wrong PINs in a row before a pause
LOCKOUT = 300              # seconds

# Silo compares minimum ages, so one rung covers every rating system's
# equivalents (a PG-13 limit admits TV-14 and 12A too). The value is what
# Silo stores; it must be a rating Silo recognises.
RATINGS = [
    ("No limit", None),
    ("All ages only (G, TV-G)", "G"),
    ("Up to 7 (TV-Y7)", "TV-Y7"),
    ("Up to PG (PG, TV-PG)", "PG"),
    ("Up to 13 (PG-13, TV-14, 12A)", "PG-13"),
    ("Up to 15 (M, MA15+, 15)", "MA15+"),
    ("Up to 17 (R, TV-MA)", "R"),
]
ADVISORY_AGES = [None, 5, 7, 9, 11, 13, 15, 17]


# ------------------------------------------------------------------ storage
def _path():
    return os.path.join(ku.profile_dir(), PIN_FILE)


def _load():
    try:
        with open(_path(), "r") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {}
    except (IOError, OSError, ValueError):
        return {}


def _save(data):
    path = _path()
    if not os.path.isdir(os.path.dirname(path)):
        os.makedirs(os.path.dirname(path))
    tmp = path + ".tmp"
    with open(tmp, "w") as fh:
        json.dump(data, fh)
    os.replace(tmp, path)


def _hash(pin, salt_hex, iterations=ITERATIONS):
    return hashlib.pbkdf2_hmac("sha256", pin.encode("utf-8"), bytes.fromhex(salt_hex), iterations).hex()


def pin_set():
    return bool(_load().get("pin_hash"))


def store_pin(pin):
    data = _load()
    salt = os.urandom(16).hex()
    data.update(pin_hash=_hash(pin, salt), salt=salt, iterations=ITERATIONS, fails=0, locked_until=0)
    _save(data)


def clear_pin():
    data = _load()
    for k in ("pin_hash", "salt", "iterations", "fails", "locked_until"):
        data.pop(k, None)
    _save(data)


def pin_matches(pin):
    """Checks a PIN, counting wrong ones. Returns True, False, or "locked"."""
    data = _load()
    if not data.get("pin_hash"):
        return True
    now = time.time()
    if data.get("locked_until", 0) > now:
        return "locked"
    good = hmac.compare_digest(_hash(pin or "", data["salt"], data.get("iterations", ITERATIONS)),
                               data["pin_hash"])
    if good:
        data.update(fails=0, locked_until=0)
    else:
        data["fails"] = data.get("fails", 0) + 1
        if data["fails"] >= TRIES:
            data.update(fails=0, locked_until=now + LOCKOUT)
    _save(data)
    return good


def check_pin(why):
    """Asks for the parental PIN when one is set. True when it may go ahead."""
    if not pin_set():
        return True
    data = _load()
    if data.get("locked_until", 0) > time.time():
        ku.notify("Too many wrong PINs: try again in a few minutes", ms=5000)
        return False
    pin = xbmcgui.Dialog().input("Parental PIN: %s" % why, type=xbmcgui.INPUT_NUMERIC,
                                 option=xbmcgui.ALPHANUM_HIDE_INPUT)
    if not pin:
        return False
    ok = pin_matches(pin)
    if ok is True:
        return True
    locked = ok == "locked" or _load().get("locked_until", 0) > time.time()
    ku.notify("Too many wrong PINs: try again in a few minutes" if locked else "Wrong parental PIN", ms=4000)
    return False


# ------------------------------------------------------------------ profiles
def is_limited(profile):
    return bool((profile.get("max_content_rating") or "").strip() or profile.get("max_advisory_age")
                or profile.get("library_restrictions_enabled"))


def rating_label(value):
    for label, v in RATINGS:
        if v and value and v.lower() == value.lower():
            return label
    return value or "No limit"


def limits_text(profile):
    bits = []
    if (profile.get("max_content_rating") or "").strip():
        bits.append(profile["max_content_rating"])
    if profile.get("max_advisory_age"):
        bits.append("age %s%s" % (profile["max_advisory_age"], " (rated only)" if profile.get("require_advisory_age")
                                  else ""))
    if profile.get("library_restrictions_enabled"):
        bits.append("some libraries")
    return ", ".join(bits)


def may_open(profile):
    """The profile switcher's check: a profile without limits needs the
    parental PIN, unless Silo protects it with its own PIN."""
    if not pin_set() or is_limited(profile) or profile.get("has_pin"):
        return True
    return check_pin("open %s" % (profile.get("name") or "this profile"))


def _manager_token(client, profiles):
    """The household manager's (primary profile's) id and token: Silo only
    lets the manager change limits. Returns (id, token) or None."""
    primary = next((p for p in profiles if p.get("is_primary")), None)
    if not primary:
        ku.error("This Silo account has no main profile to change limits with")
        return None
    if primary["id"] == client.state.get("profile_id") and client.state.get("profile_token"):
        return primary["id"], client.state.get("profile_token")
    if not primary.get("has_pin"):
        return primary["id"], None
    pin = xbmcgui.Dialog().input("Silo PIN for %s (the main profile)" % primary.get("name"),
                                 type=xbmcgui.INPUT_NUMERIC, option=xbmcgui.ALPHANUM_HIDE_INPUT)
    if not pin:
        return None
    try:
        ans = client.verify_pin(primary["id"], pin)
    except SiloError as exc:
        ku.error("PIN check failed: %s" % exc.friendly)
        return None
    if not ans.get("valid"):
        ku.error("Incorrect PIN")
        return None
    return primary["id"], ans.get("profile_token")


def set_limits():
    """Settings > Parental controls > Profile limits."""
    client = ku.client()
    if not client.state.signed_in:
        ku.error("Sign in to Silo first")
        return
    if not check_pin("change profile limits"):
        return
    try:
        answer = client.profile_list()
    except SiloError as exc:
        ku.error(exc.friendly)
        return
    profiles = answer.get("items") or []
    if not profiles:
        ku.error("This Silo account has no profiles")
        return
    dlg = xbmcgui.Dialog()
    rows = []
    for p in profiles:
        li = xbmcgui.ListItem(p.get("name") or "?")
        li.setLabel2(("Limited: " + limits_text(p)) if is_limited(p) else "No limits")
        rows.append(li)
    idx = dlg.select("Limits for which profile?", rows, useDetails=True)
    if idx < 0:
        return
    prof = profiles[idx]
    current = (prof.get("max_content_rating") or "").strip() or None
    pre = next((i for i, (_, v) in enumerate(RATINGS) if v and current and v.lower() == current.lower()), 0)
    labels = [label for label, _ in RATINGS]
    if current and not any(v and v.lower() == current.lower() for _, v in RATINGS):
        labels.append("Keep %s (set elsewhere)" % current)
        pre = len(labels) - 1
    r = dlg.select("%s: highest rating allowed" % prof.get("name"), labels, preselect=pre)
    if r < 0:
        return
    rating = RATINGS[r][1] if r < len(RATINGS) else current
    changes = {"max_content_rating": rating}

    if answer.get("max_advisory_age_supported"):
        ages = ["No advisory-age limit"] + ["Up to age %d" % a for a in ADVISORY_AGES[1:]]
        cur_age = prof.get("max_advisory_age")
        pre = ADVISORY_AGES.index(cur_age) if cur_age in ADVISORY_AGES else 0
        a = dlg.select("%s: age advice (Common Sense Media and others)" % prof.get("name"), ages, preselect=pre)
        if a < 0:
            return
        age = ADVISORY_AGES[a]
        changes["max_advisory_age"] = age
        if answer.get("require_advisory_age_supported"):
            strict = False
            if age:
                strict = dlg.yesno(ku.NAME, "Also hide titles that no advice service has rated yet? Safest, but "
                                            "the profile starts with few titles and fills in as ages are looked up.",
                                   nolabel="No", yeslabel="Hide them")
            changes["require_advisory_age"] = bool(strict)

    manager = _manager_token(client, profiles)
    if not manager:
        return
    try:
        client.update_profile(prof["id"], changes, manager[0], manager[1])
    except SiloError as exc:
        if exc.status == 403:
            ku.error("Silo refused: only the account's main profile can change limits")
        else:
            ku.error(exc.friendly)
        return
    prof.update(changes)
    ku.log("parental: limits for profile %s set to %s" % (prof.get("id"), changes))
    if is_limited(prof):
        ku.notify("%s: limited to %s" % (prof.get("name"), limits_text(prof)), ms=5000)
    else:
        ku.notify("%s: no limits" % prof.get("name"))
    if prof["id"] == client.state.get("profile_id"):
        xbmc.executebuiltin("Container.Update(plugin://plugin.video.granary/,replace)")


# ------------------------------------------------------------------ the PIN
def _new_pin(dlg):
    first = dlg.input("New parental PIN (4 to 8 digits)", type=xbmcgui.INPUT_NUMERIC,
                      option=xbmcgui.ALPHANUM_HIDE_INPUT)
    if not first:
        return None
    if not (first.isdigit() and 4 <= len(first) <= 8):
        ku.error("The PIN needs 4 to 8 digits")
        return None
    again = dlg.input("The same PIN again", type=xbmcgui.INPUT_NUMERIC, option=xbmcgui.ALPHANUM_HIDE_INPUT)
    if again != first:
        ku.error("The PINs didn't match")
        return None
    return first


def manage_pin():
    """Settings > Parental controls > Parental PIN."""
    dlg = xbmcgui.Dialog()
    if not pin_set():
        pin = _new_pin(dlg)
        if pin:
            store_pin(pin)
            ku.notify("Parental PIN set", ms=3000)
            dlg.ok(ku.NAME, "Opening a profile without limits now asks for this PIN, as do signing in or out, "
                            "switching servers and these parental controls.[CR][CR]Give the children's profiles "
                            "limits (Profile limits), and Silo PINs to the grown-ups' profiles if you like.")
        return
    if not check_pin("change the parental PIN"):
        return
    idx = dlg.select("Parental PIN", ["Change the PIN", "Turn the PIN off"])
    if idx == 0:
        pin = _new_pin(dlg)
        if pin:
            store_pin(pin)
            ku.notify("Parental PIN changed", ms=3000)
    elif idx == 1:
        clear_pin()
        set_home(None)
        ku.notify("Parental PIN off", ms=3000)


# ------------------------------------------------------------------ start-up profile
def home():
    """{"server_url", "id", "name"} or None."""
    return _load().get("home")


def set_home(value):
    data = _load()
    if value:
        data["home"] = value
    else:
        data.pop("home", None)
    _save(data)


def choose_home():
    """Settings > Parental controls > Profile when Kodi starts."""
    if not pin_set():
        ku.error("Set a parental PIN first")
        return
    if not check_pin("change the start-up profile"):
        return
    client = ku.client()
    if not client.state.signed_in:
        ku.error("Sign in to Silo first")
        return
    try:
        profiles = client.profiles()
    except SiloError as exc:
        ku.error(exc.friendly)
        return
    choices = [p for p in profiles if is_limited(p) and not p.get("has_pin")]
    rows = ["Don't change profile"] + ["%s  (%s)" % (p.get("name"), limits_text(p)) for p in choices]
    cur = home() or {}
    pre = next((i + 1 for i, p in enumerate(choices) if p["id"] == cur.get("id")), 0)
    if not choices:
        ku.error("No profile has limits yet (and no Silo PIN): set its limits first")
        return
    idx = xbmcgui.Dialog().select("Profile when Kodi starts", rows, preselect=pre)
    if idx < 0:
        return
    if idx == 0:
        set_home(None)
        ku.notify("Granary keeps the last profile used")
        return
    p = choices[idx - 1]
    set_home({"server_url": client.state.get("server_url"), "id": p["id"], "name": p.get("name")})
    ku.notify("Granary starts on %s" % p.get("name"))


def apply_home():
    """The service, when Kodi starts: back to the chosen limited profile."""
    want = home()
    if not want or not pin_set():
        return False
    st = ku.state()
    if not st.signed_in or st.get("server_url") != want.get("server_url") or st.get("profile_id") == want.get("id"):
        return False
    st.update(profile_id=want["id"], profile_name=want.get("name"), profile_token=None)
    ku.log("parental: back to the start-up profile %s" % want["id"])
    return True
