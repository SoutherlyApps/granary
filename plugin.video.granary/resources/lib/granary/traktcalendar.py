"""The Trakt menu's Calendar: coming episodes and films from the person's own
Trakt calendar, matched against the Silo library like the Trakt lists.

Trakt counts days in UTC; the list goes by this device's days."""

import datetime

import xbmc
import xbmcgui

from granary import agenda, items, trakt, traktui
from granary import kodiutils as ku

DAYS = agenda.DAYS
FILTERS = [        # (label, test on an event); the setting keeps the position
    ("Everything", lambda ev: True),
    ("Episodes", lambda ev: ev["type"] == "episode"),
    ("New shows and seasons", lambda ev: "series_premiere" in ev["badges"] or "season_premiere" in ev["badges"]),
    ("Finales", lambda ev: "finale" in ev["badges"]),
    ("Films", lambda ev: ev["type"] == "movie"),
]
EPISODE_BADGES = {"series_premiere": "series_premiere", "season_premiere": "season_premiere",
                  "season_finale": "finale", "series_finale": "finale"}


def current_filter():
    idx = ku.setting_int("trakt_calendar_filter", 0)
    return FILTERS[idx] if 0 <= idx < len(FILTERS) else FILTERS[0]


def choose_filter():
    idx = xbmcgui.Dialog().select("Calendar shows", [lbl for lbl, _ in FILTERS],
                                  preselect=ku.setting_int("trakt_calendar_filter", 0))
    if idx >= 0:
        ku.set_setting("trakt_calendar_filter", str(idx))
        xbmc.executebuiltin("Container.Refresh")


def local_day(stamp):
    """The day of a UTC time from Trakt on this device, as a date; or None."""
    try:
        at = datetime.datetime(*[int(stamp[a:b]) for a, b in ((0, 4), (5, 7), (8, 10), (11, 13), (14, 16))],
                               tzinfo=datetime.timezone.utc)
        return at.astimezone().date()
    except (TypeError, ValueError, OverflowError, OSError):
        return None


def _badge(ep):
    kind = ep.get("episode_type")
    if kind:
        return EPISODE_BADGES.get(kind)
    if ep.get("number") == 1 and ep.get("season"):
        return "series_premiere" if ep["season"] == 1 else "season_premiere"
    return None


def event(row):
    """A row of Trakt's calendar in the shape of Silo's calendar events (see
    agenda.event_label), plus `kind` and `media` for matching; or None."""
    if not isinstance(row, dict):
        return None
    if row.get("show"):
        ep = row.get("episode") or {}
        day = local_day(row.get("first_aired"))
        if not day:
            return None
        badge = _badge(ep)
        return {"type": "episode", "kind": "show", "media": row["show"], "title": row["show"].get("title"),
                "season_number": ep.get("season"), "episode_number": ep.get("number"),
                "episode_title": ep.get("title"), "air_at": row["first_aired"], "local_air_date": day.isoformat(),
                "badges": [badge] if badge else [], "overview": ep.get("overview") or ""}
    if row.get("movie"):
        day = agenda._date(row.get("released"))
        if not day:
            return None
        return {"type": "movie", "kind": "movie", "media": row["movie"], "title": row["movie"].get("title"),
                "local_air_date": day.isoformat(), "badges": [row.get("release") or "cinema"]}
    return None


def events(rows, first, last):
    """The events from `first` to `last` (dates), in order, each once."""
    out, seen = [], set()
    for row in rows:
        ev = event(row)
        if not ev or not first.isoformat() <= ev["local_air_date"] <= last.isoformat():
            continue
        ids = ev["media"].get("ids") or {}
        key = (ev["kind"], ids.get("trakt") or ids.get("slug") or ev["title"], ev["local_air_date"],
               ev.get("season_number"), ev.get("episode_number"), tuple(ev["badges"]) if ev["type"] == "movie" else ())
        if key not in seen:
            seen.add(key)
            out.append(ev)
    # A film has no time of day: after the day's episodes.
    out.sort(key=lambda ev: (ev["local_air_date"], ev.get("air_at") or "9"))
    return out


def _match(silo, evs):
    """{position: Silo card or None}. Each title is looked up once, however
    many of its episodes are listed."""
    titles, where = [], {}
    for ev in evs:
        ids = ev["media"].get("ids") or {}
        key = (ev["kind"], ids.get("trakt") or ids.get("slug") or ev["title"])
        if key not in where:
            where[key] = len(titles)
            titles.append({"type": ev["kind"], ev["kind"]: ev["media"]})
        ev["_title"] = where[key]
    cards = traktui.match_rows(silo, titles, "calendar") if titles else []
    return [cards[ev["_title"]] for ev in evs]


def _watched(ev):
    media = ev["media"]
    if not items.TRAKT_MARK:
        return False
    try:
        return bool(items.TRAKT_MARK({
            "type": ev["type"], "title": media.get("title"), "year": media.get("year"),
            "season_number": ev.get("season_number"), "episode_number": ev.get("episode_number"),
            "_trakt": {"kind": ev["kind"], "ids": media.get("ids"), "title": media.get("title"),
                       "year": media.get("year")}}))
    except Exception as exc:  # noqa: BLE001 - the tick is cosmetic
        ku.log("trakt tick skipped: %s" % exc)
        return False


def entry(ev, card, detail, silo, today, can_request):
    """(url, ListItem, is_folder): a film plays and an episode opens its
    show's seasons when they're on Silo; the rest are grey."""
    tick = ""
    if _watched(ev):
        from granary.traktwatched import mark
        tick = mark()
    label = agenda.event_label(ev, today)
    built = traktui.on_silo_entry(card, detail, silo, ev["kind"], ev["media"]) if card else None
    if not built:
        built = traktui.grey_entry(ev["kind"], ev["media"], today.isoformat(), can_request)
        label = "[COLOR %s]%s[/COLOR]" % (traktui.GREY, label)
    li = built[1]
    tag = li.getVideoInfoTag()
    li.setLabel(label + tick)
    tag.setTitle(label + tick)          # Kodi lists the title, not the label
    if ev["type"] == "episode":
        tag.setMediaType("episode")
        tag.setTvShowTitle(ev["title"] or "")
        for value, put in ((ev.get("season_number"), tag.setSeason), (ev.get("episode_number"), tag.setEpisode)):
            if agenda._int(value) is not None:
                put(agenda._int(value))
        tag.setFirstAired(ev["local_air_date"])
        tag.setPlaycount(0)             # the show's own watched state isn't this episode's
    return built


def _rows(first, fresh):
    """Trakt's answer for the page starting at `first`, kept for 10 minutes
    like the lists. A day more at each end covers every time zone."""
    start = (first - datetime.timedelta(days=1)).isoformat()
    rows, _ = traktui.cached_rows("calendar|%s" % start,
                                  lambda: (traktui.client().calendar(start, DAYS + 2), ("rank", "asc")), fresh)
    return rows


def show(ctx):
    from granary import router
    if not traktui._guard(ctx):
        return
    today = datetime.date.today()
    first = agenda.start_date(ctx.p("start"))
    last = first + datetime.timedelta(days=DAYS - 1)
    label, wanted = current_filter()
    evs = [ev for ev in events(_rows(first, ctx.p("fresh") == "1"), first, last) if wanted(ev)]
    cards = _match(ctx.client, evs)
    details = agenda.details(ctx.client, [c for c in cards if c])
    can_request = traktui.requests_open(ctx.client) if not all(cards) else False
    entries = []
    for ev, card in zip(evs, cards):
        try:
            entries.append(entry(ev, card, details.get((card or {}).get("content_id")), ctx.client, today,
                                 can_request))
        except Exception as exc:  # noqa: BLE001 - one odd row must not take the calendar down
            ku.log("trakt calendar row skipped: %r" % exc, xbmc.LOGWARNING)
    head = items.folder_item("[B]Show:[/B] %s" % label, "trakt_calendar_filter", "sort",
                             "Choose what your Trakt calendar lists.")
    earlier = items.folder_item("[B]« Earlier[/B]", "trakt_calendar", "calendar",
                                start=(first - datetime.timedelta(days=DAYS)).isoformat())
    for it in (head, earlier):
        it[1].setProperty("SpecialSort", "top")
    if not entries:
        entries = [items.folder_item("Nothing on your Trakt calendar from %s to %s" % (
            first.strftime("%d %b"), last.strftime("%d %b")), "trakt_calendar", "calendar", start=first.isoformat())]
    later = items.next_page("trakt_calendar", label="Later",
                            start=(first + datetime.timedelta(days=DAYS)).isoformat())
    router._finish(ctx, [head, earlier] + entries + [later], "videos", category="Trakt Calendar - %s" % label)
