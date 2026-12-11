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
- **Next Up** is merged into Continue Watching unless the profile's `ui.next_up_mode` is separate. Granary handles both.
- **Kodi "GetDirectory failed" log lines** when menu entries open dialogs (Sign in, Settings, Switch profile) are expected. These folder items end the listing with `succeeded=False`.

## Testing

`tools/silo-test-server.sh` builds PostgreSQL 18 + pgvector + Silo from source and creates sample media with editions, versions and multi-track files. The Docker image and the PGDG apt repo were blocked in the cloud sandbox. Then run `tests/test_integration.py` (24 end-to-end tests) and `tests/test_playback.py` (10 offline tests). Real-Kodi check: Kodi 20.5 from Ubuntu under `xvfb-run`, driven by JSON-RPC (webserver on 8085). Covered: listings, Player.Open through the plugin, direct 4K play, HLS conversion, progress and stop reaching Silo, and the edition dialog.

## Ideas for later

- Skip intro/credits (Silo markers API), trickplay.
- Watchlist titles outside the library (`/watchlist/titles`).
- Multi-part movies, and a Kodi repository add-on for auto-updates.
