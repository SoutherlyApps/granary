// GET /api/qr?id=<id>  -> PNG QR code of the form link (Kodi shows it)
import QRCode from "qrcode";
import { send, json, query, validId, baseUrl } from "../lib/http.js";

export default async function handler(req, res) {
  const { id } = query(req);
  if (!validId(id)) return json(res, 404, { error: "unknown report" });
  const png = await QRCode.toBuffer(`${baseUrl(req)}/r/${id}`, { type: "png", width: 600, margin: 2, errorCorrectionLevel: "M" });
  return send(res, 200, png, "image/png");
}
