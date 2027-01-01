# Granary: context

Kodi add-on for the user's **Silo** media server (siloserver.org, github.com/Silo-Server). It is used instead of JellyCon because it has Silo's **Watchlist**, and because it can choose **edition + version** at play time.
Status: see `HANDOVER.md` for the current version and open items. In use on an NVIDIA Shield (Kodi 21) and Windows (Kodi 22); tested against a source-built Silo and in a headless Kodi 20.5 on Linux (`tools/kodi-test.sh`).

## Key decisions

- **Silo's native `/api/v2`, not the Jellyfin layer.** Only the native API has the Watchlist and the edition/version model. Contract docs are in the silo-server repo: `docs/*-api.md`, `contracts/api/v2/openapi.json`, plus example responses in `contracts/api/v2/fixtures/`.
- **Written from scratch** from those docs. The Silo clients are AGPL and the Silo name is a trademark, so no Silo code is copied and the display name is "Granary for Silo". Granary itself is MIT-licensed.
- **Editions → versions.** `getCatalogItem.playback_variants[]` is the list of editions. `parts[0].versions[]` holds the files. Silo orders both for the viewer, and its docs ask clients not to re-rank: the first edition is the one to open on (the profile's remembered edition, else standard, then theatrical, then other cuts), and each edition's versions come best first (resolution, then HDR, then size). Granary keeps that order, opens on the first edition and picks the first version within the quality cap (else the first).
- **`allow_alternate_versions: false`** on every start, so Silo never swaps the chosen cut.
- **Direct play first.** The start request declares broad Kodi codec support for `original_http` with "declared" evidence, plus an `hls` fallback. Container names: HLS must list `"hls"`. Without it Silo refuses with "HLS delivery cannot decode the planned transcode recipe".
- **Audio and subtitle choice is applied in Kodi**, by the service after `onAVStarted`, not sent to Silo. Sending `audio_track_index` makes Silo remux to HLS just to pick a track. Exception: on an HLS plan, the chosen audio is re-requested from the server.
- **Subtitles are downloaded by the plugin** to `addon_data/.../subtitles/` and given to Kodi as files. Silo's subtitle URLs need the bearer token, and Kodi won't send it. Media stream URLs carry a signed `st` query, so Kodi plays them directly.
- **State** (tokens, profile, device id) lives in `addon_data/plugin.video.granary/state.json`, not in settings. The plugin and service share it. A 401 re-reads the file before refreshing, in case the other process already refreshed.
- **Progress:** the service posts `/playback/{id}/progress` every 10 s and on pause, resume and seek, with a rising sequence number. It ends with `DELETE /playback/{id}` (`stop_id` UUID). At a real end (inside the end credits, or a stop there) it reports position = duration, so Silo marks the item watched; an early end is treated as a lost connection. Silo closes a session left paused too long (`paused_timeout_v1`): pressing play starts the same file again in a new session. A session Silo no longer knows (404 on progress) is still followed, and its end is sent through `/sync/progress`.

- **Parental controls (1.6.0) use Silo's own profile limits** (`parental.py`).
  - **The limits:** `max_content_rating`, plus `max_advisory_age` and `require_advisory_age` when `GET /profiles` reports `*_supported`. Silo applies them everywhere (browse, search, detail, home sections, progress, recommendations, other apps), so Granary never filters lists itself.
  - **Who can change them:** only the household manager, which is the primary profile, with its `X-Profile-Token` when it has a PIN. `PATCH /profiles/{id}` is therefore sent with the primary's headers (`acting=`), whichever profile is current. This works for non-admin accounts; a limited profile changing its own limits gets a 403.
  - **Valid ratings only:** Silo stores any rating string (it accepted "XYZ"), so Granary offers only ratings Silo recognises. Silo compares minimum ages across rating systems (`internal/access/rating.go`), so a PG-13 limit also admits TV-14 and 12A.
  - **Unrated titles:** under a ceiling they are hidden unless the server's admin sets `access.unrated_content` to `allow` (the default is `hide`).
  - **The parental PIN** is Granary's, per device, kept in `parental.json` as a PBKDF2-SHA256 hash. Five wrong tries pause it for 5 minutes. It's asked before opening a profile without limits (a profile with its own Silo PIN asks that instead), before sign in, sign out and switching servers, and before changing the parental settings.
  - **Start-up profile:** with a PIN set, the service can switch back to a chosen limited profile (one without a Silo PIN) when Kodi starts.
  - **What it can't stop:** Kodi's own Settings page can't be locked by an add-on. Someone could still type a new server address there, or clear Granary's data. Kodi's master lock covers that.

## Gotchas

- **Silo API quirks found in testing:**
  - The start body's `file_id` is a **string** in `/api/v2`, though the design schema says integer.
  - `client_capabilities.audio_passthrough.spatializer_enabled`, `hdr_details.dolby_vision_profiles` and `client_playback_context.output` are required.
  - `/home/sections?item_limit` must be ≥ 1.
- **Direct play needs explicit claims** (v1.0.1, found on the Shield: some 4K films failed, `client_hls_unsupported` with conversion off).
  - `original_http.validated_claims` must include `client_managed_dynamic_range_v1` (else Dolby Vision 7 is never direct-played) and `client_selected_audio_track_v1` (else a profile-language audio track other than the file's default forces an HLS remux).
  - `client_features` needs `embedded_subtitles_v1`, with `subtitles.native_embedded` entries per container, or Silo burns selected subtitles in.
  - Audio codec names are ffprobe's (`pcm_s24le`, `pcm_bluray`...), not `pcm`.
  - With those claims Kodi must apply `selected_tracks.audio.index` and the plan's subtitle choice itself (service.py does).
- **Sorting personal lists:** `GET /watchlist` and `/favorites` only page newest-first. Granary lists them via `GET /catalog?source=watchlist|favorites&sort=...`. Allowed sorts: `added_at`, `title`, `release_date`, `year`, `runtime` (prefix `-` for descending). `rating` and `random` are refused with a 422.
- **Unwatched filter:** `groups=[{"match":"all","rules":[{"field":"watched","op":"is","value":false}]}]`. The `status` query parameter is the *metadata match* state, not watched.
- **The Watchlist hides fully-watched series** (server-side, by design).
- **Next Up** is merged into Continue Watching unless the profile's `ui.next_up_mode` is separate (Silo web: Settings > Home Screen > Next up episodes). Separate adds a Home row `system-next-up` (`section_type` `next_up`) after Continue Watching.
  - Granary reads the mode with `GET /settings/values/effective?keys=ui.next_up_mode`. The main-menu Next Up entry shows only when it is `separate` (1.7.0).
  - There is no standalone Next Up list in `/api/v2` (only the Jellyfin-compatible `/Shows/NextUp`). In combined mode TV Shows > Next Up picks the episodes out of Continue Watching and leaves out half-watched ones. Combined keeps one card per show and a half-watched episode wins, so that list can miss shows.
  - Tests set it with `PUT /settings/values/ui.next_up_mode?scope=profile {"value":"separate"}` and reset it with `DELETE` on the same path.
- **Custom Home rows** (Silo web: Settings > Home Screen, per profile; `PUT /profile/sections?scope=home {"overrides":[...]}`).
  - Filter rows (`custom_filter`) come back with `items` like any other row.
  - Rows of collections (`collection_posters`) have `items: []` and a `collections[]` list (`id`, `source` `user`|`library`, `title`, `poster_url`, `item_count`). Granary shows a folder per collection that opens `GET /catalog?source=user_collection|library_collection&collection_id=ID` (1.7.0). `/collections/{id}/items` only has thin rows, so the catalog is used for full cards.
  - A new collection has no `poster_url` until Silo makes its collage; Granary uses Kodi's `DefaultSets.png` until then.
  - Deleting a collection needs `If-Match` with the ETag from a GET (428 otherwise).
- **Library pages** (1.8.0, checked on the test server). A library in the Libraries menu opens its A–Z list, its collections and its rows.
  - `GET /library/{id}/sections` answers like `/home/sections`: rows with something in them, `collection_posters` rows with `collections[]`. Granary sends `item_limit=20`, not 1: Silo takes titles of earlier rows out of some row types (`avoid_duplicates` recipes), and a row left without cards isn't listed.
  - `GET /library/{id}/sections/{section_id}/items` refuses `item_limit` (422, unlike Home's); a row answers up to its own limit (100 by default).
  - `GET /library/{id}/collections` has `groups[]` and `ungrouped`, each with a `sort_order` and `collections[]` cards. The cards have no `source`: the group whose `kind` is `user_collections` holds personal collections (made with `include_in_server_collections`), the rest are the server's. The top-level `collections[]` has only the server's, and is used when there are no groups. Opening one with the wrong `source` gets a 404.
  - Granary lists the collections in one flat list in Silo's order, without the group names.
- **Kodi "GetDirectory failed" log lines** when menu entries open dialogs (Sign in, Settings, Switch profile) are expected. These folder items end the listing with `succeeded=False`.

## Main menu and row sorting (1.9.0)

- **`menu.json`** in the add-on's profile folder holds the menu order (this device, all profiles), the Home rows added to the menu (per Silo profile, as Home rows are) and each row's sort. Hiding stays in the settings (`menu_*`).
- **A key that isn't in the saved order** goes in after its usual neighbour, so an entry added in a later version doesn't need a migration. New entries go in `mainmenu.USUAL` and `router.MENU_KEYS`.
- **Silo can't sort a row.** `GET /catalog?source=section&scope=home&section_id=ID` pages a whole row, but refuses `sort` (422). Granary sorts the titles it already lists (up to 100), so sorting Recently Added by title gives the newest titles in A-Z order, not the whole library.
- **A row's cards have no `added_at`.** The same row as a catalog list does, so Granary reads that list (one more request, up to 200 titles) only when a row is sorted by date added.
- **No Sort entry on `section_type` lists** (the main menu's Continue Watching and Next Up, and widgets made from them).
- **Row icons** go by `section_type`. A row made in Silo is a `custom_filter` with nothing in the answer about its filter, so one titled "Recently ..." gets the star by its name.

## Phone remote (1.9.1, 1.10.0)

`remote.py`, for the Granary Remote app (its own private repository, `SoutherlyApps/granary-remote`).

- It uses Kodi's JSON-RPC on TCP 9090, which has no password. Never put a token, a stream address or the server address in a window property or a message.
- `granary.info` (version, profile) and `granary.now` (what is playing) are properties of Kodi's Home window; each change is also sent with `JSONRPC.NotifyAll`, whose `data` must be an object, never null.
- The play link takes `audio=<n>` and `subs=<n>|off`, counted in Silo's own track lists for the chosen file.
- Turning the connection on over JSON-RPC waits until someone answers Kodi's question on the TV.
- `protocol` in `granary.info` says what Granary can do for the app: 1 is 1.9.1, 2 (1.10.0) adds moving subtitles. Raise it when the app has to know before offering something.
- **Moving subtitles** (`subtitleplace.py`) uses Kodi's `subtitles.align` (2 bottom, 4 top) and `subtitles.marginvertical`. In Kodi 20 the words end up 1.2 + 1.5 x margin percent of the screen's height from the edge, also with black bars in the picture. Kodi refuses whole numbers for the margin, and moves only the next line spoken, so Granary draws a sample line while the phone is choosing.
- Kodi's own two settings are saved before the first move and put back when the film stops, or at the next start if Kodi was killed.
- Picture subtitles and ASS/SSA bring their own place and can't be moved this way (`fixed`).
- A control added to Kodi's video window can only be moved or removed through the same `xbmcgui.Window` object.

## Speed (1.8.1)

Measured on a cloud PC; a Shield is several times slower.

- **Settings are the expensive part of a list.** Kodi parses the whole settings file for each new `xbmcaddon.Addon` object that is asked for a setting (about 1 ms in the headless Kodi 20), and a 50-title page asked about 190 times: 280 ms, against 4 ms with one object. `router.run` holds one object while a list is built (`ku.hold_settings`). Dialog actions and playback let go of it first, and the service never holds one, so both still see changed settings.
- **The library index** (`library.Index`) makes its id and name tables only when a lookup needs them, and cards only for the titles found. 300 Trakt titles against 40,000: about 600 ms before, 220 ms now.
- **`json.dumps`, not `json.dump`,** for big files: only `dumps` uses Python's fast encoder.
- **Index upkeep** (`library.refresh`) remembers the file's dates while the service runs, reads the file only when it changed, and writes it only when there are new titles.
- **Requests to Silo:** gzip is asked for on JSON answers, and the https certificates are loaded once per run instead of per request.
- **`POST /catalog/items/batch`** (100 cards in one request) can't replace the details Trakt lists and the Calendar read per title: its cards have no `overlay_summary`, so the CC mark and quality flags would go.

## Trakt calendar (since 1.10.0)

- **Requests:** `/calendars/my/shows`, `/movies`, `/streaming` and `/dvd`, each `/{start_date}/{days}` (33 days at most). Granary Remote reads the same four. If the digital or disc one fails, the rest still shows.
- **Days:** Trakt counts in UTC, so Granary asks for a day more at each end and sorts by this device's days. Films carry a plain date (`released`), not a time.
- **Every episode is kept:** `trakt.collapse()` folds episodes into their show, so the calendar doesn't use it. Each title is still matched against Silo only once.
- **No `strptime`:** in Kodi it fails from the second time an add-on runs ("'NoneType' object is not callable"). The first build lost every episode when the calendar was opened again, and Silo's calendar used the same call before 1.10.0 (for events with an air time; seen in the code, not reproduced). Take dates apart by hand, and open a list twice when checking it in Kodi.
- **Badges** come from `episode_type` (with `extended=full`), and from episode 1 when it's missing.
- The *Show:* filter works on the rows already read, so changing it asks Trakt nothing.

## Trakt logo (scrobble toasts)

`plugin.video.granary/resources/media/trakt.png` is Trakt's official logo, added unchanged, and used as the icon of Granary's toasts about Trakt in place of Kodi's plain info icon (since 1.5.11).

- **Source:** Trakt's branding page, https://app.trakt.tv/branding (https://trakt.tv/branding redirects there). Downloaded by the owner on 11 December 2026, because the page sits behind a Cloudflare check that the cloud sandbox can't pass.
- **Variant:** "Circle Mark", Transparent background, PNG, 1024 × 1024, RGBA. The circle is Brand violet `#6438D0` and the mark is White `#FFFFFF`; Trakt's palette also lists Ink `#111111`. Other variants offered: Full Logo, Logo Mark, Text Logo; backgrounds Light, Dark, Brand and Transparent; SVG, PNG, JPG and WebP at 512, 1024 or 2048.
- **Why this one:** Kodi shows the toast icon small and square, and the round mark stays readable there. Kodi doesn't display SVG, and WebP support varies by Kodi version, so PNG.
- **Trakt's usage rules (quoted from the page):**
  - Do: "You may use the Trakt name and logo to refer to our service, in accordance with these guidelines." "Maintain clear space around the logo equal to the height of the "T" in Trakt." "Use only the approved logo versions provided here; do not recreate or modify them."
  - Don't: "Do not alter, modify, rotate, or recolor the logo in any way." "Do not use the logo as part of your own logo, brand name, or service." "Do not use the logo to imply sponsorship, endorsement, or affiliation with Trakt."
  - Questions: the page points to Trakt's API Docs and Dev Forum.
- **What that means for Granary:**
  - Use the file as it is, with no recolouring, cropping or badge on top. Kodi scaling it for display is fine.
  - Use it only on toasts about Trakt, such as "Trakt: Watching ...", where it refers to the service.
  - Don't use it as Granary's own icon or in Granary's branding.
  - The site already says Granary "uses Trakt but is not endorsed or certified by Trakt".
- **In the code:** `kodiutils.trakt_notify(msg, ms)` shows a toast with this icon, and the heading stays "Granary".
  - Used for: the scrobble toasts (`scrobble.notify`), "The Trakt add-on scrobbles too", and Trakt sign-in and sign-out ("Signed in to Trakt as ...", "Not signed in to Trakt", "Signed out of Trakt", "Granary's Trakt app changed").
  - Not used for: the "Request on Silo" toasts, which are about Silo, so they keep the plain icon.
  - `tests/test_scrobble.py` checks that the scrobble toasts carry this icon.

## Testing

`tools/silo-test-server.sh` builds PostgreSQL 18 + pgvector + Silo from source and creates sample media with editions, versions and multi-track files. The Docker image and the PGDG apt repo were blocked in the cloud sandbox. Then run `tests/test_integration.py` (24 end-to-end tests) and `tests/test_playback.py` (10 offline tests). Real-Kodi check: Kodi 20.5 from Ubuntu under `xvfb-run`, driven by JSON-RPC (webserver on 8085). Covered: listings, Player.Open through the plugin, direct 4K play, HLS conversion, progress and stop reaching Silo, and the edition dialog.

## Ideas for later

- Skip intro/credits (Silo markers API), trickplay.
- Watchlist titles outside the library (`/watchlist/titles`).
- Multi-part movies, and a Kodi repository add-on for auto-updates.
