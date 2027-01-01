# Granary: handover

Read this first in a new session. It covers what Granary is, how to test and release it, the outside services it depends on, the owner's conventions, and what's still open. Last updated 2026-12-31, at **Granary 1.9.1** (1.10.0 on a branch, being tried by the owner) and **repository add-on 1.0.1**.

## What it is

**Granary for Silo** (`plugin.video.granary`) is a Kodi video add-on for the [Silo](https://siloserver.org) media server. Silo has no Kodi client of its own, and JellyCon (via Silo's Jellyfin layer) has no Watchlist and no edition/version choice; that's why Granary exists. It talks to Silo's native `/api/v2`. It's written from scratch: no Silo code is copied, because the Silo clients are AGPL and "Silo" is a trademark.

- **Repo:** `SoutherlyApps/granary`, moved from `andrewf13/granary` on 2026-12-09. MIT, copyright SoutherlyApps.
- **Install site (GitHub Pages, from `docs/`):** https://southerlyapps.github.io/granary/
  - Getting-started guide: `getting-started.html`
  - Privacy page: `privacy.html` (needed for Trakt's Production approval)
- **Owner's devices:**
  - NVIDIA Shield with Kodi 21.2, the main device.
  - Windows 11 with Kodi 22 RC from the Microsoft Store, which works too.
- **Users:** the owner, about to be friends and family (the planned "2.0.0 friends release").

## Layout

```
plugin.video.granary/            the add-on (what ships in the zip)
  addon.xml                      version + <news> (release notes, newest first)
  resources/settings.xml         categories: Server, Playback, Interface, Trakt, Main menu,
                                 Parental controls, Help
  resources/language/.../strings.po
  resources/lib/granary/
    api.py          Silo client (login, refresh, catalog, playback, requests ...)
    router.py       menus and actions; dialog actions; Settings "back=" reopen
    items.py        Silo item -> Kodi ListItem (labels, CC/Trakt/ratings marks, art, flags)
    player.py       play flow: edition -> version -> tracks -> resume -> start; scrobble info
    playback.py     start request / plan handling (no Kodi imports)
    service.py      background: progress/stop, buffering log, lost-connection Recovery,
                    credits = watched, scrobbling hooks, library index upkeep
    signin.py       Silo sign-in (QR device code or password), profiles + PIN
    parental.py     parental controls: Silo profile limits, Granary's parental PIN, start profile
    servers.py      saved servers + speed compare
    skipper.py      Skip intro/credits buttons, Up Next
    downloads.py    offline downloads
    agenda.py       Calendar
    trakt.py        Trakt client (device code, refresh, lists, paging) - no Kodi imports
    trakt_app.py    Trakt Production CLIENT_ID (CLIENT_SECRET empty: PKCE-style app)
    mainmenu.py     main menu order, Home rows added to it, each row's sort (menu.json)
    traktui.py      Trakt menu, grey/white matching, sorting, Request on Silo, sign-in screen
    traktwatched.py Trakt watched history -> the watched mark after titles
    scrobble.py     scrobbling queue; failed stops saved and retried
    library.py      Silo library index (Trakt matching) + Silo search fallback
    qr.py, qrcodegen.py (Project Nayuki, MIT), qrwindow.py   QR codes drawn on device
    remote.py       what Granary Remote, the phone app, needs (see CONTEXT.md)
    subtitleplace.py  moves subtitles where the phone says, and puts Kodi's own place back
    report.py, logclean.py, cdn.py   Report a problem, log cleaning, stream source logging
  resources/media/  icon.png (also the icon on Granary's toasts), trakt.png (Trakt's logo, on Trakt
                    toasts; see CONTEXT.md for its source and usage rules), fanart.jpg, menu/
repository.granary/              the Kodi repository add-on (update URLs -> southerlyapps.github.io)
docs/                            GitHub Pages: index.html (generated), getting-started.html,
                                 privacy.html, repo/ (generated: addons.xml + zips)
relay/                           Vercel service behind Report a problem (Node 22)
tools/build_repo.py              builds docs/ (zips, addons.xml, index.html)
tools/silo-test-server.sh        throwaway Silo server with sample media
tools/make_art.py                icon, fanart, menu icons (`make_art.py trakt` = one icon)
tests/                           unit + end-to-end tests (see Testing)
CONTEXT.md                       API decisions and gotchas (see below)
```

**`CONTEXT.md`** holds the API decisions and gotchas (editions/versions, direct-play claims, audio and subtitles applied in Kodi, state in `state.json`, sort and filter quirks). It was brought up to date in 1.5.9, and has notes on parental controls (1.6.0), the Trakt logo (1.5.11), Next Up and custom Home rows (1.7.0), library pages (1.8.0), and the phone remote (1.9.1, 1.10.0).

## Release

1. Bump `version` in `plugin.video.granary/addon.xml`, and prepend a line to `<news>` in the style `1.5.8 - What changed, in user terms. 1.5.7 - ...`.
2. Run `python3 tools/build_repo.py`. It rebuilds `docs/` and must be committed with the release.
3. Commit with the trailers below on a `claude/...` branch, push it, and open a PR (`gh api repos/SoutherlyApps/granary/pulls -f title='...' -f head=claude/... -f base=main -F body=@body.md`). Sessions can't push `main`: the owner says "merge", then `gh api -X PUT repos/SoutherlyApps/granary/pulls/N/merge -f merge_method=squash`. Merging a version bump releases it, so only on the owner's go-ahead.
   - Also update this file's version line.
   - Two stacked PRs: after the first is squash-merged the second conflicts. Merge `origin/main` into its branch (no rebase or force-push), retest, push, then merge.
4. The **Release** workflow runs when `addon.xml` changes and publishes a GitHub release with zips. **Pages** redeploys `docs/`. If the Release job fails with a GitHub HTTP 500, re-run the failed jobs.

**Version scheme:** patch for fixes (1.5.x); minor for a new feature area (1.3 was Trakt scrobbling, 1.4 ratings, 1.5 QR sign-in). The owner asked for minor bumps on new features. The repository add-on has its own version (now 1.0.1); bump it only when its URLs change.

**Commit trailers (always):**
```
Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>
Claude-Session: <the current session's link>
```
Never put model identifiers anywhere else: not in code, docs or release notes.

## Testing

- **Silo test server:** `sudo tools/silo-test-server.sh`. It builds and starts Silo on `localhost:8080` with sample media, user `tester` / `Granary-Test-2026!`, a non-admin `friend` account, downloads enabled, and Rotten Tomatoes switched on.
  - Fixture ratings: Sample Film is RT 87/92, IMDb 7.8, TMDB 7.25; Another Film is RT 45/30, IMDb 5.1, TMDB 4.95. Sample Show is IMDb 8.4, with its episodes rated.
  - Run again on the same server, the end-to-end tests can fail in 10 to 14 and 30, because an earlier run left Sample Film's Director's Cut as the last one watched (also on 1.8.1). The next run passes.
  - It often dies between turns; start it again. `... stop` shuts it down.
- **End-to-end tests (52):**
  ```
  GRANARY_TEST_PROFILE=$(mktemp -d) SILO_URL=http://localhost:8080 SILO_USER=tester SILO_PASS='Granary-Test-2026!' python3 -m unittest tests/test_integration.py
  ```
  They use stand-in Kodi modules (`tests/kodistub`); `GRANARY_TEST_PROFILE` keeps them out of any real Kodi profile. Tests that change the tester account (parental limits, a child profile, Next Up mode, custom rows and a collection) put it back afterwards. Trakt tests use `tests/fake_trakt.py` (set `GRANARY_TRAKT_API`, `GRANARY_TRAKT_CLIENT_ID`, `GRANARY_TRAKT_CLIENT_SECRET`).
- **Unit tests:** `test_playback` (1 skipped without the silo-server source), `test_api`, `test_logclean`, `test_report`, `test_cdn`, `test_trakt`, `test_service`, `test_scrobble`, `test_qr`, `test_parental`, `test_library`, `test_speed`, `test_menu`, `test_remote`. Each runs as `python3 -m unittest tests/<name>.py`. `test_qr` decodes codes when `opencv-python-headless` is installed.
- **Relay tests:** `cd relay && npm install && npm test` (6 tests, fake GitHub, no network).
- **Real Kodi checks:** `tools/kodi-test.sh` starts a headless Kodi 20 (Ubuntu's package) under `xvfb-run` with Granary linked in from this checkout, JSON-RPC on `localhost:8085` and a PulseAudio null sink (without an audio device Kodi's clock runs freely). `tools/kodi-test.sh signin` signs it in to the Silo test server; `tools/kodi-test.sh rpc Method '{...}'` drives it; run the script again to restart Kodi after changing code. In a fresh container run `apt-get update` first. Useful tricks:
  - **Screenshots:** `tools/kodi-test.sh rpc Input.ExecuteAction '{"action":"screenshot"}'`; the script prints the folder they go to; used to check the parental dialogs and the toast icons.
  - **Silo's paused timeout:** set `playback.paused_session_timeout_minutes` to 1 (admin settings `PUT /admin/settings/{key}` with `If-Match`), pause, and Silo closes the session after about 70 seconds. Put it back to 15.
  - **A session Silo has forgotten:** `UPDATE playback_v3_attempts SET stopped_at=now() WHERE session_id='...'` (psql at `/opt/pg18/bin/psql -h localhost -U postgres -d silo`). Progress then gets a 404 while the stream keeps playing.
  - **A lost connection:** a small throttling relay that cuts the stream (not in the repo).

## Outside services

**Trakt** (Production app, approved): the Client ID is in `trakt_app.py`, with no secret. Notes:
- **API host:** `api.trakt.tv`. The owner's cloud environment allows it; trakt.tv and auth.trakt.tv are blocked.
- **Required notice:** "Granary for Silo uses Trakt but is not endorsed or certified by Trakt." It must stay on the install page, the README, the getting-started guide and the Use Trakt help text.
- **Sign-in** is device code. Sign-ins record the `client_id` that issued them; one from another app is cleared, with a message to sign in again.
- **Paging:** Trakt pages watched history and collections at 100 items. Use `get_all` (`limit` 250 is the maximum).
- **QR sign-in:** Trakt's activation page does **not** read `?code=`, so the code is typed on the phone. Silo's page does fill it in.
- **The Trakt add-on (script.trakt)** also scrobbles, through its `scrobble_movie` and `scrobble_episode` settings. Granary warns once, so plays aren't counted twice.

**Report a problem relay** (Vercel project `granary-report`, team `andrewf13s-projects`): served at https://granary-report.vercel.app. Its environment variables:
- `GITHUB_REPO` = `SoutherlyApps/granary`.
- `GITHUB_TOKEN`: a fine-grained token, resource owner SoutherlyApps, repo granary, Issues read/write. Replaced after the move; issue #7 was the test report.
- `BLOB_READ_WRITE_TOKEN`, from the Blob store.

It deploys from GitHub `main`. Vercel's **Redeploy** button re-runs the *same* commit; to ship new code, deploy the latest commit. The phone page is dark by default ("Light page" switch, no scripts).

**GitHub Pages** serves `docs/` from `main`. The old `andrewf13.github.io/granary` site does not redirect.

**Silo API contract** (for new features): the silo-server repo's `docs/*-api.md` and `contracts/api/v2/openapi.json`. Useful facts:
- **Ratings:** cards carry `rating_imdb` / `rating_tmdb`, and `rating_rt_*` only when the admin enables `catalog.extra_rating_sources`. Episodes carry a `ratings` list (0-100); seasons have none, so Granary shows the episodes' average.
- **IDs:** there's no lookup by outside id. Granary indexes the whole catalog (the owner's library is over 40,000 titles, built in the background) and falls back to Silo's search.
- **Requests** (`/requests/*`) are switched off on the owner's server.
- **Credits:** Silo marks a title watched when it stops inside the stored credits.
- **Profile limits** (`max_content_rating`, advisory age) are changed as the household manager; Silo then filters every list, search and Home row itself. Unrated titles are hidden under a limit (the owner's choice: "better safe than sorry") unless the server's admin sets `access.unrated_content` to `allow`.
- **Next Up mode** (`ui.next_up_mode`, per profile) and **custom Home rows** (`/profile/sections?scope=home`): see CONTEXT.md. Read a setting with `GET /settings/values/effective?keys=...`.
- **Collections** need `If-Match` (ETag from a GET) to delete; adding a title is `PUT /collections/{id}/items/{item_id}` with `{"position": n}`.
- **Pause timeout:** Silo closes a session left paused (15 minutes by default); since 1.5.8 Granary reopens it on play.

## Owner's conventions

- **Privacy:** never ask for or paste secrets in chat. Credentials go in through the owner (GitHub web editor, Vercel settings). Never use the owner's e-mail outside.
- **Git:** no force-pushes or history rewrites. Don't open PRs unless asked.
- **GitHub comments** end with `---` and `_Generated by [Claude Code](https://claude.ai/code)_`.
- **Logs** sent to GitHub are cleaned of personal details (`logclean.py`); keep it that way.
- **Writing:** plain, user-facing wording in UI text and release notes; Australian/British spelling in prose.
- **Scope:** build what was asked, no extras. (1.6.0: an automatic re-lock was built unasked and removed at the owner's request.)
- **Issue reports:** check the reporter's account against the log, and ask when the log can't settle it (#10 said Continue Watching; the log had no folder paths, and the owner then confirmed it was the Watchlist).
- **Checking:** test before releasing; check UI in a real Kodi or a browser where possible, and say plainly what wasn't tested.

## Open items

1. **Vercel → granary-report → Settings → Git** should say `SoutherlyApps/granary`, so pushes deploy by themselves. The live version (deployed 2026-12-10 from `7a570b6`) has the current relay code, but no push to `main` since then has made a deployment, so check this before the next relay change.
2. **Trakt Production app page:** update the links (repo, privacy URL, notice URL) to the SoutherlyApps addresses.
3. **Cable test on the Shield:** pull the network mid-film. Expect the corner "Connection to Silo lost - reconnecting" bar, then the film carrying on. The 1.2.22 recovery (no Kodi freeze) has only been checked in a desktop Kodi.
4. **Check 1.6.0 to 1.8.0 on the Shield:** parental controls (limits, PIN, profile at start), the toast icons, Next Up as its own row, and a row of collections, including one of the server's collections (the test server has none), and a library's menu with the owner's own rows and collections (posters, speed in a large library). So far: 1.6.x in the test harness and the headless Kodi 20; 1.7.0 in the test harness only; 1.8.0's menus in both, but no playback from them.
5. **Speed on the Shield (1.8.1):** compare opening a 50-title page and a long Trakt list with 1.8.0, and look for `sqlite check: ok` in its log (send a report). All timings so far are from a cloud PC.
6. **Check 1.9.0 on the Shield:** the *Move...* and *Add to main menu* entries in the long-press menu, *Sort:* in a Home row, and the icons of the owner's own Home rows.
7. **Granary Remote** (Android app, private repository `SoutherlyApps/granary-remote`): being tested by the owner on Windows; not yet on the Shield. Decide how friends install it, then change "still being tested" in the README and the getting-started guide. Both already carry the warning about Kodi's open connection.
8. **Trakt calendar, for the next build (#24):** the Trakt menu lacks Trakt's own calendar (the main menu's *Calendar* is Silo's). Asked for by the owner on 2027-01-01, who wants it in the next build and said not to build 1.9.2. Not built; the plan is in the issue.
9. **Then tag 2.0.0**, the friends release.

## Session log, 2026-12-11 to 2026-12-31 (1.5.8 to 1.9.1)

- **1.5.8:** fixes from checking Granary's requests against Silo's API: a long pause no longer ends playback (Silo's paused timeout); a session Silo has forgotten is still followed, saved and scrobbled; TV lists show episodes left; playback survives a reinstalled server.
- **1.5.9 (#8, issue #9):** the sign-in code follows Silo's deadline once the link is opened; editions in Silo's order; no "Granary failed" notice when Kodi updates Granary while starting (the old service exits quietly); the device field in reports on Android.
  - Report logs at `granary-report.vercel.app` need that host allowed in the cloud environment's network; it was added to the owner's "personal" environment.
- **1.5.10 (#11, issue #10):** a fix for the list going blank after stopping playback: Granary's refresh waits for Kodi's own reload. That was the likely cause; the blank list was never reproduced in testing.
- **1.5.11 (#12):** Trakt's Circle Mark logo on Trakt toasts (`ku.trakt_notify`). The owner downloaded it; trakt.tv's branding page is behind a Cloudflare check.
- **1.6.0 (#13):** parental controls, all off by default: Silo profile limits, a parental PIN (unlimited profiles, sign in/out, switching servers, parental settings), and "Profile when Kodi starts".
- **1.6.1 (#14):** Granary's icon on its own toasts (`ku.notify`); errors keep Kodi's error icon.
- **1.7.0 (#15, #16):** a main-menu Next Up entry when the profile has Next Up as its own Silo row; rows of collections open a folder per collection, then its titles. Filter rows already worked.
- **Move to SoutherlyApps:** the install side is done (Vercel and Trakt are under Open items). Pages deploys from the new repo, releases 1.5.6 onwards are there, and the owner's Shield and Windows Kodi both have repository add-on 1.0.1 (logs in #7 and #9; the Shield updated itself to 1.5.8).
- **1.8.0 (#19):** a library opens on its own menu: the A–Z list, its collections, and the rows of its page in Silo.
- **1.8.1:** faster browsing. See "Speed" in CONTEXT.md. The service also logs one `sqlite check:` line about 15 seconds after Kodi starts. The owner calls its speed "great" (2026-12-25).
- **1.9.0:** asked for by the owner after 1.8.1: main menu order, a Home row in the main menu, a Sort entry in rows, and icons for collections and custom rows. See "Main menu and row sorting" in CONTEXT.md.
- **1.9.1:** what the phone app needs: Connect a phone, tracks chosen in the play link, what is playing, and What did they say? The owner chose Kodi's open connection over its password web server. New screenshots in the README.
- **1.10.0 (not released; waits for the owner to try it with Granary Remote 0.3.0):** moving subtitles from the phone, and What did they say? in the right language when Silo converts the film.

## Parked ideas

- **Rotten Tomatoes via MDBList:** each user would need their own free key. Not built: mdblist.com was blocked here, so its API couldn't be read or tested.
- **Changing Trakt from Granary:** add to or remove from the watchlist, ratings.
- **Request on Silo:** built; it appears once a server enables requests.
- **Parental extras the owner turned down for 1.6.0:** locking again automatically, hiding restricted titles until the PIN is entered.
- **From the README's "Not included" list:**
  - whole-season download;
  - trickplay thumbnails;
  - multi-part films (CD1/CD2);
  - Silo watchlist titles that aren't in the library.
