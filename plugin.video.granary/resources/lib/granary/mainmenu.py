"""The main menu's order, Home rows added to it, and the sort chosen for each row.

Kept in menu.json in the add-on's profile folder:
  {"order": [entry keys, every one, top first],
   "rows": {profile id: [{"id", "title", "type"}]},
   "sorts": {row key: sort}}
The order is this device's. Added rows belong to the profile they were added
in, because Silo keeps Home rows per profile.
"""

import json
import os

import xbmc
import xbmcgui

from granary import kodiutils as ku

# Every entry in the usual order. Added Home rows go in after Home.
USUAL = ["home", "continue", "nextup", "movies", "tvshows", "favorites", "watchlist", "calendar", "trakt",
         "libraries", "search", "downloads", "server", "profile", "settings", "report"]
ROW = "row:"
# These rows have a main menu entry of their own.
OWN_ENTRY = ("continue_watching", "next_up")


def _path():
    return os.path.join(ku.profile_dir(), "menu.json")


def load():
    try:
        with open(_path(), "r") as fh:
            data = json.load(fh)
    except (IOError, OSError, ValueError):
        data = {}
    if not isinstance(data, dict):
        data = {}
    for key, kind in (("order", list), ("rows", dict), ("sorts", dict)):
        if not isinstance(data.get(key), kind):
            data[key] = kind()
    return data


def save(data):
    if not os.path.isdir(ku.profile_dir()):
        os.makedirs(ku.profile_dir())
    tmp = _path() + ".tmp"
    with open(tmp, "w") as fh:
        json.dump(data, fh, indent=1, sort_keys=True)
    os.replace(tmp, _path())


# ------------------------------------------------------------------ order
def order(data):
    """Every key in the viewer's order. One that isn't in the saved order (new
    in this version, or a row just added) goes in after its usual neighbour."""
    usual = [USUAL[0]] + [ROW + r["id"] for rows in data["rows"].values() for r in rows] + USUAL[1:]
    out = [k for k in data["order"] if k in usual]
    for i, key in enumerate(usual):
        if key not in out:
            out.insert(out.index(usual[i - 1]) + 1 if i else 0, key)
    return out


def in_order(entries, data):
    """(key, entry) pairs in the viewer's order."""
    place = {k: i for i, k in enumerate(order(data))}
    return sorted(entries, key=lambda e: place[e[0]])


def _place(key, names):
    """Ask where an entry goes and put it there; False when cancelled.
    names: (key, name) of the entries on show, in order."""
    others = [(k, n) for k, n in names if k != key]
    idx = xbmcgui.Dialog().select("Move %s" % dict(names)[key],
                                  ["To the top"] + ["Below %s" % n for _, n in others],
                                  preselect=[k for k, _ in names].index(key))
    if idx < 0:
        return False
    data = load()
    keys = [k for k in order(data) if k != key]
    keys.insert(keys.index(others[idx - 1][0]) + 1 if idx else 0, key)
    data["order"] = keys
    save(data)
    return True


def move(key, names):
    """Move... in an entry's long-press menu."""
    if key in dict(names) and _place(key, names):
        xbmc.executebuiltin("Container.Refresh")


def arrange(names):
    """Settings > Main menu > Change the order: move entries until done.
    names: (key, name) of the entries on show."""
    changed, last = False, 0
    while True:
        data = load()
        names = in_order(names, data)
        reset = ["[I]Back to the usual order[/I]"] if data["order"] else []
        idx = xbmcgui.Dialog().select("Choose an entry to move", [n for _, n in names] + reset, preselect=last)
        if idx < 0:
            break
        if idx == len(names):
            data["order"] = []
            save(data)
            changed, last = True, 0
            continue
        key = names[idx][0]
        changed = _place(key, names) or changed
        last = [k for k, _ in in_order(names, load())].index(key)
    if changed:
        xbmc.executebuiltin("Container.Refresh")


# ------------------------------------------------------------------ Home rows in the menu
def rows(data, profile):
    return data["rows"].get(str(profile)) or []


def add_row(profile, row_id, title, kind):
    data = load()
    mine = data["rows"].setdefault(str(profile), [])
    if row_id not in [r["id"] for r in mine]:
        mine.append({"id": row_id, "title": title, "type": kind})
        save(data)
    ku.notify("%s added to the main menu" % title)
    xbmc.executebuiltin("Container.Refresh")


def remove_row(profile, row_id):
    data = load()
    mine = rows(data, profile)
    gone = [r for r in mine if r["id"] == row_id]
    if gone:
        data["rows"][str(profile)] = [r for r in mine if r["id"] != row_id]
        save(data)
        ku.notify("%s removed from the main menu" % gone[0]["title"])
    xbmc.executebuiltin("Container.Refresh")


def update_titles(data, profile, sections):
    """Follow rows that were renamed in Silo."""
    now = {s["id"]: s.get("title") for s in sections}
    renamed = [r for r in rows(data, profile) if now.get(r["id"]) and now[r["id"]] != r["title"]]
    for r in renamed:
        r["title"] = now[r["id"]]
    if renamed:
        save(data)


# ------------------------------------------------------------------ each row's sort
def row_sort(row_key):
    return load()["sorts"].get(row_key) or ""


def set_row_sort(row_key, sort):
    data = load()
    if sort:
        data["sorts"][row_key] = sort
    else:
        data["sorts"].pop(row_key, None)
    save(data)
