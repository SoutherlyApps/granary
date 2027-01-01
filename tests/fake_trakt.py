"""A small stand-in for the Trakt API, for tests (http.server in a thread).

Its titles are chosen against the Silo test library (tools/silo-test-server.sh):
some match by id, one only by title and year, one by a year off by one, and
some aren't in the library at all.
"""

import datetime
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlsplit

CLIENT_ID = "test-client-id"
CLIENT_SECRET = "test-client-secret"


def movie(title, year, released, **ids):
    return {"title": title, "year": year, "released": released, "ids": dict({"trakt": abs(hash(title)) % 10000}, **ids),
            "overview": "About %s." % title, "runtime": 100, "genres": ["science-fiction"], "rating": 7.5,
            "votes": 1000, "status": "released" if released and released < "2090" else "in production",
            "images": {"poster": ["media.example/%s-poster.jpg" % title.replace(" ", "")]}}


def show(title, year, first_aired, **ids):
    return {"title": title, "year": year, "first_aired": first_aired, "ids": dict({"trakt": 77}, **ids),
            "overview": "About %s." % title, "runtime": 30, "genres": ["comedy"], "status": "returning series"}


WATCHLIST = [
    {"rank": 1, "listed_at": "2026-01-05T00:00:00.000Z", "type": "movie",
     "movie": movie("Sample Film", 2020, "2020-05-01", tmdb=900001)},
    {"rank": 2, "listed_at": "2026-01-04T00:00:00.000Z", "type": "movie",           # no ids Silo knows: title + year
     "movie": movie("Another Film", 2019, "2019-05-01", imdb="tt0000002")},
    {"rank": 3, "listed_at": "2026-01-03T00:00:00.000Z", "type": "show",
     "show": show("Sample Show", 2021, "2021-01-01T00:00:00.000Z", tvdb=900003, tmdb=123456)},
    {"rank": 4, "listed_at": "2026-01-02T00:00:00.000Z", "type": "movie",
     "movie": movie("Future Film", 2099, "2099-03-14", tmdb=555001, imdb="tt0555001")},
    {"rank": 5, "listed_at": "2026-01-01T00:00:00.000Z", "type": "movie",
     "movie": movie("Missing Classic", 1999, "1999-10-15", tmdb=555002)},
    {"rank": 6, "listed_at": "2026-01-01T00:00:00.000Z", "type": "season",
     "season": {"number": 1}, "show": show("Sample Show", 2021, "", tvdb=900003)},
    {"rank": 7, "listed_at": "2025-12-31T00:00:00.000Z", "type": "movie",           # Silo says 2015
     "movie": movie("PCM Film", 2016, "2016-02-01", tmdb=999999)},
]

# Times are UTC. Two episodes of a show on Silo, one of a show that isn't.
CALENDAR = {
    "shows": [
        {"first_aired": "2026-03-10T10:00:00.000Z", "show": show("Sample Show", 2021, "2021-01-01T00:00:00.000Z", tvdb=900003),
         "episode": {"season": 1, "number": 2, "title": "Second", "episode_type": "standard"}},
        {"first_aired": "2026-03-11T10:00:00.000Z", "show": show("Sample Show", 2021, "2021-01-01T00:00:00.000Z", tvdb=900003),
         "episode": {"season": 2, "number": 1, "title": "Third", "episode_type": "season_premiere"}},
        {"first_aired": "2026-03-12T10:00:00.000Z",
         "show": dict(show("Elsewhere Show", 2026, "2026-03-12T10:00:00.000Z", tvdb=777), ids={"trakt": 78, "tvdb": 777}),
         "episode": {"season": 1, "number": 8, "title": "Goodbye", "episode_type": "season_finale"}}],
    "movies": [{"released": "2026-03-11", "movie": movie("Sample Film", 2020, "2020-05-01", tmdb=900001)}],
    "streaming": [{"released": "2026-03-13", "movie": movie("Missing Classic", 1999, "1999-10-15", tmdb=555002)}],
    "dvd": [],
}

MY_LISTS = [{"name": "Weekend", "description": "For Saturday.", "item_count": 2, "privacy": "private",
             "ids": {"trakt": 11, "slug": "weekend"}, "user": {"username": "tester", "ids": {"slug": "tester"}}}]
LIKED = [{"liked_at": "2026-01-01T00:00:00.000Z", "type": "list",
          "list": {"name": "Friends picks", "item_count": 1, "ids": {"trakt": 22, "slug": "friends-picks"},
                   "user": {"username": "pal", "ids": {"slug": "pal"}}}}]
LIST_ITEMS = {
    "11": [{"rank": 1, "type": "movie", "movie": movie("Multi Track Film", 2018, "2018-05-01", tmdb=900004)},
           {"rank": 2, "type": "movie", "movie": movie("Missing Classic", 1999, "1999-10-15", tmdb=555002)}],
    "22": [{"rank": 1, "type": "episode", "episode": {"season": 1, "number": 2},
            "show": show("Sample Show", 2021, "", tmdb=900003)},
           {"rank": 2, "type": "season", "season": {"number": 1}, "show": show("Sample Show", 2021, "", tmdb=900003)},
           {"rank": 3, "type": "person", "person": {"name": "Someone"}}],
}


class State(object):
    def __init__(self):
        self.reset()

    def reset(self):
        self.calls = []              # (method, path, headers)
        self.polls_before_ok = 1
        self.access = "acc-1"
        self.refresh_token = "ref-1"
        self.expire_next = False     # answer the next authenticated call with 401
        self.sort = ("title", "asc")
        self.revoked = []
        self.watched_stamp = "2026-12-01T00:00:00.000Z"
        # Sample Show: season 1 (2 episodes) watched, season 2 (1 episode) not.
        self.watched_episodes = {1: [1, 2]}
        self.secret = CLIENT_SECRET
        self.scrobbles = []          # (action, body)
        self.history = []            # bodies sent to /sync/history
        self.fail_with = None        # e.g. 503: Trakt down
        self.calendar_fails = {}     # {"dvd": 500}: that calendar answers with an error
        self.conflict = False        # 409 on the next scrobble  # None: an app without a secret (PKCE-era Trakt apps)


STATE = State()


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, body=None, headers=None):
        raw = json.dumps(body).encode() if body is not None else b""
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        for k, v in (headers or {}).items():
            self.send_header(k, str(v))
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def _body(self):
        n = int(self.headers.get("Content-Length") or 0)
        return json.loads(self.rfile.read(n) or b"{}") if n else {}

    def do_POST(self):
        path = urlsplit(self.path).path
        body = self._body()
        STATE.calls.append(("POST", path, dict(self.headers)))
        if path == "/oauth/device/code":
            if body.get("client_id") != CLIENT_ID:
                return self._send(403)
            return self._send(200, {"device_code": "dev-1", "user_code": "ABCD1234",
                                    "verification_url": "https://trakt.tv/activate", "expires_in": 30, "interval": 1})
        if path == "/oauth/device/token":
            if body.get("client_secret") != STATE.secret:
                return self._send(401)
            if STATE.polls_before_ok > 0:
                STATE.polls_before_ok -= 1
                return self._send(400)
            return self._send(200, {"access_token": STATE.access, "refresh_token": STATE.refresh_token,
                                    "expires_in": 86400, "created_at": 1767225600 + 10 ** 9, "token_type": "bearer"})
        if path == "/oauth/token":
            if body.get("refresh_token") != STATE.refresh_token or body.get("grant_type") != "refresh_token" \
                    or body.get("client_secret") != STATE.secret:
                return self._send(401)
            STATE.access, STATE.refresh_token = STATE.access + "x", STATE.refresh_token + "x"
            return self._send(200, {"access_token": STATE.access, "refresh_token": STATE.refresh_token,
                                    "expires_in": 86400, "created_at": 1767225600 + 10 ** 9})
        if path.startswith("/scrobble/") or path == "/sync/history":
            if self.headers.get("Authorization") != "Bearer " + STATE.access:
                return self._send(401)
            if STATE.fail_with:
                return self._send(STATE.fail_with)
            if path == "/sync/history":
                STATE.history.append(body)
                return self._send(201, {"added": {"movies": len(body.get("movies") or []), "episodes": 1}})
            action = path.rsplit("/", 1)[1]
            if STATE.conflict:
                STATE.conflict = False
                return self._send(409, {"watched_at": "2026-12-05T00:00:00.000Z"})
            STATE.scrobbles.append((action, body))
            done = "scrobble" if action == "stop" and body.get("progress", 0) >= 80 else action
            if action == "stop" and done != "scrobble":
                done = "pause"
            return self._send(201, dict(body, id=len(STATE.scrobbles), action=done))
        if path == "/oauth/revoke":
            STATE.revoked.append(body.get("token"))
            return self._send(200, {})
        return self._send(404)

    def do_GET(self):
        parts = urlsplit(self.path)
        path, qs = parts.path, {k: v[0] for k, v in parse_qs(parts.query).items()}
        STATE.calls.append(("GET", path, dict(self.headers)))
        if self.headers.get("trakt-api-key") != CLIENT_ID or self.headers.get("trakt-api-version") != "2":
            return self._send(403)
        public = path.startswith("/lists/") or path.startswith("/search/")
        if not public:
            if STATE.expire_next:
                STATE.expire_next = False
                return self._send(401)
            if self.headers.get("Authorization") != "Bearer " + STATE.access:
                return self._send(401)
        if path == "/users/settings":
            return self._send(200, {"user": {"username": "tester", "name": "Test Person", "vip": True,
                                             "ids": {"slug": "tester"}}})
        if path == "/sync/last_activities":
            return self._send(200, {"all": STATE.watched_stamp, "movies": {"watched_at": STATE.watched_stamp},
                                    "episodes": {"watched_at": STATE.watched_stamp}})
        if path == "/sync/watched/movies":
            return self._send(200, [{"plays": 1, "movie": movie("Sample Film", 2020, "2020-05-01", tmdb=900001)},
                                    {"plays": 2, "movie": movie("Missing Classic", 1999, "1999-10-15", tmdb=555002)}])
        if path == "/sync/watched/shows":
            sh = dict(show("Sample Show", 2021, "2021-01-01T00:00:00.000Z", tvdb=900003, tmdb=123456),
                      aired_episodes=3)
            return self._send(200, [{"plays": 2, "show": sh, "seasons": [
                {"number": n, "episodes": [{"number": e, "plays": 1} for e in eps]}
                for n, eps in sorted(STATE.watched_episodes.items())]}])
        if path == "/shows/77/seasons":
            return self._send(200, [{"number": 0, "aired_episodes": 0}, {"number": 1, "aired_episodes": 2},
                                    {"number": 2, "aired_episodes": 1}])
        if path.startswith("/calendars/my/"):
            kind, start, days = path[len("/calendars/my/"):].split("/")
            if kind in STATE.calendar_fails:
                return self._send(STATE.calendar_fails[kind])
            first = datetime.date(*[int(x) for x in start.split("-")])
            last = first + datetime.timedelta(days=int(days) - 1)
            return self._send(200, [r for r in CALENDAR[kind] if first.isoformat()
                                    <= (r.get("first_aired") or r.get("released"))[:10] <= last.isoformat()])
        if path == "/sync/watchlist":
            return self._paged(WATCHLIST, qs, sort=STATE.sort)
        if path == "/sync/collection/movies":
            return self._send(200, [{"collected_at": "2026-01-01T00:00:00.000Z",
                                     "movie": movie("Sample Film", 2020, "2020-05-01", tmdb=900001)}])
        if path == "/sync/collection/shows":
            return self._send(200, [])
        if path == "/users/me/lists":
            return self._send(200, MY_LISTS)
        if path == "/users/likes/lists":
            return self._paged(LIKED, qs)
        if path in ("/lists/popular", "/lists/trending"):
            return self._send(200, [{"like_count": 5, "list": dict(LIKED[0]["list"], name="Popular one")}])
        if path == "/search/list":
            found = [{"type": "list", "score": 10, "list": l["list"]} for l in LIKED
                     if qs.get("query", "").lower() in l["list"]["name"].lower()]
            return self._send(200, found)
        for prefix in ("/users/tester/lists/", "/users/pal/lists/", "/lists/"):
            if path.startswith(prefix) and path.endswith("/items"):
                list_id = path[len(prefix):].split("/")[0]
                list_id = {"weekend": "11", "friends-picks": "22"}.get(list_id, list_id)
                if list_id not in LIST_ITEMS:
                    return self._send(404)
                return self._paged(LIST_ITEMS[list_id], qs, sort=("rank", "asc"))
        return self._send(404)

    def _paged(self, rows, qs, sort=None):
        headers = {}
        if sort:
            headers.update({"X-Sort-By": sort[0], "X-Sort-How": sort[1]})
        if "page" in qs:
            page, limit = int(qs["page"]), int(qs.get("limit", 10))
            pages = max(1, -(-len(rows) // limit))
            headers.update({"X-Pagination-Page": page, "X-Pagination-Limit": limit,
                            "X-Pagination-Page-Count": pages, "X-Pagination-Item-Count": len(rows)})
            rows = rows[(page - 1) * limit:page * limit]
        return self._send(200, rows, headers)


def start():
    """Start the server; returns its base URL."""
    srv = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return "http://127.0.0.1:%d" % srv.server_address[1]
