// The phone pages. Plain HTML, no scripts, works on any phone browser. Dark by default.
import { escapeHtml as e, EXPIRY_MS } from "./http.js";
import { LIMITS } from "./report.js";

const STYLE = `
/* Dark by default (people often report mid-film, in a dark room), in Granary's
   dusk colours. "Light page" at the top swaps to light, with no scripts. */
body { --bg:#141A2E; --card:#1C2440; --ink:#ECE6D8; --muted:#AEB4C8; --accent:#F0A56E; --line:#34406A;
  --err:#FF9A8C; --btn:#C4703C; --btn-ink:#141A2E; }
body:has(#light:checked) { --bg:#f6f3ee; --card:#fff; --ink:#1d1b18; --muted:#6b645a; --accent:#8a2e22; --line:#ddd4c7;
  --err:#b3261e; --btn:#8a2e22; --btn-ink:#fff; }
* { box-sizing: border-box; }
html { background:#141A2E; }
body { margin:0; min-height:100vh; background:var(--bg); color:var(--ink); color-scheme:dark;
  font:16px/1.5 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif; }
body:has(#light:checked) { color-scheme:light; }
main { max-width:640px; margin:0 auto; padding:14px 16px 48px; }
.top { display:flex; justify-content:space-between; align-items:center; gap:12px; margin:0 0 10px; }
.brand { font-weight:700; color:var(--muted); font-size:.95rem; }
.mode { display:flex; align-items:center; gap:6px; font-size:.88rem; color:var(--muted); font-weight:400; margin:0; }
.mode input { width:18px; height:18px; accent-color:var(--btn); }
h1 { font-size:1.4rem; margin:.2em 0 .1em; }
.sub { color:var(--muted); margin:0 0 1.2em; }
.card { background:var(--card); border:1px solid var(--line); border-radius:14px; padding:16px; margin:0 0 14px; }
label { display:block; font-weight:600; margin:14px 0 4px; }
.hint { color:var(--muted); font-size:.88rem; font-weight:400; }
input[type=text], textarea { width:100%; font:inherit; color:inherit; background:transparent; border:1px solid var(--line); border-radius:10px; padding:10px 12px; }
::placeholder { color:var(--muted); opacity:.8; }
textarea { min-height:9em; resize:vertical; }
input:focus, textarea:focus { outline:2px solid var(--accent); outline-offset:1px; }
.err { color:var(--err); font-size:.9rem; margin-top:4px; }
button { margin-top:18px; width:100%; font:inherit; font-weight:700; color:var(--btn-ink); background:var(--btn); border:0; border-radius:12px; padding:14px; }
button:focus-visible { outline:3px solid var(--accent); outline-offset:2px; }
.meta { font-size:.9rem; color:var(--muted); margin:0; padding-left:1.1em; }
.big { font-size:1.15rem; }
a { color:var(--accent); }
.hp { position:absolute; left:-5000px; }
`;

function layout(title, inner) {
  return `<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex">
<title>${e(title)}</title><style>${STYLE}</style></head>
<body><main>
<div class="top"><span class="brand">Granary for Silo</span>
<label class="mode"><input type="checkbox" id="light"> Light page</label></div>
${inner}</main></body></html>`;
}

export function formPage({ id, meta, values = {}, errors = {}, logKb }) {
  const m = meta.meta || {};
  const hoursLeft = Math.max(1, Math.round((Date.parse(meta.created) + EXPIRY_MS - Date.now()) / 3600000));
  const err = (k) => (errors[k] ? `<div class="err">${e(errors[k])}</div>` : "");
  return layout("Report a Granary problem", `
<h1>Report a problem</h1>
<p class="sub">Granary for Silo, on Kodi. Your log is attached already. Just tell us what went wrong.</p>
<div class="card">
<ul class="meta">
<li>Log: ${logKb ? `${logKb} KB, cleaned of server addresses, tokens and IP addresses` : "none attached"}</li>
${m.addon_version ? `<li>Granary ${e(m.addon_version)}, Kodi ${e(m.kodi_version || "?")}${m.platform ? ` on ${e(m.platform)}` : ""}</li>` : ""}
<li>This link works for about ${hoursLeft} more hour${hoursLeft === 1 ? "" : "s"}.</li>
</ul>
</div>
<form class="card" method="post" action="/api/report">
<input type="hidden" name="id" value="${e(id)}">
<div class="hp" aria-hidden="true"><label>Leave empty <input type="text" name="website" tabindex="-1" autocomplete="off"></label></div>
<label for="title">Short title</label>
<input type="text" id="title" name="title" maxlength="${LIMITS.titleMax}" required minlength="${LIMITS.titleMin}"
 placeholder="e.g. 4K version of Police Story won't start" value="${e(values.title)}">
${err("title")}
<label for="description">What happened? <span class="hint">(required)</span></label>
<textarea id="description" name="description" required minlength="${LIMITS.descriptionMin}" maxlength="${LIMITS.descriptionMax}"
 placeholder="What did you do, what did you expect, and what happened instead? Which film or episode? Any error message on screen?">${e(values.description)}</textarea>
${err("description")}
<label for="steps">Steps to make it happen again <span class="hint">(optional)</span></label>
<textarea id="steps" name="steps" maxlength="${LIMITS.stepsMax}" style="min-height:5em"
 placeholder="1. Open Movies&#10;2. Play Police Story, 4K version&#10;3. ...">${e(values.steps)}</textarea>
${err("steps")}
<label for="name">Your name <span class="hint">(optional, shown publicly on the issue)</span></label>
<input type="text" id="name" name="name" maxlength="${LIMITS.nameMax}" value="${e(values.name)}">
${err("name")}
${errors.form ? `<div class="err">${e(errors.form)}</div>` : ""}
<button type="submit">Send report</button>
</form>
<p class="hint">The report becomes a public issue on GitHub so we can work on it together. Don't include passwords or personal details.</p>
`);
}

export function donePage({ issue }) {
  return layout("Report sent", `
<h1>Thanks, report sent</h1>
<div class="card">
<p class="big">Issue <strong>#${e(issue.number)}</strong> has been created.</p>
<p><a href="${e(issue.url)}">Open issue #${e(issue.number)} on GitHub</a>. Follow it to see replies, or quote the number when you talk about it.</p>
<p class="hint">Your TV shows the issue number too. You can close this page.</p>
</div>`);
}

export function messagePage(title, text) {
  return layout(title, `<h1>${e(title)}</h1><div class="card"><p>${e(text)}</p></div>`);
}
