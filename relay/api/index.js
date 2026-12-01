import { html } from "../lib/http.js";
import { messagePage } from "../lib/pages.js";

export default function handler(req, res) {
  return html(res, 200, messagePage("Granary problem reports",
    "To report a problem, open Granary on your TV and choose Report a problem. It shows a code to scan with your phone."));
}
