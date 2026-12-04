"""Name the CDN or proxy a stream comes through, from its response headers,
for the log (no Kodi imports).

Silo can send media from the API server itself, from a stream proxy node, or
through a CDN in front of either. The provider and its edge location (POP)
are in well-known response headers, so one small ranged request after
playback starts tells us which path a stream took.
"""

import re
import time
from urllib import request
from urllib.parse import urlsplit

PROBE_BYTES = 1024 * 1024   # enough to time the transfer, small next to a stream

# Headers worth keeping in the log as they are (lower case).
KEEP = ("server", "via", "x-cache", "x-cache-status", "cf-cache-status", "cf-ray", "x-amz-cf-pop",
        "x-amz-cf-id", "x-served-by", "x-azure-ref", "cdn-pullzone", "cdn-cache", "cdn-requestcountrycode",
        "x-akamai-request-id", "x-edge-location", "x-id", "age", "x-silo-node", "x-proxy-cache")


def _lower(headers):
    out = {}
    for k, v in (headers.items() if hasattr(headers, "items") else headers or []):
        out[str(k).lower()] = str(v)
    return out


def identify(headers):
    """(provider, pop, cache) from response headers; '' where unknown."""
    h = _lower(headers)
    server = h.get("server", "").lower()
    via = h.get("via", "").lower()
    xcache = h.get("x-cache", "")
    if "cf-ray" in h or server == "cloudflare":
        ray = h.get("cf-ray", "")
        return "Cloudflare", ray.rsplit("-", 1)[-1] if "-" in ray else "", h.get("cf-cache-status", "")
    if "x-amz-cf-pop" in h or "cloudfront" in via or "cloudfront" in xcache.lower():
        cache = xcache.split(" from ")[0] if xcache else ""
        return "Amazon CloudFront", h.get("x-amz-cf-pop", ""), cache
    if server.startswith("bunnycdn") or "cdn-pullzone" in h:
        return "Bunny CDN", server.split("-", 1)[1].upper() if "-" in server else "", h.get("cdn-cache", "")
    if "x-served-by" in h and ("cache-" in h["x-served-by"] or "fastly" in via or "varnish" in via):
        pops = re.findall(r"cache-[a-z0-9]+-([A-Za-z]{3})\b", h["x-served-by"])
        return "Fastly", "-".join(p.upper() for p in pops), xcache
    if "akamai" in server or "x-akamai-request-id" in h:
        return "Akamai", "", xcache
    if "x-azure-ref" in h:
        return "Azure Front Door", "", xcache
    if "google" in via or server in ("google frontend", "gws"):
        return "Google Cloud CDN", "", xcache
    if "keycdn" in server:
        return "KeyCDN", h.get("x-edge-location", ""), xcache
    if "gcore" in server:
        return "Gcore", "", h.get("cache", xcache)
    return "", "", xcache or h.get("x-cache-status", "")


def describe(headers, status=None):
    """One log-friendly line: provider, POP, cache, then the raw headers."""
    provider, pop, cache = identify(headers)
    h = _lower(headers)
    parts = ["CDN: %s" % (provider or "none recognised")]
    if pop:
        parts.append("POP %s" % pop)
    if cache:
        parts.append("cache %s" % cache)
    if status is not None:
        parts.append("HTTP %s" % status)
    raw = ", ".join("%s=%s" % (k, h[k]) for k in KEEP if k in h)
    return "; ".join(parts) + (" [%s]" % raw if raw else "")


def host_of(url):
    try:
        return urlsplit(url).hostname or ""
    except ValueError:
        return ""


def probe(url, headers=None, timeout=8, context=None, nbytes=PROBE_BYTES):
    """Fetch the start of a stream. Returns a dict: status, headers, ms to
    first byte, kbps over the bytes read, or error."""
    hdrs = {"Range": "bytes=0-%d" % (nbytes - 1), "User-Agent": "Granary-Kodi"}
    hdrs.update(headers or {})
    out = {"host": host_of(url)}
    started = time.time()
    try:
        resp = request.urlopen(request.Request(url, headers=hdrs), timeout=timeout, context=context)
    except Exception as exc:  # noqa: BLE001
        status = getattr(exc, "code", None)
        out.update(status=status, headers=_lower(getattr(exc, "headers", None) or {}),
                   error=str(getattr(exc, "reason", exc)))
        return out
    try:
        out["status"] = resp.getcode()
        out["headers"] = _lower(resp.headers)
        first = resp.read(1)
        out["ttfb_ms"] = int((time.time() - started) * 1000)
        got, t0 = len(first), time.time()
        while got < nbytes:
            chunk = resp.read(min(65536, nbytes - got))
            if not chunk:
                break
            got += len(chunk)
        secs = time.time() - t0
        if got > 65536 and secs > 0:
            out["kbps"] = int(got * 8 / 1000 / secs)
    except Exception as exc:  # noqa: BLE001
        out["error"] = str(exc)
    finally:
        try:
            resp.close()
        except Exception:  # noqa: BLE001
            pass
    return out


def summary(result, server_url=""):
    """The log line for a probe() result."""
    host = result.get("host") or "?"
    where = "the Silo server" if host and host == host_of(server_url) else "a separate host %s" % host
    line = "stream source: %s; %s" % (where, describe(result.get("headers") or {}, result.get("status")))
    if result.get("ttfb_ms") is not None:
        line += "; first byte %d ms" % result["ttfb_ms"]
    if result.get("kbps"):
        line += "; %.1f Mbit/s over the first MB" % (result["kbps"] / 1000.0)
    if result.get("error"):
        line += "; error: %s" % result["error"]
    return line
