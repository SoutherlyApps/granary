// GET /api/status?id=<id>  (Kodi polls this while showing the QR code)
import { json, query, validId, expired } from "../lib/http.js";
import { getMeta } from "../lib/store.js";

export default async function handler(req, res) {
  const { id } = query(req);
  if (!validId(id)) return json(res, 404, { status: "unknown" });
  const meta = await getMeta(id);
  if (!meta) return json(res, 404, { status: "unknown" });
  if (meta.status === "submitted") return json(res, 200, { status: "submitted", issue_number: meta.issue.number, issue_url: meta.issue.url });
  return json(res, 200, { status: expired(meta) ? "expired" : "pending" });
}
