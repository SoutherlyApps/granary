// Report storage: Vercel Blob (private) in production, a local folder when
// STORE_DIR is set (tests / local runs).
//
//   reports/<id>/meta.json     status, versions, issue number once filed
//   reports/<id>/log.txt.gz    the cleaned Kodi log, gzip-compressed
//
// Everything expires by itself (Blob TTL): unsent reports after
// PENDING_TTL_DAYS, sent ones RETENTION_DAYS after they became an issue.
// The excerpt in the GitHub issue is the permanent record.

import { promises as fs } from "node:fs";
import path from "node:path";
import zlib from "node:zlib";

const DIR = process.env.STORE_DIR;
export const PENDING_TTL_DAYS = 3;
export const RETENTION_DAYS = Math.min(730, Math.max(1, Number(process.env.LOG_RETENTION_DAYS) || 90));

async function blob() {
  return import("@vercel/blob");
}

async function streamToBuffer(stream) {
  const chunks = [];
  for await (const chunk of stream) chunks.push(Buffer.from(chunk));
  return Buffer.concat(chunks);
}

async function put(name, body, contentType, ttlDays) {
  if (DIR) {
    const file = path.join(DIR, name);
    await fs.mkdir(path.dirname(file), { recursive: true });
    await fs.writeFile(file, body);
    await fs.writeFile(file + ".ttl", String(ttlDays));   // lets tests check expiry
    return;
  }
  const { put: blobPut } = await blob();
  await blobPut(name, body, { access: "private", addRandomSuffix: false, allowOverwrite: true, contentType, ttlDays });
}

async function getBuffer(name) {
  if (DIR) {
    try {
      return await fs.readFile(path.join(DIR, name));
    } catch {
      return null;
    }
  }
  const { get } = await blob();
  const res = await get(name, { access: "private", useCache: false });
  return res ? streamToBuffer(res.stream) : null;
}

async function setTtl(names, ttlDays) {
  if (DIR) {
    for (const name of names) {
      try {
        await fs.access(path.join(DIR, name));
        await fs.writeFile(path.join(DIR, name) + ".ttl", String(ttlDays));
      } catch { /* missing: nothing to extend */ }
    }
    return;
  }
  const { setTtl: blobSetTtl } = await blob();
  await blobSetTtl(names, { ttlDays });   // missing blobs come back as per-item errors
}

export async function getMeta(id) {
  const raw = await getBuffer(`reports/${id}/meta.json`);
  return raw ? JSON.parse(raw.toString("utf8")) : null;
}

export async function putMeta(id, meta, ttlDays) {
  await put(`reports/${id}/meta.json`, JSON.stringify(meta, null, 1), "application/json", ttlDays);
}

export async function putLog(id, text, ttlDays) {
  await put(`reports/${id}/log.txt.gz`, zlib.gzipSync(text), "application/gzip", ttlDays);
}

export async function getLog(id) {
  const gz = await getBuffer(`reports/${id}/log.txt.gz`);
  if (gz) return zlib.gunzipSync(gz).toString("utf8");
  const plain = await getBuffer(`reports/${id}/log.txt`);   // reports from before compression
  return plain ? plain.toString("utf8") : null;
}

// A report became an issue: keep its files RETENTION_DAYS from now.
export async function keepSubmitted(id) {
  await setTtl([`reports/${id}/log.txt.gz`, `reports/${id}/log.txt`], RETENTION_DAYS);
}
