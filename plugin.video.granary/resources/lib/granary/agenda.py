"""Calendar: episodes airing and films coming out at home, from Silo's
/calendar. Each row is one airing or release, prefixed with its day."""

import datetime
import time
import traceback

import xbmc
import xbmcgui

from granary import items
from granary import kodiutils as ku

DAYS = 14          # one page; Silo allows at most 31 days per request
FILTERS = [        # (label, Silo filter)
    ("Everything", "all"),
    ("Shows I follow", "following"),
    ("My Favorites", "favorites"),
    ("My Watchlist", "watchlist"),
    ("Popular", "popular"),
    ("Trending", "trending"),
]
BADGES = {"series_premiere": "Series premiere", "season_premiere": "Season premiere", "finale": "Finale",
          "digital": "Digital release", "physical": "Disc release", "cinema": "In cinemas"}


def current_filter():
    idx = ku.setting_int("calendar_filter", 0)
    return FILTERS[idx] if 0 <= idx < len(FILTERS) else FILTERS[0]


def timezone_name():
    """The IANA zone the days are counted in. Kodi's own setting where it has
    one (Linux), else a fixed offset from the system clock (Etc/GMT-10 for
    UTC+10; the sign is inverted in these names). None means UTC."""
    tz = ku.jsonrpc("Settings.GetSettingValue", setting="locale.timezone") or {}
    name = tz.get("value") if isinstance(tz, dict) else None
    if name and "/" in name:
        return name
    offset = time.localtime().tm_gmtoff or 0
    if offset == 0:
        return "UTC"
    if offset % 3600:
        return None
    hours = offset // 3600
    return "Etc/GMT%+d" % -hours


def _date(value):
    """A date from YYYY-MM-DD (or a longer timestamp); None when unreadable."""
    try:
        return datetime.date(*[int(x) for x in str(value)[:10].split("-")])
    except (TypeError, ValueError):
        return None


def _int(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def day_label(iso_day, today):
    d = _date(iso_day)
    if d is None:
        return ""
    delta = (d - today).days
    if delta == 0:
        return "Today"
    if delta == 1:
        return "Tomorrow"
    if delta == -1:
        return "Yesterday"
    return d.strftime("%a %d %b").replace(" 0", " ")


def local_time(event):
    """HH:MM of the airing on this device's clock, when Silo knows the instant."""
    at = event.get("air_at")
    if not at or not isinstance(at, str):
        return ""
    try:
        # Not strptime: in Kodi it breaks from the second time an add-on runs
        # ("'NoneType' object is not callable"), and the row with it.
        stamp = datetime.datetime(*[int(at[a:b]) for a, b in ((0, 4), (5, 7), (8, 10), (11, 13), (14, 16))])
        if at.endswith("Z") or at[19:].startswith("+00"):
            stamp = stamp.replace(tzinfo=datetime.timezone.utc).astimezone()
        return stamp.strftime("%H:%M")
    except (ValueError, OverflowError, OSError):
        return ""


def event_label(ev, today):
    day = day_label(ev.get("local_air_date") or ev.get("air_date") or "", today)
    when = " ".join(x for x in (day, local_time(ev)) if x)
    title = str(ev.get("title") or "?")
    if ev.get("type") != "movie":
        s, e = _int(ev.get("season_number")), _int(ev.get("episode_number"))
        code = "S%02dE%02d" % (s, e) if s is not None and e is not None else ""
        title = " · ".join(x for x in (title, code, str(ev.get("episode_title") or "")) if x)
    badges = [BADGES[b] for b in ev.get("badges") or [] if b in BADGES]
    label = "[B]%s[/B]   %s" % (when, title) if when else title
    if badges:
        label += "  [COLOR FFB8B0A0][LIGHT]%s[/LIGHT][/COLOR]" % ", ".join(badges)
    return label


def details(client, events, workers=6):
    """Full catalog details of the events' titles, by content id, fetched in
    parallel: the calendar itself only sends a title, date and poster, and
    these give the info panel its plot, studio, quality flags and so on.
    Titles that can't be read (not in the library yet) are left out."""
    ids = []
    for ev in events:
        cid = ev.get("content_id")
        if cid and cid not in ids:
            ids.append(cid)
    if not ids:
        return {}
    try:
        if client._expiring():
            client.refresh()        # once, before the parallel requests
    except Exception:  # noqa: BLE001
        return {}
    from concurrent.futures import ThreadPoolExecutor
    size = ku.image_size()

    def one(cid):
        try:
            return cid, client.item(cid, image_size=size)
        except Exception:  # noqa: BLE001
            return cid, None

    with ThreadPoolExecutor(max_workers=workers) as pool:
        return {cid: d for cid, d in pool.map(one, ids) if d}


def entry(ev, client, today, detail=None):
    """(url, ListItem, is_folder) for one calendar event."""
    label = event_label(ev, today)
    if detail:
        built = _from_detail(ev, client, detail, label)
        if built:
            return built
    li = xbmcgui.ListItem(label, offscreen=True)
    tag = li.getVideoInfoTag()
    poster = client.absolute(ev.get("poster_url") or "")
    if poster:
        li.setArt({"poster": poster, "thumb": poster, "icon": poster})
    aired = _date(ev.get("air_date"))
    aired = aired.isoformat() if aired else ""
    if ev.get("type") == "movie":
        tag.setMediaType("movie")
        # Kodi lists the title rather than the label: keep the day on it.
        tag.setTitle(label)
        if aired:
            tag.setPremiered(aired)
        if not ev.get("content_id"):
            return items.url(action="calendar"), li, True
        if ev.get("watched"):
            tag.setPlaycount(1)
        li.setProperty("IsPlayable", "true")
        return items.url(action="play", id=ev.get("content_id")), li, False
    tag.setMediaType("episode")
    tag.setTvShowTitle(ev.get("title") or "")
    tag.setTitle(label)
    if _int(ev.get("season_number")) is not None:
        tag.setSeason(_int(ev["season_number"]))
    if _int(ev.get("episode_number")) is not None:
        tag.setEpisode(_int(ev["episode_number"]))
    if aired:
        tag.setFirstAired(aired)
    if ev.get("watched"):
        tag.setPlaycount(1)
    # The show's seasons: the episode may not be in the library yet.
    series = ev.get("series_id") or ev.get("content_id")
    if not series:
        return items.url(action="calendar"), li, True
    return items.url(action="seasons", id=series), li, True


def _from_detail(ev, client, detail, label):
    """The library item, as the Movies and TV lists show it, under the
    calendar's label. A film plays; an episode opens its show."""
    built = items.build(detail, client)
    if not built:
        return None
    url, li, folder = built
    li.setLabel(label)
    li.getVideoInfoTag().setTitle(label)   # Kodi lists the title, not the label
    if ev.get("type") == "movie" or detail.get("type") == "movie":
        return url, li, folder
    series = ev.get("series_id") or detail.get("series_id")
    if not series:
        return url, li, folder
    li.setProperty("IsPlayable", "false")
    return items.url(action="seasons", id=series), li, True


def safe_entry(ev, client, today, detail=None):
    """entry(), or a plain line when an event has a shape Granary doesn't
    expect: one odd event must not take the whole calendar down."""
    try:
        return entry(ev, client, today, detail)
    except Exception:  # noqa: BLE001
        ku.log("calendar event skipped: %r\n%s" % (ev, traceback.format_exc()), xbmc.LOGWARNING)
        title = ev.get("title") if isinstance(ev, dict) else None
        return items.url(action="calendar"), xbmcgui.ListItem(str(title or "?"), offscreen=True), True


def start_date(start):
    return _date(start) or datetime.date.today()


def listing(client, start=None):
    """Entries for the window starting at `start` (YYYY-MM-DD, default today)."""
    today = datetime.date.today()
    first = start_date(start)
    last = first + datetime.timedelta(days=DAYS - 1)
    label, key = current_filter()
    data = client.calendar(first.isoformat(), last.isoformat(), key, timezone_name())
    events = []
    for day in (data.get("events") if isinstance(data, dict) else None) or []:
        if not isinstance(day, dict):
            continue
        for ev in day.get("items") or []:
            if not isinstance(ev, dict):
                continue
            if not ev.get("local_air_date"):
                ev["local_air_date"] = day.get("date")
            events.append(ev)
    try:
        info = details(client, events)
    except Exception as exc:  # noqa: BLE001
        ku.log("calendar details: %s" % exc)
        info = {}
    out = [safe_entry(ev, client, today, info.get(ev.get("content_id"))) for ev in events]
    return out, first, last, label
