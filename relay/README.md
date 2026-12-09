# granary-report

The web service behind Granary's **Report a problem**. Kodi uploads a cleaned log, the TV shows a QR code, and the phone page (description required) files a GitHub issue.

| Route | Who | What |
|---|---|---|
| `POST /api/upload` | Kodi | gzip+base64 log and versions → `{id, url, qr, status_url}`. Logs are cleaned again server-side and limited to 8 MB. |
| `GET /api/qr?id=` | Kodi | PNG QR code of the form link |
| `GET /api/status?id=` | Kodi | `pending` / `submitted` (+ issue number) / `expired` |
| `GET /r/<id>` | phone | the form |
| `POST /api/report` | phone | validates (title ≥ 8, description ≥ 40 and meaningful, honeypot), creates the issue, one per report |
| `GET /l/<id>` | anyone with the issue | the full cleaned log, only after the report became an issue |

Storage is a private Vercel Blob store (`reports/<id>/meta.json`, `log.txt.gz`).

## Retention

Files delete themselves (Blob TTL), so no cleanup job is needed:

| What | Kept |
|---|---|
| Report never sent from the phone | form link 48 h, files deleted after 3 days |
| Sent report: full log + metadata | 90 days after it became an issue (`LOG_RETENTION_DAYS`, 1-730) |
| GitHub issue with description and log excerpt | permanently (that is the archive) |

After that the issue's "full cleaned log" link says the log was deleted as planned.

## Usage on the free (Hobby) plan

Per report: about 3 storage writes and 2 expiry changes (Blob "advanced operations"), and one storage read every 5 s while the TV shows the QR code (at most 15 minutes, usually 1-3). Logs are stored gzip-compressed, typically 50-150 KB each, so even hundreds of reports stay far below the free storage. Check *Vercel → Usage* if reports ever become frequent.

## Configuration (Vercel → Project → Settings → Environment Variables)

- `GITHUB_REPO`: `SoutherlyApps/granary`
- `GITHUB_TOKEN`: a fine-grained GitHub token limited to that one repository, with **Issues: Read and write**. Redeploy after setting it.
- `BLOB_READ_WRITE_TOKEN`: added automatically by the connected Blob store
- `PUBLIC_BASE_URL` (optional): use a custom domain in the QR links

## Develop

```
npm install
npm test                      # local server + fake GitHub, no network
node test/serve-local.js      # run it locally (prints its address)
```
