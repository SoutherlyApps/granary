"""Which titles are on the Silo server: an index of the library's films and
series by TMDB, TVDB and IMDb id, and by title and year.

Silo has no lookup by outside id, but its catalog cards carry them, so the
whole video catalog is read (200 cards a page) and kept on the device for an
hour, per server and profile. Matching a Trakt list against it is then
instant, however long the list.

Matching order (first hit wins):
  films:  TMDB, IMDb, then title + year
  shows:  TVDB, TMDB, IMDb, then title + year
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
KEEP = ("type", "title", "year", "release_date", "first_air_date", "tmdb_id", "imdb_id", "tvdb_id",
        "content_id", "poster_url", "backdrop_url", "overview", "genres", "runtime")
PAGE = 200
MAX_PAGES = 200            # 40,000 titles


def norm_title(title):
    t = unicodedata.normalize("NFKD", title or "")
    t = "".join(c for c in t if not unicodedata.combining(c)).lower()
    t = t.replace("&", " and ")
    t = re.sub(r"[^a-z0-9]+", " ", t).strip()
    for art in ("the ", "a ", "an "):
        if t.startswith(art):
            t = t[len(art):]
            break
    return t.replace(" ", "")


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
            kind = "movie" if c.get("type") == "movie" else "show" if c.get("type") == "series" else None
            if not kind:
                continue
            for src in ("tmdb", "tvdb", "imdb"):
                v = _id(c.get(src + "_id"))
                if v:
                    self.by.setdefault((kind, src, v), i)
            t = norm_title(c.get("title"))
            if t:
                self.by.setdefault((kind, "title", t, _year(c)), i)
                self.by.setdefault((kind, "titles", t), [])
                self.by[(kind, "titles", t)].append(i)

    def match(self, kind, ids, title, year):
        """The Silo card for a Trakt movie/show, or None."""
        order = ("tmdb", "imdb") if kind == "movie" else ("tvdb", "tmdb", "imdb")
        for src in order:
            v = _id((ids or {}).get(src))
            if v and (kind, src, v) in self.by:
                return self.cards[self.by[(kind, src, v)]]
        t = norm_title(title)
        if not t:
            return None
        year = int(year or 0)
        if year and (kind, "title", t, year) in self.by:
            return self.cards[self.by[(kind, "title", t, year)]]
        same = self.by.get((kind, "titles", t)) or []
        if year:
            # A year either side (a festival year, or a show dated by its
            # premiere in another country), but only when it's the only one.
            near = [i for i in same if abs(_year(self.cards[i]) - year) <= 1]
            if len(near) == 1:
                return self.cards[near[0]]
            return None
        return self.cards[same[0]] if len(same) == 1 else None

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
        log("library index: %d films and series" % len(cards))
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
    try:
        os.remove(os.path.join(folder, "library_index.json"))
    except OSError:
        pass
