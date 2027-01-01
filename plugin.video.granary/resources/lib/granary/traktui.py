"""The Trakt menu: your Trakt watchlist, lists and collection, matched against
the Silo library. Titles on Silo play like anywhere else in Granary; the
rest are greyed out, with their release date when they aren't out yet, and
can be requested on Silo when the server takes requests."""

import datetime
import hashlib
import json
import os
import time

import xbmc
import xbmcgui
import xbmcplugin

from granary import items, library, trakt
from granary import kodiutils as ku
from granary.api import SiloError

LIST_TTL = 600                 # Trakt lists are kept on the device for 10 minutes
REQUESTS_TTL = 600
GREY = "FF8A8A8A"
REQ_PROP = "granary.requests_status"


def in_use():
    """Trakt is set up in this build and switched on (Settings > Trakt > Use Trakt)."""
    return trakt.configured() and ku.setting_bool("trakt_enabled", True)


def tokens():
    tk = trakt.Tokens(os.path.join(ku.profile_dir(), "trakt.json"))
    if tk.signed_in:
        try:
            cid, _ = trakt.app_credentials()
        except trakt.NotConfigured:
            return tk
        if tk.get("client_id") != cid:
            # A sign-in from another Trakt app (Granary's Development app before
            # the Production one): Trakt won't accept it with this app's id.
            tk.clear()
            ku.set_setting("trakt_user", "")
            ku.log("trakt: sign-in was for another Trakt app; signed out")
            ku.trakt_notify("Granary's Trakt app changed: sign in to Trakt again (Settings > Trakt)", ms=8000)
    return tk


def client():
    return trakt.Trakt(tokens(), log=ku.log)


def _cache_dir():
    return os.path.join(ku.profile_dir(), "trakt_cache")


# ------------------------------------------------------------------ sign-in
def sign_in():
    if not trakt.configured():
        return not_configured_dialog()
    tc = client()
    try:
        start = tc.device_start()
    except trakt.TraktError as exc:
        ku.error("Could not start Trakt sign-in: %s" % exc.friendly)
        return False
    code = start.get("user_code") or ""
    uri = start.get("verification_url") or trakt.ACTIVATE
    interval = max(int(start.get("interval") or 5), 1)
    lifetime = max(int(start.get("expires_in") or 600), 1)
    deadline = time.time() + lifetime
    from granary import qrwindow
    lines = ("1. Scan the code with your phone's camera.\n"
             "2. Sign in to Trakt there if asked, enter the code below and approve.\n\n"
             "Code:  [B]%s[/B]\n\n"
             "No QR scanner? On your phone or computer open\n[B]%s[/B]" % (code, uri))
    # Trakt sends only the page's address. The code goes on the link too: if
    # Trakt's page reads it, the box is filled in; if not, nothing changes.
    link = "%s%scode=%s" % (uri, "&" if "?" in uri else "?", code) if code else uri
    win, qr_path = qrwindow.show("Sign in to Trakt", link, lines)
    try:
        while time.time() < deadline:
            left = int(deadline - time.time())
            win.status.setLabel("Waiting for you to approve...   (code valid for %d:%02d)" % (left // 60, left % 60))
            if not qrwindow.wait(win, interval):
                return False
            try:
                status = tc.device_poll(start.get("device_code"))
            except trakt.TraktError as exc:
                ku.error("Trakt sign-in failed: %s" % exc.friendly)
                return False
            if status == "approved":
                who = tc.tokens.get("username") or ""
                ku.set_setting("trakt_user", who)
                ku.log("trakt: signed in as %s (vip %s)" % (who, tc.tokens.get("vip")))
                ku.trakt_notify("Signed in to Trakt as %s" % who if who else "Signed in to Trakt")
                return True
            if status == "slow_down":
                interval += 1
            elif status != "pending":
                ku.error({"expired": "The code expired. Please try again.",
                          "denied": "Sign-in was declined on Trakt.",
                          "used": "That code was already used. Please try again."}.get(
                              status, "Trakt sign-in failed (%s)." % status))
                return False
        ku.error("The code expired. Please try again.")
        return False
    finally:
        qrwindow.close(win, qr_path)


def sign_out():
    tk = tokens()
    if not tk.signed_in:
        ku.set_setting("trakt_user", "")
        ku.trakt_notify("Not signed in to Trakt")
        return
    if not xbmcgui.Dialog().yesno(ku.NAME, "Sign out of Trakt (%s)?" % (tk.get("username") or "")):
        return
    try:
        client().sign_out()
    except trakt.NotConfigured:
        tk.clear()
    ku.set_setting("trakt_user", "")
    forget_lists()
    ku.trakt_notify("Signed out of Trakt")


def not_configured_dialog():
    xbmcgui.Dialog().ok("Trakt", "This version of Granary has no Trakt app set up yet, so it can't sign in to "
                                 "Trakt.\n\nA Granary update will add it.")
    return False


# ------------------------------------------------------------------ list cache
def _cache_path(key):
    return os.path.join(_cache_dir(), hashlib.sha1(key.encode("utf-8")).hexdigest()[:16] + ".json")


def cached_rows(key, loader, fresh=False):
    """(rows, (sort_by, sort_how)) of a Trakt list, from the device when
    it's under 10 minutes old."""
    path = _cache_path(key + "|" + (tokens().get("username") or ""))
    if not fresh:
        try:
            with open(path, "r") as fh:
                data = json.load(fh)
            if time.time() - float(data.get("at") or 0) < LIST_TTL:
                return data.get("rows") or [], tuple(data.get("sort") or ("rank", "asc"))
        except (IOError, OSError, ValueError):
            pass
    rows, sort = loader()
    try:
        if not os.path.isdir(_cache_dir()):
            os.makedirs(_cache_dir())
        with open(path + ".tmp", "w") as fh:
            fh.write(json.dumps({"at": time.time(), "rows": rows, "sort": list(sort)}))   # dumps: see library._write
        os.replace(path + ".tmp", path)
    except (IOError, OSError):
        pass
    return rows, sort


def forget_lists():
    folder = _cache_dir()
    if os.path.isdir(folder):
        for name in os.listdir(folder):
            try:
                os.remove(os.path.join(folder, name))
            except OSError:
                pass


def reload():
    """Read the lists from Trakt and the library from Silo again."""
    from granary import traktwatched
    forget_lists()
    library.forget(ku.profile_dir(), index=True)
    traktwatched.forget()
    xbmc.executebuiltin("Container.Refresh")


# ------------------------------------------------------------------ Silo requests
def requests_status(silo):
    """Silo's request capability, kept for 10 minutes."""
    raw = ku.HOME.getProperty(REQ_PROP)
    if raw:
        try:
            data = json.loads(raw)
            if time.time() - data.get("at", 0) < REQUESTS_TTL:
                return data.get("status") or {}
        except ValueError:
            pass
    try:
        status = silo.request_status()
    except SiloError as exc:
        ku.debug("request status: %s" % exc)
        status = {}
    ku.HOME.setProperty(REQ_PROP, json.dumps({"at": time.time(), "status": status}))
    return status


def requests_open(silo):
    st = requests_status(silo)
    return bool(st.get("requests_enabled") and st.get("allowed"))


def request_on_silo(silo, params):
    """Request a title Silo doesn't have yet. `params` come from the list
    entry: kind, tmdb, tvdb, imdb, title, year."""
    kind = params.get("kind")
    media_type = "movie" if kind == "movie" else "series"
    title = params.get("title") or "?"
    tmdb = params.get("tmdb")
    if not tmdb or not str(tmdb).isdigit():
        ku.error("%s has no TMDB id on Trakt, so Silo can't look it up." % title)
        return
    if not requests_open(silo):
        st = requests_status(silo)
        ku.error("Your Silo server isn't taking requests." if not st.get("requests_enabled")
                 else "Your Silo account can't make requests.")
        return
    try:
        detail = silo.request_detail(media_type, tmdb)
    except SiloError as exc:
        ku.error(exc.friendly)
        return
    if detail.get("availability") == "available":
        library.forget(ku.profile_dir())
        ku.notify("%s is on Silo now" % title)
        xbmc.executebuiltin("Container.Refresh")
        return
    state = detail.get("request") or {}
    if state.get("request_id"):
        what = state.get("state") or state.get("status") or "pending"
        ku.notify("%s was already requested (%s)" % (title, what), ms=5000)
        return
    if state and not state.get("requestable", True):
        ku.error("Can't request %s: %s" % (title, state.get("reason") or "not allowed"))
        return
    year = params.get("year")
    label = "%s (%s)" % (title, year) if year else title
    if not xbmcgui.Dialog().yesno("Request on Silo", "Ask your Silo server to get [B]%s[/B]?%s" % (
            label, "\n\nAll aired seasons are requested." if media_type == "series" else "")):
        return
    body = {"media_type": media_type, "tmdb_id": int(tmdb), "title": detail.get("title") or title}
    for key, val in (("year", year), ("tvdb_id", params.get("tvdb"))):
        if val and str(val).isdigit():
            body[key] = int(val)
    if params.get("imdb"):
        body["imdb_id"] = params["imdb"]
    for key in ("poster_path", "backdrop_path", "overview"):
        if detail.get(key):
            body[key] = detail[key]
    try:
        made = silo.create_request(body)
    except SiloError as exc:
        ku.error("Request failed: %s" % exc.friendly)
        return
    ku.log("requested on Silo: %s %s (tmdb %s): %s" % (media_type, label, tmdb, made.get("status") or "ok"))
    ku.notify("Requested %s on Silo" % label)


def missing(ctx):
    """A greyed-out title was chosen."""
    p = ctx.params
    title = p.get("title") or "?"
    out = p.get("released") or ""
    choices, actions = [], []
    if p.get("tmdb") and requests_open(ctx.client):
        choices.append("Request on Silo")
        actions.append("request")
    if not choices:
        # Nothing to do but read about it: no menu with one entry.
        xbmc.executebuiltin("Action(Info)")
        return
    choices.append("Show details")
    actions.append("info")
    if out and out > datetime.date.today().isoformat():
        heading = "%s - out %s, not on Silo" % (title, nice_date(out))
    else:
        heading = "%s - not on your Silo server" % title
    pick = xbmcgui.Dialog().select(heading, choices)
    if pick < 0:
        return
    if actions[pick] == "request":
        request_on_silo(ctx.client, p)
    else:
        xbmc.executebuiltin("Action(Info)")


# ------------------------------------------------------------------ list building
def nice_date(iso):
    try:
        d = datetime.date(int(iso[:4]), int(iso[5:7]), int(iso[8:10]))
    except (ValueError, TypeError):
        return iso
    return "%d %s %d" % (d.day, d.strftime("%b"), d.year)


def grey_entry(kind, media, today, can_request, watched=False):
    """A title that isn't on Silo: grey, not playable. `watched` adds the
    Trakt tick."""
    title = media.get("title") or "?"
    year = media.get("year")
    out = trakt.release_date(kind, media)
    label = "%s (%s)" % (title, year) if year else title
    note = ""
    if out and out > today:
        note = "out %s" % nice_date(out)
    elif not out and kind == "movie" and (media.get("status") or "") not in ("released", ""):
        note = (media.get("status") or "").replace("_", " ")
    tick = ""
    if watched:
        from granary.traktwatched import mark
        tick = mark()
    shown = "[COLOR %s]%s%s[/COLOR]%s" % (GREY, label, "  -  " + note if note else "", tick)
    li = xbmcgui.ListItem(shown, offscreen=True)
    tag = li.getVideoInfoTag()
    tag.setMediaType("movie" if kind == "movie" else "tvshow")
    # Kodi lists the title, not the label, and adds the year itself.
    tag.setTitle("[COLOR %s]%s%s[/COLOR]%s" % (GREY, title, "  -  " + note if note else "", tick))
    if kind == "show":
        tag.setTvShowTitle(title)
    first = "Not on your Silo server." if not note.startswith("out") else \
        "Out %s. Not on your Silo server yet." % nice_date(out)
    tag.setPlot("[COLOR %s]%s[/COLOR]\n\n%s" % (GREY, first, media.get("overview") or ""))
    if year:
        tag.setYear(int(year))
    if out:
        tag.setPremiered(out)
    if media.get("genres"):
        tag.setGenres([g.replace("-", " ").title() for g in media["genres"]])
    if media.get("runtime"):
        tag.setDuration(int(media["runtime"]) * 60)
    if media.get("certification"):
        tag.setMpaa(media["certification"])
    if media.get("tagline"):
        tag.setTagLine(media["tagline"])
    if media.get("rating"):
        try:
            tag.setRating(float(media["rating"]), int(media.get("votes") or 0), "trakt", True)
        except (TypeError, ValueError):
            pass
    ids = {k: str(v) for k, v in (media.get("ids") or {}).items() if k in ("tmdb", "imdb", "tvdb", "trakt") and v}
    if ids:
        tag.setUniqueIDs(ids, "tmdb" if "tmdb" in ids else list(ids)[0])
    art = {}
    poster, fanart = trakt.image(media, "poster"), trakt.image(media, "fanart")
    if poster:
        art.update(poster=poster, thumb=poster)
    if fanart:
        art.update(fanart=fanart, landscape=fanart)
    logo = trakt.image(media, "logo")
    if logo:
        art["clearlogo"] = logo
    if art:
        li.setArt(art)
    mids = media.get("ids") or {}
    params = dict(action="trakt_missing", kind=kind, title=title, year=year, released=out or None,
                  tmdb=mids.get("tmdb"), tvdb=mids.get("tvdb"), imdb=mids.get("imdb"))
    cm = []
    if can_request and mids.get("tmdb"):
        req = dict(params, action="trakt_request")
        cm.append(("Request on Silo", items.run_plugin(**req)))
    cm.append(("Reload from Trakt", items.run_plugin(action="trakt_reload")))
    li.addContextMenuItems(cm)
    li.setProperty("granary.on_silo", "false")
    # Not a folder: Kodi would load the list again when it's chosen, and
    # missing() couldn't open the details of the title that was selected.
    li.setProperty("IsPlayable", "false")
    return items.url(**params), li, False


def on_silo_entry(card, detail, silo, kind=None, media=None):
    item = dict(detail or card)
    if media:
        # The exact Trakt title, for the watched tick.
        item["_trakt"] = {"kind": kind, "ids": media.get("ids"), "title": media.get("title"), "year": media.get("year")}
    built = items.build(item, silo)
    if built:
        built[1].setProperty("granary.on_silo", "true")
        built[1].addContextMenuItems([("Reload from Trakt", items.run_plugin(action="trakt_reload"))])
    return built


# ------------------------------------------------------------------ sorting
SORTS = [
    ("List order (as on Trakt)", "list"),
    ("Added to the list (newest first)", "-listed"),
    ("Added to the list (oldest first)", "listed"),
    ("Added to Silo (newest first)", "-silo_added"),
    ("On Silo first", "on_silo"),
    ("Title A-Z", "title"),
    ("Title Z-A", "-title"),
    ("Release date (newest first)", "-released"),
    ("Release date (oldest first)", "released"),
    ("Running time (shortest first)", "runtime"),
    ("Running time (longest first)", "-runtime"),
    ("Trakt rating (highest first)", "-rating"),
]
SORT_SECTIONS = {"watchlist": "trakt_sort_watchlist", "collection": "trakt_sort_collection", "list": "trakt_sort_lists"}


def sort_key(section):
    want = ku.setting("trakt_sort_" + {"watchlist": "watchlist", "collection": "collection"}.get(section, "lists"))
    return want if want in [k for _, k in SORTS] else "list"


def sort_label(key):
    return dict((k, label) for label, k in SORTS).get(key, SORTS[0][0])


def _sort_value(key, row, card):
    kind, media = trakt.media_of(row)
    media = media or {}
    if key == "listed":
        return row.get("listed_at") or None
    if key == "silo_added":
        return (card or {}).get("added_at") or None
    if key == "title":
        return trakt._title_key(media.get("title") or "") or None
    if key == "released":
        return trakt.release_date(kind, media) or None
    if key == "runtime":
        return media.get("runtime") or None
    if key == "rating":
        return media.get("rating") or None
    return None


def apply_sort(pairs, key):
    """Sort (row, Silo card) pairs; titles without the value go last, in
    list order. 'list' keeps the order the list's owner chose."""
    if key == "list":
        return list(pairs)
    if key == "on_silo":
        return [p for p in pairs if p[1]] + [p for p in pairs if not p[1]]
    field = key.lstrip("-")
    have, without = [], []
    for p in pairs:
        v = _sort_value(field, *p)
        (have if v is not None else without).append((v, p))
    have.sort(key=lambda x: x[0], reverse=key.startswith("-"))
    return [p for _, p in have] + [p for _, p in without]


def choose_sort(ctx):
    section = ctx.p("section") or "list"
    current = sort_key(section)
    keys = [k for _, k in SORTS]
    idx = xbmcgui.Dialog().select("Sort by", [label for label, _ in SORTS], preselect=keys.index(current))
    if idx < 0:
        return
    ku.set_setting(SORT_SECTIONS.get(section, SORT_SECTIONS["list"]), keys[idx])
    params = {k: v for k, v in ctx.params.items() if k not in ("action", "section", "start")}
    xbmc.executebuiltin("Container.Update(%s,replace)" % items.url(action="trakt_list", **params))


SEARCH_WORKERS = 8
MISSES_LOGGED = 10


def match_rows(silo, rows, list_name=""):
    """The Silo card for each row (or None): from the library index, then
    Silo's search for what the index can't place. Titles not out yet aren't
    searched. Search answers are kept for an hour."""
    started = time.time()
    folder = ku.profile_dir()
    idx = library.ensure(silo, folder, log=ku.log) or library.Index([])
    cache = library.SearchCache(folder, library.cache_key(silo))
    today = datetime.date.today().isoformat()
    matched, todo = [], []
    for i, r in enumerate(rows):
        kind, media = trakt.media_of(r)
        card = idx.match(kind, media.get("ids"), media.get("title"), media.get("year"), media.get("original_title"))
        matched.append(card)
        if card or not media.get("title"):
            continue
        out = trakt.release_date(kind, media)
        if out and out > today:
            continue
        qkey = cache.qkey(kind, media.get("ids"), media.get("title"), media.get("year"))
        if qkey in cache:
            matched[i] = cache.get(qkey)
        else:
            todo.append((i, kind, media, qkey))
    by_index = sum(1 for m in matched if m)
    found = 0
    if todo:
        try:
            if silo._expiring():
                silo.refresh()          # once, before the parallel searches
        except Exception:  # noqa: BLE001
            pass
        from concurrent.futures import ThreadPoolExecutor
        size = ku.image_size()

        def one(job):
            i, kind, media, qkey = job
            try:
                return job, library.search_match(silo, kind, media.get("ids"), media.get("title"), media.get("year"),
                                                 media.get("original_title"), size)
            except Exception as exc:  # noqa: BLE001 - a failed search is a miss, not a broken list
                return job, (None, "search failed: %s" % exc, None)

        misses = 0
        with ThreadPoolExecutor(max_workers=SEARCH_WORKERS) as pool:
            for (i, kind, media, qkey), (card, how, seen) in pool.map(one, todo):
                ids = {k: v for k, v in (media.get("ids") or {}).items() if k in ("tmdb", "tvdb", "imdb")}
                if card:
                    found += 1
                    matched[i] = card
                    ku.log("trakt match by %s: %s '%s' (%s) %s -> Silo '%s' (%s) tmdb %s tvdb %s imdb %s" % (
                        how, kind, media.get("title"), media.get("year"), ids, card.get("title"), library._year(card),
                        card.get("tmdb_id"), card.get("tvdb_id"), card.get("imdb_id")))
                elif misses < MISSES_LOGGED:
                    misses += 1
                    ku.log("trakt not on Silo: %s '%s' (%s) %s; Silo search found %s" % (
                        kind, media.get("title"), media.get("year"), ids, "; ".join(
                            "'%s' (%s) tmdb %s tvdb %s" % (c.get("title"), library._year(c), c.get("tmdb_id"),
                                                          c.get("tvdb_id")) for c in (seen or [])) or how or "nothing"))
                if not (how or "").startswith("search failed"):
                    cache.put(qkey, card)
        cache.save()
    ku.log("trakt list %s: %d titles, %d by the library index, %d by Silo search, %d searched, %d not on Silo, %.1f s"
           % (list_name or "?", len(rows), by_index, found, len(todo), sum(1 for m in matched if not m),
              time.time() - started))
    return matched


def show_rows(ctx, rows, sort, title, **page_params):
    """One page of a Trakt list."""
    from granary import agenda, router
    rows = trakt.sort_rows(trakt.collapse(rows), *sort)
    matched = match_rows(ctx.client, rows, title)
    have = sum(1 for m in matched if m)
    section = "list" if page_params.get("kind") not in ("watchlist", "collection") else page_params["kind"]
    order = sort_key(section)
    pairs = apply_sort(list(zip(rows, matched)), order)
    start = int(ctx.p("start") or 0)
    size = ku.page_size()
    page = pairs[start:start + size]
    details = agenda.details(ctx.client, [m for _, m in page if m])
    today = datetime.date.today().isoformat()
    can_request = requests_open(ctx.client) if have < len(rows) else False
    entries, kinds = [], set()
    if not start and rows:
        params = {k: v for k, v in page_params.items() if v is not None}
        url, li, folder = items.folder_item("[B]Sort:[/B] %s" % sort_label(order), "trakt_sort", "DefaultIconInfo.png",
                                            "Change the order of this list.", section=section, **params)
        li.setProperty("SpecialSort", "top")
        entries.append((url, li, folder))
    for r, card in page:
        kind, media = trakt.media_of(r)
        kinds.add(kind)
        try:
            if card:
                built = on_silo_entry(card, details.get(card.get("content_id")), ctx.client, kind, media)
            else:
                built = grey_entry(kind, media, today, can_request, _watched_grey(kind, media))
        except Exception as exc:  # noqa: BLE001 - one odd row must not take the list down
            ku.log("trakt row skipped: %s" % exc, xbmc.LOGWARNING)
            built = None
        if built:
            entries.append(built)
    content = ctx.p("content") or ("movies" if kinds == {"movie"} else "tvshows" if kinds == {"show"} else "videos")
    if start + size < len(rows):
        entries.append(items.next_page(ctx.p("action"), start=start + size, content=content, **page_params))
    if not rows:
        entries.append(items.folder_item("This list is empty", "trakt"))
    router._finish(ctx, entries, content,
                   category="%s - %d of %d on Silo" % (title, have, len(rows)) if rows else title)


def _watched_grey(kind, media):
    """Watched on Trakt, for a title that isn't on Silo."""
    if not items.TRAKT_MARK:
        return False
    item = {"type": "movie" if kind == "movie" else "series", "title": media.get("title"), "year": media.get("year"),
            "_trakt": {"kind": kind, "ids": media.get("ids"), "title": media.get("title"), "year": media.get("year")}}
    try:
        return bool(items.TRAKT_MARK(item))
    except Exception as exc:  # noqa: BLE001 - the tick is cosmetic
        ku.log("trakt tick skipped: %s" % exc)
        return False


# ------------------------------------------------------------------ menus
def _guard(ctx):
    """True when Trakt can be used; otherwise lists what to do instead."""
    from granary import router
    if not trakt.configured():
        router._finish(ctx, [items.folder_item(
            "Trakt isn't set up in this version of Granary yet", "trakt_info", "DefaultIconInfo.png",
            "A Granary update will add the Trakt sign-in.")], "files", category="Trakt")
        return False
    if not in_use():
        router._finish(ctx, [items.folder_item(
            "Trakt is switched off (Settings > Trakt > Use Trakt)", "settings", "DefaultIconInfo.png",
            "Turn it on in Granary's settings to use your Trakt lists.")], "files", category="Trakt")
        return False
    if not tokens().signed_in:
        router._finish(ctx, [items.folder_item(
            "[B]Sign in to Trakt[/B]", "trakt_signin", "signin",
            "Show your Trakt watchlist, lists and collection here, and play what's on your Silo server.")],
            "files", category="Trakt")
        return False
    return True


def menu(ctx):
    from granary import router
    if not _guard(ctx):
        return
    who = tokens().get("username") or ""
    e = [
        items.folder_item("Watchlist", "trakt_list", "DefaultPlaylist.png",
                          "Your Trakt watchlist. White titles are on Silo; grey ones aren't (yet).",
                          kind="watchlist"),
        items.folder_item("Calendar", "trakt_calendar", "calendar",
                          "Coming episodes of the shows you watch, and films on your watchlist, from your Trakt "
                          "calendar."),
        items.folder_item("My lists", "trakt_lists", "DefaultVideoPlaylists.png", "Lists you made on Trakt.",
                          kind="mine"),
        items.folder_item("Liked lists", "trakt_lists", "DefaultFavourites.png",
                          "Other people's lists you liked on Trakt.", kind="liked"),
        items.folder_item("Collection", "trakt_list", "DefaultMovies.png", "Your Trakt collection.",
                          kind="collection"),
        items.folder_item("Popular lists", "trakt_lists", "DefaultGenre.png", "The most liked lists on Trakt.",
                          kind="popular"),
        items.folder_item("Trending lists", "trakt_lists", "DefaultRecentlyAddedMovies.png",
                          "Lists people are liking on Trakt right now.", kind="trending"),
        items.folder_item("Search Trakt lists...", "trakt_lists", "DefaultAddonsSearch.png",
                          "Find a list by name, or paste a trakt.tv list link.", kind="search"),
    ]
    router._finish(ctx, e, "files", category="Trakt - %s" % who if who else "Trakt")
    try:
        from granary import scrobble
        if ku.setting_bool("trakt_scrobble", True):
            scrobble.warn_other_scrobbler()
    except Exception as exc:  # noqa: BLE001
        ku.log("script.trakt check: %s" % exc)


LIST_KINDS = {"mine": "My lists", "liked": "Liked lists", "popular": "Popular lists",
              "trending": "Trending lists", "search": "Search"}


def lists(ctx):
    from granary import router
    if not _guard(ctx):
        return
    kind = ctx.p("kind") or "mine"
    tc = client()
    if kind == "search":
        query = ctx.p("q")
        if not query:
            query = xbmcgui.Dialog().input("Search Trakt lists (or paste a list link)", type=xbmcgui.INPUT_ALPHANUM)
            xbmcplugin.endOfDirectory(ctx.handle, succeeded=False)
            if query:
                xbmc.executebuiltin("Container.Update(%s)" % items.url(action="trakt_lists", kind="search", q=query))
            return
        link = trakt.parse_list_link(query) if ("/" in query or query.isdigit()) else None
        if link:
            xbmcplugin.endOfDirectory(ctx.handle, succeeded=False)
            xbmc.executebuiltin("Container.Update(%s)" % items.url(
                action="trakt_list", kind="list", user=link[0] or None, id=link[1], name=query))
            return
        found = tc.search_lists(query)
    elif kind == "mine":
        found = tc.my_lists()
    elif kind == "liked":
        found = tc.liked_lists()
    else:
        found = tc.popular_lists(kind)
    entries = []
    for lst in found:
        ids = lst.get("ids") or {}
        owner = lst.get("user") or {}
        owner_slug = (owner.get("ids") or {}).get("slug") or owner.get("username") or ""
        count = lst.get("item_count")
        name = lst.get("name") or "?"
        label = name if kind == "mine" else "%s  [COLOR %s]by %s[/COLOR]" % (name, GREY, owner.get("username") or "?")
        plot = "%s%s" % ("%s title%s. " % (count, "" if count == 1 else "s") if count is not None else "", lst.get("description") or "")
        url, li, folder = items.folder_item(label, "trakt_list", "DefaultVideoPlaylists.png", plot.strip(),
                                            kind="list", user=owner_slug or None,
                                            id=ids.get("trakt") or ids.get("slug"), name=name)
        if count is not None:
            li.setLabel2("%s" % count)
        entries.append((url, li, folder))
    if not entries:
        entries.append(items.folder_item("No lists found" if kind == "search" else "No lists here yet", "trakt"))
    title = LIST_KINDS.get(kind, "Lists")
    if kind == "search":
        title = "Lists matching '%s'" % ctx.p("q")
    router._finish(ctx, entries, "files", category="Trakt - %s" % title)


def list_items(ctx):
    if not _guard(ctx):
        return
    kind = ctx.p("kind") or "watchlist"
    tc = client()
    fresh = ctx.p("fresh") == "1"
    if kind == "watchlist":
        rows, sort = cached_rows("watchlist", tc.watchlist, fresh)
        return show_rows(ctx, rows, sort, "Trakt Watchlist", kind=kind)
    if kind == "collection":
        rows, sort = cached_rows("collection", tc.collection, fresh)
        return show_rows(ctx, rows, sort, "Trakt Collection", kind=kind)
    user, list_id = ctx.p("user") or "", ctx.p("id")
    rows, sort = cached_rows("list|%s|%s" % (user, list_id), lambda: tc.list_items(user, list_id), fresh)
    return show_rows(ctx, rows, sort, ctx.p("name") or "Trakt list", kind=kind, user=user or None, id=list_id,
                     name=ctx.p("name"))
