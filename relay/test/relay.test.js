import { test, before, after } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import zlib from "node:zlib";

process.env.STORE_DIR = fs.mkdtempSync(path.join(os.tmpdir(), "granary-relay-"));
process.env.GITHUB_REPO = "SoutherlyApps/granary";
process.env.GITHUB_TOKEN = "test-token";

const { start, fakeGitHub } = await import("./devserver.js");
let relay, gh, base;

before(async () => {
  gh = await fakeGitHub();
  process.env.GITHUB_API_URL = `http://127.0.0.1:${gh.server.address().port}`;
  relay = await start();
  base = `http://127.0.0.1:${relay.address().port}`;
});
after(() => { relay.close(); gh.server.close(); });

const LOG = [
  "2026-12-01 08:15:01.000 T:1 info <general>: [plugin.video.granary] GET http://10.0.0.5:8090/api/v2/catalog?x=1",
  "2026-12-01 08:15:02.000 T:1 info <general>: VideoPlayer::OpenFile: http://silo.example.com/api/v2/stream/abc?st=eyJhbGciOiJIUzI1NiJ9.eyJzaWQiOiJ4eHh4eHh4eCJ9.c2lnbmF0dXJlc2ln",
  "2026-12-01 08:15:03.000 T:1 info <general>: Authorization: Bearer abcdefghijklmnop1234",
  "2026-12-01 08:15:04.000 T:1 error <general>: something broke for andrew@example.com",
  "2026-12-01 08:15:05.000 T:1 debug <general>: unrelated noise line",
].join("\n");

async function upload(log = LOG) {
  const res = await fetch(`${base}/api/upload`, {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ log: zlib.gzipSync(log).toString("base64"),
      meta: { addon_version: "1.2.0", kodi_version: "22.0", platform: "Android", debug_logging: true } }),
  });
  assert.equal(res.status, 201);
  return res.json();
}

async function submit(fields) {
  return fetch(`${base}/api/report`, {
    method: "POST", headers: { "Content-Type": "application/x-www-form-urlencoded" },
    body: new URLSearchParams(fields).toString(), redirect: "manual",
  });
}

test("upload, form, required description, issue, status, log", async () => {
  const up = await upload();
  assert.match(up.id, /^[a-hjkmnp-z2-9]{12}$/);
  assert.equal(up.url, `${base}/r/${up.id}`);

  const qr = await fetch(up.qr);
  assert.equal(qr.headers.get("content-type"), "image/png");
  assert.ok((await qr.arrayBuffer()).byteLength > 500);

  const form = await (await fetch(up.url)).text();
  assert.match(form, /What happened\?/);
  assert.match(form, /Granary 1\.2\.0, Kodi 22\.0 on Android/);

  let st = await (await fetch(up.status_url)).json();
  assert.equal(st.status, "pending");

  // Too short / meaningless descriptions are refused and the text is kept.
  for (const description of ["", "doesn't work", "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"]) {
    const res = await submit({ id: up.id, title: "Playback fails", description });
    assert.equal(res.status, 422);
    assert.match(await res.text(), /Reports without a description are not accepted/);
  }
  assert.equal(gh.issues.length, 0);

  const desc = "Pressing play on the 4K version of Police Story spins for a while and then says playback failed.";
  const res = await submit({ id: up.id, title: "4K Police Story won't play", description: desc, steps: "1. Movies\n2. Play", name: "Sam" });
  assert.equal(res.status, 200);
  assert.match(await res.text(), /Issue <strong>#1<\/strong>/);
  assert.equal(gh.issues.length, 1);
  const issue = gh.issues[0];
  assert.equal(issue.title, "[Kodi] 4K Police Story won't play");
  assert.deepEqual(issue.labels, ["kodi-report"]);
  assert.match(issue.body, /### What happened\n\n.*Police Story/);
  assert.match(issue.body, /\| Granary \| 1\.2\.0 \|/);
  assert.match(issue.body, /plugin\.video\.granary/);
  assert.doesNotMatch(issue.body, /unrelated noise/);
  assert.doesNotMatch(issue.body, /eyJhbGci|abcdefghijklmnop1234|andrew@example\.com|10\.0\.0\.5/);
  assert.match(issue.body, /by \*\*Sam\*\*/);

  st = await (await fetch(up.status_url)).json();
  assert.deepEqual(st, { status: "submitted", issue_number: 1, issue_url: "https://github.com/SoutherlyApps/granary/issues/1" });

  // Submitting again doesn't make a second issue.
  await submit({ id: up.id, title: "again again", description: desc });
  assert.equal(gh.issues.length, 1);

  const full = await (await fetch(`${base}/l/${up.id}`)).text();
  assert.match(full, /unrelated noise line/);
  assert.doesNotMatch(full, /eyJhbGci|abcdefghijklmnop1234|andrew@example\.com/);
  assert.match(full, /10\.0\.x\.x/);
});

test("log is private until submitted; bad ids; honeypot; expiry", async () => {
  const up = await upload();
  assert.equal((await fetch(`${base}/l/${up.id}`)).status, 404);
  assert.equal((await fetch(`${base}/r/not-an-id`)).status, 404);
  assert.equal((await fetch(`${base}/r/abcdefghjkmn`)).status, 404);
  const hp = await submit({ id: up.id, title: "Real title here", description: "x".repeat(10) + " a real looking description of a problem", website: "spam" });
  assert.equal(hp.status, 400);
  // Age the report past 48 h.
  const metaFile = path.join(process.env.STORE_DIR, "reports", up.id, "meta.json");
  const meta = JSON.parse(fs.readFileSync(metaFile, "utf8"));
  meta.created = new Date(Date.now() - 49 * 3600 * 1000).toISOString();
  fs.writeFileSync(metaFile, JSON.stringify(meta));
  assert.equal((await fetch(up.url)).status, 410);
  assert.equal((await (await fetch(up.status_url)).json()).status, "expired");
});

test("retention: unsent reports expire in 3 days, sent ones keep the log 90 days, then a clear message", async () => {
  const dir = path.join(process.env.STORE_DIR, "reports");
  const ttl = (id, f) => fs.readFileSync(path.join(dir, id, f + ".ttl"), "utf8");
  const up = await upload();
  assert.ok(fs.existsSync(path.join(dir, up.id, "log.txt.gz")), "log stored compressed");
  assert.equal(ttl(up.id, "log.txt.gz"), "3");
  assert.equal(ttl(up.id, "meta.json"), "3");
  const desc = "Subtitles show in German although I picked the English external file before playback.";
  assert.equal((await submit({ id: up.id, title: "Wrong subtitle language", description: desc })).status, 200);
  assert.equal(ttl(up.id, "log.txt.gz"), "90");
  assert.equal(ttl(up.id, "meta.json"), "90");
  assert.match(gh.issues.at(-1).body, /\(kept 90 days\)/);
  assert.match(await (await fetch(`${base}/l/${up.id}`)).text(), /unrelated noise line/);
  fs.rmSync(path.join(dir, up.id, "log.txt.gz"));          // what the TTL does after 90 days
  const gone = await fetch(`${base}/l/${up.id}`);
  assert.equal(gone.status, 404);
  assert.match(await gone.text(), /kept for 90 days after a report and then deleted/);
});

test("rejects oversized logs and non-JSON uploads", async () => {
  const huge = zlib.gzipSync(Buffer.alloc(9 * 1024 * 1024, 65)).toString("base64");
  const res = await fetch(`${base}/api/upload`, { method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ log: huge, meta: {} }) });
  assert.equal(res.status, 413);
  const bad = await fetch(`${base}/api/upload`, { method: "POST", headers: { "Content-Type": "text/plain" }, body: "hello" });
  assert.equal(bad.status, 400);
});

test("GitHub failure keeps the text and can be retried", async () => {
  const up = await upload();
  const saved = process.env.GITHUB_TOKEN;
  process.env.GITHUB_TOKEN = "";
  const desc = "The Watchlist shows the same film twice after adding it from the context menu.";
  const res = await submit({ id: up.id, title: "Duplicate in watchlist", description: desc });
  assert.equal(res.status, 503);
  assert.match(await res.text(), /Duplicate in watchlist/);
  process.env.GITHUB_TOKEN = saved;
  assert.equal((await submit({ id: up.id, title: "Duplicate in watchlist", description: desc })).status, 200);
});

test("excerpt: Granary lines and Granary tracebacks only, Android tracebacks joined, menu noise dropped", async () => {
  const { excerpt } = await import("../lib/report.js");
  const L = (t, th, lvl, msg) => `2026-12-01 16:51:${t} T:${th}    ${lvl} <general>: ${msg}`;
  const log = [
    L("10.000", "1", "error", "CAddonInfoBuilder::Generate: No platform for add-on vfs.libarchive"),
    L("29.604", "7", "error", "Exception in thread "),
    L("29.605", "7", "error", "Traceback (most recent call last):"),
    L("29.606", "7", "error", '  File "/x/addons/plugin.video.themoviedb.helper/cronjob.py", line 99, in run'),
    L("29.606", "7", "info", "Skipped 10 duplicate messages.."),
    L("29.606", "7", "error", '  File "/x/addons/plugin.video.themoviedb.helper/other.py", line 5, in f'),
    L("29.607", "7", "error", "KeyError: 'x'"),
    L("40.000", "2", "info", "[plugin.video.granary] route play {'id': 'movie-1'}"),
    L("40.100", "2", "error", "Traceback (most recent call last):"),
    L("40.101", "2", "error", ""),
    L("40.102", "2", "error", '  File "/x/addons/plugin.video.granary/resources/lib/granary/player.py", line 10, in play'),
    L("40.103", "2", "error", "    ^"),
    L("40.104", "2", "error", "ValueError: boom"),
    L("41.000", "3", "warning", "CCurlFile::Stat - something near Granary"),
    L("42.000", "1", "error", "CSomething: an error near Granary activity"),
    L("50.000", "4", "error", "GetDirectory - Error getting plugin://plugin.video.granary/?action=report"),
    L("51.000", "4", "debug", "CPythonInvoker(40): /storage/.kodi/addons/plugin.video.granary"),
    L("05.000", "5", "error", "CCurlFile::Open - <https://r.aussieaddons.com/repository/matrix/addons.xml.md5> Failed with code 0:"),
    L("06.000", "5", "error", "CCurlFile::Open - <https://<silo-server>/api/v2/stream/abc?st=<token>> Failed with code 0:"),
  ].join("\n");
  const ex = excerpt(log);
  assert.doesNotMatch(ex, /themoviedb|vfs\.libarchive|aussieaddons/);
  assert.match(ex, /<silo-server>\/api\/v2\/stream/);
  assert.doesNotMatch(ex, /action=report|CPythonInvoker/);
  assert.match(ex, /route play/);
  assert.match(ex, /\(traceback, joined\)\nTraceback \(most recent call last\):\n {2}File ".*granary\/player\.py", line 10, in play\nValueError: boom/);
  assert.match(ex, /CCurlFile::Stat/);
  assert.match(ex, /an error near Granary activity/);
});
