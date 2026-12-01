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

// The interesting part of a Kodi log for an issue body: Granary's own lines,
// warnings/errors and Python tracebacks, newest last, capped in size.
export function excerpt(log, maxChars = 40000) {
  const lines = String(log || "").split(/\r?\n/);
  const keep = [];
  let inTraceback = 0;
  for (const line of lines) {
    if (/Traceback \(most recent call last\)/.test(line)) inTraceback = 40;
    const relevant = inTraceback > 0 ||
      /plugin\.video\.granary|granary/i.test(line) ||
      /\b(error|warning)\b\s*<general>/i.test(line) ||
      /(CVideoPlayer|VideoPlayer::OpenFile|CDVDDemuxFFmpeg|CCurlFile|InputStream|Playback failed)/.test(line);
    if (relevant) keep.push(line);
    if (inTraceback > 0) inTraceback -= 1;
  }
  let text = keep.join("\n");
  if (text.length > maxChars) text = "[... earlier lines trimmed ...]\n" + text.slice(-maxChars);
  return text;
}

function fence(text) {
  // A fence longer than any run of backticks in the text.
  const longest = Math.max(2, ...(String(text).match(/`+/g) || [""]).map((s) => s.length));
  return "`".repeat(longest + 1);
}

export function issueBody({ values, meta, log, logUrl }) {
  const m = meta.meta || {};
  const env = [
    ["Granary", m.addon_version],
    ["Kodi", m.kodi_version],
    ["Platform", m.platform],
    ["Device", m.device],
    ["Silo server", m.server_version],
    ["Debug logging", m.debug_logging === undefined ? "" : m.debug_logging ? "on" : "off"],
    ["Log", log ? `${Math.round(log.length / 1024)} KB, [full cleaned log](${logUrl})` : "none attached"],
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
