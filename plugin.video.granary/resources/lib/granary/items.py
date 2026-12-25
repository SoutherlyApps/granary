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
    name = icon if icon in MENU_ICONS.values() or icon in ("signin", "unwatched", "nextup", "calendar", "downloads", "trakt",
                                                             "collections", "row") else MENU_ICONS.get(icon or "")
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


def _first(*values):
    for v in values:
        if v is not None:
            return v
    return None


def state_of(item):
    return _state(item)


def _state(item):
    us = item.get("user_state") or {}
    ud = item.get("user_data") or {}
    return {
        "played": bool(us.get("played") or ud.get("played")),
        "favorite": bool(us.get("is_favorite")),
        "watchlist": bool(us.get("in_watchlist")),
        "position": item.get("position_seconds") or ud.get("position_seconds") or 0,
        "duration": item.get("duration_seconds") or ud.get("duration_seconds") or 0,
        # Browse cards carry the episode counts in user_state, detail pages
        # and season lists in user_data.
        "unplayed": _first(us.get("unplayed_count"), ud.get("unplayed_count")),
        "watched": _first(us.get("watched_count"), ud.get("watched_count")),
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


# Set by the router from the cached Silo download capability.
OFFER_DOWNLOAD = False
# Set by the router when signed in to Trakt: item -> True for the watched tick.
TRAKT_MARK = None


def context_menu(item):
    cid = item.get("content_id")
    t = item.get("type")
    st = _state(item)
    menu = []
    if t in PLAYABLE:
        menu.append(("Play edition / version...", "PlayMedia(%s)" % url(action="play", id=cid, ask="1")))
        if st["position"]:
            menu.append(("Play from beginning", "PlayMedia(%s)" % url(action="play", id=cid, start="0")))
    if OFFER_DOWNLOAD and t in ("movie", "episode"):
        menu.append(("Download...", run_plugin(action="download", id=cid)))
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


CC_MARK = "  [COLOR FFB8B0A0][LIGHT][CC][/LIGHT][/COLOR]"

# Rotten Tomatoes, from Silo (only when the server's admin shows that source:
# catalog.extra_rating_sources). Plain text, no Rotten Tomatoes artwork.
RT_FRESH = 60
RT_COLOURS = {"critic": ("FFFA4B2A", "FF6DBE45"),      # fresh red, rotten green
              "audience": ("FFF5B819", "FF9AA0A6")}   # liked gold, disliked grey
RT_OFF, RT_TITLE, RT_PLOT, RT_BOTH = 0, 1, 2, 3


def rt_scores(item):
    """(critics, audience) percentages, None where Silo has none."""
    out = []
    for key in ("rating_rt_critic", "rating_rt_audience"):
        try:
            v = item.get(key)
            out.append(int(round(float(v))) if v not in (None, "") else None)
        except (TypeError, ValueError):
            out.append(None)
    return tuple(out)


def _rt(kind, score, text):
    fresh, rotten = RT_COLOURS[kind]
    return "[COLOR %s]%s[/COLOR]" % (fresh if score >= RT_FRESH else rotten, text)


def rt_after_title(critic, audience):
    parts = []
    if critic is not None:
        parts.append(_rt("critic", critic, "%d%%" % critic))
    if audience is not None:
        parts.append(_rt("audience", audience, "%d%%" % audience))
    return "  [LIGHT]%s[/LIGHT]" % " ".join(parts) if parts else ""


def rt_plot_line(critic, audience):
    parts = []
    if critic is not None:
        parts.append(_rt("critic", critic, "RT %d%%" % critic))
    if audience is not None:
        parts.append(_rt("audience", audience, "RT Audience %d%%" % audience))
    return "  \u00b7  ".join(parts)


# IMDb and TMDB ratings, out of 10, from Silo (always on its cards when
# known). Each source has its own switch; where they show is the same
# setting as Rotten Tomatoes.
TEN_SOURCES = (("imdb", "rating_imdb", "IMDb", "FFF5C518"), ("tmdb", "rating_tmdb", "TMDB", "FF01B4E4"))


def _tenth(v):
    """One decimal, halves away from zero (as Silo's own display)."""
    import math
    return "%.1f" % (math.floor(float(v) * 10 + 0.5) / 10.0)


def source_scores(item):
    """{"imdb": 7.8, "tmdb": 7.3} out of 10: films and series carry
    rating_imdb / rating_tmdb, episodes a `ratings` list (0-100 scores),
    seasons the average of their episodes (set by the seasons list)."""
    out = {}
    for key, field, _, _ in TEN_SOURCES:
        v = item.get(field)
        try:
            if v not in (None, "", 0) and 0 < float(v) <= 10:
                out[key] = float(v)
        except (TypeError, ValueError):
            pass
    for r in item.get("ratings") or []:
        key = r.get("source")
        if key in ("imdb", "tmdb") and key not in out:
            try:
                score = float(r.get("score"))
                if 0 < score <= 100:
                    out[key] = score / 10.0
            except (TypeError, ValueError):
                pass
    for key, v in (item.get("_season_ratings") or {}).items():
        out.setdefault(key, v)
    return out


def ten_scores(item):
    """[(name, colour, '7.8')] for the switched-on sources the item has."""
    from granary import kodiutils as ku
    have = source_scores(item)
    out = []
    for key, _, name, colour in TEN_SOURCES:
        if key in have and ku.setting_bool("rating_show_" + key, True):
            out.append((name, colour, _tenth(have[key])))
    return out


def ratings_after_title(critic, audience, tens):
    rt = rt_after_title(critic, audience)
    more = " ".join("[COLOR %s]%s[/COLOR]" % (c, v) for _, c, v in tens)
    if not more:
        return rt
    if rt:
        return rt[:-len("[/LIGHT]")] + " " + more + "[/LIGHT]"
    return "  [LIGHT]%s[/LIGHT]" % more


def ratings_plot_line(critic, audience, tens, average=False):
    parts = [p for p in (rt_plot_line(critic, audience),) if p]
    parts += ["[COLOR %s]%s %s[/COLOR]" % (c, n, v) for n, c, v in tens]
    line = "  \u00b7  ".join(parts)
    return line + ("  (season average)" if average and tens else "")

# Silo's overlay_summary spellings → what Kodi's media flags expect.
RESOLUTIONS = {"2160p": (3840, 2160), "1440p": (2560, 1440), "1080p": (1920, 1080), "1080i": (1920, 1080),
               "720p": (1280, 720), "576p": (720, 576), "576i": (720, 576), "480p": (720, 480), "480i": (720, 480)}
VIDEO_CODECS = {"H.265": "hevc", "H.264": "h264", "AV1": "av1", "VP9": "vp9", "MPEG-4": "mpeg4",
                "MPEG-2": "mpeg2video", "VC-1": "vc1"}
AUDIO_CODECS = {"Atmos": "truehd", "TrueHD": "truehd", "DTS-HD": "dtshd_ma", "DTS": "dca", "EAC3": "eac3",
                "AC3": "ac3", "AAC": "aac", "FLAC": "flac"}
CHANNELS = {"Mono": 1, "Stereo": 2, "5.1": 6, "6.1": 7, "7.1": 8}


def _aspect(text):
    try:
        a, b = (text or "").split(":")
        return round(float(a) / float(b), 2)
    except (ValueError, ZeroDivisionError):
        return 0.0


def _hdr(text):
    text = text or ""
    if text.startswith("DV"):
        return "dolbyvision"
    if text == "HLG":
        return "hlg"
    return "hdr10" if text else ""


def stream_flags(item, duration=0):
    """Kodi stream details from Silo's overlay_summary (the title's best
    file), so skins show resolution / codec / HDR / audio flags for every
    title, not only ones Kodi has already played. None when Silo has none."""
    import xbmc
    ov = item.get("overlay_summary") or {}
    width, height = RESOLUTIONS.get((ov.get("resolution") or "").lower(), (0, 0))
    vcodec = VIDEO_CODECS.get(ov.get("video_codec") or "", "")
    video = None
    if width or vcodec:
        video = xbmc.VideoStreamDetail(width=width, height=height, aspect=_aspect(ov.get("aspect_ratio")),
                                       duration=int(duration or 0), codec=vcodec)
        hdr = _hdr(ov.get("hdr"))
        if hdr and hasattr(video, "setHDRType"):     # Kodi 21+; Kodi 20 has no HDR flag here
            video.setHDRType(hdr)
    acodec = AUDIO_CODECS.get(ov.get("audio") or "", "")
    chan = ov.get("audio_channels") or ""
    channels = CHANNELS.get(chan) or (int(chan[:-2]) if chan.endswith("ch") and chan[:-2].isdigit() else 0)
    audio = xbmc.AudioStreamDetail(channels=channels, codec=acodec) if (acodec or channels) else None
    return video, audio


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
    # episodes, so the marks go on both.
    # Rotten Tomatoes first, then the Trakt mark, then CC.
    critic, audience = rt_scores(item) if t in ("movie", "series") else (None, None)
    if not ku.setting_bool("rating_show_rt", True):
        critic = audience = None
    tens = ten_scores(item) if t in ("movie", "series", "season", "episode") else []
    rt_mode = ku.setting_int("rt_scores", RT_TITLE) if (critic is not None or audience is not None or tens) \
        else RT_OFF
    if cc and rt_mode in (RT_TITLE, RT_BOTH):
        label += ratings_after_title(critic, audience, tens)
        title += ratings_after_title(critic, audience, tens)
    if cc and TRAKT_MARK and t in ("movie", "series", "season", "episode"):
        try:
            if TRAKT_MARK(item):
                from granary.traktwatched import mark
                label += mark()
                title += mark()
        except Exception as exc:  # noqa: BLE001 - the tick is cosmetic; never break a list for it
            ku.log("trakt tick skipped: %s" % exc)
    if cc and t in PLAYABLE and has_subtitles(item) and ku.setting_bool("show_cc"):
        label += CC_MARK
        title += CC_MARK
    li = xbmcgui.ListItem(label, offscreen=True)
    tag = li.getVideoInfoTag()
    tag.setMediaType(MEDIA_TYPE.get(t, "video"))
    tag.setTitle(title)
    plot = item.get("overview") or ""
    if rt_mode in (RT_PLOT, RT_BOTH):
        plot = (ratings_plot_line(critic, audience, tens, t == "season") + "\n\n" + plot).strip()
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
    if item.get("studios") and ku.setting_bool("show_studio"):
        tag.setStudios([s if isinstance(s, str) else s.get("name", "") for s in item["studios"]])
    if item.get("content_rating"):
        tag.setMpaa(item["content_rating"])
    scores = source_scores(item)
    for key in ("imdb", "tmdb"):
        if key in scores:
            # Kodi's own rating, which skins show: IMDb, else TMDB.
            tag.setRating(round(scores[key], 2), 0, key, True)
            break
    # For skins that show Rotten Tomatoes with their own artwork (the
    # names other add-ons use), whatever the setting above.
    rt_critic, rt_audience = rt_scores(item) if t in ("movie", "series") else (None, None)
    for name, score in (("tomatometerallcritics", rt_critic), ("tomatometerallaudience", rt_audience)):
        if score is not None:
            tag.setRating(score / 10.0, 0, name, False)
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
    if cc and t in PLAYABLE and ku.setting_bool("show_flags"):   # the played item gets real ones from Kodi
        try:
            video, audio = stream_flags(item, dur)
            if video:
                tag.addVideoStream(video)
            if audio:
                tag.addAudioStream(audio)
        except Exception as exc:  # noqa: BLE001 - flags are cosmetic; never break a list for them
            ku.log("quality flags skipped: %s" % exc)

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

