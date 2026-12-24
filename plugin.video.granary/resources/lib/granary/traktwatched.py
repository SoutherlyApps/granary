"""What you've watched on Trakt, for the tick after a title (like the CC
mark): films, whole series, whole seasons and single episodes.

The watched history (/sync/watched/movies and /shows) is kept on the device.
Every 5 minutes at most, Trakt's last-activity times are checked (one small
request) and the history read again only when something was watched since.
Silo titles are found in it by TMDB/TVDB/IMDb id, then title and year, the
same way Trakt lists are matched against Silo.
"""

import json
import os
import time

import xbmc

from granary import kodiutils as ku
from granary import library, trakt

CHECK_EVERY = 300
SEASONS_TTL = 12 * 3600
GREEN = "FF6FD08C"
# Settings > Trakt > Watched mark. The dot (U+2022) is in every Western
# font; the tick (U+2713) isn't in every skin's font (an empty box there).
MARKS = ["  [COLOR %s]\u2022[/COLOR]" % GREEN, "  [COLOR %s]\u2713[/COLOR]" % GREEN,
         "  [COLOR %s][LIGHT][Seen][/LIGHT][/COLOR]" % GREEN]


def mark():
    i = ku.setting_int("trakt_mark_style", 0)
    return MARKS[i] if 0 <= i < len(MARKS) else MARKS[0]


TICK = MARKS[1]   # the tick itself, for tests


def _path(name):
    return os.path.join(ku.profile_dir(), name)


def _ids(media):
    return {k: v for k, v in (media.get("ids") or {}).items() if k in ("trakt", "tmdb", "tvdb", "imdb", "slug") and v}


def _slim(data):
    """Only what the tick needs, so the file stays small."""
    movies = [{"t": m["movie"].get("title"), "y": m["movie"].get("year"), "ids": _ids(m["movie"])}
              for m in data.get("movies") or [] if m.get("movie")]
    shows = []
    for s in data.get("shows") or []:
        show = s.get("show") or {}
        eps = {}
        for season in s.get("seasons") or []:
            nums = [e.get("number") for e in season.get("episodes") or [] if e.get("plays", 1)]
            if nums:
                eps[str(season.get("number"))] = nums
        shows.append({"t": show.get("title"), "y": show.get("year"), "ids": _ids(show),
                      "aired": show.get("aired_episodes") or 0, "eps": eps})
    return {"movies": movies, "shows": shows}


def load_history(tc, log=ku.log, fresh=False):
    """The slimmed watched history, from the device when it's up to date."""
    path = _path("trakt_watched.json")
    cached = None
    try:
        with open(path, "r") as fh:
            cached = json.load(fh)
    except (IOError, OSError, ValueError):
        pass
    if cached and not fresh and time.time() - float(cached.get("checked") or 0) < CHECK_EVERY:
        return cached
    try:
        acts = tc.get("/sync/last_activities") or {}
        stamp = [(acts.get("movies") or {}).get("watched_at"), (acts.get("episodes") or {}).get("watched_at")]
        if cached and not fresh and cached.get("stamp") == stamp:
            cached["checked"] = time.time()
        else:
            # Trakt pages these (100 a page unless asked for more).
            data = _slim({"movies": tc.get_all("/sync/watched/movies"),
                          "shows": tc.get_all("/sync/watched/shows", extended="full")})
            cached = dict(data, stamp=stamp, checked=time.time())
            log("trakt watched: %d films, %d series" % (len(data["movies"]), len(data["shows"])))
        with open(path + ".tmp", "w") as fh:
            fh.write(json.dumps(cached))        # dumps: see library._write
        os.replace(path + ".tmp", path)
    except (trakt.TraktError, trakt.NotConfigured, IOError, OSError) as exc:
        log("trakt watched not refreshed: %s" % exc, xbmc.LOGWARNING)
    return cached


def forget():
    for name in ("trakt_watched.json", "trakt_seasons.json"):
        try:
            os.remove(_path(name))
        except OSError:
            pass


class History(object):
    """Lookups over a slimmed history (no Kodi or network use)."""

    def __init__(self, data):
        data = data or {}
        self.movies = data.get("movies") or []
        self.shows = data.get("shows") or []
        self.movie_trakt = {str(m["ids"].get("trakt")) for m in self.movies if m["ids"].get("trakt")}
        self.show_trakt = {str(s["ids"].get("trakt")): s for s in self.shows if s["ids"].get("trakt")}
        self.midx = library.Index([self._card("movie", m, i) for i, m in enumerate(self.movies)])
        self.sidx = library.Index([self._card("series", s, i) for i, s in enumerate(self.shows)])

    @staticmethod
    def _card(kind, m, i):
        ids = m.get("ids") or {}
        return {"type": kind, "title": m.get("t"), "year": m.get("y"), "tmdb_id": ids.get("tmdb"),
                "tvdb_id": ids.get("tvdb"), "imdb_id": ids.get("imdb"), "_i": i}

    def movie(self, ids, title, year):
        if ids and str(ids.get("trakt") or "") in self.movie_trakt:
            return True
        return bool(self.midx.match("movie", ids, title, year))

    def show(self, ids, title, year):
        if ids and str(ids.get("trakt") or "") in self.show_trakt:
            return self.show_trakt[str(ids["trakt"])]
        card = self.sidx.match("show", ids, title, year)
        return self.shows[card["_i"]] if card else None

    @staticmethod
    def watched_count(entry):
        return sum(len(v) for k, v in entry["eps"].items() if k != "0")

    def show_complete(self, entry):
        return bool(entry) and entry["aired"] > 0 and self.watched_count(entry) >= entry["aired"]

    @staticmethod
    def season_complete(entry, season, aired):
        return bool(entry) and aired > 0 and len(entry["eps"].get(str(season)) or []) >= aired

    @staticmethod
    def episode(entry, season, number):
        return bool(entry) and number in (entry["eps"].get(str(season)) or [])


def _silo_ids(item, prefix=""):
    return {k: item.get(prefix + k + "_id") for k in ("tmdb", "tvdb", "imdb") if item.get(prefix + k + "_id")}


class Marker(object):
    """items.build calls this for each title: True puts the tick on it.
    Nothing is read from Trakt until the first title asks."""

    def __init__(self, tc):
        self.tc = tc
        self.hist = None
        self.seasons = {}

    def _history(self):
        if self.hist is None:
            self.hist = History(load_history(self.tc))
        return self.hist

    def _season_aired(self, entry, season):
        tid = str(entry["ids"].get("trakt") or entry["ids"].get("slug") or "")
        if not tid:
            return 0
        if tid not in self.seasons:
            path = _path("trakt_seasons.json")
            try:
                with open(path, "r") as fh:
                    stored = json.load(fh)
            except (IOError, OSError, ValueError):
                stored = {}
            got = stored.get(tid)
            if not got or time.time() - got.get("at", 0) > SEASONS_TTL:
                try:
                    rows = self.tc.get("/shows/%s/seasons" % tid, extended="full") or []
                    got = {"at": time.time(), "aired": {str(r.get("number")): r.get("aired_episodes") or 0
                                                         for r in rows}}
                    stored[tid] = got
                    with open(path + ".tmp", "w") as fh:
                        fh.write(json.dumps(stored))
                    os.replace(path + ".tmp", path)
                except (trakt.TraktError, IOError, OSError) as exc:
                    ku.log("trakt seasons of %s not read: %s" % (tid, exc), xbmc.LOGWARNING)
                    got = got or {"aired": {}}
            self.seasons[tid] = got.get("aired") or {}
        return int(self.seasons[tid].get(str(season)) or 0)

    def _show_of(self, item):
        """The Trakt show of a Silo series, season or episode."""
        h = self._history()
        hint = item.get("_trakt")
        if hint and hint.get("kind") == "show":
            found = h.show(hint.get("ids"), hint.get("title"), hint.get("year"))
            if found:
                return found
        series = item.get("_series")
        if item.get("type") == "series":
            return h.show(_silo_ids(item), item.get("title"), library._year(item))
        if series:
            return h.show(_silo_ids(series), series.get("title"), library._year(series))
        return h.show(_silo_ids(item, "series_"), item.get("series_title"), 0)

    def __call__(self, item):
        t = item.get("type")
        h = self._history()
        if t == "movie":
            hint = item.get("_trakt") or {}
            if hint.get("kind") == "movie" and h.movie(hint.get("ids"), hint.get("title"), hint.get("year")):
                return True
            return h.movie(_silo_ids(item), item.get("title"), library._year(item))
        if t not in ("series", "season", "episode"):
            return False
        entry = self._show_of(item)
        if not entry:
            return False
        if t == "series":
            return h.show_complete(entry)
        if t == "season":
            season = item.get("season_number")
            return season is not None and h.season_complete(entry, season, self._season_aired(entry, season))
        return h.episode(entry, item.get("season_number"), item.get("episode_number"))


def marker():
    """A Marker when signed in to Trakt with the tick switched on, else None."""
    if not ku.setting_bool("trakt_watched_mark", True):
        return None
    try:
        from granary import traktui
        if not traktui.in_use():
            return None
        tk = traktui.tokens()
        if not tk.signed_in:
            return None
        return Marker(trakt.Trakt(tk, log=ku.log))
    except Exception as exc:  # noqa: BLE001 - the tick is cosmetic
        ku.log("trakt tick off: %s" % exc)
        return None
