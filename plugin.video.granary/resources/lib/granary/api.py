"""Silo native API client (the /api/v2 contract).

Pure Python, no Kodi imports, so it can be tested outside Kodi.

State (tokens, chosen profile, device id) lives in a small JSON file in the
add-on's profile folder. The plugin and the background service both read it,
so a token refresh in one is picked up by the other.
"""

import gzip
import json
import os
import ssl
import zlib
import time
import uuid
from urllib import error as urlerror
from urllib import parse, request

API = "/api/v2"
USER_AGENT = "Granary/1.0 (Kodi)"


class SiloError(Exception):
    """An API call failed. `status` is the HTTP status (0 for network errors)."""

    def __init__(self, status, code="", detail=""):
        self.status = status
        self.code = code
        self.detail = detail
        super().__init__("%s %s %s" % (status, code, detail))

    @property
    def friendly(self):
        if self.status == 0:
            return "Cannot reach the server (%s)" % (self.detail or "network error")
        if self.status == 401:
            return "Signed out. Please sign in again."
        if self.status == 403 and self.code == "profile_verification_required":
            return "This profile needs its PIN."
        return self.detail or self.code or ("Server error %s" % self.status)


_default_ctx = None


def default_context():
    """The usual certificate checks, set up once: Python otherwise loads every
    trusted certificate again for each https request."""
    global _default_ctx
    if _default_ctx is None:
        ctx = ssl.create_default_context()
        ctx.set_alpn_protocols(["http/1.1"])     # as http.client does for its own
        _default_ctx = ctx
    return _default_ctx


class NotSignedIn(SiloError):
    def __init__(self):
        super().__init__(401, "not_signed_in", "Not signed in")


class State(object):
    """Persistent client state stored as JSON."""

    FIELDS = (
        "server_url", "access_token", "refresh_token", "expires_at", "username",
        "user_id", "profile_id", "profile_name", "profile_token", "device_id",
        "installation_id",
    )

    def __init__(self, path):
        self.path = path
        self.data = {}
        self.load()

    def load(self):
        try:
            with open(self.path, "r") as fh:
                self.data = json.load(fh)
        except (IOError, OSError, ValueError):
            self.data = {}
        if not self.data.get("device_id"):
            self.data["device_id"] = str(uuid.uuid4())
            self.save()
        return self

    def save(self):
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

    def get(self, key, default=None):
        return self.data.get(key, default)

    def update(self, **kw):
        self.data.update(kw)
        self.save()

    def clear_session(self):
        for k in ("access_token", "refresh_token", "expires_at", "username", "user_id",
                  "profile_id", "profile_name", "profile_token", "installation_id"):
            self.data.pop(k, None)
        self.save()

    @property
    def signed_in(self):
        return bool(self.data.get("refresh_token") and self.data.get("server_url"))

    @property
    def has_profile(self):
        return bool(self.data.get("profile_id"))


def normalise_server_url(url):
    url = (url or "").strip().rstrip("/")
    if not url:
        return ""
    if "://" not in url:
        url = "http://" + url
    if url.endswith(API):
        url = url[: -len(API)]
    return url


class SiloClient(object):
    def __init__(self, state, verify_ssl=True, timeout=30, log=None, device_name="Kodi"):
        self.state = state
        self.timeout = timeout
        self.last_headers = {}   # response headers of the last API call (CDN check)
        self.log = log or (lambda msg: None)
        self.device_name = device_name
        self._verify = verify_ssl
        self._own_ctx = None
        if not verify_ssl:
            self._own_ctx = ssl.create_default_context()
            self._own_ctx.check_hostname = False
            self._own_ctx.verify_mode = ssl.CERT_NONE

    # ---------------------------------------------------------------- basics
    @property
    def _ctx(self):
        if not self._verify:
            return self._own_ctx
        return default_context() if self.server.startswith("https://") else None

    @property
    def server(self):
        return self.state.get("server_url", "")

    def absolute(self, url):
        """Turn a server-relative URL from a response into an absolute one."""
        if not url:
            return ""
        if url.startswith("http://") or url.startswith("https://"):
            return url
        if url.startswith(API + "/") or url.startswith("/api/"):
            return self.server + url
        if url.startswith("/"):
            # Playback plans project media URLs relative to /api/v2.
            return self.server + API + url
        return self.server + API + "/" + url

    def auth_headers(self, profile=True, acting=None):
        """acting=(profile_id, profile_token): send as that profile for this
        one call (the household manager, for parental controls)."""
        h = {}
        tok = self.state.get("access_token")
        if tok:
            h["Authorization"] = "Bearer " + tok
        if acting:
            h["X-Profile-Id"] = acting[0]
            if acting[1]:
                h["X-Profile-Token"] = acting[1]
        elif profile and self.state.get("profile_id"):
            h["X-Profile-Id"] = self.state.get("profile_id")
            if self.state.get("profile_token"):
                h["X-Profile-Token"] = self.state.get("profile_token")
        return h

    def _raw(self, method, path, params=None, body=None, headers=None):
        url = self.server + (path if path.startswith("/api/") else API + path)
        if params:
            clean = [(k, v) for k, v in params.items() if v is not None and v != ""]
            if clean:
                url += ("&" if "?" in url else "?") + parse.urlencode(clean, doseq=True)
        data = None
        hdrs = {
            "Accept": "application/json",
            "Accept-Encoding": "gzip",
            "User-Agent": USER_AGENT,
            "X-Silo-Device-Id": self.state.get("device_id"),
            "X-Silo-Device-Name": self.device_name,
            "X-Silo-Device-Platform": "kodi",
        }
        if headers:
            hdrs.update(headers)
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            hdrs["Content-Type"] = "application/json"
        req = request.Request(url, data=data, method=method, headers=hdrs)
        self.log("%s %s" % (method, url))
        try:
            resp = request.urlopen(req, timeout=self.timeout, context=self._ctx)
            raw = resp.read()
            status = resp.getcode()
            self.last_headers = dict(resp.headers.items())
        except urlerror.HTTPError as exc:
            raw = exc.read()
            status = exc.code
            self.last_headers = dict(exc.headers.items()) if exc.headers else {}
        except (urlerror.URLError, OSError) as exc:
            raise SiloError(0, "network", str(getattr(exc, "reason", exc)))
        if raw[:2] == b"\x1f\x8b":            # gzip (JSON never starts like this)
            try:
                raw = gzip.decompress(raw)
            except (OSError, EOFError, zlib.error) as exc:
                raise SiloError(0, "network", "incomplete answer: %s" % exc)
        payload = None
        if raw:
            try:
                payload = json.loads(raw.decode("utf-8"))
            except ValueError:
                payload = None
        if status >= 400:
            code, detail = "", ""
            if isinstance(payload, dict):
                code = payload.get("type") or payload.get("code") or ""
                if "/" in code:
                    code = code.rsplit("/", 1)[-1]
                detail = payload.get("detail") or payload.get("title") or payload.get("message") or ""
                errs = payload.get("errors")
                if isinstance(errs, list) and errs:
                    detail += " " + "; ".join("%s: %s" % (e.get("location"), e.get("detail")) for e in errs[:4])
            raise SiloError(status, code, detail)
        return payload

    def call(self, method, path, params=None, body=None, profile=True, auth=True, acting=None):
        if not auth:
            return self._raw(method, path, params, body)
        if not self.state.signed_in:
            raise NotSignedIn()
        if self._expiring():
            self.refresh()
        try:
            return self._raw(method, path, params, body, self.auth_headers(profile, acting))
        except SiloError as exc:
            if exc.status != 401:
                raise
            # Another process (plugin vs. service) may have refreshed already.
            before = self.state.get("access_token")
            self.state.load()
            if self.state.get("access_token") == before:
                self.refresh()
            return self._raw(method, path, params, body, self.auth_headers(profile, acting))

    def get(self, path, **params):
        return self.call("GET", path, params=params)

    def fetch(self, url):
        """Download a server file (e.g. a subtitle) with the account token.
        The token is only ever sent to the configured server."""
        if not url.startswith(self.server + "/"):
            raise SiloError(0, "foreign_url", "Refusing to send credentials to another host")
        hdrs = {"User-Agent": USER_AGENT, "X-Silo-Device-Id": self.state.get("device_id")}
        hdrs.update(self.auth_headers())
        req = request.Request(url, headers=hdrs)
        try:
            return request.urlopen(req, timeout=self.timeout, context=self._ctx).read()
        except urlerror.HTTPError as exc:
            if exc.code == 401 and self.state.get("refresh_token"):
                self.refresh()
                hdrs.update(self.auth_headers())
                return request.urlopen(request.Request(url, headers=hdrs), timeout=self.timeout,
                                       context=self._ctx).read()
            raise SiloError(exc.code, "http", str(exc))
        except (urlerror.URLError, OSError) as exc:
            raise SiloError(0, "network", str(getattr(exc, "reason", exc)))

    # ---------------------------------------------------------------- auth
    def _expiring(self):
        exp = self.state.get("expires_at") or 0
        return bool(self.state.get("access_token")) and exp and time.time() > exp - 60

    def _store_tokens(self, tokens, **extra):
        data = dict(
            access_token=tokens["access_token"],
            refresh_token=tokens.get("refresh_token") or self.state.get("refresh_token"),
            expires_at=int(time.time()) + int(tokens.get("expires_in") or 3600),
        )
        user = tokens.get("user")
        if user:
            data["username"] = user.get("username")
            data["user_id"] = user.get("id")
        data.update(extra)
        self.state.update(**data)

    def refresh(self):
        rt = self.state.get("refresh_token")
        if not rt:
            raise NotSignedIn()
        try:
            tokens = self._raw("POST", "/auth/refresh", body={"refresh_token": rt})
        except SiloError as exc:
            if exc.status in (400, 401, 403):
                # A concurrent refresh may have rotated the token: re-read once.
                self.state.load()
                if self.state.get("refresh_token") != rt:
                    return
                self.state.clear_session()
                raise NotSignedIn()
            raise
        self._store_tokens(tokens)

    def providers(self):
        return self._raw("GET", "/auth/providers")

    def login(self, username, password):
        tokens = self._raw("POST", "/auth/login", body={"username": username, "password": password})
        self.state.update(profile_id=None, profile_name=None, profile_token=None)
        self._store_tokens(tokens)
        return tokens

    def device_start(self):
        return self._raw("POST", "/auth/device/start", body={
            "device_name": self.device_name,
            "device_platform": "kodi",
            "client_purpose": "device_login",
        })

    def device_poll(self, device_code):
        """Returns the poll answer; stores tokens when approved."""
        ans = self._raw("POST", "/auth/device/poll", body={"device_code": device_code})
        if ans.get("status") == "approved" and ans.get("tokens"):
            extra = {}
            if ans.get("profile_id"):
                extra = dict(profile_id=ans["profile_id"], profile_token=ans.get("profile_token") or None)
            self._store_tokens(ans["tokens"], **extra)
        return ans

    def device_cancel(self, device_code):
        try:
            self._raw("POST", "/auth/device/cancel", body={"device_code": device_code})
        except SiloError:
            pass

    def logout(self):
        try:
            if self.state.get("access_token"):
                self._raw("POST", "/auth/logout", headers=self.auth_headers(False))
        except SiloError:
            pass
        self.state.clear_session()

    # ---------------------------------------------------------------- profiles
    def profiles(self):
        return self.profile_list().get("items", [])

    def profile_list(self):
        """The whole answer: items plus what the server supports
        (max_advisory_age_supported, require_advisory_age_supported)."""
        return self.call("GET", "/profiles", profile=False) or {}

    def update_profile(self, profile_id, changes, manager_id, manager_token=None):
        """Change a profile's limits. Silo takes this only from the household
        manager (the account's primary profile, with its PIN token if it has one)."""
        return self.call("PATCH", "/profiles/%s" % q(profile_id), body=changes,
                         acting=(manager_id, manager_token))

    def verify_pin(self, profile_id, pin):
        return self.call("POST", "/profiles/%s/verify-pin" % q(profile_id), body={"pin": pin}, profile=False)

    def select_profile(self, profile, profile_token=None):
        self.state.update(profile_id=profile["id"], profile_name=profile.get("name"),
                          profile_token=profile_token)

    # ---------------------------------------------------------------- browsing
    def home_sections(self, item_limit=1, image_size="medium"):
        return (self.get("/home/sections", item_limit=item_limit, image_size=image_size) or {}).get("sections", [])

    def home_section_items(self, section_id, item_limit=100, image_size="medium"):
        return self.get("/home/sections/%s/items" % q(section_id), item_limit=item_limit, image_size=image_size) or {}

    def next_up_separate(self):
        """True when the profile has Silo's Next Up as its own Home row (Settings > Home Screen)."""
        try:
            got = self.get("/settings/values/effective", keys="ui.next_up_mode") or {}
        except SiloError:
            return False
        return any(i.get("key") == "ui.next_up_mode" and i.get("value") == "separate"
                   for i in got.get("items") or [])

    def libraries(self):
        return (self.get("/user/libraries") or {}).get("items", [])

    def library_sections(self, library_id, item_limit=20, image_size="small"):
        """The rows of a library's page that have something in them. Not item_limit=1: Silo takes
        titles of earlier rows out of some rows, and one left with no cards isn't listed."""
        return (self.get("/library/%s/sections" % q(library_id), item_limit=item_limit,
                         image_size=image_size) or {}).get("sections", [])

    def library_section_items(self, library_id, section_id, image_size="medium"):
        """One row of a library's page. Unlike Home's, it takes no item_limit."""
        return self.get("/library/%s/sections/%s/items" % (q(library_id), q(section_id)), image_size=image_size) or {}

    def row_added_dates(self, section_id, library_id=None):
        """{content id: date added} for the titles of a Home or library row,
        whose own cards leave it out. The row as a catalog list has it."""
        data = self.catalog(source="section", scope="library" if library_id else "home", section_id=section_id,
                            library_id=library_id, limit=200, image_size="small")
        return {i["content_id"]: i.get("added_at") for i in data.get("items") or [] if i.get("content_id")}

    def library_collections(self, library_id):
        return self.get("/library/%s/collections" % q(library_id)) or {}

    def catalog(self, **params):
        params.setdefault("image_size", "medium")
        return self.get("/catalog", **params) or {}

    def item(self, content_id, image_size="large"):
        return self.get("/catalog/items/%s" % q(content_id), image_size=image_size)

    def watch(self, content_id, file_id=None):
        """Watch detail: file versions with their marker_segments."""
        return self.get("/watch/%s" % q(content_id), file_id=file_id, image_size="medium") or {}

    def seasons(self, series_id, image_size="medium"):
        return (self.get("/catalog/series/%s/seasons" % q(series_id), image_size=image_size) or {}).get("items", [])

    def episodes(self, series_id, season, image_size="medium"):
        return (self.get("/catalog/series/%s/seasons/%s/episodes" % (q(series_id), int(season)),
                         image_size=image_size) or {}).get("items", [])

    def favorites(self, cursor=None, limit=50, image_size="medium"):
        return self.get("/favorites", cursor=cursor, limit=limit, image_size=image_size) or {}

    def watchlist(self, cursor=None, limit=50, image_size="medium"):
        return self.get("/watchlist", cursor=cursor, limit=limit, image_size=image_size) or {}

    def progress(self, status="in_progress", cursor=None, limit=50):
        return self.get("/progress", status=status, cursor=cursor, limit=limit) or {}

    # ---------------------------------------------------------------- user state
    def set_favorite(self, content_id, on):
        self.call("PUT" if on else "DELETE", "/favorites/%s" % q(content_id))

    def set_watchlist(self, content_id, on):
        self.call("PUT" if on else "DELETE", "/watchlist/%s" % q(content_id))

    def set_watched(self, content_id, on):
        self.call("POST" if on else "DELETE", "/watched/%s" % q(content_id))

    def clear_resume(self, media_item_id):
        self.call("DELETE", "/progress/%s/position" % q(media_item_id))

    # ---------------------------------------------------------------- playback
    def installation_id(self):
        iid = self.state.get("installation_id")
        if iid:
            return iid
        caps = self.get("/playback/capabilities") or {}
        iid = caps.get("installation_id") or ""
        if iid:
            self.state.update(installation_id=iid)
        return iid

    def _playback_call(self, method, path, body):
        """A playback call carrying the server's installation id. A server
        that was reinstalled has a new one (409 installation_changed): read
        it again and retry once."""
        for attempt in (0, 1):
            body = dict(body, installation_id=self.installation_id())
            try:
                return self.call(method, path, body=body)
            except SiloError as exc:
                if attempt or exc.status != 409 or exc.code != "installation_changed":
                    raise
                self.log("server installation changed; reading it again")
                self.state.update(installation_id=None)

    def playback_start(self, body):
        return self._playback_call("POST", "/playback/start", body)

    def playback_progress(self, session_id, sequence, position, paused):
        return self._playback_call("POST", "/playback/%s/progress" % q(session_id), {
            "sequence": int(sequence),
            "position": float(max(position, 0)),
            "is_paused": bool(paused),
        })

    def playback_stop(self, session_id, stop_id, sequence=None, position=None, paused=False):
        body = {"stop_id": stop_id}
        if sequence is not None and position is not None:
            body.update(sequence=int(sequence), position=float(max(position, 0)), is_paused=bool(paused))
        return self._playback_call("DELETE", "/playback/%s" % q(session_id), body)

    # ---------------------------------------------------------------- calendar
    def request_status(self):
        return self.get("/requests/status") or {}

    def request_detail(self, media_type, tmdb_id):
        return self.get("/requests/detail/%s/%s" % (q(media_type), int(tmdb_id))) or {}

    def create_request(self, body):
        return self.call("POST", "/requests", body=body) or {}

    def calendar(self, start, end, filter_=None, timezone=None):
        """Episodes airing and films released (at home) between two local days."""
        return self.get("/calendar", start=start, end=end, filter=filter_, timezone=timezone) or {}

    # ---------------------------------------------------------------- downloads
    # Managed (device) downloads: X-Silo-Device-Id, sent on every request,
    # makes them this Kodi's entries.
    def download_capability(self):
        return self.get("/capabilities/downloads") or {}

    def create_download(self, body):
        return self.call("POST", "/downloads", body=body) or {}

    def list_downloads(self):
        out, cursor = [], None
        while True:
            page = self.get("/downloads", limit=100, cursor=cursor) or {}
            out += page.get("items") or []
            info = page.get("page") or {}
            cursor = info.get("next_cursor")
            if not info.get("has_more") or not cursor:
                return out

    def report_download(self, download_id, status, revision, updated_at):
        return self.call("PATCH", "/downloads/%s" % q(download_id),
                         body={"status": status, "revision": int(revision), "updated_at": updated_at})

    def delete_download(self, download_id):
        return self.call("DELETE", "/downloads/%s" % q(download_id))

    def prepare_download(self, download_id):
        return self.call("POST", "/downloads/%s/prepare" % q(download_id), body={})

    def download_manifest(self, download_id):
        return self.get("/downloads/%s/manifest" % q(download_id)) or {}

    def open_download(self, download_id, offset=0):
        """The download's bytes as an open HTTP response, from byte `offset`
        (a 206 when the server honours the range). Raises SiloError."""
        url = self.server + API + "/downloads/%s/file" % q(download_id)
        for attempt in (0, 1):
            if self._expiring():
                self.refresh()
            hdrs = {"User-Agent": USER_AGENT, "X-Silo-Device-Id": self.state.get("device_id"),
                    "X-Silo-Device-Name": self.device_name, "X-Silo-Device-Platform": "kodi"}
            hdrs.update(self.auth_headers())
            if offset:
                hdrs["Range"] = "bytes=%d-" % offset
            try:
                return request.urlopen(request.Request(url, headers=hdrs), timeout=60, context=self._ctx)
            except urlerror.HTTPError as exc:
                if exc.code == 401 and attempt == 0 and self.state.get("refresh_token"):
                    self.refresh()
                    continue
                code = ""
                try:
                    payload = json.loads(exc.read().decode("utf-8"))
                    code = (payload.get("type") or payload.get("code") or "").rsplit("/", 1)[-1]
                except (ValueError, AttributeError):
                    pass
                raise SiloError(exc.code, code, str(exc))
            except (urlerror.URLError, OSError) as exc:
                raise SiloError(0, "network", str(getattr(exc, "reason", exc)))

    def sync_progress(self, items):
        """Offline progress: [{media_item_id, position_ms, duration_ms, updated_at}]."""
        return self.call("POST", "/sync/progress", body={"items": items}) or {}


def q(value):
    return parse.quote(str(value), safe="")
