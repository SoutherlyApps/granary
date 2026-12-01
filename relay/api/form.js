// GET /r/<id>  -> the phone form (rewritten to /api/form?id=<id>)
import { html, query, validId, expired } from "../lib/http.js";
import { getMeta } from "../lib/store.js";
import { formPage, donePage, messagePage } from "../lib/pages.js";

export default async function handler(req, res) {
  const { id } = query(req);
  if (!validId(id)) return html(res, 404, messagePage("Report not found", "This link doesn't look right. Scan the code on your TV again."));
  const meta = await getMeta(id);
  if (!meta) return html(res, 404, messagePage("Report not found", "This report doesn't exist. Start again from Granary on your TV: Settings, Report a problem."));
  if (meta.status === "submitted") return html(res, 200, donePage({ issue: meta.issue }));
  if (expired(meta)) return html(res, 410, messagePage("This link has expired", "Report links last 48 hours. Start again from Granary on your TV."));
  return html(res, 200, formPage({ id, meta, logKb: meta.log_bytes ? Math.max(1, Math.round(meta.log_bytes / 1024)) : 0 }));
}
