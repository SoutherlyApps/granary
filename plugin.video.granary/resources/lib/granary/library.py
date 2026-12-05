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
MAX_PAGES = 2500           # 500,000 titles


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


# The index on the device: compact rows of these fields, per server and
# profile. Small libraries are read on the spot; big ones (tens of thousands
# of titles take minutes) by the background service, which then only adds
# new titles each hour and rebuilds weekly to drop removed ones.
FIELDS = ("type", "title", "original_title", "year", "release_date", "first_air_date", "added_at", "tmdb_id",
          "tvdb_id", "imdb_id", "content_id")
SMALL = 5000                 # titles: read on the spot when there's no index yet
UPDATE_EVERY = 3600          # add newly added titles at most this often
REBUILD_EVERY = 7 * 86400    # read everything again (drops removed titles)
SAVE_EVERY = 25              # pages: a long build is saved as it goes, so it can carry on later


def _path(folder, name="library_index.json"):
    return os.path.join(folder, name)


def _row(card):
    return [card.get(f) for f in FIELDS]


def _card(row):
    return {f: v for f, v in zip(FIELDS, row) if v not in (None, "", [])}


def cache_key(client):
    st = client.state
    return "%s|%s" % (st.get("server_url") or "", st.get("profile_id") or "")


def _read(folder):
    try:
        with open(_path(folder), "r") as fh:
            data = json.load(fh)
        return data if data.get("v") == 2 else None
    except (IOError, OSError, ValueError):
        return None


def _write(folder, data, name="library_index.json"):
    try:
        if not os.path.isdir(folder):
            os.makedirs(folder)
        tmp = _path(folder, name) + ".tmp"
        with open(tmp, "w") as fh:
            json.dump(data, fh, separators=(",", ":"))
        os.replace(tmp, _path(folder, name))
    except (IOError, OSError):
        pass


def load_cached(client, folder):
    """The saved index for this server and profile, whatever its age, or None."""
    data = _read(folder)
    if not data or data.get("key") != cache_key(client):
        return None
    return Index([_card(r) for r in data.get("rows") or []], data.get("built_at"), data["key"])


def library_size(client):
    """How many films and series the profile can see (Silo's count)."""
    data = client.catalog(type="video", limit=1) or {}
    return int(data.get("total") or 0)


def _page(client, cursor, sort):
    data = client.catalog(type="video", limit=PAGE, cursor=cursor, skip_total="true", sort=sort,
                          image_size="small") or {}
    cards = [{k: c.get(k) for k in FIELDS} for c in (data.get("items") or []) if c.get("type") in ("movie", "series")]
    page = data.get("page") or {}
    nxt = page.get("next_cursor") if page.get("has_more") else None
    return cards, nxt


def fetch_cards(client, log=None, stop=None, resume=None, save=None):
    """Every film and series, in title order. `stop()` True pauses the read
    (returns None); `resume` is what `save(progress)` stored last time."""
    cards = list((resume or {}).get("cards") or [])
    cursor = (resume or {}).get("cursor")
    if resume and not cursor:
        return cards
    for n in range(MAX_PAGES):
        if stop and stop():
            if save:
                save({"cards": cards, "cursor": cursor})
            return None
        got, cursor = _page(client, cursor, "title")
        cards.extend(got)
        if not cursor:
            break
        if save and n % SAVE_EVERY == SAVE_EVERY - 1:
            save({"cards": cards, "cursor": cursor})
    if log:
        log_stats(cards, log)
    return cards


def log_stats(cards, log, what="library index"):
    stats = Index(cards).stats()
    log("%s: %d films and series; %s" % (what, len(cards), "; ".join(
        "%s %d (tmdb %d, tvdb %d, imdb %d, year %d)" % (k, d["count"], d["tmdb"], d["tvdb"], d["imdb"], d["year"])
        for k, d in sorted(stats.items()))))


def _store(client, folder, cards, built_at=None):
    newest = max((c.get("added_at") or "" for c in cards), default="")
    _write(folder, {"v": 2, "key": cache_key(client), "built_at": built_at or time.time(), "updated_at": time.time(),
                    "newest": newest, "rows": [_row(c) for c in cards]})


def ensure(client, folder, log=None):
    """The index for a Trakt list: the saved one, or for a small library one
    read now. None for a big library not indexed yet (lists then use Silo's
    search; the background service builds the index)."""
    idx = load_cached(client, folder)
    if idx is not None:
        return idx
    try:
        size = library_size(client)
    except Exception:  # noqa: BLE001
        return None
    if size > SMALL:
        if log:
            log("library index: %d titles, built in the background; Silo search meanwhile" % size)
        return None
    cards = fetch_cards(client, log)
    _store(client, folder, cards)
    return Index([_card(_row(c)) for c in cards], key=cache_key(client))


def refresh(client, folder, log=None, stop=None):
    """Background upkeep: build, carry on a paused build, add new titles,
    or rebuild weekly. Returns what it did, for the log."""
    key = cache_key(client)
    data = _read(folder)
    now = time.time()
    if data and data.get("key") == key and now - float(data.get("built_at") or 0) < REBUILD_EVERY:
        if now - float(data.get("updated_at") or 0) < UPDATE_EVERY:
            return "up to date"
        return _add_new(client, folder, data, log, stop)
    progress_name = "library_build.json"
    try:
        with open(_path(folder, progress_name), "r") as fh:
            resume = json.load(fh)
        if resume.get("key") != key or now - float(resume.get("started") or 0) > 86400:
            resume = None
    except (IOError, OSError, ValueError):
        resume = None
    started = (resume or {}).get("started") or now

    def save(progress):
        _write(folder, dict(progress, key=key, started=started), progress_name)

    try:
        cards = fetch_cards(client, log, stop, resume, save)
    except Exception as exc:  # noqa: BLE001 - e.g. a cursor that expired: start again next time
        try:
            os.remove(_path(folder, progress_name))
        except OSError:
            pass
        raise exc
    if cards is None:
        try:
            with open(_path(folder, progress_name), "r") as fh:
                so_far = len(json.load(fh).get("cards") or [])
        except (IOError, OSError, ValueError):
            so_far = 0
        return "paused for playback, %d titles read so far" % so_far
    _store(client, folder, cards, built_at=now)
    try:
        os.remove(_path(folder, progress_name))
    except OSError:
        pass
    return "built (%d titles, %.0f s)" % (len(cards), time.time() - started)


def _add_new(client, folder, data, log, stop):
    """Titles added since the newest one in the index (newest first)."""
    newest = data.get("newest") or ""
    rows = data.get("rows") or []
    known = {r[FIELDS.index("content_id")]: i for i, r in enumerate(rows)}
    added, cursor = [], None
    for _ in range(MAX_PAGES):
        if stop and stop():
            return "paused"
        got, cursor = _page(client, cursor, "-added_at")
        fresh = [c for c in got if (c.get("added_at") or "") > newest]
        added.extend(fresh)
        if len(fresh) < len(got) or not cursor:
            break
    for c in added:
        if c.get("content_id") in known:
            rows[known[c["content_id"]]] = _row(c)
        else:
            rows.append(_row(c))
    data.update(rows=rows, updated_at=time.time(),
                newest=max([newest] + [c.get("added_at") or "" for c in added]))
    _write(folder, data)
    if added and log:
        log("library index: %d new title(s) added" % len(added))
    return "%d new" % len(added)


def forget(folder, index=False):
    """Forget Silo search answers; with index=True the index too. A big
    library's index is only marked for an update of new titles."""
    try:
        os.remove(_path(folder, "library_search.json"))
    except OSError:
        pass
    if not index:
        return
    data = _read(folder)
    if data and len(data.get("rows") or []) > SMALL:
        data["updated_at"] = 0
        _write(folder, data)
        return
    try:
        os.remove(_path(folder))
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


HIT_TTL = 86400     # a title Silo's search found: kept a day
MISS_TTL = TTL      # one it didn't: searched again after an hour


class SearchCache(object):
    """What Silo's search answered, per Trakt title and per server and
    profile: titles found for a day, titles not found for an hour."""

    def __init__(self, folder, key):
        self.path = os.path.join(folder, "library_search.json")
        self.key = key
        self.entries = {}
        try:
            with open(self.path, "r") as fh:
                data = json.load(fh)
            if data.get("key") == key and data.get("v") == 2:
                now = time.time()
                self.entries = {k: v for k, v in (data.get("entries") or {}).items()
                                if now - v[1] < (HIT_TTL if v[0] else MISS_TTL)}
        except (IOError, OSError, ValueError, TypeError, IndexError):
            pass

    @staticmethod
    def qkey(kind, ids, title, year):
        return "%s|%s|%s|%s" % (kind, (ids or {}).get("trakt") or "", norm_title(title, False), year or "")

    def __contains__(self, qkey):
        return qkey in self.entries

    def get(self, qkey):
        return self.entries[qkey][0] or None

    def put(self, qkey, card):
        self.entries[qkey] = [card or "", time.time()]

    def save(self):
        _write(os.path.dirname(self.path), {"v": 2, "key": self.key, "entries": self.entries}, "library_search.json")
