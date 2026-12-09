// Starts the relay + a fake GitHub for the Kodi-side tests; prints {"relay": url, "github": url}.
//   STORE_DIR=/tmp/x node relay/test/serve-local.js
import fs from "node:fs";
import os from "node:os";
import path from "node:path";

process.env.STORE_DIR = process.env.STORE_DIR || fs.mkdtempSync(path.join(os.tmpdir(), "granary-relay-"));
process.env.GITHUB_REPO = process.env.GITHUB_REPO || "SoutherlyApps/granary";
process.env.GITHUB_TOKEN = process.env.GITHUB_TOKEN || "test-token";
fs.mkdirSync(process.env.STORE_DIR, { recursive: true });
const { start, fakeGitHub } = await import("./devserver.js");
const gh = await fakeGitHub();
process.env.GITHUB_API_URL = `http://127.0.0.1:${gh.server.address().port}`;
const relay = await start();
console.log(JSON.stringify({ relay: `http://127.0.0.1:${relay.address().port}`, github: process.env.GITHUB_API_URL,
  store: process.env.STORE_DIR }));
setInterval(() => fs.writeFileSync(path.join(process.env.STORE_DIR, "issues.json"), JSON.stringify(gh.issues)), 200);
