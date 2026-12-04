"""Background service: reports playback progress and stop to Silo so resume
points, watched status and Continue Watching stay in sync."""

import re
import threading
import time
import uuid

import xbmc

from granary import kodiutils as ku
from granary import playback as pb
from granary.api import SiloError

REPORT_EVERY = 10.0  # seconds
START_CHECK_DELAY = 4.0  # seconds after playback starts
STARTUP_GRACE = 15.0     # buffering this soon after start is start-up, not a stall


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

    def next_seq(self):
        self.sequence += 1
        return self.sequence


class GranaryPlayer(xbmc.Player):
    def __init__(self):
        super(GranaryPlayer, self).__init__()
        self.lock = threading.Lock()
        self.session = None
        self.client = None

    # -------------------------------------------------------------- helpers
    def _client(self):
        if self.client is None:
            self.client = ku.client()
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
        if s.local and not s.duration:
            try:
                s.duration = float(self.getTotalTime() or 0)
            except RuntimeError:
                pass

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
            if s.local:
                return
            seq, pos, paused = s.next_seq(), s.position, s.paused
        try:
            self._client().playback_progress(s.id, seq, pos, paused)
        except SiloError as exc:
            ku.debug("progress failed: %s" % exc)
            if exc.status == 410:
                # Ended by an administrator or paused too long: leave playback.
                ku.notify("Playback was ended by the server")
                self.session = None
                self.stop()
            elif exc.status == 404:
                self.session = None

    def play_next(self, url, ended=False):
        """Up Next: close this episode's session, then play the next one."""
        self.finish(ended=ended)
        xbmc.executebuiltin("PlayMedia(%s)" % url)

    def watch_skips(self):
        s = self.session
        if s and s.skip:
            s.skip.tick(self)

    def finish(self, ended=False):
        s0 = self.session
        if s0 is not None and s0.skip:
            s0.skip.close()
        with self.lock:
            s = self.session
            self.session = None
            if not s or s.stopped:
                return
            s.stopped = True
            if ended and s.duration:
                s.position = s.duration
            seq, pos = s.next_seq(), s.position
        if s.stalls:
            ku.log("playback summary: %d stall(s), %.0f s buffering in total" % (s.stalls, s.stall_secs))
        if s.local:
            duration = s.duration
            try:
                duration = duration or self.getTotalTime()
            except RuntimeError:
                pass
            from granary import downloads
            downloads.queue_progress(s.content_id, pos, duration, s.download_id)
            ku.debug("downloaded file stopped at %.1f" % pos)
            return
        try:
            self._client().playback_stop(s.id, str(uuid.uuid4()), seq, pos, False)
            ku.debug("stopped session %s at %.1f" % (s.id, pos))
        except SiloError as exc:
            ku.log("stop failed: %s" % exc)
        # Let the server settle, then refresh our list so ticks/resume update.
        xbmc.sleep(500)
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

    def onPlayBackPaused(self):
        if self.session:
            self.session.paused = True
            self.report(force=True)

    def onPlayBackResumed(self):
        if self.session:
            self.session.paused = False
            self.report(force=True)

    def onPlayBackSeek(self, time_ms, offset_ms):
        if self.session:
            self.report(force=True)

    def onPlayBackStopped(self):
        self.finish()

    def onPlayBackEnded(self):
        s = self.session
        nxt = s.skip if s and s.skip else None
        if nxt and nxt.ended(self):
            return   # the episode ended while Up Next was counting down: went straight on
        self.finish(ended=True)

    def onPlayBackError(self):
        self.finish()


def run():
    ku.log("service started (v%s)" % ku.version())
    monitor = xbmc.Monitor()
    player = GranaryPlayer()
    from granary import downloads
    downloads.Worker(monitor, player).start()
    debug_check_at = time.time() + 15  # let Kodi finish starting up
    while not monitor.abortRequested():
        if debug_check_at and time.time() >= debug_check_at:
            debug_check_at = None
            try:
                from granary import report
                report.enforce_debug_off()
            except Exception as exc:  # noqa: BLE001 - never let this stop the service
                ku.log("debug check failed: %s" % exc)
        s = player.session
        if s and s.check_start_at and time.time() >= s.check_start_at:
            s.check_start_at = None
            player.fix_start(s)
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
        if monitor.waitForAbort(1):
            break
    player.finish()
    ku.log("service stopped")
