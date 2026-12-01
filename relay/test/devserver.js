// Runs the Vercel functions locally with the same rewrites as vercel.json.
//   STORE_DIR=/tmp/reports GITHUB_REPO=o/r GITHUB_TOKEN=x node test/devserver.js 3000
import http from "node:http";

const routes = {
  "/api/upload": "../api/upload.js", "/api/form": "../api/form.js", "/api/report": "../api/report.js",
  "/api/status": "../api/status.js", "/api/qr": "../api/qr.js", "/api/log": "../api/log.js", "/api/index": "../api/index.js",
};

export function start(port = 0) {
  const server = http.createServer(async (req, res) => {
    const url = new URL(req.url, "http://local");
    req.headers["x-forwarded-proto"] = req.headers["x-forwarded-proto"] || "http";
    let m;
    if ((m = url.pathname.match(/^\/r\/([^/]+)$/))) req.url = `/api/form?id=${m[1]}`;
    else if ((m = url.pathname.match(/^\/l\/([^/]+)$/))) req.url = `/api/log?id=${m[1]}`;
    else if (url.pathname === "/") req.url = "/api/index";
    const path = new URL(req.url, "http://local").pathname;
    const mod = routes[path];
    if (!mod) { res.statusCode = 404; return res.end("not found"); }
    try {
      const { default: handler } = await import(new URL(mod, import.meta.url));
      await handler(req, res);
    } catch (err) {
      res.statusCode = 500; res.end(String(err.stack || err));
    }
  });
  return new Promise((resolve) => server.listen(port, "127.0.0.1", () => resolve(server)));
}

// Fake GitHub issues API: records issues, numbers them from 1.
export function fakeGitHub(port = 0) {
  const issues = [];
  const server = http.createServer(async (req, res) => {
    const chunks = [];
    for await (const c of req) chunks.push(c);
    const m = req.url.match(/^\/repos\/([^/]+\/[^/]+)\/issues$/);
    if (req.method === "POST" && m && /^Bearer \S+/.test(req.headers.authorization || "")) {
      const body = JSON.parse(Buffer.concat(chunks).toString());
      const issue = { ...body, repo: m[1], number: issues.length + 1, html_url: `https://github.com/${m[1]}/issues/${issues.length + 1}` };
      issues.push(issue);
      res.writeHead(201, { "Content-Type": "application/json" });
      return res.end(JSON.stringify(issue));
    }
    res.writeHead(401, { "Content-Type": "application/json" });
    res.end(JSON.stringify({ message: "Bad credentials" }));
  });
  return new Promise((resolve) => server.listen(port, "127.0.0.1", () => resolve({ server, issues })));
}

if (process.argv[1] && process.argv[1].endsWith("devserver.js")) {
  const s = await start(Number(process.argv[2] || 3000));
  console.log("relay on", s.address());
}
