"""Which titles are on the Silo server: an index of the library's films and
series by TMDB, TVDB and IMDb id, and by title and year, with Silo's own
search for titles the index can't place.

Silo has no lookup by outside id, but its catalog cards carry them (when
the server has them), so the whole video catalog is read (200 cards a page)
and kept on the device for an hour, per server and profile.

Matching order (first hit wins):
  films:  TMDB, IMDb; shows: TVDB, TMDB, IMDb
  then the exact title and year ("The Beast" is not "Beast"),
  then the title without a leading The/A/An and the year,
  then a year either side, or a card with no year, when only one title fits.
Titles still not found are searched on Silo by name (then name and year),
and the results matched the same way.
"""

import json
import os
import re
import time
import unicodedata

TTL = 3600
# What the index keeps of each card: enough to match, and to show a title if
# its full details can't be read. Lists use fresh details for watched and
# resume state.
KEEP = ("type", "title", "original_title", "year", "release_date", "first_air_date", "added_at", "tmdb_id", "imdb_id",
        "tvdb_id",
        "content_id", "poster_url", "backdrop_url", "overview", "genres", "runtime")
PAGE = 200
MAX_PAGES = 200            # 40,000 titles


def norm_title(title, strip_article=True):
    t = unicodedata.normalize("NFKD", title or "")
    t = "".join(c for c in t if not unicodedata.combining(c)).lower()
    t = t.replace("&", " and ")
    t = re.sub(r"[^a-z0-9]+", " ", t).strip()
    if strip_article:
        for art in ("the ", "a ", "an "):
            if t.startswith(art):
                t = t[len(art):]
                break
    return t.replace(" ", "")


def kind_of(card):
    return {"movie": "movie", "series": "show"}.get(card.get("type"))


def _year(card):
    y = card.get("year")
    if y:
        try:
            return int(y)
        except (TypeError, ValueError):
            pass
    d = card.get("release_date") or card.get("first_air_date") or ""
    return int(d[:4]) if d[:4].isdigit() else 0


def _id(v):
    """Ids compare as strings; IMDb ids lower case."""
    if v in (None, "", 0):
        return ""
    return str(v).strip().lower()


class Index(object):
    def __init__(self, cards, built_at=None, key=""):
        self.cards = cards
        self.built_at = built_at or time.time()
        self.key = key
        self.by = {}
        for i, c in enumerate(cards):
            kind = kind_of(c)
            if not kind:
                continue
            for src in ("tmdb", "tvdb", "imdb"):
                v = _id(c.get(src + "_id"))
                if v:
                    self.by.setdefault((kind, src, v), i)
            y = _year(c)
            for name in {c.get("title") or "", c.get("original_title") or ""}:
                full, short = norm_title(name, False), norm_title(name)
                if full:
                    self.by.setdefault((kind, "full", full, y), i)
                if short:
                    self.by.setdefault((kind, "short", short, y), i)
                    lst = self.by.setdefault((kind, "titles", short), [])
                    if i not in lst:
                        lst.append(i)

    def match(self, kind, ids, title, year, original_title=None):
        """The Silo card for a Trakt movie/show, or None."""
        return self.match_how(kind, ids, title, year, original_title)[0]

    def match_how(self, kind, ids, title, year, original_title=None):
        """(card, how) or (None, None); `how` says which rule matched."""
        order = ("tmdb", "imdb") if kind == "movie" else ("tvdb", "tmdb", "imdb")
        for src in order:
            v = _id((ids or {}).get(src))
            if v and (kind, src, v) in self.by:
                return self.cards[self.by[(kind, src, v)]], src
        year = int(year or 0)
        names = [n for n in (title, original_title) if n]
        for name in names:
            full, short = norm_title(name, False), norm_title(name)
            if year and (kind, "full", full, year) in self.by:
                return self.cards[self.by[(kind, "full", full, year)]], "title+year"
            if year and (kind, "short", short, year) in self.by:
                return self.cards[self.by[(kind, "short", short, year)]], "title+year"
        for name in names:
            same = self.by.get((kind, "titles", norm_title(name))) or []
            if not same:
                continue
            if year:
                # A year either side (a festival year, or a show dated by its
                # premiere in another country), or a card with no year, but
                # only when it's the only one.
                near = [i for i in same if abs(_year(self.cards[i]) - year) <= 1 or not _year(self.cards[i])]
                if len(near) == 1:
                    return self.cards[near[0]], "title, year near or unknown"
            elif len(same) == 1:
                return self.cards[same[0]], "title"
        return None, None

    def stats(self):
        """For the log: how many films/series, and how many carry ids and years."""
        out = {}
        for c in self.cards:
            k = kind_of(c) or "other"
            d = out.setdefault(k, {"count": 0, "tmdb": 0, "tvdb": 0, "imdb": 0, "year": 0})
            d["count"] += 1
            for src in ("tmdb", "tvdb", "imdb"):
                if c.get(src + "_id"):
                    d[src] += 1
            if _year(c):
                d["year"] += 1
        return out

    def to_json(self):
        return {"built_at": self.built_at, "key": self.key, "cards": self.cards}


def fetch_cards(client, image_size="medium", log=None):
    cards, cursor = [], None
    for _ in range(MAX_PAGES):
        data = client.catalog(type="video", limit=PAGE, cursor=cursor, skip_total="true",
                              image_size=image_size) or {}
        cards.extend({k: c[k] for k in KEEP if c.get(k) not in (None, "", [])}
                     for c in (data.get("items") or []) if c.get("type") in ("movie", "series"))
        page = data.get("page") or {}
        cursor = page.get("next_cursor")
        if not (page.get("has_more") and cursor):
            break
    if log:
        stats = Index(cards).stats()
        log("library index: %d films and series; %s" % (len(cards), "; ".join(
            "%s %d (tmdb %d, tvdb %d, imdb %d, year %d)" % (k, d["count"], d["tmdb"], d["tvdb"], d["imdb"], d["year"])
            for k, d in sorted(stats.items()))))
    return cards


def cache_key(client):
    st = client.state
    return "%s|%s" % (st.get("server_url") or "", st.get("profile_id") or "")


def load(client, folder, image_size="medium", fresh=False, log=None):
    """The index for the current server and profile, from the device when
    it's under an hour old."""
    path = os.path.join(folder, "library_index.json")
    key = cache_key(client) + "|" + image_size
    if not fresh:
        try:
            with open(path, "r") as fh:
                data = json.load(fh)
            if data.get("key") == key and time.time() - float(data.get("built_at") or 0) < TTL:
                return Index(data.get("cards") or [], data.get("built_at"), key)
        except (IOError, OSError, ValueError):
            pass
    idx = Index(fetch_cards(client, image_size, log), key=key)
    try:
        if not os.path.isdir(folder):
            os.makedirs(folder)
        tmp = path + ".tmp"
        with open(tmp, "w") as fh:
            json.dump(idx.to_json(), fh)
        os.replace(tmp, path)
    except (IOError, OSError):
        pass
    return idx


def forget(folder):
    for name in ("library_index.json", "library_search.json"):
        try:
            os.remove(os.path.join(folder, name))
        except OSError:
            pass


# ------------------------------------------------------------------ Silo search
def search_match(client, kind, ids, title, year, original_title=None, image_size="medium"):
    """Look a title up with Silo's own search: by name, then by name and
    year. Returns (card, how, seen) where `seen` lists what the search
    returned (for the log) when nothing matched."""
    stype = "movie" if kind == "movie" else "series"
    seen = []
    queries = [title]
    if year:
        queries.append("%s %s" % (title, year))
    if original_title and norm_title(original_title) != norm_title(title):
        queries.append(original_title)
    by_name = False
    for n, q in enumerate(queries):
        if n == 1 and year and by_name:
            continue                # the name alone found something: no need to add the year
        data = client.catalog(q=q, type=stype, limit=25, image_size=image_size) or {}
        found = [{k: c[k] for k in KEEP if c.get(k) not in (None, "", [])}
                 for c in (data.get("items") or []) if kind_of(c) == kind]
        if not found:
            continue
        by_name = by_name or n == 0
        card, how = Index(found).match_how(kind, ids, title, year, original_title)
        if card:
            return card, "Silo search (%s)" % how, None
        seen.extend(found[:3])
    return None, None, seen


class SearchCache(object):
    """What Silo's search answered, per Trakt title, kept as long as the
    index (an hour), per server and profile. Misses are kept too."""

    def __init__(self, folder, key):
        self.path = os.path.join(folder, "library_search.json")
        self.key = key
        self.hits = {}
        try:
            with open(self.path, "r") as fh:
                data = json.load(fh)
            if data.get("key") == key and time.time() - float(data.get("at") or 0) < TTL:
                self.hits = data.get("hits") or {}
                self.at = data.get("at")
        except (IOError, OSError, ValueError):
            pass
        self.at = getattr(self, "at", None) or time.time()

    @staticmethod
    def qkey(kind, ids, title, year):
        return "%s|%s|%s|%s" % (kind, (ids or {}).get("trakt") or "", norm_title(title, False), year or "")

    def save(self):
        try:
            with open(self.path + ".tmp", "w") as fh:
                json.dump({"key": self.key, "at": self.at, "hits": self.hits}, fh)
            os.replace(self.path + ".tmp", self.path)
        except (IOError, OSError):
            pass
