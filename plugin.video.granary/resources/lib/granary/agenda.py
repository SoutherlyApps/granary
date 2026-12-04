"""Calendar: episodes airing and films coming out at home, from Silo's
/calendar. Each row is one airing or release, prefixed with its day."""

import datetime
import time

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
          "digital": "Digital release", "physical": "Disc release"}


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


def day_label(iso_day, today):
    d = datetime.date(*[int(x) for x in iso_day.split("-")])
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
    if not at:
        return ""
    try:
        stamp = datetime.datetime.strptime(at[:19], "%Y-%m-%dT%H:%M:%S")
    except ValueError:
        return ""
    if at.endswith("Z") or at[19:].startswith("+00"):
        stamp = stamp.replace(tzinfo=datetime.timezone.utc).astimezone()
    return stamp.strftime("%H:%M")


def event_label(ev, today):
    day = day_label(ev.get("local_air_date") or ev.get("air_date") or "", today)
    when = day + (" " + local_time(ev) if local_time(ev) else "")
    title = ev.get("title") or "?"
    if ev.get("type") in ("episode", "season_premiere"):
        s, e = ev.get("season_number"), ev.get("episode_number")
        code = "S%02dE%02d" % (int(s), int(e)) if s is not None and e is not None else ""
        title = " · ".join(x for x in (title, code, ev.get("episode_title") or "") if x)
    badges = [BADGES[b] for b in ev.get("badges") or [] if b in BADGES]
    label = "[B]%s[/B]   %s" % (when, title)
    if badges:
        label += "  [COLOR FFB8B0A0][LIGHT]%s[/LIGHT][/COLOR]" % ", ".join(badges)
    return label


def entry(ev, client, today):
    """(url, ListItem, is_folder) for one calendar event."""
    label = event_label(ev, today)
    li = xbmcgui.ListItem(label, offscreen=True)
    tag = li.getVideoInfoTag()
    poster = client.absolute(ev.get("poster_url") or "")
    if poster:
        li.setArt({"poster": poster, "thumb": poster, "icon": poster})
    aired = ev.get("air_date") or ""
    if ev.get("type") == "movie":
        tag.setMediaType("movie")
        # Kodi lists the title rather than the label: keep the day on it.
        tag.setTitle(label)
        if aired:
            tag.setPremiered(aired)
        if ev.get("watched"):
            tag.setPlaycount(1)
        li.setProperty("IsPlayable", "true")
        return items.url(action="play", id=ev.get("content_id")), li, False
    tag.setMediaType("episode")
    tag.setTvShowTitle(ev.get("title") or "")
    tag.setTitle(label)
    if ev.get("season_number") is not None:
        tag.setSeason(int(ev["season_number"]))
    if ev.get("episode_number") is not None:
        tag.setEpisode(int(ev["episode_number"]))
    if aired:
        tag.setFirstAired(aired)
    if ev.get("watched"):
        tag.setPlaycount(1)
    # The show's seasons: the episode may not be in the library yet.
    series = ev.get("series_id") or ev.get("content_id")
    return items.url(action="seasons", id=series), li, True


def listing(client, start=None):
    """Entries for the window starting at `start` (YYYY-MM-DD, default today)."""
    today = datetime.date.today()
    first = datetime.date(*[int(x) for x in start.split("-")]) if start else today
    last = first + datetime.timedelta(days=DAYS - 1)
    label, key = current_filter()
    data = client.calendar(first.isoformat(), last.isoformat(), key, timezone_name())
    out = []
    for day in data.get("events") or []:
        for ev in day.get("items") or []:
            ev.setdefault("local_air_date", day.get("date"))
            out.append(entry(ev, client, today))
    return out, first, last, label
