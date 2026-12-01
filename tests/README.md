# Tests

## Offline unit tests

```
python3 -m unittest tests/test_playback.py -v
```

These cover edition/version grouping, labels and preselection, the playback start request, and plan handling. Set `SILO_SERVER_SRC=/path/to/silo-server` to also validate the start request against Silo's JSON schema.

## End-to-end tests against a Silo server

`tests/kodistub/` holds minimal stand-ins for Kodi's `xbmc*` modules. The real add-on code runs unchanged: listings are recorded and dialogs are answered from a scripted queue.

1. Start a throwaway server with sample media. It takes a few minutes the first time and under a minute after that:

   ```
   sudo tools/silo-test-server.sh          # tools/silo-test-server.sh stop  to stop it
   ```

2. Run the tests:

   ```
   SILO_URL=http://localhost:8080 SILO_USER=tester SILO_PASS='Granary-Test-2026!' \
       python3 -m unittest tests/test_integration.py -v
   ```

They cover:

- sign-in by password and by code (approved from a second "device");
- PIN profiles;
- menus and paging;
- seasons and episodes;
- search and genres;
- choosing an edition and version, then checking the bytes really come from that file;
- resume, auto mode and cancel;
- the progress and stop service;
- Favorites, Watchlist and watched;
- Continue Watching and Next Up;
- audio/subtitle choice with external subtitle download;
- server conversion to HLS;
- token refresh and sign-out.

Don't point the tests at your real server. They add and remove Favorites/Watchlist entries, change watched state, and create and delete a profile.
