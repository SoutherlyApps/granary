// The phone pages. Plain HTML, no scripts, works on any phone browser.
import { escapeHtml as e, EXPIRY_MS } from "./http.js";
import { LIMITS } from "./report.js";

const STYLE = `
:root { --bg:#f6f3ee; --card:#fff; --ink:#1d1b18; --muted:#6b645a; --accent:#8a2e22; --line:#ddd4c7; --err:#b3261e; }
@media (prefers-color-scheme: dark) { :root { --bg:#16140f; --card:#211e18; --ink:#f1ece4; --muted:#a79f92; --accent:#e08a6f; --line:#3a352c; --err:#ff8a80; } }
* { box-sizing: border-box; }
body { margin:0; background:var(--bg); color:var(--ink); font:16px/1.5 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif; }
main { max-width:640px; margin:0 auto; padding:20px 16px 48px; }
h1 { font-size:1.4rem; margin:.2em 0 .1em; }
.sub { color:var(--muted); margin:0 0 1.2em; }
.card { background:var(--card); border:1px solid var(--line); border-radius:14px; padding:16px; margin:0 0 14px; }
label { display:block; font-weight:600; margin:14px 0 4px; }
.hint { color:var(--muted); font-size:.88rem; font-weight:400; }
input[type=text], textarea { width:100%; font:inherit; color:inherit; background:transparent; border:1px solid var(--line); border-radius:10px; padding:10px 12px; }
textarea { min-height:9em; resize:vertical; }
input:focus, textarea:focus { outline:2px solid var(--accent); outline-offset:1px; }
.err { color:var(--err); font-size:.9rem; margin-top:4px; }
button { margin-top:18px; width:100%; font:inherit; font-weight:700; color:#fff; background:var(--accent); border:0; border-radius:12px; padding:14px; }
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
<body><main>${inner}</main></body></html>`;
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
