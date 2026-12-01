// POST /api/upload  (from Kodi)
// { log: base64(gzip(text)) | null, meta: {addon_version, kodi_version, platform, device, debug_logging, server_version} }
// -> { id, url, qr, status_url, expires_in }
import zlib from "node:zlib";
import { readBody, json, newId, baseUrl, EXPIRY_MS } from "../lib/http.js";
import { redact } from "../lib/redact.js";
import { putLog, putMeta, PENDING_TTL_DAYS } from "../lib/store.js";

const MAX_LOG = 8 * 1024 * 1024; // after decompression
const META_KEYS = ["addon_version", "kodi_version", "platform", "device", "debug_logging", "server_version"];

export default async function handler(req, res) {
  if (req.method !== "POST") return json(res, 405, { error: "POST only" });
  try {
    const body = await readBody(req);
    if (!body || typeof body !== "object") return json(res, 400, { error: "JSON body expected" });
    let log = "";
    if (body.log) {
      const buf = zlib.gunzipSync(Buffer.from(String(body.log), "base64"), { maxOutputLength: MAX_LOG });
      log = redact(buf.toString("utf8"));
    }
    const meta = {};
    for (const k of META_KEYS) {
      const v = body.meta && body.meta[k];
      if (v !== undefined && v !== null) meta[k] = typeof v === "boolean" ? v : redact(String(v).slice(0, 120));
    }
    const id = newId();
    if (log) await putLog(id, log, PENDING_TTL_DAYS);
    await putMeta(id, { id, status: "pending", created: new Date().toISOString(), log_bytes: log.length, meta },
      PENDING_TTL_DAYS);
    const base = baseUrl(req);
    return json(res, 201, {
      id,
      url: `${base}/r/${id}`,
      qr: `${base}/api/qr?id=${id}`,
      status_url: `${base}/api/status?id=${id}`,
      expires_in: Math.round(EXPIRY_MS / 1000),
    });
  } catch (err) {
    const status = err.status || (err.code === "ERR_BUFFER_TOO_LARGE" || /maxOutputLength|too large/i.test(err.message) ? 413 : 400);
    return json(res, status, { error: status === 413 ? "Log too large" : `Upload failed: ${err.message}` });
  }
}
