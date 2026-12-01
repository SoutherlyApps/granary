// Second line of defence: the add-on already cleans the log before upload,
// but anything that slips through must not reach a public issue.

const RULES = [
  // JSON web tokens (Silo access/refresh tokens, signed stream tokens)
  [/eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}/g, "<token>"],
  // Authorization headers
  [/(Bearer|Basic)\s+[A-Za-z0-9._~+\/=-]{8,}/gi, "$1 <token>"],
  // Query-string secrets
  [/([?&](?:st|token|access_token|api_key|apikey|key|sig|signature|password|pw)=)[^&\s"'<>]+/gi, "$1<redacted>"],
  // "access_token": "...", password=..., X-Profile-Token: ...
  [/("?(?:access_token|refresh_token|profile_token|device_code|password|pin|binding_secret)"?\s*[:=]\s*"?)[^",\s}]+/gi,
    "$1<redacted>"],
  [/(X-(?:Profile|Emby|MediaBrowser)-Token[:=]\s*)\S+/gi, "$1<redacted>"],
  // e-mail addresses
  [/[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}/g, "<email>"],
  // URLs with credentials (scheme://user:pass@host)
  [/([a-z][a-z0-9+.-]*:\/\/)[^\s\/:@]+:[^\s\/@]+@/gi, "$1<user>:<pass>@"],
  // IPv4 addresses (keep the first part, which tells local from public)
  [/\b(\d{1,3})\.(\d{1,3})\.(\d{1,3})\.(\d{1,3})\b/g, (m, a, b) => (Number(a) <= 255 && Number(b) <= 255 ? `${a}.${b}.x.x` : m)],
  // MAC addresses
  [/\b(?:[0-9a-f]{2}[:-]){5}[0-9a-f]{2}\b/gi, "<mac>"],
];

export function redact(text) {
  let out = String(text || "");
  for (const [pattern, replacement] of RULES) out = out.replace(pattern, replacement);
  return out;
}
