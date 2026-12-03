"""Build Kodi ListItems from Silo catalog items."""

from urllib.parse import urlencode

import xbmcgui

PLUGIN = "plugin://plugin.video.granary/"

PLAYABLE = ("movie", "episode", "extra", "video")
FOLDERS = ("series", "season", "collection", "box_set", "boxset")
SUPPORTED = PLAYABLE + FOLDERS

MEDIA_TYPE = {"movie": "movie", "episode": "episode", "series": "tvshow", "season": "season",
              "collection": "set", "box_set": "set", "boxset": "set", "extra": "video", "video": "video"}


def url(**params):
    return PLUGIN + "?" + urlencode({k: v for k, v in params.items() if v is not None})


def run_plugin(**params):
    return "RunPlugin(%s)" % url(**params)


# Kodi's stock icons → Granary's own (resources/media/menu, drawn by tools/make_art.py).
# Also what Kodi shows when a Granary menu is added to Kodi's Favourites.
MENU_ICONS = {
    "DefaultAddonVideo.png": "home", "DefaultInProgressShows.png": "continue",
    "DefaultMovies.png": "movies", "DefaultTVShows.png": "tv", "DefaultFavourites.png": "favorites",
    "DefaultPlaylist.png": "watchlist", "DefaultVideoPlaylists.png": "libraries",
    "DefaultAddonsSearch.png": "search", "DefaultUser.png": "profile", "DefaultAddonProgram.png": "settings",
    "DefaultIconWarning.png": "report", "DefaultRecentlyAddedMovies.png": "recent",
    "DefaultRecentlyAddedEpisodes.png": "recent", "DefaultGenre.png": "genres", "DefaultIconInfo.png": "sort",
}


def menu_icon(icon):
    from granary import kodiutils as ku
    name = icon if icon in MENU_ICONS.values() or icon in ("signin", "unwatched", "nextup") else MENU_ICONS.get(icon or "")
    return ku.media_path("menu/%s.png" % name) if name else (icon or "DefaultFolder.png")


def folder_item(label, action, icon=None, plot=None, **params):
    from granary import kodiutils as ku
    li = xbmcgui.ListItem(label, offscreen=True)
    icon = menu_icon(icon)
    art = {"icon": icon, "thumb": icon, "fanart": ku.media_path("fanart.jpg")}
    li.setArt(art)
    if plot:
        li.getVideoInfoTag().setPlot(plot)
    return url(action=action, **params), li, True


def _state(item):
    us = item.get("user_state") or {}
    ud = item.get("user_data") or {}
    return {
        "played": bool(us.get("played") or ud.get("played")),
        "favorite": bool(us.get("is_favorite")),
        "watchlist": bool(us.get("in_watchlist")),
        "position": item.get("position_seconds") or ud.get("position_seconds") or 0,
        "duration": item.get("duration_seconds") or ud.get("duration_seconds") or 0,
        "unplayed": ud.get("unplayed_count"),
        "watched": ud.get("watched_count"),
    }


def _year(item):
    y = item.get("year")
    if y:
        return int(y)
    d = item.get("release_date") or item.get("air_date") or item.get("first_air_date") or ""
    return int(d[:4]) if d[:4].isdigit() else 0


def label_for(item, show_series=False):
    t = item.get("type")
    title = item.get("title") or item.get("name") or "?"
    if t == "episode":
        s, e = item.get("season_number"), item.get("episode_number")
        prefix = ""
        if s is not None and e is not None:
            prefix = "%dx%02d. " % (int(s), int(e))
        elif e is not None:
            prefix = "%d. " % int(e)
        label = prefix + title
        if show_series and item.get("series_title"):
            label = "%s - %s" % (item["series_title"], label)
        return label
    y = _year(item)
    if t == "movie" and y:
        return "%s (%d)" % (title, y)
    return title


def context_menu(item):
    cid = item.get("content_id")
    t = item.get("type")
    st = _state(item)
    menu = []
    if t in PLAYABLE:
        menu.append(("Play edition / version...", "PlayMedia(%s)" % url(action="play", id=cid, ask="1")))
        if st["position"]:
            menu.append(("Play from beginning", "PlayMedia(%s)" % url(action="play", id=cid, start="0")))
    if t in ("movie", "series", "episode"):
        if st["favorite"]:
            menu.append(("Remove from Silo Favorites", run_plugin(action="favorite", id=cid, on="0")))
        else:
            menu.append(("Add to Silo Favorites", run_plugin(action="favorite", id=cid, on="1")))
    if t in ("movie", "series"):
        if st["watchlist"]:
            menu.append(("Remove from Silo Watchlist", run_plugin(action="watchlist_set", id=cid, on="0")))
        else:
            menu.append(("Add to Silo Watchlist", run_plugin(action="watchlist_set", id=cid, on="1")))
    if t in ("movie", "episode", "series", "season"):
        if st["played"]:
            menu.append(("Mark as unwatched", run_plugin(action="watched", id=cid, on="0")))
        else:
            menu.append(("Mark as watched", run_plugin(action="watched", id=cid, on="1")))
    if t == "episode" and item.get("series_id"):
        menu.append(("Go to series", "Container.Update(%s)" % url(action="seasons", id=item["series_id"])))
    menu.append(("Refresh", "Container.Refresh"))
    return menu


def has_subtitles(item):
    """Silo's list data sets overlay_summary.multi_sub when the title's file
    has any subtitle track, embedded or external (despite the name)."""
    return bool((item.get("overlay_summary") or {}).get("multi_sub"))


CC_MARK = "  [COLOR FFB8B0A0][LIGHT]CC[/LIGHT][/COLOR]"


def build(item, client, show_series=False, extra_plot=None, cc=True):
    """Returns (url, ListItem, is_folder) or None for unsupported types.
    cc=False leaves the CC mark off the label (the item being played)."""
    from granary import kodiutils as ku
    t = item.get("type") or ""
    if t not in SUPPORTED:
        return None
    cid = item.get("content_id")
    label = label_for(item, show_series)
    title = item.get("title") or ""
    # Kodi's list views show the title (not our label) for films and
    # episodes, so the mark goes on both.
    if cc and t in PLAYABLE and has_subtitles(item) and ku.setting_bool("show_cc"):
        label += CC_MARK
        title += CC_MARK
    li = xbmcgui.ListItem(label, offscreen=True)
    tag = li.getVideoInfoTag()
    tag.setMediaType(MEDIA_TYPE.get(t, "video"))
    tag.setTitle(title)
    plot = item.get("overview") or ""
    if extra_plot:
        plot = (extra_plot + "\n\n" + plot).strip()
    if plot:
        tag.setPlot(plot)
    if item.get("tagline"):
        tag.setTagLine(item["tagline"])
    y = _year(item)
    if y:
        tag.setYear(y)
    date = item.get("release_date") or item.get("air_date") or item.get("first_air_date")
    if date and len(date) >= 10:
        tag.setPremiered(date[:10])
        if t == "episode":
            tag.setFirstAired(date[:10])
    if item.get("genres"):
        tag.setGenres(list(item["genres"]))
    if item.get("studios"):
        tag.setStudios([s if isinstance(s, str) else s.get("name", "") for s in item["studios"]])
    if item.get("content_rating"):
        tag.setMpaa(item["content_rating"])
    rating = item.get("rating_imdb") or item.get("rating_tmdb")
    if rating:
        try:
            tag.setRating(float(rating), 0, "imdb" if item.get("rating_imdb") else "tmdb", True)
        except (TypeError, ValueError):
            pass
    ids = {}
    for k in ("tmdb_id", "imdb_id", "tvdb_id"):
        if item.get(k):
            ids[k.split("_")[0]] = str(item[k])
    if ids:
        tag.setUniqueIDs(ids, "tmdb" if "tmdb" in ids else list(ids)[0])
    if item.get("series_title"):
        tag.setTvShowTitle(item["series_title"])
    elif t == "series":
        tag.setTvShowTitle(item.get("title") or "")
    if item.get("season_number") is not None:
        tag.setSeason(int(item["season_number"]))
    if item.get("episode_number") is not None:
        tag.setEpisode(int(item["episode_number"]))

    st = _state(item)
    dur = st["duration"] or (int(item.get("runtime") or 0) * 60)
    if dur:
        tag.setDuration(int(dur))
    if st["played"]:
        tag.setPlaycount(1)
    if st["position"] and dur and t in PLAYABLE:
        tag.setResumePoint(float(st["position"]), float(dur))

    art = {}
    poster = client.absolute(item.get("poster_url") or item.get("series_poster_url") or "")
    backdrop = client.absolute(item.get("backdrop_url") or item.get("series_backdrop_url") or "")
    still = client.absolute(item.get("still_url") or item.get("thumb_url") or "")
    if poster:
        art["poster"] = poster
        art["thumb"] = poster
    if backdrop:
        art["fanart"] = backdrop
        art["landscape"] = backdrop
    if t == "episode":
        art["thumb"] = still or backdrop or poster
        art.pop("poster", None)
        if item.get("series_backdrop_url"):
            art["fanart"] = client.absolute(item["series_backdrop_url"])
        if item.get("series_poster_url"):
            art["tvshow.poster"] = client.absolute(item["series_poster_url"])
    if item.get("logo_url"):
        art["clearlogo"] = client.absolute(item["logo_url"])
    if art:
        li.setArt(art)

    if t == "series" and st["unplayed"] is not None:
        li.setProperty("UnWatchedEpisodes", str(st["unplayed"]))
        li.setProperty("WatchedEpisodes", str(st["watched"] or 0))

    li.addContextMenuItems(context_menu(item))

    if t in PLAYABLE:
        li.setProperty("IsPlayable", "true")
        return url(action="play", id=cid), li, False
    if t == "series":
        return url(action="seasons", id=cid), li, True
    if t == "season":
        series = item.get("series_id") or item.get("_series_id")
        return url(action="episodes", series=series, season=item.get("season_number")), li, True
    # collections / box sets
    return url(action="boxset", id=cid), li, True


def next_page(action, label="Next page", **params):
    li = xbmcgui.ListItem("[B]%s »[/B]" % label, offscreen=True)
    li.setArt({"icon": "DefaultFolder.png", "thumb": "DefaultFolder.png"})
    li.setProperty("SpecialSort", "bottom")
    return url(action=action, **params), li, True

