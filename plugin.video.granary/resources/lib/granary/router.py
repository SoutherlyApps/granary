"""Plugin entry point: menus and actions."""

import json
from urllib.parse import parse_qsl

import xbmc
import xbmcgui
import xbmcplugin

from granary import items, signin
from granary import kodiutils as ku
from granary.api import NotSignedIn, SiloError

UNWATCHED = json.dumps([{"match": "all", "rules": [{"field": "watched", "op": "is", "value": False}]}],
                       separators=(",", ":"))


class Ctx(object):
    def __init__(self, argv):
        self.base = argv[0]
        self.handle = int(argv[1]) if len(argv) > 1 and argv[1].lstrip("-").isdigit() else -1
        self.params = dict(parse_qsl((argv[2] if len(argv) > 2 else "").lstrip("?")))
        # Kodi 19+ adds "resume:true"/"resume:false" when it has already asked
        # the user (its own resume dialog for items with a resume point).
        extra = argv[3] if len(argv) > 3 else ""
        self.kodi_resume = True if extra == "resume:true" else False if extra == "resume:false" else None
        self.client = ku.client()
        from granary import downloads
        items.OFFER_DOWNLOAD = downloads.allowed_cached(self.client.state)
        from granary import traktwatched
        items.TRAKT_MARK = traktwatched.marker() if self.params.get("action") not in ("play", "play_download") \
            else None

    def p(self, key, default=None):
        return self.params.get(key, default)


# ------------------------------------------------------------------ listing helpers
def _finish(ctx, entries, content="videos", sort=False, cache=False, category=None):
    # Kodi keeps a view per folder address, and every next page has a new
    # one (its cursor), so it would open in the default view. Keep the view
    # of the page we come from.
    keep_view = ku.current_view_id() if (ctx.p("cursor") or ctx.p("start")) else None
    if category:
        xbmcplugin.setPluginCategory(ctx.handle, category)
    xbmcplugin.setContent(ctx.handle, content)
    xbmcplugin.addDirectoryItems(ctx.handle, entries, len(entries))
    if sort:
        xbmcplugin.addSortMethod(ctx.handle, xbmcplugin.SORT_METHOD_LABEL_IGNORE_THE)
        xbmcplugin.addSortMethod(ctx.handle, xbmcplugin.SORT_METHOD_VIDEO_YEAR)
        xbmcplugin.addSortMethod(ctx.handle, xbmcplugin.SORT_METHOD_DATEADDED)
    else:
        xbmcplugin.addSortMethod(ctx.handle, xbmcplugin.SORT_METHOD_UNSORTED)
    xbmcplugin.endOfDirectory(ctx.handle, succeeded=True, cacheToDisc=cache)
    if keep_view:
        xbmc.executebuiltin("Container.SetViewMode(%d)" % keep_view)


def _content_for(item_list):
    types = {i.get("type") for i in item_list}
    if types == {"movie"}:
        return "movies"
    if types == {"series"}:
        return "tvshows"
    if types == {"episode"}:
        return "episodes"
    if types == {"season"}:
        return "seasons"
    return "videos"


def _page_content(ctx, item_list):
    """Later pages keep the first page's content type. Kodi remembers a view
    (Wide list, Posters ...) per content type, so a Watchlist whose first page
    mixes films and shows ("videos") but whose next page is all films
    ("movies") would otherwise switch view between pages."""
    carried = ctx.p("content")
    return carried if carried in CONTENT_TYPES else _content_for(item_list)


CONTENT_TYPES = ("movies", "tvshows", "episodes", "seasons", "videos")


def _entries(ctx, item_list, show_series=True):
    out = []
    for it in item_list:
        built = items.build(it, ctx.client, show_series=show_series)
        if built:
            out.append(built)
    return out


# ------------------------------------------------------------------ menus
# Main menu entries that can be hidden (Settings never is), with their names.
MENU_KEYS = [("home", "Home"), ("continue", "Continue Watching"), ("nextup", "Next Up"), ("movies", "Movies"), ("tvshows", "TV Shows"),
             ("favorites", "Favorites"), ("watchlist", "Watchlist"), ("calendar", "Calendar"), ("trakt", "Trakt"),
             ("libraries", "Libraries"), ("search", "Search"), ("downloads", "Downloads"),
             ("server", "Switch server"), ("profile", "Switch profile"), ("report", "Report a problem")]


def menu_hide(key):
    names = dict(MENU_KEYS)
    if key not in names:
        return
    ku.set_setting("menu_" + key, "false")
    ku.notify("%s hidden. Bring it back: long-press > Show hidden items, or Settings > Main menu" % names[key],
              ms=6000)
    xbmc.executebuiltin("Container.Refresh")


def menu_restore():
    hidden = [(k, n) for k, n in MENU_KEYS if not ku.setting_bool("menu_" + k, True)]
    if not hidden:
        ku.notify("Nothing is hidden")
        return
    chosen = xbmcgui.Dialog().multiselect("Show again in the main menu", [n for _, n in hidden])
    if not chosen:
        return
    for i in chosen:
        ku.set_setting("menu_" + hidden[i][0], "true")
    xbmc.executebuiltin("Container.Refresh")


def _main_menu(ctx):
    """((key, entry) pairs of the main menu in the viewer's order, whether any are hidden)."""
    from granary import mainmenu
    st = ctx.client.state
    who = st.get("profile_name") or st.get("username") or ""
    menu = [
        ("home", items.folder_item("Home", "home", "DefaultAddonVideo.png", "Your Silo home rows.")),
        ("continue", items.folder_item(
            "Continue Watching", "section_type", "DefaultInProgressShows.png",
            "What you're in the middle of. It also has the next episodes of your shows, unless Next Up is "
            "its own row in Silo (Settings > Home Screen > Next up episodes).",
            type="continue_watching")),
    ]
    if ku.setting_bool("menu_nextup", True) and ctx.client.next_up_separate():
        # Only when Next Up is its own row in Silo; otherwise it lives in Continue Watching.
        menu.append(("nextup", items.folder_item(
            "Next Up", "section_type", "nextup",
            "The next episode of each show you're watching.", type="next_up")))
    menu += [
        ("movies", items.folder_item("Movies", "movies_menu", "DefaultMovies.png")),
        ("tvshows", items.folder_item("TV Shows", "shows_menu", "DefaultTVShows.png")),
        ("favorites", items.folder_item("Favorites", "favorites", "DefaultFavourites.png", "Your Silo Favorites.")),
        ("watchlist", items.folder_item("Watchlist", "watchlist", "DefaultPlaylist.png", "Your Silo Watchlist.")),
        ("calendar", items.folder_item("Calendar", "calendar", "calendar",
                                       "Episodes airing and films coming out at home.")),
        ("trakt", items.folder_item("Trakt", "trakt", "trakt",
                                    "Your Trakt watchlist and lists. Titles on Silo play; the rest are greyed out.")),
        ("libraries", items.folder_item("Libraries", "libraries", "DefaultVideoPlaylists.png")),
        ("search", items.folder_item("Search", "search", "DefaultAddonsSearch.png")),
    ]
    from granary import downloads
    if downloads.capability(ctx.client).get("allowed") or downloads.Index().read():
        menu.append(("downloads", items.folder_item("Downloads", "downloads", "downloads",
                                                    "Films and episodes saved on this Kodi.")))
    from granary import servers
    saved = servers.sync_current()["servers"]
    if len(saved) > 1:
        menu.append(("server", items.folder_item(
            "Switch server (%s)" % servers.current_name(), "server", "DefaultNetwork.png",
            "Change to another saved Silo address, add one, or compare their speeds.")))
    menu.append(("profile", items.folder_item("Switch profile (%s)" % who if who else "Switch profile", "profile",
                                              "DefaultUser.png")))
    menu.append(("settings", items.folder_item("Settings", "settings", "DefaultAddonProgram.png")))
    menu.append(("report", items.folder_item("Report a problem", "report", "DefaultIconWarning.png",
                                             "Send your Kodi log and a description to the Granary developer.")))
    from granary import traktui
    if not traktui.in_use():
        menu = [m for m in menu if m[0] != "trakt"]
    data = mainmenu.load()
    for row in mainmenu.rows(data, st.get("profile_id")):
        menu.append((mainmenu.ROW + row["id"], _row_entry({"id": row["id"], "title": row["title"],
                                                           "section_type": row.get("type")})))
    hidden = [k for k, _ in MENU_KEYS if not ku.setting_bool("menu_" + k, True)]
    return [m for m in mainmenu.in_order(menu, data) if m[0] not in hidden], bool(hidden)


def _menu_names(ctx):
    return [(key, entry[1].getLabel()) for key, entry in _main_menu(ctx)[0]]


def root(ctx):
    entries = []
    if not ctx.client.state.signed_in:
        entries.append(items.folder_item("[B]Sign in to Silo[/B]", "login", "signin",
                                         "Connect Granary to your Silo server."))
        entries.append(items.folder_item("Settings", "settings", "DefaultAddonProgram.png"))
        return _finish(ctx, entries, "files")
    from granary import mainmenu
    menu, hidden = _main_menu(ctx)
    for key, entry in menu:
        cm = [("Move...", items.run_plugin(action="menu_move", key=key))]
        if key.startswith(mainmenu.ROW):
            cm.append(("Remove from this menu", items.run_plugin(action="menu_row_remove",
                                                                 id=key[len(mainmenu.ROW):])))
        elif key != "settings":
            cm.append(("Hide from this menu", items.run_plugin(action="menu_hide", key=key)))
        if hidden:
            cm.append(("Show hidden items...", items.run_plugin(action="menu_restore")))
        entry[1].addContextMenuItems(cm)
        entries.append(entry)
    _finish(ctx, entries, "files")


def movies_menu(ctx):
    entries = [
        items.folder_item("All movies (A-Z)", "catalog", "DefaultMovies.png", type="movie", sort="title"),
        items.folder_item("Recently added", "catalog", "DefaultRecentlyAddedMovies.png", type="movie", sort="-added_at"),
        items.folder_item("Unwatched", "catalog", "unwatched", type="movie", sort="title", groups=UNWATCHED),
        items.folder_item("Genres", "genres", "DefaultGenre.png", type="movie"),
    ]
    _finish(ctx, entries, "files", category="Movies")


def shows_menu(ctx):
    entries = [
        items.folder_item("All TV shows (A-Z)", "catalog", "DefaultTVShows.png", type="series", sort="title"),
        items.folder_item("Recently added", "catalog", "DefaultRecentlyAddedEpisodes.png", type="series", sort="-added_at"),
        items.folder_item("Next Up", "section_type", "nextup", type="next_up"),
        items.folder_item("Unwatched", "catalog", "unwatched", type="series", sort="title", groups=UNWATCHED),
        items.folder_item("Genres", "genres", "DefaultGenre.png", type="series"),
    ]
    _finish(ctx, entries, "files", category="TV Shows")


SECTION_ICONS = {"continue_watching": "continue", "next_up": "nextup", "recently_added": "recent",
                 "recently_released": "recent", "new_to_library": "recent", "favorites": "favorites",
                 "watchlist": "watchlist", "genre": "genres", "collection": "collections",
                 "collection_posters": "collections"}


def _row_icon(section):
    """By the row's type. A row someone made in Silo has no telling type, so
    one named Recently ... gets the same icon as Silo's own."""
    icon = SECTION_ICONS.get(section.get("section_type"))
    if not icon and (section.get("title") or "").lower().startswith("recently "):
        icon = "recent"
    return icon or "row"


def _row_entry(section, **params):
    return items.folder_item(section.get("title") or section.get("section_type") or "?", "section",
                             _row_icon(section), id=section["id"], title=section.get("title"), **params)


def _has_titles(section):
    return bool(section.get("total_count") or section.get("items"))


def _row_entries(sections, **params):
    """A folder per Silo row that has something in it."""
    return [_row_entry(s, **params) for s in sections if _has_titles(s)]


def home(ctx):
    from granary import mainmenu
    sections = ctx.client.home_sections(item_limit=1, image_size="medium")
    profile, data = ctx.client.state.get("profile_id"), mainmenu.load()
    mainmenu.update_titles(data, profile, sections)
    added = [r["id"] for r in mainmenu.rows(data, profile)]
    entries = []
    for s in sections:
        if not _has_titles(s):
            continue
        entry = _row_entry(s)
        if s["id"] in added:
            entry[1].addContextMenuItems([("Remove from main menu",
                                           items.run_plugin(action="menu_row_remove", id=s["id"]))])
        elif s.get("section_type") not in mainmenu.OWN_ENTRY:
            entry[1].addContextMenuItems([("Add to main menu", items.run_plugin(
                action="menu_row_add", id=s["id"], title=s.get("title") or "?", type=s.get("section_type")))])
        entries.append(entry)
    if not entries:
        entries.append(items.folder_item("Nothing here yet", "home"))
    _finish(ctx, entries, "files", category="Home")


def section(ctx):
    if ctx.p("library"):
        data = ctx.client.library_section_items(ctx.p("library"), ctx.p("id"), image_size=ku.image_size())
    else:
        try:
            data = ctx.client.home_section_items(ctx.p("id"), item_limit=100, image_size=ku.image_size())
        except SiloError as exc:
            if exc.status != 404:
                raise
            raise SiloError(404, exc.code, "This row is no longer on your Home screen in Silo.")
    lst = data.get("items") or []
    title = ctx.p("title") or data.get("title")
    if not lst and data.get("collections"):
        # A row of collections (Silo: Settings > Home Screen, custom rows): one folder each.
        head, colls = _sorted_row(ctx, data["collections"], data.get("section_type"))
        return _finish(ctx, head + [_collection_entry(ctx, c) for c in colls], "videos", category=title)
    head, lst = _sorted_row(ctx, lst, data.get("section_type"))
    _finish(ctx, head + _entries(ctx, lst), _content_for(lst), category=title)


# Rows Silo reads from the library, so it knows when their titles were added.
DATED_ROWS = ("recently_added", "recently_released", "genre", "custom_filter", "collection", "random", "watchlist",
              "favorites")


def _sorted_row(ctx, lst, kind):
    """([the Sort: entry], the row's titles in the order chosen for this row).
    Silo can't sort a row, so its titles are sorted here. Not for the main
    menu's Continue Watching and Next Up, which stay in Silo's order."""
    if ctx.p("action") != "section" or len(lst) < 2:
        return [], lst
    from granary import mainmenu
    row = "%s|%s" % (ctx.p("library") or "home", ctx.p("id"))
    fields = [f for f in ROW_SORT_VALUES if any(ROW_SORT_VALUES[f](i) for i in lst)]
    if kind in DATED_ROWS:
        fields.append("added_at")       # not on a row's cards: read when it's wanted
    sort = mainmenu.row_sort(row)
    if sort.lstrip("-") not in fields:
        sort = ""
    if sort.lstrip("-") == "added_at":
        try:
            added = ctx.client.row_added_dates(ctx.p("id"), ctx.p("library"))
        except SiloError as exc:
            ku.log("row %s: no dates added: %s" % (row, exc), xbmc.LOGWARNING)
            added = {}
        lst = [dict(i, added_at=i.get("added_at") or added.get(i.get("content_id"))) for i in lst]
    return [_sort_entry(sort, target="section", row=row, fields=",".join(fields))], sort_row(lst, sort)


def _collection_entry(ctx, coll):
    """A Silo collection (yours or the server's) that opens its titles."""
    n = coll.get("item_count")
    plot = ("1 title" if n == 1 else "%d titles" % n) if n is not None else None
    source = "library_collection" if coll.get("source") == "library" else "user_collection"
    entry = items.folder_item(coll.get("title") or "Collection", "catalog", "collections", plot,
                              source=source, collection_id=coll["id"])
    if coll.get("poster_url"):
        poster = ctx.client.absolute(coll["poster_url"])
        entry[1].setArt({"thumb": poster, "poster": poster, "icon": poster})
    return entry


def section_type(ctx):
    """Continue Watching / Next Up, found by section type so widgets keep working."""
    want = ctx.p("type")
    sections = ctx.client.home_sections(item_limit=1, image_size="medium")
    match = [s for s in sections if s.get("section_type") == want]
    if match:
        ctx.params["id"] = match[0]["id"]
        ctx.params["title"] = match[0].get("title")
        return section(ctx)
    if want == "next_up":
        # Silo merges Next Up into Continue Watching by default: show its episodes.
        cw = [s for s in sections if s.get("section_type") == "continue_watching"]
        if cw:
            data = ctx.client.home_section_items(cw[0]["id"], item_limit=100, image_size=ku.image_size())
            # Leave out half-watched episodes: they are Continue Watching, not Next Up.
            eps = [i for i in data.get("items") or [] if i.get("type") == "episode"
                   and not items.state_of(i)["position"]]
            return _finish(ctx, _entries(ctx, eps), "episodes", category="Next Up")
    if want == "continue_watching":
        # Fallback: the in-progress list.
        prog = ctx.client.progress(limit=50).get("items") or []
        lst = []
        for p in prog:
            try:
                lst.append(ctx.client.item(p["media_item_id"], image_size=ku.image_size()))
            except SiloError:
                pass
        return _finish(ctx, _entries(ctx, lst), _content_for(lst), category="Continue Watching")
    _finish(ctx, [], "videos")


def catalog(ctx):
    params = {k: v for k, v in ctx.params.items() if k not in ("action", "page", "content")}
    params.setdefault("limit", ku.page_size())
    params["image_size"] = ku.image_size()
    data = ctx.client.catalog(**params)
    lst = data.get("items") or []
    entries = []
    if not ctx.p("cursor") and not ctx.p("q"):
        base = {k: v for k, v in ctx.params.items() if k not in ("action", "cursor", "sort")}
        entries.append(_sort_entry(ctx.p("sort") or "", target="catalog", **base))
    entries += _entries(ctx, lst)
    content = _page_content(ctx, lst)
    nxt = (data.get("page") or {})
    if nxt.get("has_more") and nxt.get("next_cursor"):
        p = dict(ctx.params)
        p.pop("action", None)
        p["cursor"] = nxt["next_cursor"]
        p["content"] = content
        entries.append(items.next_page("catalog", **p))
    total = data.get("total")
    cat = None
    if total is not None:
        cat = "%d items" % total
    _finish(ctx, entries, content, category=cat)


def genres(ctx):
    t = ctx.p("type")
    names = []
    try:
        data = ctx.client.get("/catalog/filters/search", facet="genre", type=t, limit=100)
        for v in (data or {}).get("values") or []:
            names.append(v.get("value") or v.get("name") if isinstance(v, dict) else v)
    except SiloError:
        pass
    if not names:
        # Fallback: collect genres from the first pages of the catalog.
        seen = set()
        data = ctx.client.catalog(type=t, limit=200, image_size="small")
        for it in data.get("items") or []:
            for g in it.get("genres") or []:
                seen.add(g)
        names = sorted(seen)
    entries = [items.folder_item(g, "catalog", "DefaultGenre.png", type=t, genre=g, sort="title")
               for g in names if g]
    _finish(ctx, entries, "files", category="Genres")


def libraries(ctx):
    entries = []
    for lib in ctx.client.libraries():
        if lib.get("type") not in ("movie", "movies", "tv", "show", "shows", "series", "mixed", "video", None):
            continue
        li_url, li, folder = items.folder_item(lib.get("name") or "?", "library", "DefaultVideoPlaylists.png",
                                               id=lib.get("id"), title=lib.get("name"))
        if lib.get("poster_url"):
            li.setArt({"thumb": ctx.client.absolute(lib["poster_url"]), "icon": ctx.client.absolute(lib["poster_url"])})
        entries.append((li_url, li, folder))
    _finish(ctx, entries, "files", category="Libraries")


def library_menu(ctx):
    """One library: its A-Z list, its collections, then the rows of its page in Silo."""
    lib, title = ctx.p("id"), ctx.p("title")
    entries = [items.folder_item("All titles (A-Z)", "catalog", "DefaultVideoPlaylists.png",
                                 scope="library", library_id=lib, sort="title")]

    def collections():
        found = _library_collections(ctx.client, lib)
        return [items.folder_item("Collections", "library_collections", "collections",
                                  id=lib, title=title)] if found else []

    def rows():
        return _row_entries(ctx.client.library_sections(lib), library=lib)

    for part in (collections, rows):
        try:
            entries += part()
        except NotSignedIn:
            raise
        except SiloError as exc:
            # Leave that part out: the A-Z list stays reachable.
            ku.log("library %s: no %s: %s" % (lib, part.__name__, exc), xbmc.LOGWARNING)
    _finish(ctx, entries, "files", category=title)


def _library_collections(client, library_id):
    """The collections on a library's Collections tab, in the order Silo shows them."""
    tab = client.library_collections(library_id)
    shelves = list(tab.get("groups") or [])
    if tab.get("ungrouped"):
        shelves.append(tab["ungrouped"])
    if not shelves:
        # A server without collection groups lists only its own collections.
        return [dict(c, source="library") for c in tab.get("collections") or []]
    shelves.sort(key=lambda shelf: shelf.get("sort_order") or 0)
    # Cards don't say whose they are: people's own collections come in a group of that kind.
    return [dict(c, source="user" if shelf.get("kind") == "user_collections" else "library")
            for shelf in shelves for c in shelf.get("collections") or []]


def library_collections(ctx):
    entries = [_collection_entry(ctx, c) for c in _library_collections(ctx.client, ctx.p("id"))]
    title = ctx.p("title")
    _finish(ctx, entries, "videos", category="%s - Collections" % title if title else "Collections")


def together(client, *calls):
    """The answers of independent reads from Silo, asked at the same time."""
    if client._expiring():
        client.refresh()        # once, before the parallel requests
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=len(calls)) as pool:
        return [f.result() for f in [pool.submit(c) for c in calls]]


def _series(client, sid, size):
    """A show's details, or {} when they can't be read."""
    try:
        return client.item(sid, image_size=size)
    except SiloError:
        return {}


def seasons(ctx):
    sid = ctx.p("id")
    size = ku.image_size()
    lst = ctx.client.seasons(sid, image_size=size)
    if len(lst) == 1 and lst[0].get("season_number") is not None:
        ctx.params.update(series=sid, season=str(lst[0]["season_number"]))
        return episodes(ctx)
    averages, series = together(ctx.client, lambda: season_ratings(ctx.client, sid, lst),
                                lambda: _series(ctx.client, sid, size))
    for s in lst:
        s["type"] = "season"
        s["series_id"] = sid
        if averages.get(s.get("season_number")):
            s["_season_ratings"] = averages[s.get("season_number")]
        s.setdefault("series_title", series.get("title"))
        if not s.get("poster_url"):
            s["poster_url"] = series.get("poster_url")
        s.setdefault("backdrop_url", series.get("backdrop_url"))
        s.setdefault("overview", series.get("overview") if not s.get("overview") else s["overview"])
        s["_series"] = series
    entries = _entries(ctx, lst, show_series=False)
    _finish(ctx, entries, "seasons", category=series.get("title"))


def season_ratings(client, sid, seasons, workers=6):
    """{season number: {"imdb": average, "tmdb": average}} of its episodes'
    ratings (Silo rates episodes, not seasons). One request per season, in
    parallel; skipped for shows with very many seasons."""
    numbers = [s.get("season_number") for s in seasons if s.get("season_number") is not None]
    if not numbers or len(numbers) > 40:
        return {}
    try:
        if client._expiring():
            client.refresh()
    except Exception:  # noqa: BLE001
        return {}
    from concurrent.futures import ThreadPoolExecutor

    def one(n):
        try:
            eps = client.episodes(sid, n, image_size="small")
        except Exception:  # noqa: BLE001 - a season without an average is fine
            return n, {}
        sums = {}
        for e in eps:
            for key, v in items.source_scores(e).items():
                sums.setdefault(key, []).append(v)
        return n, {k: sum(v) / len(v) for k, v in sums.items()}

    with ThreadPoolExecutor(max_workers=workers) as pool:
        return {n: avg for n, avg in pool.map(one, numbers) if avg}


def episodes(ctx):
    sid, season = ctx.p("series"), ctx.p("season")
    size = ku.image_size()
    lst, series = together(ctx.client, lambda: ctx.client.episodes(sid, season, image_size=size),
                           lambda: _series(ctx.client, sid, size))
    for e in lst:
        e["type"] = "episode"
        e.setdefault("series_id", sid)
        e.setdefault("series_title", series.get("title"))
        e.setdefault("series_poster_url", series.get("poster_url"))
        e.setdefault("series_backdrop_url", series.get("backdrop_url"))
        if series.get("genres"):
            e.setdefault("genres", series["genres"])
        e["_series"] = series
    entries = _entries(ctx, lst, show_series=False)
    xbmcplugin.addSortMethod(ctx.handle, xbmcplugin.SORT_METHOD_EPISODE)
    title = series.get("title")
    _finish(ctx, entries, "episodes", category=("%s - Season %s" % (title, season)) if title else None)


def boxset(ctx):
    data = ctx.client.get("/catalog/items/%s/box-set" % ctx.p("id"), image_size=ku.image_size()) or {}
    lst = data.get("items") or data.get("members") or []
    _finish(ctx, _entries(ctx, lst), _content_for(lst), category=data.get("title"))


def _personal_list(ctx, action, title):
    """Favorites / Watchlist through the catalog, which can sort them."""
    sort = list_sort(action)
    data = ctx.client.catalog(source=action, sort=sort, cursor=ctx.p("cursor"), limit=ku.page_size(),
                              image_size=ku.image_size())
    lst = data.get("items") or []
    entries = []
    if not ctx.p("cursor"):
        entries.append(_sort_entry(sort, target=action))
    entries += _entries(ctx, lst)
    page = data.get("page") or {}
    content = _page_content(ctx, lst)
    if page.get("has_more") and page.get("next_cursor"):
        entries.append(items.next_page(action, cursor=page["next_cursor"], content=content))
    if not lst:
        li_url, li, folder = items.folder_item("Your %s is empty" % title, "root")
        entries.append((li_url, li, folder))
    _finish(ctx, entries, content, category="%s - %s" % (title, sort_label(sort)))


# ------------------------------------------------------------------ sorting
SORTS = [
    ("Date added (newest first)", "-added_at"),
    ("Date added (oldest first)", "added_at"),
    ("Title A-Z", "title"),
    ("Title Z-A", "-title"),
    ("Release date (newest first)", "-release_date"),
    ("Release date (oldest first)", "release_date"),
    ("Running time (shortest first)", "runtime"),
    ("Running time (longest first)", "-runtime"),
]


def _row_title(item):
    """Without a leading The/A/An, as Kodi sorts. Episodes by show, season and number."""
    title = (item.get("series_title") or item.get("title") or "").lower()
    for article in ("the ", "a ", "an "):
        if title.startswith(article):
            title = title[len(article):]
            break
    return (title, item.get("season_number") or 0, item.get("episode_number") or 0) if title else None


# What each sort goes by on a row's cards, and None for a card without it.
ROW_SORT_VALUES = {
    "added_at": lambda i: i.get("added_at"),
    "title": _row_title,
    "release_date": lambda i: i.get("release_date") or i.get("air_date") or i.get("first_air_date")
    or (str(i["year"]) if i.get("year") else None),
    "runtime": lambda i: i.get("runtime"),
}


def sort_row(lst, sort):
    """A row's titles by one of SORTS; "" keeps Silo's order. Titles without
    the value go last, in Silo's order."""
    if not sort:
        return lst
    value = ROW_SORT_VALUES[sort.lstrip("-")]
    have = sorted((i for i in lst if value(i)), key=value, reverse=sort.startswith("-"))
    return have + [i for i in lst if not value(i)]


LIST_SORT_SETTING = {"watchlist": "watchlist_sort", "favorites": "favorites_sort"}


def list_sort(which):
    idx = ku.setting_int(LIST_SORT_SETTING[which], 0)
    return SORTS[idx][1] if 0 <= idx < len(SORTS) else SORTS[0][1]


def sort_label(sort):
    for label, key in SORTS:
        if key == sort:
            return label
    return "Default order"


def _sort_entry(current, target, **params):
    li_url, li, folder = items.folder_item("[B]Sort:[/B] %s" % sort_label(current), "sort",
                                           "DefaultIconInfo.png", "Change the order of this list.",
                                           target=target, current=current, **params)
    li.setProperty("SpecialSort", "top")
    return li_url, li, folder


def choose_sort(ctx):
    current = ctx.p("current") or ""
    target = ctx.p("target")
    sorts = SORTS
    if target == "section":
        fields = (ctx.p("fields") or "").split(",")
        sorts = [(sort_label(""), "")] + [s for s in SORTS if s[1].lstrip("-") in fields]
    keys = [k for _, k in sorts]
    pre = keys.index(current) if current in keys else 0
    idx = xbmcgui.Dialog().select("Sort by", [label for label, _ in sorts], preselect=pre)
    if idx < 0:
        return
    if target == "section":
        from granary import mainmenu
        mainmenu.set_row_sort(ctx.p("row"), keys[idx])
        xbmc.executebuiltin("Container.Refresh")
        return
    if target in LIST_SORT_SETTING:
        ku.set_setting(LIST_SORT_SETTING[target], str(idx))
        new_url = items.url(action=target)
    else:
        params = {k: v for k, v in ctx.params.items() if k not in ("action", "target", "current", "cursor")}
        params["sort"] = SORTS[idx][1]
        new_url = items.url(action="catalog", **params)
    xbmc.executebuiltin("Container.Update(%s,replace)" % new_url)


def favorites(ctx):
    _personal_list(ctx, "favorites", "Favorites")


def watchlist(ctx):
    _personal_list(ctx, "watchlist", "Watchlist")


def search(ctx):
    query = ctx.p("q")
    if not query:
        # Ask, then open the results under an address that holds the query:
        # a refresh (after Mark as watched etc.) or coming back to the list
        # then reloads the results instead of asking again.
        query = xbmcgui.Dialog().input("Search Silo")
        xbmcplugin.endOfDirectory(ctx.handle, succeeded=False)
        if query:
            xbmc.executebuiltin("Container.Update(%s)" % items.url(action="search", q=query))
        return
    data = ctx.client.catalog(q=query, limit=ku.page_size(), image_size=ku.image_size())
    lst = [i for i in data.get("items") or [] if i.get("type") in items.SUPPORTED]
    entries = _entries(ctx, lst)
    if not entries:
        ku.notify("No results for \"%s\"" % query)
    _finish(ctx, entries, _content_for(lst), category="Search: %s" % query)


# ------------------------------------------------------------------ calendar
def calendar(ctx):
    import datetime
    from granary import agenda
    try:
        entries, first, last, label = agenda.listing(ctx.client, ctx.p("start"))
    except Exception as exc:  # noqa: BLE001
        # Keep the Show: line so another list can be chosen: the choice is
        # saved, and an error page alone would lock the calendar.
        import traceback
        ku.log("calendar failed: %s" % traceback.format_exc(), xbmc.LOGWARNING)
        first = agenda.start_date(ctx.p("start"))
        last = first + datetime.timedelta(days=agenda.DAYS - 1)
        label = agenda.current_filter()[0]
        reason = exc.friendly if isinstance(exc, SiloError) else "unexpected reply (see the log)"
        entries = [items.folder_item("Couldn't load this list: %s" % reason, "calendar", "calendar",
                                     start=first.isoformat())]
    head = items.folder_item("[B]Show:[/B] %s" % label, "calendar_filter", "sort",
                             "Choose which shows and films the calendar lists.")
    head[1].setProperty("SpecialSort", "top")
    earlier = items.folder_item("[B]« Earlier[/B]", "calendar", "calendar",
                                start=(first - datetime.timedelta(days=agenda.DAYS)).isoformat())
    earlier[1].setProperty("SpecialSort", "top")
    if not entries:
        entries = [items.folder_item("Nothing on the calendar from %s to %s" % (
            first.strftime("%d %b"), last.strftime("%d %b")), "calendar", "calendar", start=first.isoformat())]
    later = items.next_page("calendar", label="Later",
                            start=(first + datetime.timedelta(days=agenda.DAYS)).isoformat())
    _finish(ctx, [head, earlier] + entries + [later], "videos",
            category="Calendar - %s" % label)


def choose_calendar_filter():
    from granary import agenda
    idx = xbmcgui.Dialog().select("Calendar shows", [lbl for lbl, _ in agenda.FILTERS],
                                  preselect=ku.setting_int("calendar_filter", 0))
    if idx >= 0:
        ku.set_setting("calendar_filter", str(idx))
        xbmc.executebuiltin("Container.Refresh")


# ------------------------------------------------------------------ downloads
def downloads_list(ctx):
    from granary import downloads
    entries = []
    rows = sorted(downloads.Index().read().values(), key=lambda e: -float(e.get("added") or 0))
    for e in rows:
        built = items.build(dict(e.get("item") or {}, content_id=e.get("play_id")), ctx.client, cc=False)
        if not built:
            continue
        _, li, _ = built
        status = downloads.status_text(e)
        if status:
            li.setLabel("%s  [COLOR FFB8B0A0][LIGHT]%s[/LIGHT][/COLOR]" % (li.getLabel(), status))
            li.getVideoInfoTag().setTitle("%s  [COLOR FFB8B0A0][LIGHT]%s[/LIGHT][/COLOR]" % (
                e.get("title") or "", status))
        plot = " · ".join(x for x in (e.get("version"), downloads.QUALITY_NAMES.get(e.get("quality"))
                                      or "Converted (%s)" % e.get("quality")) if x)
        tag = li.getVideoInfoTag()
        tag.setPlot("%s\n\n%s" % (plot, (e.get("item") or {}).get("overview") or ""))
        menu = [("Delete download", items.run_plugin(action="download_delete", id=e["id"])),
                ("Refresh", "Container.Refresh")]
        li.addContextMenuItems(menu, replaceItems=True)
        if e.get("status") == downloads.DONE:
            li.setProperty("IsPlayable", "true")
            entries.append((items.url(action="play_download", id=e["id"]), li, False))
        else:
            li.setProperty("IsPlayable", "false")
            entries.append((items.url(action="downloads"), li, False))
    if not entries:
        entries.append(items.folder_item("No downloads yet: choose Download... in a film's or episode's menu",
                                         "downloads", "downloads"))
    _finish(ctx, entries, "videos", category="Downloads")


# ------------------------------------------------------------------ actions (RunPlugin)
def set_flag(ctx, kind):
    cid, on = ctx.p("id"), ctx.p("on") == "1"
    fn = {"favorite": ctx.client.set_favorite, "watchlist": ctx.client.set_watchlist,
          "watched": ctx.client.set_watched}[kind]
    fn(cid, on)
    names = {"favorite": ("Added to Favorites", "Removed from Favorites"),
             "watchlist": ("Added to Watchlist", "Removed from Watchlist"),
             "watched": ("Marked as watched", "Marked as unwatched")}
    ku.notify(names[kind][0 if on else 1])
    xbmc.executebuiltin("Container.Refresh")


def play_download(ctx):
    from granary import downloads
    downloads.play(ctx.handle, ctx.client, ctx.p("id"), kodi_resume=ctx.kodi_resume)


def play(ctx):
    from granary import player
    player.play(ctx.handle, ctx.p("id"), ask=ctx.p("ask") == "1", start=ctx.p("start"),
                kodi_resume=ctx.kodi_resume, auto=ctx.p("auto") == "1", file_id=ctx.p("file"),
                audio=ctx.p("audio"), subs=ctx.p("subs"))


ROUTES = {
    None: root, "root": root, "home": home, "section": section, "section_type": section_type,
    "movies_menu": movies_menu, "shows_menu": shows_menu, "catalog": catalog, "genres": genres,
    "libraries": libraries, "library": library_menu, "library_collections": library_collections,
    "seasons": seasons, "episodes": episodes, "boxset": boxset,
    "favorites": favorites, "watchlist": watchlist, "search": search, "play": play,
    "calendar": calendar, "downloads": downloads_list, "play_download": play_download,
    "trakt": lambda ctx: _traktui().menu(ctx), "trakt_lists": lambda ctx: _traktui().lists(ctx),
    "trakt_list": lambda ctx: _traktui().list_items(ctx),
    "trakt_calendar": lambda ctx: _traktcalendar().show(ctx),
}


def _traktui():
    from granary import traktui
    return traktui


def _traktcalendar():
    from granary import traktcalendar
    return traktcalendar


TRAKT_DIALOGS = ("trakt_signin", "trakt_signout", "trakt_missing", "trakt_request", "trakt_reload", "trakt_info",
                 "trakt_sort", "trakt_calendar_filter")


def trakt_dialog(ctx, action):
    from granary import trakt
    tu = _traktui()
    try:
        if action == "trakt_signin":
            if tu.sign_in():
                xbmc.executebuiltin("Container.Refresh")
        elif action == "trakt_signout":
            tu.sign_out()
            xbmc.executebuiltin("Container.Refresh")
        elif action == "trakt_missing":
            tu.missing(ctx)
        elif action == "trakt_request":
            tu.request_on_silo(ctx.client, ctx.params)
        elif action == "trakt_reload":
            tu.reload()
        elif action == "trakt_sort":
            tu.choose_sort(ctx)
        elif action == "trakt_calendar_filter":
            _traktcalendar().choose_filter()
        elif action == "trakt_info":
            tu.not_configured_dialog()
    except trakt.NotConfigured:
        tu.not_configured_dialog()
    except trakt.TraktError as exc:
        ku.error(exc.friendly)

PARENTAL_DIALOGS = ("parental_limits", "parental_pin", "parental_home")

# With a parental PIN set, these ask for it first.
PIN_GUARDED = {"login": "sign in", "logout": "sign out", "server": "switch servers"}

NO_LISTING = ("play", "play_download", "favorite", "watchlist_set", "watched")


def run(argv):
    ku.hold_settings()
    try:
        _run(argv)
    finally:
        ku.release_settings()


def _run(argv):
    ctx = Ctx(argv)
    action = ctx.p("action")
    ku.debug("route %s %s" % (action, ctx.params))

    # Menu entries that open dialogs: close the (empty) listing first.
    if action in ("login", "logout", "profile", "settings", "sort", "report", "debug_off",
                  "check_updates", "calendar_filter", "download", "download_delete", "server",
                  "menu_hide", "menu_restore", "menu_move", "menu_order", "menu_row_add",
                  "menu_row_remove", "connect_phone") + TRAKT_DIALOGS + PARENTAL_DIALOGS:
        ku.release_settings()       # these can wait on the viewer, and change settings
        _end_if_listing(ctx)
        try:
            dialog_action(ctx, action)
        finally:
            back = ctx.p("back")
            if back is not None and back.isdigit():
                ku.reopen_settings(int(back))     # started from a Settings button: back there
        return

    if action in NO_LISTING:
        ku.release_settings()
    try:
        if action in ("favorite", "watched"):
            return set_flag(ctx, action)
        if action == "watchlist_set":
            return set_flag(ctx, "watchlist")
        if action not in (None, "root") and not ctx.client.state.signed_in:
            raise NotSignedIn()
        if ctx.client.state.signed_in and not ctx.client.state.has_profile and action not in (None, "root"):
            ku.release_settings()
            if not signin.choose_profile(ctx.client):
                raise NotSignedIn()
        ROUTES.get(action, root)(ctx)
    except NotSignedIn:
        ku.release_settings()
        ku.notify("Please sign in to Silo")
        if action == "play":
            xbmcplugin.setResolvedUrl(ctx.handle, False, xbmcgui.ListItem(offscreen=True))
        elif ctx.handle >= 0:
            xbmcplugin.endOfDirectory(ctx.handle, succeeded=False)
        if signin.login():
            xbmc.executebuiltin("Container.Update(plugin://plugin.video.granary/,replace)")
    except Exception as exc:  # noqa: BLE001 - Trakt errors in Trakt lists
        from granary import trakt
        if not isinstance(exc, (trakt.TraktError, trakt.NotConfigured, SiloError)):
            raise
        ku.error(exc.friendly if hasattr(exc, "friendly") else "Trakt isn't set up in this version of Granary")
        if action == "play":
            xbmcplugin.setResolvedUrl(ctx.handle, False, xbmcgui.ListItem(offscreen=True))
        elif ctx.handle >= 0 and action not in NO_LISTING:
            xbmcplugin.endOfDirectory(ctx.handle, succeeded=False)


def dialog_action(ctx, action):
    """The menu entries and Settings buttons that open dialogs."""
    if action in TRAKT_DIALOGS:
        return trakt_dialog(ctx, action)
    from granary import parental
    if action in PIN_GUARDED and not parental.check_pin(PIN_GUARDED[action]):
        return
    if action == "parental_limits":
        return parental.set_limits()
    if action == "parental_pin":
        return parental.manage_pin()
    if action == "parental_home":
        return parental.choose_home()
    if action == "report":
        from granary import report
        report.run()
    elif action == "check_updates":
        xbmc.executebuiltin("UpdateAddonRepos")
        ku.notify("Checking for Granary updates... Kodi installs a new version by itself.")
    elif action == "debug_off":
        from granary import report
        report.turn_off_debug()
    elif action == "sort":
        choose_sort(ctx)
    elif action == "menu_hide":
        menu_hide(ctx.p("key"))
    elif action == "menu_restore":
        menu_restore()
    elif action in ("menu_move", "menu_order"):
        from granary import mainmenu
        if not ctx.client.state.signed_in:
            ku.notify("Please sign in to Silo")
        elif action == "menu_move":
            mainmenu.move(ctx.p("key"), _menu_names(ctx))
        else:
            mainmenu.arrange(_menu_names(ctx))
    elif action == "menu_row_add":
        from granary import mainmenu
        mainmenu.add_row(ctx.client.state.get("profile_id"), ctx.p("id"), ctx.p("title"), ctx.p("type"))
    elif action == "menu_row_remove":
        from granary import mainmenu
        mainmenu.remove_row(ctx.client.state.get("profile_id"), ctx.p("id"))
    elif action == "server":
        from granary import servers
        servers.choose()
    elif action == "connect_phone":
        from granary import remote
        remote.connect_phone()
    elif action == "calendar_filter":
        choose_calendar_filter()
    elif action == "download":
        from granary import downloads
        downloads.add(ctx.client, ctx.p("id"))
    elif action == "download_delete":
        from granary import downloads
        downloads.delete(ctx.client, ctx.p("id"))
        xbmc.executebuiltin("Container.Refresh")
    elif action == "login":
        signin.login()
    elif action == "logout":
        signin.logout()
    elif action == "profile":
        signin.switch_profile()
    else:
        ku.addon().openSettings()


def _end_if_listing(ctx):
    if ctx.handle >= 0:
        xbmcplugin.endOfDirectory(ctx.handle, succeeded=False)
