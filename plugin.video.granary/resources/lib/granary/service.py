"""Background service: reports playback progress and stop to Silo so resume
points, watched status and Continue Watching stay in sync."""

import re
import threading
import time
import uuid

import xbmc
import xbmcgui

from granary import kodiutils as ku
from granary import playback as pb
from granary import remote
from granary.api import SiloError

REPORT_EVERY = 10.0  # seconds
CALL_TIMEOUT = 8         # seconds, for the service's calls to Silo
START_CHECK_DELAY = 4.0  # seconds after playback starts
STARTUP_GRACE = 15.0     # buffering this soon after start is start-up, not a stall
RECOVER_FOR = 300        # after a lost connection, keep trying to reach Silo this long (seconds)
RECOVER_EVERY = 5
STEADY_CHECK = 2         # seconds between the two answers that mean Silo is back
SETTLE = 10.0            # never restart sooner after playback ended: Android Kodi may still be
                         # switching the TV's display mode back from the film's refresh rate
REWIND = 10.0            # pick up a little before where it stopped
LIST_FIRST_WAIT = 1.0     # after a stop, before checking whether Kodi is still reloading the list
LIST_GIVE_UP = 15.0       # stop waiting for Kodi to be quiet after this long
LIST_BUSY = ("Container.IsUpdating", "Window.IsActive(busydialog)", "Window.IsActive(busydialognocancel)",
             "Window.IsActive(fullscreenvideo)")
LIBRARY_EVERY = 600      # check the Trakt library index this often (when signed in to Trakt)


def _base(url):
    return (url or "").split("|", 1)[0].split("?", 1)[0]


class Session(object):
    def __init__(self, pending):
        # A downloaded file played from this Kodi has no Silo session; its
        # progress is sent with /sync/progress when it stops.
        self.local = bool(pending.get("local"))
        self.download_id = pending.get("download_id")
        self.id = pending.get("session_id")
        self.content_id = pending.get("content_id")
        self.offset = float(pending.get("timeline_offset") or 0)
        self.duration = float(pending.get("duration") or 0)
        self.audio_index = pending.get("audio_index")
        self.subtitle = pending.get("subtitle")
        self.added_subtitles = int(pending.get("added_subtitles") or 0)
        self.expected_start = float(pending.get("expected_start") or 0)
        # Kodi applies its own resume seek just after playback starts, so
        # check the position a few seconds later.
        self.check_start_at = time.time() + START_CHECK_DELAY if self.expected_start >= 5 else None
        self.file_id = pending.get("file_id")
        self.media_type = pending.get("media_type") or ""
        self.series_title = pending.get("series_title") or ""
        self.skip = None          # skipper.Controller once playback starts
        self.url = pending.get("url")
        self.headers = pending.get("headers") or {}
        self.started = time.time()
        self.stall_since = None   # when Kodi started buffering mid-play
        self.stall_at = 0.0
        self.stalls = 0
        self.stall_secs = 0.0
        self.sequence = 0
        self.position = 0.0
        self.paused = False
        self.last_report = 0.0
        self.stopped = False
        # Silo ended the session while it was paused too long: pressing play
        # starts the same file again from here.
        self.paused_out = False
        # Silo no longer knows the session (it expired, e.g. after a long
        # network drop): keep following the film and send where it was left
        # through /sync/progress, as for a downloaded file.
        self.detached = False
        self.kodi_total = 0.0     # the length Kodi sees, in Silo's timeline
        self.trakt = pending.get("trakt")   # what to name to Trakt (scrobble.info_from_detail)
        self.about = pending.get("about")   # for the phone remote (remote.describe)
        self.kodi_tracks = None   # its subtitles, with Kodi's stream numbers
        self.track_tries = 0
        self.said = None          # "What did they say?" under way
        self.place = False        # where its subtitles sit; False until looked up (subtitleplace)

    def next_seq(self):
        self.sequence += 1
        return self.sequence


class GranaryPlayer(xbmc.Player):
    def __init__(self):
        super(GranaryPlayer, self).__init__()
        self.lock = threading.Lock()
        self.session = None
        self.client = None
        self.failed_stop = None
        self.recovery = None        # Recovery after a lost connection
        self.scrobbler = None       # scrobble.Scrobbler, made on first use
        self.pending_stops = []     # sessions whose stop is still to be sent

    # -------------------------------------------------------------- helpers
    def _client(self):
        if self.client is None:
            self.client = ku.client()
            # Short: with the network down, a progress report must not hold
            # up the watch on playback for the usual 30 seconds.
            self.client.timeout = CALL_TIMEOUT
        else:
            self.client.state.load()
        return self.client

    def _now(self):
        try:
            return self.getTime()
        except RuntimeError:
            return None

    def sample(self):
        s = self.session
        if not s:
            return
        t = self._now()
        if t is not None:
            s.position = t + s.offset
        try:
            total = float(self.getTotalTime() or 0)
            if total:
                s.kodi_total = total + s.offset
        except RuntimeError:
            pass
        if s.local and not s.duration:
            s.duration = s.kodi_total

    def watch_buffering(self):
        """Log each stall during playback (Kodi's Player.Caching), with a
        stream check on the 1st and 5th, so a report after a long film still
        shows when and where it buffered. Start-up buffering isn't counted."""
        s = self.session
        if not s or s.paused:
            return
        caching = xbmc.getCondVisibility("Player.Caching")
        if caching and s.stall_since is None:
            if time.time() - s.started > STARTUP_GRACE:
                s.stall_since, s.stall_at = time.time(), s.position
        elif not caching and s.stall_since is not None:
            secs = time.time() - s.stall_since
            s.stall_since = None
            if secs < 1:
                return
            s.stalls += 1
            s.stall_secs += secs
            ku.log("buffering at %s for %.0f s (stall %d this playback)" % (
                pb.fmt_duration(s.stall_at), secs, s.stalls))
            if s.stalls in (1, 5) and s.url and not s.local:
                threading.Thread(target=self._check_stream, args=(s.url, s.headers), daemon=True).start()

    def _check_stream(self, url, headers):
        try:
            from granary import cdn
            client = self._client()
            ku.log("after buffering, " + cdn.summary(cdn.probe(url, headers=headers, context=client._ctx),
                                                     client.server))
        except Exception as exc:  # noqa: BLE001
            ku.log("stream check after buffering failed: %s" % exc)

    def report(self, force=False):
        with self.lock:
            s = self.session
            if not s or s.stopped:
                return
            if not force and time.time() - s.last_report < REPORT_EVERY:
                return
            self.sample()
            s.last_report = time.time()
            if s.local or s.detached or s.paused_out:
                return
            seq, pos, paused = s.next_seq(), s.position, s.paused
        try:
            self._client().playback_progress(s.id, seq, pos, paused)
        except SiloError as exc:
            ku.debug("progress failed: %s" % exc)
            if exc.status == 410 and exc.code == "playback_session_paused_timeout":
                ku.log("session %s closed by Silo after a long pause at %s" % (s.id, pb.fmt_duration(pos)))
                s.paused_out = True
                if s.paused:
                    ku.notify("Paused too long: press play",
                              ms=10000)
                else:
                    self.carry_on(s)
            elif exc.status == 410:
                # Ended by an administrator: leave playback.
                ku.notify("Playback was ended by the server")
                self.session = None
                self.stop()
            elif exc.status == 404:
                ku.log("Silo no longer knows session %s; keeping track here" % s.id)
                s.detached = True

    def carry_on(self, s):
        """After Silo closed a paused session: the same file again, from
        where it was paused, in a new session."""
        with self.lock:
            if self.session is s:
                self.session = None
            s.stopped = True
        if s.skip:
            s.skip.close()
        from granary import items
        ku.log("carrying on from %s in a new session" % pb.fmt_duration(s.position))
        xbmc.executebuiltin("PlayMedia(%s)" % items.url(action="play", id=s.content_id,
                                                        start="%.0f" % max(s.position, 0.0),
                                                        auto="1", file=s.file_id))

    def play_next(self, url, ended=False):
        """Up Next: close this episode's session, then play the next one."""
        self.finish(ended=ended)
        xbmc.executebuiltin("PlayMedia(%s)" % url)

    def watch_skips(self):
        s = self.session
        if s and s.skip:
            s.skip.tick(self)

    def finish(self, ended=False, session=None):
        """Report the stop to Silo. `session`: one already taken off the
        player (after a lost connection); else the current one."""
        s0 = session or self.session
        if s0 is not None and s0.skip:
            s0.skip.close()
        with self.lock:
            if session is None:
                s = self.session
                self.session = None
            else:
                s = session
            if not s or s.stopped:
                return
            s.stopped = True
            if ended and s.duration:
                s.position = s.duration
            seq, pos = s.next_seq(), s.position
        self.scrobble("stop", s, 100.0 if ended else None)
        if s.stalls:
            ku.log("playback summary: %d stall(s), %.0f s buffering in total" % (s.stalls, s.stall_secs))
        if s.local or s.detached:
            duration = s.duration
            try:
                duration = duration or self.getTotalTime()
            except RuntimeError:
                pass
            from granary import downloads
            downloads.queue_progress(s.content_id, pos, duration, s.download_id, client=self._client())
            ku.debug("%s stopped at %.1f" % ("downloaded file" if s.local else "untracked session", pos))
            return
        stop_id = str(uuid.uuid4())
        try:
            self._client().playback_stop(s.id, stop_id, seq, pos, False)
            ku.debug("stopped session %s at %.1f" % (s.id, pos))
            self.failed_stop = None
        except SiloError as exc:
            ku.log("stop failed: %s" % exc)
            self.failed_stop = (s.id, stop_id, seq, pos)
        threading.Thread(target=self.refresh_list, name="granary-refresh", daemon=True).start()

    def refresh_list(self, first_wait=LIST_FIRST_WAIT, step=0.25, give_up=LIST_GIVE_UP):
        """Reload the Granary list on screen once the stop has reached Silo,
        so resume points and watched marks are current.

        Kodi reloads a plugin's list by itself when playback stops, often
        before Silo has the stop. A second reload sent while Kodi's own is
        still running (on the Shield, while the TV also switches display
        mode) can leave the list empty (#10), so wait until Kodi has
        finished and the screen has been quiet for a moment."""
        time.sleep(first_wait)
        end = time.time() + give_up
        quiet = 0
        while time.time() < end:
            if self.isPlaying():
                return                      # something else started (Up Next, or the viewer)
            if any(xbmc.getCondVisibility(c) for c in LIST_BUSY):
                quiet = 0
            else:
                quiet += 1
                if quiet >= 3:
                    break
            time.sleep(step)
        else:
            ku.debug("list refresh skipped: Kodi stayed busy")
            return
        if xbmc.getInfoLabel("Container.FolderPath").startswith("plugin://plugin.video.granary/"):
            xbmc.executebuiltin("Container.Refresh")

    def fix_start(self, s):
        """Make sure playback starts where Granary asked (the resume point).

        Kodi can override StartOffset with its own stored bookmark, and a
        seek issued while a large file is still opening can land on 0.
        """
        want = s.expected_start
        if want < 5:
            return
        now = self._now()
        if now is None:
            return
        if abs(now - want) > 10:
            ku.log("start position %.1f s, expected %.1f s: seeking" % (now, want))
            try:
                self.seekTime(want)
            except RuntimeError as exc:
                ku.log("seek failed: %s" % exc)

    def _kodi_subtitles(self):
        """Kodi's own subtitle list: [{index, language, name, ...}], or [] if unavailable."""
        players = ku.jsonrpc("Player.GetActivePlayers") or []
        pid = next((p.get("playerid") for p in players if p.get("type") == "video"), 1)
        props = ku.jsonrpc("Player.GetProperties", playerid=pid, properties=["subtitles"]) or {}
        return sorted(props.get("subtitles") or [], key=lambda t: t.get("index", 0))

    def pick_subtitle(self, sub, kodi_subs):
        """Find the Kodi subtitle stream for Granary's choice.

        Kodi's order mixes embedded and added files (it differs between
        versions), so match by name instead of position: Kodi names each
        file Granary added after it, e.g. "granary 3 (External)" for
        granary.3.eng.vtt; the file's own streams are everything else, in
        stream order.
        """
        def added_no(t):
            m = re.match(r"\s*granary\s+(\d+)\b", t.get("name") or "", re.I)
            return int(m.group(1)) if m else None

        if sub["mode"] == "added":
            for t in kodi_subs:
                if added_no(t) == int(sub["ord"]):
                    return t
        elif sub["mode"] == "embedded":
            own = [t for t in kodi_subs if added_no(t) is None and "(external)" not in (t.get("name") or "").lower()]
            if 0 <= int(sub["ord"]) < len(own):
                return own[int(sub["ord"])]
        return None

    def apply_tracks(self, s):
        """Apply the audio/subtitle choice (yours, or your Silo profile's)."""
        try:
            if s.audio_index is not None:
                if s.audio_index < len(self.getAvailableAudioStreams()):
                    self.setAudioStream(int(s.audio_index))
                    ku.log("audio: stream %d" % int(s.audio_index))
            sub = s.subtitle
            if not sub:
                return
            if sub["mode"] == "off":
                self.showSubtitles(False)
                ku.log("subtitles: off")
                return
            kodi_subs = self._kodi_subtitles()
            ku.log("subtitles in Kodi: %s" % ", ".join(
                "%s=%s/%s" % (t.get("index"), t.get("language") or "?", t.get("name") or "") for t in kodi_subs))
            match = self.pick_subtitle(sub, kodi_subs)
            if match is None:
                ku.log("subtitles: no match for %s, leaving Kodi's choice" % sub)
                return
            self.setSubtitleStream(int(match["index"]))
            self.showSubtitles(True)
            ku.log("subtitles: chose %s (%s, %s) for %s" % (match["index"], match.get("language"), match.get("name"), sub))
        except (RuntimeError, ValueError, KeyError, TypeError) as exc:
            ku.log("could not apply track choice: %s" % exc)

    # -------------------------------------------------------------- callbacks
    def onAVStarted(self):
        pending = ku.peek_pending()
        if not pending:
            return
        try:
            playing = self.getPlayingFile()
        except RuntimeError:
            return
        if _base(playing) != _base(pending.get("url")):
            return
        ku.take_pending()
        if self.session:
            self.finish()
        self.session = Session(pending)
        ku.log("tracking session %s" % self.session.id)
        if not self.session.local and self.session.media_type in ("movie", "episode"):
            from granary import skipper
            self.session.skip = skipper.Controller(self.session)
            self.session.skip.load(self._client())
        self.apply_tracks(self.session)
        self.report(force=True)
        self.sample()
        self.scrobble("start", self.session)

    def onPlayBackPaused(self):
        if self.session:
            self.session.paused = True
            self.report(force=True)
            self.scrobble("pause", self.session)

    def onPlayBackResumed(self):
        s = self.session
        if s and s.paused_out:
            return self.carry_on(s)
        if self.session:
            self.session.paused = False
            self.report(force=True)
            self.scrobble("start", self.session)

    def onPlayBackSeek(self, time_ms, offset_ms):
        if self.session:
            self.report(force=True)

    def onPlayBackStopped(self):
        s = self.session
        if s and s.paused_out:
            return self.drop_paused_out(s)
        if s and at_end(s) and ku.setting_bool("credits_watched", True):
            ku.log("stopped at %s, in the end credits (from %s): counted as watched" % (
                pb.fmt_duration(s.position), pb.fmt_duration(end_starts(s))))
            return self.finish(ended=True)
        self.finish()

    def onPlayBackEnded(self):
        s = self.session
        if s and s.paused_out:
            return self.drop_paused_out(s)
        nxt = s.skip if s and s.skip else None
        if nxt and nxt.ended(self):
            return   # the episode ended while Up Next was counting down: went straight on
        if s and cut_short(s):
            return self.lost_connection(s, "ended")
        self.finish(ended=True)

    def onPlayBackError(self):
        s = self.session
        if s and s.paused_out:
            return self.drop_paused_out(s)
        if s and cut_short(s) and s.position >= 30:
            return self.lost_connection(s, "failed")
        self.finish()

    def drop_paused_out(self, s):
        """Kodi gave up on a stream Silo closed during a long pause (or it was
        stopped): Silo already has the position, so just let go."""
        with self.lock:
            if self.session is s:
                self.session = None
            s.stopped = True
        if s.skip:
            s.skip.close()
        self.scrobble("stop", s)
        ku.log("paused session %s let go at %s" % (s.id, pb.fmt_duration(s.position)))

    # -------------------------------------------------------------- Trakt
    def scrobble(self, action, s, progress=None):
        """Tell Trakt (in the background): start, pause or stop."""
        if not s or not s.trakt:
            return
        try:
            from granary import scrobble
            if not scrobble.enabled():
                return
            if self.scrobbler is None:
                self.scrobbler = scrobble.Scrobbler()
                other = scrobble.other_scrobbler()
                ku.log("trakt scrobble on; script.trakt %s" % (
                    "not installed" if other is None else "installed: scrobbling films %s, episodes %s" % (
                        "on" if other["movies"] else "off", "on" if other["episodes"] else "off")))
                scrobble.warn_other_scrobbler(during_playback=True)
            total = s.kodi_total or s.duration
            if progress is None:
                progress = scrobble.progress_of(s.position, total)
            getattr(self.scrobbler, action)(s.trakt, progress)
        except Exception as exc:  # noqa: BLE001 - never disturb playback for Trakt
            ku.log("trakt scrobble %s not queued: %s" % (action, exc))

    # -------------------------------------------------------------- lost connection
    def lost_connection(self, s, how):
        """Kodi gives up on a stream whose connection drops (it reads it as
        the end of the file) instead of waiting. Report where it really
        stopped, not "finished", then wait for Silo and carry on from there.
        Only noted here (a Kodi callback): the service loop does the rest."""
        total = s.kodi_total or s.duration
        ku.log("playback %s at %s of %s, not at the end: connection lost?%s" % (
            how, pb.fmt_duration(s.position), pb.fmt_duration(total),
            " (%d stall(s) before)" % s.stalls if s.stalls else ""))
        with self.lock:
            self.session = None
        if self.recovery or not s.content_id:
            self.pending_stops.append(s)
            return
        self.recovery = Recovery(s)

    def recovery_tick(self):
        """Called by the service loop about once a second."""
        rec = self.recovery
        if rec is None:
            return
        try:
            if rec.tick(self):
                return
        except Exception as exc:  # noqa: BLE001 - never take the service down
            ku.log("reconnect failed: %s" % exc)
        rec.close()
        self.recovery = None

    def send_late_stops(self):
        while self.pending_stops:
            self.finish(ended=False, session=self.pending_stops.pop(0))
        if self.failed_stop:
            sid, stop_id, seq, spos = self.failed_stop
            try:
                self._client().playback_stop(sid, stop_id, seq, spos, False)
            except SiloError as exc:
                ku.debug("late stop failed: %s" % exc)
            self.failed_stop = None


class Recovery(object):
    """After a lost connection: a small progress bar (not a full-screen
    dialog), Silo checked every few seconds, and the same file played again
    from just before where it stopped once Silo has answered twice in a row
    and Kodi is idle. Starting anything else yourself cancels it."""

    def __init__(self, s):
        self.s = s
        self.content_id = s.content_id
        self.file_id = s.file_id
        self.position = s.position
        self.started = time.time()
        self.stop_sent = False
        self.bar = None
        self.good = 0
        self.next_check = 0.0

    def close(self):
        if self.bar is not None:
            try:
                self.bar.close()
            except Exception:  # noqa: BLE001
                pass
            self.bar = None

    def tick(self, player):
        """False when done (carried on, gave up or cancelled)."""
        where = pb.fmt_duration(self.position)
        if not self.stop_sent:
            self.stop_sent = True
            player.finish(ended=False, session=self.s)     # can take a few seconds with the network down
            return True
        if player.isPlaying():
            ku.log("reconnect cancelled: something else is playing")
            return False
        if self.bar is None:
            self.bar = xbmcgui.DialogProgressBG()
            self.bar.create("Connection to Silo lost", "Stopped at %s. Reconnecting..." % where)
        elapsed = time.time() - self.started
        if elapsed > RECOVER_FOR:
            ku.log("Silo still not reachable after %d s; gave up" % RECOVER_FOR)
            ku.notify("Silo is still not reachable. Stopped at %s: play it again to carry on." % where,
                      icon=xbmcgui.NOTIFICATION_WARNING, ms=8000)
            return False
        self.bar.update(int(100 * elapsed / RECOVER_FOR), "Connection to Silo lost",
                        "Stopped at %s. Reconnecting..." % where)
        if time.time() < self.next_check:
            return True
        if self.good < 2:
            ok = silo_reachable(player._client())
            self.good = self.good + 1 if ok else 0
            # A second answer soon after the first: a connection that's
            # really back, not one that's flapping.
            self.next_check = time.time() + (STEADY_CHECK if self.good == 1 else RECOVER_EVERY)
            if self.good < 2:
                return True
        if not kodi_idle() or time.time() - self.started < SETTLE:
            return True                                      # let Kodi finish closing the old player first
        player.send_late_stops()
        pos = max(0.0, float(self.position) - REWIND)
        ku.log("connection back after %.0f s: carrying on from %s" % (time.time() - self.started,
                                                                     pb.fmt_duration(pos)))
        self.close()
        from granary import items
        xbmc.executebuiltin("PlayMedia(%s)" % items.url(action="play", id=self.content_id, start="%.0f" % pos,
                                                        auto="1", file=self.file_id))
        return False


def kodi_idle():
    """No player, no dialog, no busy spinner: safe to start playback."""
    return not any(xbmc.getCondVisibility(c) for c in (
        "Player.HasMedia", "System.HasActiveModalDialog", "Window.IsActive(busydialog)",
        "Window.IsActive(busydialognocancel)", "Window.IsActive(fullscreenvideo)"))


def end_starts(s):
    """Where "the end" of a film or episode starts (timeline seconds): Silo's
    end-credits marker, else the last 5% of a film (3 to 10 minutes) or 3% of
    an episode (1 to 3 minutes), never more than the last 10%. None when the
    length isn't known."""
    total = s.kodi_total or s.duration
    if not total:
        return None
    credits = None
    if s.skip and s.skip.segments:
        from granary import skipper
        credits = skipper.end_credits(s.skip.segments)
    if credits and total * 0.5 < credits["start"] < total:
        return float(credits["start"])
    if s.media_type == "episode":
        margin = min(max(60.0, 0.03 * total), 180.0)
    else:
        margin = min(max(180.0, 0.05 * total), 600.0)
    return total - min(margin, 0.1 * total)     # a short film: no more than its last 10%


def at_end(s):
    start = end_starts(s)
    return start is not None and s.position >= start


def cut_short(s):
    """True when Kodi ended a Silo stream before its end (credits)."""
    if s.local:
        return False
    return end_starts(s) is not None and not at_end(s)


def silo_reachable(client):
    try:
        client._raw("GET", "/system/identity")
        return True
    except Exception:  # noqa: BLE001 - any failure means not yet
        return False


def library_upkeep(player, monitor):
    """Keep the Silo library index Trakt lists are matched against: built
    here, not while a list waits, and paused while something plays."""
    try:
        from granary import library, trakt, traktui
        if not traktui.in_use() or not traktui.tokens().signed_in:
            return
        client = ku.client()
        if not client.state.signed_in or not client.state.has_profile:
            return
        started = time.time()
        what = library.refresh(client, ku.profile_dir(), ku.log,
                               stop=lambda: player.isPlaying() or monitor.abortRequested())
        if what != "up to date":
            ku.log("library index upkeep: %s (%.0f s)" % (what, time.time() - started))
    except Exception as exc:  # noqa: BLE001 - never take the service down
        ku.log("library index upkeep failed: %s" % exc)


def check_sqlite():
    """One line in the log on whether this Kodi's Python can keep an SQLite
    database in Granary's folder: a report from each kind of device settles
    whether the library index can move to one."""
    import os
    path = os.path.join(ku.profile_dir(), "sqlite_check.db")
    try:
        import sqlite3
        for step in ("CREATE TABLE t (a)", "INSERT INTO t VALUES (1)", "SELECT a FROM t"):
            db = sqlite3.connect(path, timeout=2)
            try:
                with db:
                    got = db.execute(step).fetchall()
            finally:
                db.close()
        ku.log("sqlite check: %s, version %s" % ("ok" if got == [(1,)] else "wrong answer", sqlite3.sqlite_version))
    except Exception as exc:  # noqa: BLE001 - only a check
        ku.log("sqlite check: failed: %s: %s" % (type(exc).__name__, exc))
    finally:
        for name in (path, path + "-journal"):
            try:
                os.remove(name)
            except OSError:
                pass


def run():
    ku.log("service started (v%s)" % ku.version())
    try:
        from granary import parental
        parental.apply_home()
    except Exception as exc:  # noqa: BLE001 - never let this stop the service
        ku.log("parental start-up profile failed: %s" % exc)
    player = GranaryPlayer()
    announcer = remote.Announcer()
    monitor = remote.Listener(player, announcer)
    from granary import downloads
    downloads.Worker(monitor, player).start()
    debug_check_at = time.time() + 15  # let Kodi finish starting up
    library_at = time.time() + 60
    scrobble_at = time.time() + 30
    upkeep = None
    while not monitor.abortRequested():
        if time.time() >= library_at and not player.isPlaying() and not player.recovery \
                and not (upkeep and upkeep.is_alive()):
            library_at = time.time() + LIBRARY_EVERY
            upkeep = threading.Thread(target=library_upkeep, args=(player, monitor), daemon=True)
            upkeep.start()
        if debug_check_at and time.time() >= debug_check_at:
            debug_check_at = None
            check_sqlite()
            try:
                from granary import report
                report.enforce_debug_off()
            except Exception as exc:  # noqa: BLE001 - never let this stop the service
                ku.log("debug check failed: %s" % exc)
        s = player.session
        if s and s.check_start_at and time.time() >= s.check_start_at:
            s.check_start_at = None
            player.fix_start(s)
        if player.recovery:
            player.recovery_tick()
        if not player.isPlaying() and time.time() >= scrobble_at:
            scrobble_at = time.time() + 60
            try:
                from granary import scrobble
                if player.scrobbler is None and scrobble.has_saved() and scrobble.enabled():
                    player.scrobbler = scrobble.Scrobbler()     # saved stops from before a restart
                if player.scrobbler:
                    player.scrobbler.retry_saved()
            except Exception as exc:  # noqa: BLE001
                ku.log("trakt retry: %s" % exc)
        if player.session:
            if player.isPlaying():
                with player.lock:
                    player.sample()
                    player.watch_buffering()
                try:
                    player.watch_skips()
                except Exception as exc:  # noqa: BLE001 - never stop the service
                    ku.log("skip/up next: %s" % exc)
                player.report()
        try:
            remote.said_tick(player)
            monitor.place.tick(player.session)
            announcer.now(player)
            announcer.info()
        except Exception as exc:  # noqa: BLE001 - never stop the service
            ku.log("phone remote: %s" % exc)
        if monitor.waitForAbort(1):
            break
    if player.recovery:
        player.recovery.close()
    player.finish()
    monitor.place.tick(None)
    ku.log("service stopped")
