# Granary for Silo (Kodi add-on)

A Kodi video add-on for the [Silo](https://siloserver.org) media server. Browse movies and TV, keep your **Silo Favorites and Watchlist** in sync, and pick the **edition** (Director's Cut, Theatrical...) and **version** (4K, 1080p...) each time you press play. JellyCon can't do the Watchlist, and Silo has no Kodi client of its own, which is why this exists.

It talks to Silo's own `/api/v2` API, the same one the official Android, Apple and Roku apps use. It does not go through the Jellyfin compatibility layer.

- Add-on id: `plugin.video.granary`. Name in Kodi: **Granary for Silo**. Searching the add-on browser for "Silo" finds it.
- Works on Kodi 20 and later (Kodi 22 recommended). In daily use on an NVIDIA Shield (2019).
- Status: in use with friends and family. New users: the [getting started guide](https://southerlyapps.github.io/granary/getting-started.html) covers install, sign-in and the basics. Found a problem? Use **Report a problem** inside Granary (see below).

![Main menu](docs/kodi-main-menu.png)

## Install

Install from the Granary repository, and Kodi keeps Granary up to date by itself:

(Prefer a plain zip? Every version is attached to the [Releases](https://github.com/SoutherlyApps/granary/releases) page. Zip installs don't update automatically, though.)

1. **Settings → System → Add-ons**: turn on **Unknown sources** (and confirm the warning).
2. **Settings → File manager → Add source**: select *&lt;None&gt;*, type `https://southerlyapps.github.io/granary/`, name it `granary`, OK.
3. **Settings → Add-ons → Install from zip file → granary → `repository.granary-1.0.1.zip`**. This small add-on only tells Kodi where Granary's updates are, so it has its own version number (1.0.1); it installs the latest Granary in the next step.
4. **Install from repository → Granary repository → Video add-ons → Granary for Silo → Install**.
5. Open it from **Add-ons → Video add-ons → Granary for Silo**.

Already installed Granary from a zip file? Do steps 1-4 once. Kodi says the manually installed copy "will be uninstalled and replaced": choose **Yes**. When it asks whether to also remove the add-on's data, choose **No** to keep your sign-in and settings. After that, updates arrive automatically.

## First run

1. Open Granary and choose **Sign in to Silo**.
2. Enter your server address: the same one you use for the Silo web app, e.g. `http://192.168.1.20:8090` or `https://silo.example.com`.
3. Choose how to sign in:
   - **Sign in with a code.** The TV shows a QR code: scan it with your phone's camera and the approval page opens with the code already filled in; check the two words it shows match the TV's, and approve. No QR scanner? Open `<server>/activate` and type the 8-digit code shown beside it. No typing passwords on the remote.
   - **Sign in with username and password.**
4. Pick your profile ("Who's watching?"). Profiles with a PIN ask for it.

The session stays signed in and renews itself. *Switch profile* is in the main menu and in **Settings → Server**; *Sign out* is in **Settings → Server**. Setting Granary up for children too? See [Parental controls](#parental-controls).

## What's in it

| Menu | What it shows |
|---|---|
| Home | Your Silo home rows, as configured in Silo, including rows of collections (see below) |
| Continue Watching | In-progress titles plus next episodes (Silo merges Next Up in here by default) |
| Next Up | The next episode of each show you're watching. Only shown when Next Up is its own row in Silo (see below). |
| Movies | A-Z, Recently added, Unwatched, Genres |
| TV Shows | A-Z, Recently added, Next Up, Unwatched, Genres → seasons → episodes |
| Favorites | Your Silo Favorites |
| Watchlist | Your Silo Watchlist. Silo itself drops a series once you've watched all of it. |
| Trakt | Your Trakt watchlist, lists, liked lists and collection, matched against Silo (see below). Shown once Granary has a Trakt app set up. |
| Calendar | Episodes airing and films coming out, two weeks at a time (*« Earlier* / *Later »*). *Show:* picks Everything, Shows I follow, My Favorites, My Watchlist, Popular or Trending. |
| Libraries | Each Silo video library: its A-Z list, its collections, and the rows of its page in Silo |
| Search | Movies, shows and episodes |
| Downloads | Films and episodes saved to this device (only shown when the server allows downloads) |

**Context menu** (long-press OK or press *Menu* on any item):

- *Play edition / version...*: always asks for edition and version, then audio track and subtitles.
- *Play from beginning* (when there's a resume point).
- *Add to / Remove from Silo Favorites* (films, series and episodes).
- *Add to / Remove from Silo Watchlist* (films and series).
- *Mark as watched / unwatched*.
- *Go to series* (on episodes).
- *Download...* (films and episodes, when the server allows downloads).

Watched ticks, resume points and progress go back to Silo while you watch. The other Silo apps pick up where Kodi left off, and the other way round.

## Home rows, Next Up and collections

What's on **Home** is set in Silo, separately for each profile: open the Silo web app and go to *Settings > Home Screen*. Granary shows the same rows.

- **Next Up.** Normally the next episodes of your shows are mixed into Continue Watching. To keep them apart, set *Next up episodes* to *Separate row* on that Silo page. Granary's main menu then has a **Next Up** entry below Continue Watching, and Continue Watching keeps only what you're partway through. You can hide the entry like any other. *TV Shows > Next Up* is there either way.
- **Rows of collections.** A collection is a set of titles grouped in Silo, such as all the films in a series. When you add a row of collections to your Home screen in Silo, opening that row in Granary shows a folder for each collection, with its poster and how many titles it has. Open a folder to see its titles.
- **Rows of filtered titles** that you add in Silo open straight to their titles.
- **Sorting a row.** Each row starts with a **Sort:** entry and remembers its own order; *Default order* is Silo's. It sorts the titles the row holds (Silo gives up to 100). The main menu's own Continue Watching and Next Up entries stay in Silo's order.
- **A row in the main menu.** Long-press a row on Home and choose *Add to main menu*. It goes in below Home, only for the profile you're using; move it wherever you like (see below). Long-press it and choose *Remove from this menu* to take it out again.

## Trakt

*Granary for Silo uses Trakt but is not endorsed or certified by Trakt.*

Silo no longer connects to Trakt, so Granary signs in to Trakt itself: *Settings > Trakt > Sign in to Trakt...* shows a QR code of Trakt's activation page and the code to enter there. The sign-in belongs to this Kodi, whichever Silo server or profile is in use. *Settings > Trakt > Use Trakt* switches all of it off (the Trakt menu entry, scrobbling, watched marks) and keeps the sign-in for later.

*Trakt* in the main menu then has your **Watchlist**, **Calendar**, **My lists**, **Liked lists** (other people's lists you liked), **Collection**, **Popular** and **Trending lists**, and **Search Trakt lists...** (by name, or paste a trakt.tv list link). Lists open in the order their owner chose on Trakt; **Sort:** at the top changes it (added to the list, added to Silo, on Silo first, title, release date, running time, Trakt rating). The Watchlist, the Collection and other lists each remember their own order. Seasons and episodes on a list show as their series, once.

Each title is looked up in your Silo library:

- **White**: it's on Silo. Films play and shows open their seasons, like anywhere else in Granary.
- **Grey**: it isn't on Silo. Titles not out yet show their date (*out 14 Mar 2027*). Choosing one shows its details, and offers **Request on Silo** when your server takes requests (also in the long-press menu).

**Calendar** is your own Trakt calendar: coming episodes of the shows you watch or have on your Trakt watchlist, and films from your Trakt watchlist as they reach cinemas, digital or disc. It shows two weeks at a time (*« Earlier* / *Later »*), by this device's time zone, and **Show:** narrows it to episodes, new shows and seasons, finales or films. A film on Silo plays; an episode opens its show's seasons. Shows you've hidden from the calendar on Trakt stay hidden. The *Calendar* in the main menu is a separate one, from Silo.

Matching uses TMDB for films and TVDB for shows, then the other ids (TMDB, IMDb), then the exact title and year (*The Beast* isn't *Beast*), then the title without a leading The/A/An (a year either side, or no year on Silo's side, when only one title fits). Titles still not found are looked up with Silo's own search, by name, then name and year. The log notes how each search match was made, and the first few titles not found with what Silo's search returned, so Report a problem shows why a title stayed grey. The list title shows how many are on Silo (*Trakt Watchlist - 42 of 120 on Silo*). Trakt lists are kept for 10 minutes. The Silo library index is built by Granary's background service while nothing plays (a library of tens of thousands of titles takes a few minutes; a small one is read on the spot); after that only newly added titles are fetched, hourly, and it's rebuilt weekly. Until it exists, lists use Silo's search alone. Titles found by search are remembered for a day, titles not found for an hour. *Reload from Trakt* in the long-press menu reads the lists again and fetches new titles.

**Watched on Trakt**: a green mark after the title (like the CC mark; a dot by default, or a ✓ or *[Seen]* in *Settings > Trakt > Watched mark*: the ✓ shows as an empty box in skins whose font lacks it) shows what you've watched on Trakt, everywhere in Granary, not just in the Trakt menu: films, single episodes, and a season or series once every aired episode of it is watched (specials don't count). It sits apart from Kodi's own watched mark on the left, which is Silo's. Granary checks Trakt's last-activity time at most every 5 minutes and only reads the watched history again when something changed. *Settings > Trakt > Tick titles watched on Trakt* turns it off.

**Scrobbling**: what you watch in Granary goes to Trakt as you watch it: Trakt shows it as watching now, keeps where you stopped for its Continue Watching, and counts a play at the end (Trakt's 80%, or stopping in the end credits, see Playback). Films are named to Trakt by their TMDB/IMDb ids, episodes by their series' ids and season and episode number. Downloads played offline count too. If the internet or Trakt is down, the stop is kept on the device and sent when Trakt answers again (a finished title goes into your history at the time you watched it); kept stops are dropped after a week. *Settings > Trakt > Scrobble what you watch to Trakt* turns it off; *Notify when scrobbling* (off by default) shows a short notification when Trakt hears you started or stopped (watched, or the position it saved), or when a stop is kept for later. If you also use the Trakt add-on (script.trakt), turn off its scrobbling so plays aren't counted twice; Granary says so once.

## Changing the main menu

**Order:** long-press an entry and choose *Move...*, then pick where it goes: to the top, or below another entry. *Settings > Main menu > Change the order...* does the same for several entries in a row, and has *Back to the usual order*. The order is kept on this device, for all profiles.

**Hiding:** long-press an entry on Granary's main menu and choose *Hide from this menu*. Once anything is hidden, the long-press menu also has *Show hidden items...* to bring entries back. Settings > Main menu switches each entry on or off directly. Settings itself can't be hidden.

## Editions and versions

Silo groups the files of one movie into **editions** (Theatrical, Director's Cut, Extended...). Each edition holds one or more **versions** (4K HDR, 1080p...). Granary asks in two steps when there's a choice:

![Choose edition](docs/kodi-choose-edition.png)

1. **Edition**: shows each cut's running time and the qualities it comes in. The one you watched last is preselected. Otherwise the standard edition is.
2. **Version**: for example `4K · HDR10 · HEVC · TrueHD 7.1 · 58.3 GB` or `FHD 1080p · H.264 · DD+ 5.1 · 12.1 GB`, with the last-played version marked.

Then a resume prompt if you stopped partway. If you'd rather not be asked, use **Settings → Playback**: *Edition: last watched, else standard* and *Version: best quality*. *Play edition / version...* in the context menu still asks.

The file you pick is the one that plays. Granary tells Silo never to switch to another cut behind your back.

## Audio language and subtitles

By default Silo picks the audio track and subtitles from your Silo profile's settings. To choose before each film instead, go to **Settings → Playback**:

- **Audio language: Ask when there is more than one.** Lists each track by language and format, e.g. `Chinese · DTS-HD 5.1 — original language`, `German · AC3 5.1 — file default`. The track your profile would pick is preselected.
- **Subtitles: Ask when available.** Lists *Off* plus every subtitle (forced, SDH and external files are marked).

*Play edition / version...* in the context menu always asks both. You can still switch tracks during playback in Kodi's player as usual.

Films and episodes that have subtitles (embedded or as separate files) show **[CC]** after their title in lists. Turn this off under **Settings → Interface → Mark titles that have subtitles (CC)**.

## Quality flags and studio logos

Granary gives Kodi each title's resolution, HDR, video codec and audio format (from the best file Silo has), so skins show their flags (4K, DOLBY VISION, H.265, DTS-MA, 5.1 ...) in every list, not only for films you've played before. It also passes the studio, which many skins show as a logo. Both can be turned off under **Settings → Interface**: *Show quality flags* and *Show studio*. Whether and where the flags appear depends on the skin.

## Ratings

Films and series can show their ratings after the title (like CC), at the top of the plot, or both: *Settings > Interface > Ratings* (off, after the title (default), top of the plot, both), with a switch per source:

- **Rotten Tomatoes** (on): critics and audience, `87% 92%`. Critics red when fresh (60% or more), green when rotten; audience gold when liked (60% or more), grey when not. The plot line labels them: `RT 87% · RT Audience 92%`.
- **IMDb** (on) in yellow and **TMDB** (on) in blue, out of 10: `7.8`. Films, series and episodes have their own; a season shows the average of its episodes (the plot says so), as Silo rates episodes, not seasons. Kodi's own rating field gets them too (IMDb, else TMDB), so the skin's rating shows for seasons and episodes even with these off.

They're plain text, no rating sites' artwork, and come from your Silo server. IMDb and TMDB ratings are on Silo's titles when its metadata has them. Rotten Tomatoes is hidden until Silo's administrator turns that source on (*extra rating sources* `rt_critic,rt_audience`; the scores come from the library's NFO files, as Radarr and tinyMediaManager write them, or a metadata plugin). The Rotten Tomatoes scores also go into Kodi's own rating fields (`tomatometerallcritics`, `tomatometerallaudience`), so skins that show them with their own artwork can.

## Sorting

The **Watchlist**, **Favorites** and the Movie/TV lists start with a **Sort:** entry. Choose from:
- date added (newest or oldest first)
- title (A-Z or Z-A)
- release date (newest or oldest first)
- running time (shortest or longest first)

Rows on Home and on a library's page have it too, with whichever of these their titles have, plus Silo's own order. Each row's order is remembered.

The Watchlist and Favorites order is remembered. It's also under **Settings → Interface**. Silo doesn't allow rating or random order for these lists.

## Playback

- **Direct play first.** Kodi on the Shield plays nearly everything (HEVC, HDR10, Dolby Vision 5/8, TrueHD/DTS passthrough), so Granary asks Silo for the original file and Kodi plays it untouched. All audio and subtitle tracks remain switchable in Kodi's player as usual.
- **Server conversion as a fallback.** When the original can't be sent as is, Silo converts it and Granary plays that HLS stream instead. Causes include: above *Maximum resolution*, an admin bitrate limit, remote access caps, or AV1 (the 2019 Shield has no AV1 decoder).
- **External subtitles** (`.srt`/`.ass` files next to the video on the server) are added to the subtitle list automatically.
- **A dropped connection.** When the stream's connection drops, Kodi reconnects straight away (twice, by default) and keeps playing from its buffer meanwhile; once the buffer runs out with Silo still unreachable, it ends playback as if the file had ended. That's Kodi's player, the same for any add-on streaming over the internet (a Plex or Jellyfin server at home isn't affected by an internet outage). Granary tells a real ending from that: it reports where playback really stopped (not "watched"), shows a small *Connection to Silo lost - reconnecting* bar in the corner, checks for Silo every few seconds for up to 5 minutes, and carries on from just before that point, same file, once Silo has answered twice in a row and Kodi has settled (no dialog open, the old player gone, and at least 10 seconds after the stop, so Android Kodi has finished switching the TV back from the film's refresh rate). Playing anything else yourself cancels it; play the title again to resume. A bigger Kodi buffer rides out longer drops without stopping at all (Kodi's cache settings: memory size).
- **Stopping in the end credits counts as watched.** "The end" starts at Silo's end-credits marker; without one, the last 5% of a film (3 to 10 minutes) or 3% of an episode (1 to 3 minutes), never more than the last tenth. Stop there and the title is marked watched (*Settings > Playback > Stopping in the end credits counts as watched* to turn it off). A connection that drops there is the end too, not a lost connection.

## Skip intro, Skip credits and Up Next

When Silo knows where a film's or episode's intro, recap or end credits are (its markers, from TheIntroDB or Silo's own detection), Granary shows a **Skip intro** / **Skip recap** / **Skip credits** button in the corner while that part plays. Press OK to jump past it, or Back to dismiss it.

**Up Next** (series): near the end of an episode, a card shows the next episode with a countdown, then plays it. It appears when the end credits start, if Silo knows where they are; otherwise in the last seconds of the episode. *Play now* starts it straight away, *Cancel* stays on the current episode. The countdown pauses while you pause. After an episode's last one, Up Next goes on to the next season. Moving on counts the episode as watched. The next episode starts with no questions: your usual edition, the best version, your profile's audio and subtitles, resuming if you'd started it.

**Settings → Playback → Skip and Up Next**:

| Setting | Choices | Default |
|---|---|---|
| Intro and recap | Show a Skip button / Skip automatically / Off | Show a Skip button |
| Credits | Show a Skip button / Skip automatically / Off (on series with Up Next on, the Up Next card replaces the button) | Show a Skip button |
| Up Next for series | on / off | on |
| Up Next countdown (advanced) | 10 / 15 / 20 / 30 seconds | 15 |
| Stopping in the end credits counts as watched | on / off | on |

## Saved servers

**Settings → Server → Saved servers...** (and **Switch server** in the main menu once there are two or more) keeps several Silo addresses, each with its own sign-in, and switches between them like profiles, without signing in again.

- *Add a server...* asks for the address and a name. If it's another address of the server you're on (for example a home address and a public one), Granary recognises it and offers to use the same sign-in for both.
- *Compare speeds...* runs Silo's speed test against each saved server (10 MB each) and shows the speed and response time. Results also go to the log. Speeds change with the time of day, so test at the times you usually watch.
- *Rename or remove...* tidies the list.

Changing the address directly under Settings works too: the old server's sign-in is kept, and coming back to it needs no new sign-in. Each playback's `stream source:` log line names the server it used.

## Parental controls

**Settings → Parental controls** limits what children can see. Everything is off until you set it up. The limits belong to Silo profiles, so give each child their own profile in Silo first, then:

1. **Profile limits.** Choose a profile, then the highest rating it may see:

   | Choice | Ratings it covers |
   |---|---|
   | No limit | everything |
   | All ages only | G, TV-G |
   | Up to 7 | TV-Y7 |
   | Up to PG | PG, TV-PG |
   | Up to 13 | PG-13, TV-14, 12A |
   | Up to 15 | M, MA15+, 15 |
   | Up to 17 | R, TV-MA |

   If your Silo server supports it, Granary then asks for an age limit based on advice services such as Common Sense Media (5 to 17, or none). When you choose an age it may also ask whether to hide titles that no advice service has rated yet.

   Silo does the hiding itself: in lists, search, Home and Continue Watching, in Granary and in the other Silo apps. With a rating limit set, titles with no rating are hidden too, unless the server's administrator allows them. Only the account's main profile can change limits, so if that profile has a Silo PIN, Granary asks for it.
2. **Parental PIN.** 4 to 8 digits, for Granary on this device only. Once it's set, Granary asks for it before opening a profile without limits, signing in or out, switching servers, or changing any of these parental controls. A profile that has its own Silo PIN asks for that one instead. Five wrong PINs in a row lock it for 5 minutes. Choose *Parental PIN* again to change it or turn it off; turning it off also clears *Profile when Kodi starts*.
3. **Profile when Kodi starts** (needs the parental PIN). Granary goes back to the limited profile you choose every time Kodi starts, so a grown-up's profile isn't left open. The list has profiles that have limits and no Silo PIN. *Don't change profile* keeps the last one used. It applies to the server you were on when you chose it.

While a grown-up's profile stays open, anyone can browse and play from it without the PIN, so switch back to the child's profile when you finish watching. The PIN also doesn't lock Kodi itself: someone could still change the server address on Granary's settings page or remove Granary's data. Kodi's own master lock covers that.

## Phone remote

**Granary Remote** is an Android app for choosing a film from the sofa: browse your Silo library on the phone, pick the edition, sound and subtitles there, and it plays on the TV through Granary. While something plays, the phone has pause, skips, the timeline, subtitles and sound, and **What did they say?**, which goes back 10 seconds with subtitles on and hides them again once you're back where you were. From Granary 1.10.0 it can also move subtitles off a film's black bars, remembered for each film or series.

The app is still being tested and can't be downloaded yet. Granary is ready for it from version 1.9.1; if you don't use it, leave this alone and nothing changes.

![Connect a phone, in Granary's settings](docs/kodi-settings.png)

To connect: **Settings → Server → Connect a phone...**, choose **Yes** if Kodi asks about remote control, and scan the QR code with the app. The phone and Kodi need to be on the same network, and the phone signs in to Silo itself.

**Only do this on a network where you trust everyone.** The app uses Kodi's own remote connection (TCP port 9090), which has no password and no encryption:

- Any device on the same network can then control Kodi and see what's playing, including the address of the stream.
- Don't use it on shared Wi-Fi, such as a share house, hotel or student residence. At home, put visitors on a guest network that can't reach the TV.
- Never forward port 9090 on your router.
- To turn it off again: Kodi's **Settings → Services → Control → Allow remote control from applications on other systems**.

Your Silo sign-in never goes over that connection. The QR code holds only the addresses of Kodi and your Silo server, and the TV's name.

## Downloads

Choose *Download...* in a film's or episode's menu. Granary asks for the version, then the quality (only when the server is allowed to convert), and the first time, a folder: internal storage, a USB drive or a network share. Change it under **Settings → Playback → Downloads**.

- The transfer runs in the background and pauses while you're watching something.
- Interrupted transfers carry on where they stopped (local folders).
- External subtitles are saved next to the video.
- Converted copies show *preparing* in **Downloads** until the server has made them.
- Downloaded titles play from the file, with no server needed. The resume point goes back to Silo when the server can be reached again.
- *Delete download* removes the file and the server's record. A download the server withdraws is deleted too.

Leave room on the Shield: a 4K original can be 50 GB or more.

## Settings

| Section | Setting | Default |
|---|---|---|
| Server | Silo server address, Saved servers, Sign in, Switch profile, Sign out (these buttons come back to Settings when done) | |
| | Connect a phone (see [Phone remote](#phone-remote)) | not connected |
| Server (expert) | Verify HTTPS certificates | on |
| Playback | Edition: ask / last watched | ask when there's more than one |
| | Version: ask / best quality | ask when there's more than one |
| | Maximum resolution: 4K / 1080p / 720p | 4K |
| | Resume: ask / always / never | ask |
| | Audio language: profile / ask | profile |
| | Subtitles: profile / ask | profile |
| | Load external subtitle files | on |
| Playback → Downloads | Download folder | asked on first download |
| Playback → Device (advanced) | Allow server conversion | on |
| | Device plays HDR10/HLG, Dolby Vision, AV1 | on, on, off |
| Interface | Watchlist order, Favorites order | date added, newest first |
| | Items per page (25/50/100), artwork size, quality flags, studio, CC mark | 50, large, on, on, on |
| | Ratings: off / after the title / top of the plot / both; Rotten Tomatoes, IMDb, TMDB | after the title; on, on, on |
| Trakt | Use Trakt | on |
| | Signed in as, Sign in to Trakt, Sign out of Trakt | |
| | Scrobble what you watch to Trakt, Notify when scrobbling | on, off |
| | Watched mark: green dot / tick / [Seen] | green dot |
| | Tick titles watched on Trakt | on |
| Main menu | Change the order | the usual order |
| | Show or hide each main menu entry (Next Up also needs its own row in Silo) | all shown |
| Parental controls | Profile limits | no limits |
| | Parental PIN | not set |
| | Profile when Kodi starts (needs the parental PIN) | the last profile used |
| Help | Debug logging, Report a problem, Check for Granary updates, Turn off Kodi debug logging | off |

## Widgets for skins

Any Granary list can be a home-screen widget in skins that support them (Arctic Fuse, Aeon Nox, etc.). Useful paths:

```
plugin://plugin.video.granary/?action=section_type&type=continue_watching
plugin://plugin.video.granary/?action=section_type&type=next_up
plugin://plugin.video.granary/?action=catalog&type=movie&sort=-added_at
plugin://plugin.video.granary/?action=catalog&type=series&sort=-added_at
plugin://plugin.video.granary/?action=favorites
plugin://plugin.video.granary/?action=watchlist
```

## Report a problem

**Granary → Report a problem** (bottom of the main menu, or **Settings → Help**):

1. If Kodi's debug logging is off, Granary offers to turn it on. Make the problem happen again, then come back.
2. Granary collects the newest part of the Kodi log, optionally plus the previous session's log if Kodi crashed. Before anything leaves the TV, it removes:
   - the Silo server address and any other host media came from (shown as `<stream-host-1>` ...), tokens and signed links, passwords and PINs;
   - account and profile names, e-mail, IP and MAC addresses;
   - home-folder user names.
3. It uploads the log and shows a **QR code**. Scan it with a phone and describe what went wrong. **A description is required**; empty or "doesn't work" reports are refused.
4. The report becomes a GitHub issue. The phone shows the issue number, and so does the TV within a few seconds. Granary then offers to turn debug logging off again.

Each playback also writes where the stream came from to the log, so streaming problems can be traced: whether it came from the Silo server or another host (a stream proxy node), which CDN served it if any (Cloudflare, CloudFront, Fastly, Bunny, Akamai ...), the CDN location (POP) and cache status, the time to the first byte and the speed over the first megabyte. Stalls during playback are logged too, one line each with the film position and length (`buffering at 1:12:30 for 7 s`), with the same stream check after the 1st and 5th stall and a total when playback stops. Start-up buffering isn't counted. So after buffering in the middle of a long film, finish or stop watching, then run Report a problem: the report starts with these playback notes from the whole Kodi session, even when the rest of the log is trimmed to its newest 3 MB. Debug logging doesn't need to be on for these lines.

Behind it is a small web service on Vercel (`relay/`, at https://granary-report.vercel.app). It stores logs privately in Vercel Blob and files issues with a GitHub token that never ships in the add-on. Report links expire after 48 hours. Full logs are deleted automatically 90 days after a report; the description and log excerpt stay in the GitHub issue.

## Not included (yet)

- Music, audiobooks, ebooks, manga, live TV, Watch Together.
- Downloading a whole season at once.
- Trickplay (seek preview) thumbnails.
- Changing Trakt lists (watchlist, ratings) from Granary.
- Watchlist entries for titles that aren't in your library (Silo keeps these separately, by TMDB id).
- Multi-part movies (CD1/CD2): only the first part plays.

## Development

```
plugin.video.granary/        the add-on (what goes in the zip)
  resources/lib/granary/
    api.py        Silo /api/v2 client: login, refresh, profiles, catalog, lists, playback
    playback.py   editions/versions, the playback start request, plan handling (no Kodi imports)
    router.py     menus and actions
    items.py      Silo item → Kodi ListItem (art, info, context menu)
    player.py     the play flow: edition → version → tracks → resume → start → Kodi
    service.py    background service: progress/stop reports, applies track choices
    signin.py     sign-in by code (QR) or password, profile + PIN
    parental.py   parental controls: Silo profile limits, the parental PIN, the start-up profile
    qr.py, qrcodegen.py, qrwindow.py   QR codes drawn on the device (Project Nayuki's encoder, MIT) and the sign-in screen
    remote.py     what Granary does for the phone app: connect, track choices, what is playing, What did they say?
    subtitleplace.py  moves subtitles where the phone says, and puts Kodi's own place back
    trakt.py      Trakt client: device-code sign-in, token refresh, lists (no Kodi imports)
    library.py    the Silo library index Trakt lists are matched against (no Kodi imports)
    mainmenu.py   the main menu's order, Home rows added to it, each row's sort
    traktui.py    the Trakt menu, grey entries, sorting and Request on Silo
    traktcalendar.py  the Trakt menu's Calendar
    traktwatched.py  the Trakt watched tick: history kept on the device, matched to Silo titles
    scrobble.py   scrobbling to Trakt: start/pause/stop in the background, stops kept while offline
    trakt_app.py  Granary's Trakt app client ID (and secret, for older Trakt apps); without it the Trakt menu is hidden
tests/                       unit tests + end-to-end tests against a real Silo server
tools/build_repo.py          builds the Kodi repository in docs/ (GitHub Pages)
tools/silo-test-server.sh    builds and starts a throwaway Silo server with sample media
tools/make_art.py            draws the icon and fanart
```

See [tests/README.md](tests/README.md) for running the tests and [CONTEXT.md](CONTEXT.md) for design notes.

Privacy: [southerlyapps.github.io/granary/privacy.html](https://southerlyapps.github.io/granary/privacy.html).

Licence: [MIT](LICENSE). The QR code encoder (`qrcodegen.py`) is Project Nayuki's, also MIT, with its own notice.

Unofficial. Not affiliated with Silo Media L.L.C. "Silo" is their trademark. Written from scratch against Silo's published API docs. No Silo client code is copied.

## Releasing a new version

1. Bump `version` (and add a line to `<news>`) in `plugin.video.granary/addon.xml`.
2. `python3 tools/build_repo.py`
3. Commit and push to `main`. GitHub Pages republishes `docs/` within a minute or two.

Kodi checks repositories about once a day (or immediately via *Add-ons → ... → Check for updates*) and installs the new version automatically.
