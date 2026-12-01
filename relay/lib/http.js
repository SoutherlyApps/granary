// Small helpers so the handlers run the same on Vercel and in the local test server.
import crypto from "node:crypto";

export const MAX_BODY = 4 * 1024 * 1024; // Vercel's request limit is 4.5 MB

export async function readBody(req) {
  if (req.body !== undefined && req.body !== null && typeof req.body !== "string" && !Buffer.isBuffer(req.body)) {
    return req.body; // already parsed by Vercel
  }
  let raw = req.body;
  if (raw === undefined || raw === null) {
    const chunks = [];
    let size = 0;
    for await (const chunk of req) {
      size += chunk.length;
      if (size > MAX_BODY) throw Object.assign(new Error("Request too large"), { status: 413 });
      chunks.push(chunk);
    }
    raw = Buffer.concat(chunks);
  }
  const text = Buffer.isBuffer(raw) ? raw.toString("utf8") : String(raw);
  const type = String(req.headers["content-type"] || "");
  if (type.includes("application/json")) return text ? JSON.parse(text) : {};
  if (type.includes("application/x-www-form-urlencoded")) return Object.fromEntries(new URLSearchParams(text));
  return text;
}

export function send(res, status, body, type = "application/json; charset=utf-8", extra = {}) {
  res.statusCode = status;
  res.setHeader("Content-Type", type);
  res.setHeader("Cache-Control", "no-store");
  res.setHeader("X-Content-Type-Options", "nosniff");
  for (const [k, v] of Object.entries(extra)) res.setHeader(k, v);
  res.end(typeof body === "string" || Buffer.isBuffer(body) ? body : JSON.stringify(body));
}

export function json(res, status, obj) {
  send(res, status, obj);
}

export function html(res, status, page) {
  send(res, status, page, "text/html; charset=utf-8", {
    "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; base-uri 'none'",
    "Referrer-Policy": "no-referrer",
  });
}

export function query(req) {
  const url = new URL(req.url, "http://local");
  return Object.fromEntries(url.searchParams);
}

export function baseUrl(req) {
  if (process.env.PUBLIC_BASE_URL) return process.env.PUBLIC_BASE_URL.replace(/\/+$/, "");
  const proto = String(req.headers["x-forwarded-proto"] || "https").split(",")[0];
  const host = req.headers["x-forwarded-host"] || req.headers.host;
  return `${proto}://${host}`;
}

// Report ids: 12 characters without look-alikes (0/o, 1/l/i), ~59 bits.
const ALPHABET = "abcdefghjkmnpqrstuvwxyz23456789";
export function newId() {
  const bytes = crypto.randomBytes(12);
  return Array.from(bytes, (b) => ALPHABET[b % ALPHABET.length]).join("");
}

export function validId(id) {
  return typeof id === "string" && /^[a-hjkmnp-z2-9]{12}$/.test(id);
}

export const EXPIRY_MS = 48 * 3600 * 1000;

export function expired(meta) {
  return meta.status === "pending" && Date.now() - Date.parse(meta.created) > EXPIRY_MS;
}

export function escapeHtml(s) {
  return String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
}
