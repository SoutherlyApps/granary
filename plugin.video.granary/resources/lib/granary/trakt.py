"""Trakt: sign-in (device code), and the lists Granary shows.

Silo no longer talks to Trakt, so Granary signs in to Trakt itself, with its
own Trakt app (its client ID in trakt_app.py; newer Trakt apps sign in with
PKCE and have no client secret, older ones have one). The sign-in is kept per
Kodi profile in trakt.json in the add-on's profile folder, whatever Silo
server or profile is in use.

Only reads lists for now; nothing is written back to Trakt.
"""

import json
import os
import time
from urllib import request
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlsplit

from granary.api import default_context

API = "https://api.trakt.tv"
ACTIVATE = "https://trakt.tv/activate"
REDIRECT = "urn:ietf:wg:oauth:2.0:oob"
PAGE_LIMIT = 250          # items per Trakt request when a list is read in pages
MAX_PAGES = 40            # 10,000 items: more than any Trakt list allows


class TraktError(Exception):
    def __init__(self, status, message=""):
        Exception.__init__(self, "%s %s" % (status, message))
        self.status = status
        self.message = message

    @property
    def friendly(self):
        if self.status == 401:
            return "Trakt sign-in expired. Sign in again (Settings > Trakt)."
        if self.status == 403:
            return "Trakt refused the request (the app's client ID may be wrong)."
        if self.status == 404:
            return "Not found on Trakt (the list may be private or deleted)."
        if self.status == 420:
            return "Trakt's limit for your account was reached (a list too long for a free account?)."
        if self.status == 429:
            return "Trakt is busy (rate limit). Try again in a minute."
        if self.status in (500, 502, 503, 504, 520, 521, 522):
            return "Trakt is having problems right now (HTTP %s). Try again later." % self.status
        if self.status == 0:
            return "Can't reach Trakt (%s)." % self.message
        return "Trakt error %s %s" % (self.status, self.message)


class NotConfigured(Exception):
    """This build of Granary has no Trakt app credentials."""


def app_credentials():
    """(client_id, client_secret) or raise NotConfigured. The secret is ''
    for apps Trakt issued without one. Tests set them in the environment."""
    cid = os.environ.get("GRANARY_TRAKT_CLIENT_ID")
    secret = os.environ.get("GRANARY_TRAKT_CLIENT_SECRET")
    if not cid:
        try:
            import importlib
            trakt_app = importlib.import_module("granary.trakt_app")   # optional file, added by the maintainer
            cid = getattr(trakt_app, "CLIENT_ID", "")
            secret = getattr(trakt_app, "CLIENT_SECRET", "")
        except ImportError:
            pass
    cid, secret = (cid or "").strip(), (secret or "").strip()
    placeholder = lambda v: "..." in v or v.lower().startswith("your ")  # noqa: E731 - the README's example
    if not cid or placeholder(cid):
        raise NotConfigured()
    return cid, "" if placeholder(secret) else secret


def _with_secret(body, secret):
    if secret:
        body["client_secret"] = secret
    return body


def configured():
    try:
        app_credentials()
        return True
    except NotConfigured:
        return False


def api_base():
    return (os.environ.get("GRANARY_TRAKT_API") or API).rstrip("/")


# ------------------------------------------------------------------ token store
class Tokens(object):
    """trakt.json: access_token, refresh_token, expires_at, username, name, vip."""

    def __init__(self, path):
        self.path = path
        self.data = {}
        try:
            with open(path, "r") as fh:
                self.data = json.load(fh) or {}
        except (IOError, OSError, ValueError):
            self.data = {}

    def get(self, key, default=None):
        return self.data.get(key, default)

    def save(self, **kw):
        self.data.update(kw)
        folder = os.path.dirname(self.path)
        if folder and not os.path.isdir(folder):
            os.makedirs(folder)
        tmp = self.path + ".tmp"
        with open(tmp, "w") as fh:
            json.dump(self.data, fh, indent=1, sort_keys=True)
        os.replace(tmp, self.path)
        try:
            os.chmod(self.path, 0o600)
        except OSError:
            pass

    def clear(self):
        self.data = {}
        try:
            os.remove(self.path)
        except OSError:
            pass

    @property
    def signed_in(self):
        return bool(self.data.get("access_token"))


# ------------------------------------------------------------------ client
class Trakt(object):
    def __init__(self, tokens, timeout=20, log=None, context=None):
        self.tokens = tokens
        self.timeout = timeout
        self.log = log or (lambda msg: None)
        self.context = context
        self.last_headers = {}

    # -- HTTP
    def _request(self, method, path, body=None, auth=True, params=None):
        cid, _ = app_credentials()
        url = api_base() + path
        if params:
            from urllib.parse import urlencode
            url += ("&" if "?" in url else "?") + urlencode({k: v for k, v in params.items() if v is not None})
        headers = {"Content-Type": "application/json", "trakt-api-version": "2", "trakt-api-key": cid,
                   "User-Agent": "Granary-Kodi"}
        if auth and self.tokens.get("access_token"):
            headers["Authorization"] = "Bearer %s" % self.tokens.get("access_token")
        data = json.dumps(body).encode("utf-8") if body is not None else None
        req = request.Request(url, data=data, headers=headers, method=method)
        try:
            resp = request.urlopen(req, timeout=self.timeout, context=self.context or (
                default_context() if url.startswith("https://") else None))
        except HTTPError as exc:
            detail = ""
            try:
                detail = exc.read().decode("utf-8", "replace")[:200]
            except Exception:  # noqa: BLE001
                pass
            self.last_headers = {k.lower(): v for k, v in (exc.headers or {}).items()}
            raise TraktError(exc.code, detail)
        except (URLError, OSError) as exc:
            raise TraktError(0, str(getattr(exc, "reason", exc)))
        with resp:
            self.last_headers = {k.lower(): v for k, v in resp.headers.items()}
            raw = resp.read()
        if not raw:
            return None
        try:
            return json.loads(raw.decode("utf-8"))
        except ValueError:
            raise TraktError(resp.getcode(), "not JSON")

    def call(self, method, path, body=None, params=None):
        """An authenticated call: refreshes the sign-in when it is about to
        expire, and once more on a 401."""
        if self.tokens.signed_in and self._expiring():
            self.refresh()
        try:
            return self._request(method, path, body, params=params)
        except TraktError as exc:
            if exc.status == 401 and self.tokens.get("refresh_token"):
                self.refresh()
                return self._request(method, path, body, params=params)
            raise

    def get(self, path, **params):
        return self.call("GET", path, params=params or None)

    def get_all(self, path, **params):
        """Every page of a paginated Trakt list, in order."""
        out = []
        page = 1
        while page <= MAX_PAGES:
            batch = self.get(path, page=page, limit=PAGE_LIMIT, **params) or []
            out.extend(batch)
            pages = _int(self.last_headers.get("x-pagination-page-count"))
            if not pages or page >= pages or not batch:
                break
            page += 1
        return out

    # -- sign-in
    def _expiring(self):
        return float(self.tokens.get("expires_at") or 0) - time.time() < 300

    def _store(self, tok):
        created = float(tok.get("created_at") or time.time())
        cid, _ = app_credentials()
        self.tokens.save(access_token=tok.get("access_token"), refresh_token=tok.get("refresh_token"),
                         expires_at=created + float(tok.get("expires_in") or 86400), client_id=cid)

    def device_start(self):
        cid, _ = app_credentials()
        return self._request("POST", "/oauth/device/code", {"client_id": cid}, auth=False) or {}

    def device_poll(self, device_code):
        """'approved', 'pending', 'slow_down', or 'expired' / 'denied' /
        'used' / 'invalid'."""
        cid, secret = app_credentials()
        try:
            tok = self._request("POST", "/oauth/device/token",
                                _with_secret({"code": device_code, "client_id": cid}, secret), auth=False)
        except TraktError as exc:
            return {400: "pending", 404: "invalid", 409: "used", 410: "expired", 418: "denied",
                    429: "slow_down"}.get(exc.status) or _raise(exc)
        self._store(tok or {})
        self.load_user()
        return "approved"

    def refresh(self):
        cid, secret = app_credentials()
        try:
            tok = self._request("POST", "/oauth/token", _with_secret({
                "refresh_token": self.tokens.get("refresh_token"), "client_id": cid,
                "redirect_uri": REDIRECT, "grant_type": "refresh_token"}, secret), auth=False)
        except TraktError as exc:
            if exc.status in (400, 401):
                self.tokens.clear()
                raise TraktError(401, "refresh refused")
            raise
        self._store(tok or {})
        self.log("trakt: sign-in refreshed")

    def load_user(self):
        info = self.get("/users/settings") or {}
        user = info.get("user") or {}
        self.tokens.save(username=user.get("username") or "", name=user.get("name") or "",
                         slug=(user.get("ids") or {}).get("slug") or user.get("username") or "",
                         vip=bool(user.get("vip")))
        return user

    def sign_out(self):
        cid, secret = app_credentials()
        token = self.tokens.get("access_token")
        if token:
            try:
                self._request("POST", "/oauth/revoke", _with_secret({"token": token, "client_id": cid}, secret),
                              auth=False)
            except TraktError as exc:
                self.log("trakt: revoke failed: %s" % exc)
        self.tokens.clear()

    # -- lists
    def watchlist(self):
        # All types; seasons and episodes are dropped when listed. The headers
        # carry the sort the user chose for their watchlist on Trakt.
        rows = self.get_all("/sync/watchlist", extended="full,images")
        return rows, _sort_of(self.last_headers, "rank", "asc")

    def collection(self):
        movies = self.get_all("/sync/collection/movies", extended="full,images")
        shows = self.get_all("/sync/collection/shows", extended="full,images")
        for r in movies:
            r.setdefault("type", "movie")
            r["listed_at"] = r.get("collected_at")
        for r in shows:
            r.setdefault("type", "show")
            r["listed_at"] = r.get("last_collected_at")
        return movies + shows, ("added", "desc")

    def calendar(self, start, days):
        """The person's own calendar from `start` (YYYY-MM-DD, UTC; at most 33
        days): episodes ({first_aired, episode, show}) and films ({released,
        movie}), with `release` saying how a film comes out."""
        when = "%s/%d" % (start, days)
        rows = self.get_all("/calendars/my/shows/" + when, extended="full,images")
        for path, release in (("movies", "cinema"), ("streaming", "digital"), ("dvd", "physical")):
            try:
                films = self.get_all("/calendars/my/%s/%s" % (path, when), extended="full,images")
            except TraktError as exc:
                if exc.status in (0, 401, 429) or path == "movies":
                    raise
                # Digital and disc releases are extras: the rest still shows.
                self.log("trakt calendar: no %s releases: %s" % (release, exc))
                continue
            rows += [dict(r, release=release) for r in films]
        return rows

    def my_lists(self):
        return self.get_all("/users/me/lists")

    def liked_lists(self):
        return [r.get("list") for r in self.get_all("/users/likes/lists") if r.get("list")]

    def popular_lists(self, kind="popular"):
        return [r.get("list") for r in (self.get("/lists/%s" % kind, limit=50) or []) if r.get("list")]

    def search_lists(self, query):
        return [r.get("list") for r in (self.get("/search/list", query=query, limit=50) or []) if r.get("list")]

    def list_items(self, user, list_id):
        """Items of a list. `user` may be '' for a list known by its Trakt id."""
        if user:
            path = "/users/%s/lists/%s/items" % (quote(str(user), safe=""), quote(str(list_id), safe=""))
        else:
            path = "/lists/%s/items" % quote(str(list_id), safe="")
        rows = self.get_all(path, extended="full,images")
        return rows, _sort_of(self.last_headers, "rank", "asc")


def _raise(exc):
    raise exc


def _int(v):
    try:
        return int(v)
    except (TypeError, ValueError):
        return 0


def _sort_of(headers, default_by, default_how):
    return (headers.get("x-sort-by") or default_by, headers.get("x-sort-how") or default_how)


def parse_list_link(text):
    """'https://trakt.tv/users/someone/lists/best-films' (or 'someone/best-films')
    -> ('someone', 'best-films'); a bare number -> ('', number); else None."""
    text = (text or "").strip()
    if text.isdigit():
        return "", text
    path = urlsplit(text).path if "://" in text else text.split("?")[0]
    parts = [p for p in path.split("/") if p]
    for i, part in enumerate(parts):
        if part == "users" and len(parts) >= i + 4 and parts[i + 2] == "lists":
            return parts[i + 1], parts[i + 3]
        if part == "lists" and len(parts) >= i + 2 and parts[i + 1].isdigit() and (i == 0 or parts[i - 1] != "users"):
            return "", parts[i + 1]
    if len(parts) == 2 and "." not in parts[0]:
        return parts[0], parts[1]
    return None


# ------------------------------------------------------------------ list rows
def media_of(row):
    """(kind 'movie'|'show', media dict) of a list row, or (None, None) for
    seasons, episodes and people."""
    kind = row.get("type")
    if kind:
        return (kind, row[kind]) if kind in ("movie", "show") and row.get(kind) else (None, None)
    for k in ("movie", "show"):
        if row.get(k):
            return k, row[k]
    return None, None


def collapse(rows):
    """Films and shows of a list, each once. Seasons and episodes become
    their show, at the place it first appears (a list of Loki episodes
    shows Loki); people are left out."""
    out, seen = [], set()
    for r in rows:
        if r.get("type") in ("season", "episode") and r.get("show"):
            r = dict(r, type="show")
        kind, media = media_of(r)
        if not kind:
            continue
        ids = media.get("ids") or {}
        key = (kind, ids.get("trakt") or ids.get("slug") or media.get("title"))
        if key in seen:
            continue
        seen.add(key)
        out.append(r)
    return out


def release_date(kind, media):
    """'YYYY-MM-DD' or ''."""
    d = media.get("released") if kind == "movie" else media.get("first_aired")
    return (d or "")[:10]


def image(media, kind):
    """First image URL of a kind (poster, fanart, logo ...) from extended=images."""
    imgs = (media.get("images") or {}).get(kind) or []
    if not imgs:
        return ""
    url = imgs[0]
    return url if "://" in url else "https://" + url


SORT_KEYS = {
    "rank": lambda r, m, k: r.get("rank") or 0,
    "added": lambda r, m, k: r.get("listed_at") or "",
    "title": lambda r, m, k: _title_key(m.get("title") or ""),
    "released": lambda r, m, k: release_date(k, m) or None,
    "runtime": lambda r, m, k: m.get("runtime") or None,
    "percentage": lambda r, m, k: m.get("rating") or 0,
    "votes": lambda r, m, k: m.get("votes") or 0,
    "popularity": lambda r, m, k: (m.get("rating") or 0) * (m.get("votes") or 0),
}


def _title_key(t):
    t = t.lower()
    for art in ("the ", "a ", "an "):
        if t.startswith(art):
            return t[len(art):]
    return t


def sort_rows(rows, sort_by, sort_how):
    """Sort list rows the way the list's owner chose on Trakt. Titles
    without the value (no release date yet ...) go last either way."""
    key = SORT_KEYS.get(sort_by)
    if not key:
        return list(rows)
    have, without = [], []
    for i, r in enumerate(rows):
        kind, media = media_of(r)
        k = key(r, media or {}, kind)
        (have if k is not None else without).append((k, i, r))
    have.sort(key=lambda x: x[0], reverse=(sort_how == "desc"))
    return [r for _, _, r in have] + [r for _, _, r in without]
