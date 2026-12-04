"""Clean a Kodi log before it leaves the device (no Kodi imports).

Problem reports become public GitHub issues, so the log loses: the Silo
server address, tokens and signed stream links, passwords/PINs, the user's
Silo account and profile names, e-mail addresses, IP and MAC addresses, and
user names in home-folder paths. The report service repeats the generic
rules as a second line of defence.
"""

import re

RULES = [
    (re.compile(r"eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}"), "<token>"),
    (re.compile(r"(Bearer|Basic)\s+[A-Za-z0-9._~+/=-]{8,}", re.I), r"\1 <token>"),
    (re.compile(r"([?&](?:st|token|access_token|api_key|apikey|key|sig|signature|password|pw)=)[^&\s\"'<>|]+", re.I),
     r"\1<redacted>"),
    (re.compile(r"(\"?(?:access_token|refresh_token|profile_token|device_code|password|pin|binding_secret)\"?\s*[:=]\s*\"?)"
                r"[^\",\s}]+", re.I), r"\1<redacted>"),
    (re.compile(r"(X-(?:Profile|Emby|MediaBrowser)-Token[:=]\s*)\S+", re.I), r"\1<redacted>"),
    (re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"), "<email>"),
    (re.compile(r"([a-z][a-z0-9+.-]*://)[^\s/:@]+:[^\s/@]+@", re.I), r"\1<user>:<pass>@"),
    (re.compile(r"\b(\d{1,3})\.(\d{1,3})\.\d{1,3}\.\d{1,3}\b"), r"\1.\2.x.x"),
    (re.compile(r"\b(?:[0-9a-f]{2}[:-]){5}[0-9a-f]{2}\b", re.I), "<mac>"),
    # Home folders: C:\Users\Name\..., /home/name/..., /Users/name/...
    (re.compile(r"([A-Za-z]:\\\\?Users\\\\?)[^\\/\s]+", re.I), r"\1<user>"),
    # ...but only real paths, not URL paths such as /api/v2/home/sections.
    (re.compile(r"(?<![\w./:-])(/(?:home|Users)/)[^/\s]+"), r"\1<user>"),
]


def _host_patterns(server_url):
    """The server's address in the forms it shows up in logs."""
    out = []
    m = re.match(r"^[a-z]+://([^/:]+)(?::(\d+))?", server_url or "", re.I)
    if m:
        host, port = m.group(1), m.group(2)
        if port:
            out.append(re.escape("%s:%s" % (host, port)))
        out.append(r"(?<![A-Za-z0-9.-])" + re.escape(host) + r"(?![A-Za-z0-9-])")
    return out


def clean(text, server_url="", names=(), stream_hosts=()):
    """Return text with private details replaced by <placeholders>.
    `stream_hosts` are other hosts media came from (proxy nodes, CDN names);
    they become <stream-host-1>, <stream-host-2> ... so they stay
    distinguishable without being shown."""
    out = text or ""
    for pat in _host_patterns(server_url):
        out = re.sub(pat, "<silo-server>", out, flags=re.I)
    for i, host in enumerate(h for h in stream_hosts or () if h):
        for pat in _host_patterns("https://" + host):
            out = re.sub(pat, "<stream-host-%d>" % (i + 1), out, flags=re.I)
    for pattern, repl in RULES:
        out = pattern.sub(repl, out)
    for name in names:
        name = (name or "").strip()
        # Skip very short or generic names that would mangle ordinary words.
        if len(name) >= 3 and name.lower() not in ("kodi", "admin", "user", "main", "default", "silo", "home"):
            pat = re.compile(r"(?<![A-Za-z0-9])" + re.escape(name) + r"(?![A-Za-z0-9])", re.I)
            # Not inside web addresses: Silo's API paths and add-on repository
            # hosts (e.g. /home/sections, <owner>.github.io) are not personal,
            # and rewriting them makes the log misleading.
            parts = URL_RE.split(out)
            out = "".join(p if i % 2 else pat.sub("<user>", p) for i, p in enumerate(parts))
    return out


# A web address, including placeholders already put in by the rules above.
URL_RE = re.compile(r"([a-z][a-z0-9+.-]*://(?:<[a-z-]+>|[^\s\"'<>|])+)", re.I)


def tail(text, max_bytes):
    """The last max_bytes of a log, starting on a whole line."""
    data = text.encode("utf-8", "replace")
    if len(data) <= max_bytes:
        return text
    cut = data[-max_bytes:].decode("utf-8", "replace")
    nl = cut.find("\n")
    return "[... earlier log trimmed ...]\n" + (cut[nl + 1:] if nl >= 0 else cut)
