# Speed: what comes after 1.8.1

A plan, not a commitment. 1.8.1 has the low-risk fixes; this is what was left out, in the order it's worth doing. Timings are from a cloud PC with a made-up library of 40,000 titles; a Shield is several times slower.

| # | Work | Gain | Risk | Waits on |
|---|---|---|---|---|
| 1 | Library index in SQLite | Trakt list matching 220 ms → about 3 ms; adding a title 90 ms → under 1 ms | Medium | The `sqlite check` line from a Shield |
| 2 | Trakt watched history in the same database | Up to about 25 to 40 ms on every page with the watched mark | Medium | 1 |
| 3 | Trakt history refreshed in the background | No wait for Trakt on the first page after 5 minutes | Low to medium | Nothing |
| 4 | Keep connections to Silo open | One TLS handshake instead of one per title in Trakt lists and the Calendar | Medium | Nothing |
| 5 | One request less for Continue Watching | It opens sooner, and is still read fresh every time | Low | Nothing |

## 1. Library index in SQLite

**Why.** The index is one 6 MB JSON file. Every Trakt list reads all of it to find a few hundred titles, and each batch of new titles rewrites all of it.

**Will it run everywhere?**

- Kodi's own build recipe lists `sqlite3` as a dependency of its Python (`tools/depends/target/Makefile`, Kodi 20 and 21 branches). That recipe is used for Android. Widely used add-ons such as YouTube and Jellyfin for Kodi already use the module.
- It worked in the headless Kodi 20 here (SQLite 3.45.1).
- Linux systems that build their own Python can lack it: [a Gentoo case on the Kodi forum](https://forum.kodi.tv/showthread.php?tid=352476).
- Not checked: the Shield, and Windows with Kodi 22. From 1.8.1 the log has a `sqlite check:` line that creates, writes and reads a small database in Granary's own folder. **Don't start before it says `ok` on the Shield and on Windows.**

**Design.**

- One file, `library.db`, with a table of titles (one row per server, profile and title) and indexes on the TMDB, TVDB and IMDb ids and the normalised title. A second small table holds the dates and the build's progress.
- `library.Index` keeps its `match` and `match_how`, so Trakt lists don't change. The matching rules stay in Python; SQLite only finds candidates.
- Only the background service writes. Menus open the file read-only.
- Short transactions, a page of titles at a time, never held open during a request to Silo. Seren had [lasting "database is locked" errors](https://github.com/nixgates/plugin.video.seren/issues/870) around its maintenance tasks; its users suspected long-held connections.
- Default journal, not WAL, which needs shared memory that Android's storage may not offer.
- If the module is missing, or the file is damaged, fall back to today's JSON index. The database is only a cache, so a damaged one is deleted and built again.
- First run: import the existing JSON index, so nobody waits for a new build, and remove the JSON file a release later.

**Also gained.** The weekly rebuild can mark titles as it reads them and delete the ones it didn't see, instead of holding the whole library in memory. A paused build carries on without the separate progress file, which is rewritten in full every 25 pages today.

**Done when.** The same answers as the JSON index over a large random library, the existing matching tests pass on both, and a menu can read while the service writes.

**Not planned:** browsing Silo's own lists from the database. Silo filters them by profile and parental limits, and a local copy could show a title it shouldn't.

## 2. Trakt watched history in the same database

Each page with the watched mark reads the whole history and makes its lookup tables again. With the history in tables, a page looks up only its own titles. Trakt's history has no "changed since" list, so a change still means reading it again, but the comparison can then write only the rows that differ.

## 3. Trakt history refreshed in the background

At most every 5 minutes, one page waits for Trakt's "last activity" answer, and for the whole history when something was watched. Instead, show the page with the saved history and let the service refresh it for the next one. The service should do this only after a menu was opened, not all day. Marks for something watched elsewhere would then show one page later.

## 4. Keep connections to Silo open

Python's `urllib` opens a new connection for each request. A page of a Trakt list can ask Silo for 50 titles' details, each with its own handshake. Reuse one connection per worker for reads only, and try once more on a fresh connection when an old one was closed. Test with a proxy in front of Silo, a restarted server and a dropped network.

`POST /catalog/items/batch` would be better still, but its cards have no quality or subtitle information, so the CC mark and flags would go.

## 5. One request less for Continue Watching

**Continue Watching and Next Up are always read fresh from Silo, never from a saved copy** (Andrew, 2026-12-24): people pause, change devices and carry on, so what they see has to be current.

Opening Continue Watching reads all Home rows to find the right one, then the row itself. Only the row's id could be remembered; its titles and resume points would still come from Silo each time. If the id no longer works, fall back to today's way.

## Looked at and dropped

- **Indexing without Trakt:** already avoided. The library is only indexed when someone is signed in to Trakt.
- **A longer gap between library checks:** since 1.8.1 a check with nothing new is one request and no disk writes.
- **Keeping the main menu's Next Up answer for 5 minutes:** saves one request, but a change made in Silo would show late.
