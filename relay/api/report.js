// POST /api/report  (the phone form) -> files the GitHub issue
import { readBody, html, validId, expired, baseUrl } from "../lib/http.js";
import { getMeta, putMeta, getLog, keepSubmitted, RETENTION_DAYS } from "../lib/store.js";
import { formPage, donePage, messagePage } from "../lib/pages.js";
import { validate, issueBody } from "../lib/report.js";
import { redact } from "../lib/redact.js";
import { createIssue } from "../lib/github.js";

export default async function handler(req, res) {
  if (req.method !== "POST") return html(res, 405, messagePage("Not allowed", "Use the form."));
  let form;
  try {
    form = await readBody(req);
  } catch {
    return html(res, 400, messagePage("Something went wrong", "The form could not be read. Please try again."));
  }
  const id = String(form.id || "");
  if (!validId(id)) return html(res, 404, messagePage("Report not found", "Scan the code on your TV again."));
  const meta = await getMeta(id);
  if (!meta) return html(res, 404, messagePage("Report not found", "Start again from Granary on your TV."));
  if (meta.status === "submitted") return html(res, 200, donePage({ issue: meta.issue }));
  if (expired(meta)) return html(res, 410, messagePage("This link has expired", "Start again from Granary on your TV."));
  const logKb = meta.log_bytes ? Math.max(1, Math.round(meta.log_bytes / 1024)) : 0;
  if (form.website) return html(res, 400, messagePage("Not sent", "Please try again."));  // honeypot
  const check = validate(form);
  if (!check.ok) return html(res, 422, formPage({ id, meta, values: check.values, errors: check.errors, logKb }));
  const values = {
    title: redact(check.values.title),
    description: redact(check.values.description),
    steps: redact(check.values.steps),
    name: redact(check.values.name),
  };
  const log = await getLog(id);
  try {
    const issue = await createIssue({
      title: `[Kodi] ${values.title}`,
      body: issueBody({ values, meta, log, logUrl: `${baseUrl(req)}/l/${id}`, retentionDays: RETENTION_DAYS }),
      labels: ["kodi-report"],
    });
    meta.status = "submitted";
    meta.submitted = new Date().toISOString();
    meta.issue = issue;
    meta.retention_days = RETENTION_DAYS;
    await putMeta(id, meta, RETENTION_DAYS);
    await keepSubmitted(id);
    return html(res, 200, donePage({ issue }));
  } catch (err) {
    return html(res, err.status || 502, formPage({ id, meta, values: check.values, logKb,
      errors: { form: `${err.message} Your text is still here; try again in a minute.` } }));
  }
}
