// Turns a submitted form + stored log into a GitHub issue.

export const LIMITS = {
  titleMin: 8,
  titleMax: 100,
  descriptionMin: 40,
  descriptionMax: 8000,
  stepsMax: 4000,
  nameMax: 60,
};

const MEANINGLESS = /^(.)\1+$|^(test|testing|asdf|na|n\/a|none|nothing|help|bug|issue|error|broken|doesn'?t work|not working)[.!\s]*$/i;

export function validate(form) {
  const errors = {};
  const title = String(form.title || "").trim();
  const description = String(form.description || "").trim();
  const steps = String(form.steps || "").trim();
  const name = String(form.name || "").trim();
  if (title.length < LIMITS.titleMin) errors.title = `Please give the problem a short title (at least ${LIMITS.titleMin} characters).`;
  else if (title.length > LIMITS.titleMax) errors.title = `Please keep the title under ${LIMITS.titleMax} characters.`;
  if (description.length < LIMITS.descriptionMin || MEANINGLESS.test(description) || new Set(description.toLowerCase().replace(/\s/g, "")).size < 8) {
    errors.description = `Please describe what happened in your own words: what you did, what you expected and what went wrong (at least ${LIMITS.descriptionMin} characters). Reports without a description are not accepted.`;
  } else if (description.length > LIMITS.descriptionMax) {
    errors.description = `Please keep the description under ${LIMITS.descriptionMax} characters.`;
  }
  if (steps.length > LIMITS.stepsMax) errors.steps = `Please keep the steps under ${LIMITS.stepsMax} characters.`;
  if (name.length > LIMITS.nameMax) errors.name = "That name is too long.";
  return { ok: Object.keys(errors).length === 0, errors, values: { title, description, steps, name } };
}

// The interesting part of a Kodi log for an issue body:
//  - Granary's own lines (minus the harmless "GetDirectory failed" Kodi logs
//    when a menu entry opens a dialog instead of a list),
//  - playback lines (player, demuxer, HTTP),
//  - other warnings/errors only within NEAR_MS of Granary activity,
//  - tracebacks only when they involve Granary. On Android Kodi splits a
//    traceback over many log lines; they are stitched back into one block.
const STAMP = /^(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d\.\d+)\s+T:(\d+)\s+(\w+)\s+<(\w+)>:\s?(.*)$/;
const GRANARY = /plugin\.video\.granary|\[granary|granary/i;
const MENU_NOISE = /GetDirectory.*plugin:\/\/plugin\.video\.granary\/\?action=(report|settings|login|logout|profile|sort)\b/;
const PLAYBACK = /(CVideoPlayer|VideoPlayer::OpenFile|CDVDDemuxFFmpeg|InputStream|Playback failed)/;
// Debug-level lines are only kept when they are Granary's own or one of
// these kinds (stream lists, added subtitle languages, seeks).
const USEFUL_DEBUG = /\[plugin\.video\.granary\]|CDVDDemuxFFmpeg|GetExternalStreamDetailsFromFilename|SeekTime|demuxer seek/;
// Network errors only matter when they involve the Silo server (other
// add-ons' repository checks fail all the time).
const SILO_HTTP = /CCurlFile.*(<silo-server>|\/api\/v2\/)/;
const NEAR_MS = 10000;
// Kodi's own debug chatter that only mentions Granary's path or URL.
const KODI_NOISE = /CPythonInvoker|CScriptRunner|onExecutionDone|SetLastUsed|LanguageInvoker|Loading settings for|InitCurrentItem|UPNP::BuildObject|CAddonDatabase|Thread (ScriptObs|LanguageInvoker)/;

function parse(log) {
  const entries = [];
  for (const raw of String(log || "").split(/\r?\n/)) {
    const m = raw.match(STAMP);
    if (m) {
      entries.push({ time: Date.parse(m[1].replace(" ", "T")), thread: m[2], level: m[3].toLowerCase(), raw, text: m[5] });
    } else if (entries.length) {
      const last = entries[entries.length - 1];
      last.raw += "\n" + raw;
      last.text += "\n" + raw;
    } else if (raw.trim()) {
      entries.push({ time: NaN, thread: "", level: "", raw, text: raw });
    }
  }
  return entries;
}

export function excerpt(log, maxChars = 40000) {
  const entries = parse(log);
  // 1. Group tracebacks: from "Traceback"/"Exception in thread" on, the same
  //    thread's error entries within 2 s belong to it.
  const blocks = new Map(); // first entry index -> {end, granary, text}
  const inBlock = new Set();
  for (let i = 0; i < entries.length; i++) {
    const e = entries[i];
    if (inBlock.has(i) || e.level !== "error" || !/Traceback \(most recent call last\)|Exception in thread/.test(e.text)) continue;
    const members = [i];
    let lastTime = e.time;
    for (let j = i + 1; j < entries.length && members.length < 400; j++) {
      const f = entries[j];
      if (f.thread !== e.thread) continue;
      // Kodi interleaves "Skipped N duplicate messages.." info lines.
      const dup = /Skipped \d+ duplicate messages/.test(f.text);
      if ((f.level !== "error" && !dup) || f.time - lastTime > 2000) break;
      members.push(j);
      lastTime = f.time;
    }
    members.forEach((k) => inBlock.add(k));
    const body = members.filter((k) => !/Skipped \d+ duplicate messages/.test(entries[k].text)).map((k) => entries[k].text).join("\n").split("\n").map((t) => t.replace(/\s+$/, ""))
      .filter((t) => t.trim() && t.trim() !== "^" && t.trim() !== ":").join("\n");
    const head = entries[i].raw.split("\n")[0].replace(/<general>:.*$/, "<general>: (traceback, joined)");
    blocks.set(i, { granary: GRANARY.test(body), text: head + "\n" + body });
  }
  // 2. When was Granary active?
  const granaryTimes = entries.filter((e) => GRANARY.test(e.text) && !MENU_NOISE.test(e.text) && !KODI_NOISE.test(e.text) &&
    !isNaN(e.time)).map((e) => e.time);
  const nearGranary = (t) => !isNaN(t) && granaryTimes.some((g) => Math.abs(g - t) <= NEAR_MS);
  // 3. Pick lines.
  const keep = [];
  entries.forEach((e, i) => {
    if (blocks.has(i)) {
      if (blocks.get(i).granary) keep.push(blocks.get(i).text);
      return;
    }
    if (inBlock.has(i) || MENU_NOISE.test(e.text) || KODI_NOISE.test(e.text)) return;
    if (e.level === "debug" && !USEFUL_DEBUG.test(e.text)) return;
    if (GRANARY.test(e.text) || PLAYBACK.test(e.text) || SILO_HTTP.test(e.text) ||
        ((e.level === "error" || e.level === "warning") && nearGranary(e.time))) keep.push(e.raw);
  });
  let text = keep.join("\n");
  if (text.length > maxChars) text = "[... earlier lines trimmed ...]\n" + text.slice(-maxChars);
  return text;
}

function fence(text) {
  // A fence longer than any run of backticks in the text.
  const longest = Math.max(2, ...(String(text).match(/`+/g) || [""]).map((s) => s.length));
  return "`".repeat(longest + 1);
}

export function issueBody({ values, meta, log, logUrl, retentionDays }) {
  const m = meta.meta || {};
  const env = [
    ["Granary", m.addon_version],
    ["Kodi", m.kodi_version],
    ["Platform", m.platform],
    ["Device", m.device],
    ["Silo server", m.server_version],
    ["Debug logging", m.debug_logging === undefined ? "" : m.debug_logging ? "on" : "off"],
    ["Log", log ? `${Math.round(log.length / 1024)} KB, [full cleaned log](${logUrl})` +
      (retentionDays ? ` (kept ${retentionDays} days)` : "") : "none attached"],
  ].filter(([, v]) => v !== undefined && v !== null && v !== "");
  const ex = excerpt(log);
  const f = fence(ex);
  const parts = [
    "### What happened",
    values.description,
  ];
  if (values.steps) parts.push("### Steps to reproduce", values.steps);
  parts.push("### Environment", "| | |\n|---|---|\n" + env.map(([k, v]) => `| ${k} | ${String(v).replace(/\|/g, "\\|")} |`).join("\n"));
  if (ex) {
    parts.push(`<details><summary>Log excerpt (Granary lines, warnings and errors)</summary>\n\n${f}\n${ex}\n${f}\n\n</details>`);
  }
  parts.push(`---\n_Sent from Kodi with Granary's "Report a problem"${values.name ? ` by **${values.name.replace(/[<>*_`[\]]/g, "")}**` : ""}. Report id \`${meta.id}\`. Logs are cleaned of server addresses, tokens, e-mail and IP addresses before upload._`);
  return parts.join("\n\n");
}
