"""Skip intro / recap / credits buttons and Up Next for series.

Silo stores markers per file: `marker_segments` on each version in watch
detail, as {kind, start_seconds, end_seconds} with kind intro, recap,
credits or preview, in source-file seconds. A kind can occur more than once;
each range is skipped on its own.

The service calls Controller.tick() about once a second while a video
plays. Markers and the next episode are looked up in the background when
playback starts, so they never delay it.
"""

import threading
import time
from urllib.parse import quote

import xbmc
import xbmcgui

from granary import kodiutils as ku

ASK, AUTO, OFF = 0, 1, 2
START_KINDS = ("intro", "recap")
END_KINDS = ("credits", "preview")
LABELS = {"intro": "Skip intro", "recap": "Skip recap", "credits": "Skip credits", "preview": "Skip preview"}
MIN_SEGMENT = 3.0        # ignore ranges too short to be worth a button
SKIP_MARGIN = 1.0        # don't offer a skip in its last second
END_GAP = 2.0            # a skip this close to the end of the file just ends it


# ------------------------------------------------------------------ pure logic
def segments_of(watch, file_id):
    """The marker ranges of one file version from watch detail."""
    versions = (watch or {}).get("versions") or []
    chosen = None
    for v in versions:
        if str(v.get("file_id")) == str(file_id):
            chosen = v
            break
    if chosen is None and len(versions) == 1:
        chosen = versions[0]
    out = []
    for m in (chosen or {}).get("marker_segments") or []:
        try:
            start, end = float(m.get("start_seconds") or 0), float(m["end_seconds"])
        except (KeyError, TypeError, ValueError):
            continue
        if m.get("kind") in LABELS and end - start >= MIN_SEGMENT:
            out.append({"kind": m["kind"], "start": start, "end": end})
    return sorted(out, key=lambda m: m["start"])


def active(segments, pos, kinds):
    """The range of one of `kinds` that `pos` is inside, or None."""
    for m in segments:
        if m["kind"] in kinds and m["start"] <= pos < m["end"] - SKIP_MARGIN:
            return m
    return None


def end_credits(segments):
    """The credits range that starts last (the end credits), or None."""
    credits = [m for m in segments if m["kind"] == "credits"]
    return credits[-1] if credits else None


def next_episode(client, detail):
    """The episode after `detail` (an episode): the next in its season, else
    the first of the next regular season. None for a finale or a movie."""
    series = detail.get("series_id")
    season = detail.get("season_number")
    if not series or season is None:
        return None
    eps = client.episodes(series, int(season))
    ids = [e.get("content_id") for e in eps]
    cid = detail.get("content_id")
    if cid in ids and ids.index(cid) + 1 < len(eps):
        return eps[ids.index(cid) + 1]
    if cid not in ids:
        num = detail.get("episode_number")
        later = [e for e in eps if num is not None and (e.get("episode_number") or 0) > num]
        if later:
            return later[0]
    seasons = sorted((s for s in client.seasons(series)
                      if (s.get("season_number") or 0) > int(season)),
                     key=lambda s: s.get("season_number") or 0)
    for s in seasons:
        nxt = client.episodes(series, int(s["season_number"]))
        if nxt:
            return nxt[0]
    return None


def episode_code(ep):
    s, e = ep.get("season_number"), ep.get("episode_number")
    return "S%02dE%02d" % (int(s), int(e)) if s is not None and e is not None else ""


def play_url(content_id):
    return "plugin://plugin.video.granary/?action=play&auto=1&id=" + quote(str(content_id), safe="")


# ------------------------------------------------------------------ dialogs
class SkipDialog(xbmcgui.WindowXMLDialog):
    BUTTON = 3001

    def __init__(self, *args, **kwargs):
        self.label = kwargs.pop("label", "Skip")
        self.clicked = False
        self.closed = False
        super(SkipDialog, self).__init__(*args)

    def onInit(self):
        try:
            self.getControl(self.BUTTON).setLabel(self.label)
            self.setFocusId(self.BUTTON)
        except RuntimeError:
            pass

    def onClick(self, control_id):
        if control_id == self.BUTTON:
            self.clicked = True
            self.dismiss()

    def onAction(self, action):
        if action.getId() in (9, 10, 13, 92, 216, 247, 257, 275, 61467, 61448):   # back / close
            self.dismiss()

    def dismiss(self):
        self.closed = True
        self.close()


class UpNextDialog(xbmcgui.WindowXMLDialog):
    TITLE, THUMB, PROGRESS, PLAY, CANCEL, HEAD, SUB, COUNT = 3010, 3011, 3012, 3013, 3014, 3015, 3016, 3017

    def __init__(self, *args, **kwargs):
        self.episode = kwargs.pop("episode", {})
        self.thumb = kwargs.pop("thumb", "")
        self.total = float(kwargs.pop("seconds", 15))
        self.play_now = False
        self.cancelled = False
        self.closed = False
        super(UpNextDialog, self).__init__(*args)

    def onInit(self):
        ep = self.episode
        try:
            self.getControl(self.TITLE).setLabel(ep.get("series_title") or ep.get("title") or "")
            self.getControl(self.SUB).setLabel(" · ".join(
                x for x in (episode_code(ep), ep.get("title") or "") if x))
            if self.thumb:
                self.getControl(self.THUMB).setImage(self.thumb, False)
            self.setFocusId(self.PLAY)
        except RuntimeError:
            pass
        self.update(self.total)

    def update(self, remaining):
        try:
            self.getControl(self.COUNT).setLabel("Starts in %d s" % max(0, int(round(remaining))))
            self.getControl(self.PROGRESS).setPercent(100.0 * max(0.0, remaining) / (self.total or 1))
        except RuntimeError:
            pass

    def onClick(self, control_id):
        if control_id == self.PLAY:
            self.play_now = True
            self.dismiss()
        elif control_id == self.CANCEL:
            self.cancelled = True
            self.dismiss()

    def onAction(self, action):
        if action.getId() in (9, 10, 13, 92, 216, 247, 257, 275, 61467, 61448):
            self.cancelled = True
            self.dismiss()

    def dismiss(self):
        self.closed = True
        self.close()


def _open(cls, **kwargs):
    xml = "granary-skip.xml" if cls is SkipDialog else "granary-upnext.xml"
    dlg = cls(xml, ku.ADDON_PATH, "default", "1080i", **kwargs)
    dlg.show()
    return dlg


# ------------------------------------------------------------------ per playback
class Controller(object):
    """Skip and Up Next for one playback session."""

    def __init__(self, session):
        self.s = session
        self.segments = []
        self.next_ep = None
        self.is_episode = session.media_type == "episode"
        self.handled = set()        # (kind, start) ranges already skipped or dismissed
        self.button = None          # (SkipDialog, range)
        self.upnext = None          # UpNextDialog
        self.upnext_elapsed = 0.0   # seconds of playback since the card opened
        self.upnext_last = 0.0
        self.upnext_seconds = 0.0
        self.upnext_done = False    # shown (or cancelled) for this playback
        self.loaded = False

    # background lookup
    def load(self, client):
        threading.Thread(target=self._load, args=(client,), daemon=True).start()

    def _load(self, client):
        s = self.s
        try:
            if (ku.setting_int("skip_intro", ASK) != OFF or ku.setting_int("skip_credits", ASK) != OFF
                    or ku.setting_bool("up_next")):
                watch = client.watch(s.content_id, s.file_id)
                self.segments = segments_of(watch, s.file_id)
                if self.is_episode and ku.setting_bool("up_next"):
                    self.next_ep = next_episode(client, watch)
            if self.segments:
                ku.log("markers: %s" % ", ".join("%s %s-%s" % (m["kind"], _t(m["start"]), _t(m["end"]))
                                                 for m in self.segments))
            if self.next_ep:
                ku.log("up next: %s %s" % (self.next_ep.get("content_id"), episode_code(self.next_ep)))
        except Exception as exc:  # noqa: BLE001 - never disturb playback
            ku.log("skip/up next lookup failed: %s" % exc)
        self.loaded = True

    # called every second or so while playing
    def tick(self, player):
        if self.s.paused:
            self.upnext_last = time.time()   # a paused countdown stays where it was
            return
        if not self.loaded:
            return
        pos = self.s.position
        duration = self._duration(player)
        self._skip_buttons(player, pos, duration)
        self._up_next(player, pos, duration)

    def _duration(self, player):
        try:
            total = float(player.getTotalTime() or 0)
        except RuntimeError:
            total = 0.0
        return (total + self.s.offset) if total else float(self.s.duration or 0)

    def _skip_buttons(self, player, pos, duration):
        start_mode = ku.setting_int("skip_intro", ASK)
        end_mode = ku.setting_int("skip_credits", ASK)
        kinds = (START_KINDS if start_mode != OFF else ()) + (END_KINDS if end_mode != OFF else ())
        seg = active(self.segments, pos, kinds)
        if seg and seg["kind"] in END_KINDS and self._up_next_owns(seg):
            seg = None
        # Close a button whose range is over, or that the viewer dismissed.
        if self.button:
            dlg, shown = self.button
            if dlg.clicked:
                self.handled.add((shown["kind"], shown["start"]))
                self.button = None
                self._seek_past(player, shown, duration)
                return
            if dlg.closed or seg is not shown:
                if dlg.closed:
                    self.handled.add((shown["kind"], shown["start"]))
                if not dlg.closed:
                    dlg.dismiss()
                self.button = None
        if not seg or (seg["kind"], seg["start"]) in self.handled or self.button:
            return
        mode = start_mode if seg["kind"] in START_KINDS else end_mode
        if mode == AUTO:
            self.handled.add((seg["kind"], seg["start"]))
            self._seek_past(player, seg, duration)
            ku.notify("Skipped %s" % seg["kind"], ms=2500)
        elif mode == ASK:
            self.button = (_open(SkipDialog, label=LABELS[seg["kind"]]), seg)

    def _seek_past(self, player, seg, duration):
        target = seg["end"]
        if duration and target >= duration - END_GAP:
            # Skipping to the very end: let Up Next or the end of playback take over.
            if self._can_up_next():
                self._start_up_next(player, duration, pos=seg["start"], now=True)
                return
            target = max(0.0, duration - END_GAP)
        ku.log("skipping %s to %s" % (seg["kind"], _t(target)))
        try:
            player.seekTime(max(0.0, target - self.s.offset))
        except RuntimeError:
            pass

    def _can_up_next(self):
        return self.is_episode and self.next_ep is not None and ku.setting_bool("up_next") and not self.upnext_done

    def _up_next_owns(self, seg):
        """On an episode with a next one, Up Next takes the place of the
        Skip credits button at the end credits."""
        return (seg["kind"] == "credits" and seg is end_credits(self.segments) and self.is_episode
                and self.next_ep is not None and ku.setting_bool("up_next"))

    def _up_next(self, player, pos, duration):
        if self.upnext:
            self._run_up_next(player, duration)
            return
        if not self._can_up_next() or not duration:
            return
        seconds = float(ku.setting_int("up_next_seconds", 15) or 15)
        credits = end_credits(self.segments)
        at_credits = credits and credits["start"] <= pos < duration - 1
        near_end = duration - pos <= seconds
        if at_credits or near_end:
            self._start_up_next(player, duration, pos=pos)

    def _start_up_next(self, player, duration, pos, now=False):
        seconds = float(ku.setting_int("up_next_seconds", 15) or 15)
        if not now and duration:
            seconds = min(seconds, max(1.0, duration - pos))
        ep = self.next_ep
        thumb = ku.client().absolute(ep.get("thumbnail_url") or ep.get("still_url") or ep.get("backdrop_url")
                                     or ep.get("poster_url") or "")
        self.upnext_done = True
        self.upnext_seconds = 0.0 if now else seconds
        self.upnext_elapsed = 0.0
        self.upnext_last = time.time()
        ku.log("up next shown: %s, %d s" % (ep.get("content_id"), self.upnext_seconds))
        if now:
            self._play_next(player)
            return
        self.upnext = _open(UpNextDialog, episode=dict(ep, series_title=self.s.series_title or ep.get("series_title")),
                            thumb=thumb, seconds=seconds)

    def _run_up_next(self, player, duration):
        dlg = self.upnext
        # Count only while the video is really playing (not paused or
        # buffering), so the next episode never starts ahead of this one.
        now = time.time()
        if not xbmc.getCondVisibility("Player.Caching"):
            self.upnext_elapsed += min(now - self.upnext_last, 2.0)
        self.upnext_last = now
        remaining = self.upnext_seconds - self.upnext_elapsed
        if dlg.play_now or (remaining <= 0 and not dlg.cancelled):
            self.upnext = None
            if not dlg.closed:
                dlg.dismiss()
            self._play_next(player)
        elif dlg.cancelled or dlg.closed:
            self.upnext = None
            ku.log("up next cancelled")
        else:
            dlg.update(remaining)

    def ended(self, player):
        """Playback reached the end while the Up Next card was counting down."""
        if self.upnext and not self.upnext.cancelled:
            self.upnext.dismiss()
            self.upnext = None
            self._play_next(player, ended=True)
            return True
        return False

    def _play_next(self, player, ended=True):
        """Moving on to the next episode counts this one as watched."""
        ep = self.next_ep
        ku.log("up next: playing %s" % ep.get("content_id"))
        self.next_ep = None
        player.play_next(play_url(ep.get("content_id")), ended=ended)

    def close(self):
        for dlg in ((self.button or (None,))[0], self.upnext):
            if dlg is not None and not dlg.closed:
                try:
                    dlg.dismiss()
                except RuntimeError:
                    pass
        self.button = self.upnext = None


def _t(sec):
    sec = int(sec)
    return "%d:%02d:%02d" % (sec // 3600, sec % 3600 // 60, sec % 60) if sec >= 3600 else "%d:%02d" % (sec // 60, sec % 60)
