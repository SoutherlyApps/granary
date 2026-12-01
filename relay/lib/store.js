// Report storage: Vercel Blob (private) in production, a local folder when
// STORE_DIR is set (tests / local runs).
//
//   reports/<id>/meta.json   status, versions, issue number once filed
//   reports/<id>/log.txt     the cleaned Kodi log

import { promises as fs } from "node:fs";
import path from "node:path";

const DIR = process.env.STORE_DIR;

async function blob() {
  return import("@vercel/blob");
}

async function streamToString(stream) {
  const chunks = [];
  for await (const chunk of stream) chunks.push(Buffer.from(chunk));
  return Buffer.concat(chunks).toString("utf8");
}

export async function putText(name, text, contentType = "text/plain; charset=utf-8") {
  if (DIR) {
    const file = path.join(DIR, name);
    await fs.mkdir(path.dirname(file), { recursive: true });
    await fs.writeFile(file, text);
    return;
  }
  const { put } = await blob();
  await put(name, text, {
    access: "private",
    addRandomSuffix: false,
    allowOverwrite: true,
    contentType,
  });
}

export async function getText(name) {
  if (DIR) {
    try {
      return await fs.readFile(path.join(DIR, name), "utf8");
    } catch {
      return null;
    }
  }
  const { get } = await blob();
  const res = await get(name, { access: "private", useCache: false });
  if (!res) return null;
  return streamToString(res.stream);
}

export async function getMeta(id) {
  const raw = await getText(`reports/${id}/meta.json`);
  return raw ? JSON.parse(raw) : null;
}

export async function putMeta(id, meta) {
  await putText(`reports/${id}/meta.json`, JSON.stringify(meta, null, 1), "application/json");
}

export async function getLog(id) {
  return getText(`reports/${id}/log.txt`);
}

export async function putLog(id, text) {
  await putText(`reports/${id}/log.txt`, text);
}
