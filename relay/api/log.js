// GET /l/<id>  -> the full cleaned log, only once the report became an issue
import { send, html, query, validId } from "../lib/http.js";
import { getMeta, getLog } from "../lib/store.js";
import { messagePage } from "../lib/pages.js";

export default async function handler(req, res) {
  const { id } = query(req);
  const meta = validId(id) ? await getMeta(id) : null;
  if (!meta || meta.status !== "submitted") return html(res, 404, messagePage("Log not available", "There is no submitted report with this id."));
  const log = await getLog(id);
  if (!log) {
    const days = meta.retention_days;
    return html(res, 404, messagePage("Log no longer available", meta.log_bytes && days
      ? `Full logs are kept for ${days} days after a report and then deleted. The excerpt in the GitHub issue remains.`
      : "This report was sent without a log."));
  }
  return send(res, 200, log, "text/plain; charset=utf-8", { "Content-Disposition": `inline; filename="granary-${id}.log"` });
}
