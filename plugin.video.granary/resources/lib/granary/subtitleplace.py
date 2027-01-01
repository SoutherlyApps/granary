"""Where the subtitles sit on the screen, chosen on the phone (Granary Remote).

Films often have black bars inside the picture, which Kodi can't know about,
so its subtitles land on the bar. The phone sends "Other.place":

    {"edge": "bottom" | "top", "at": 14.1, "bars": 12.8, "done": true}

`at` is how far the words are from that edge, in percent of the screen's
height; `bars` is only kept for the phone. A sample line shows on the TV where
the words go: Kodi itself only moves the next line spoken, not the one on
screen. The setting changes once the place is `done`.

The place is kept for the film, or the whole series. Kodi's own settings are
put back when playback ends, or at the next start if Kodi closed mid-film.
"""

import json
import os
import time

import xbmcgui

from granary import kodiutils as ku

ALIGN, MARGIN = "subtitles.align", "subtitles.marginvertical"
EDGES = {"bottom": 2, "top": 4}        # Kodi's "bottom/top of screen"
# Measured in Kodi 20: margin m puts the words 1.2 + 1.5 m percent from the edge.
SCALE, EXTRA, MARGIN_MAX = 1.5, 1.2, 50.0
SAMPLE_FOR = 4.0                       # seconds the sample line stays if the phone goes quiet
SAMPLE_LAST = 1.5                      # and once the place is chosen
KEEP = 500                             # films and series remembered
VIDEO_WINDOW = 12005
# Stored as pictures (Blu-ray, DVD), or with a layout of their own (ASS).
FIXED = ("pgs", "dvd_sub", "dvb_sub", "vobsub", "xsub", "ass", "ssa")


def is_fixed(track):
    """Subtitles that stay where their maker put them: Kodi can't move them."""
    codec = (track.get("codec") or "").lower()
    return any(c in codec for c in FIXED)


def margin(at):
    """Kodi's setting for words `at` percent from the edge."""
    return round(min(max((at - EXTRA) / SCALE, 0.0), MARGIN_MAX) / 0.05) * 0.05


# ------------------------------------------------------------------ what is remembered
def _path():
    return os.path.join(ku.profile_dir(), "subtitleplace.json")


def _load():
    try:
        with open(_path()) as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {}
    except (IOError, OSError, ValueError):
        return {}


def _save(data):
    tmp = _path() + ".tmp"
    with open(tmp, "w") as fh:
        json.dump(data, fh)
    os.replace(tmp, _path())


def _key(s):
    return str((s.about or {}).get("series_id") or s.content_id or "")


def saved(s):
    """The place remembered for what is playing, or None."""
    if s.place is False:                # not looked up yet
        s.place = (_load().get("places") or {}).get(_key(s))
    return s.place


def read(data):
    """The phone's message as a place, or None when it isn't one."""
    try:
        edge, at, bars = data["edge"], float(data["at"]), float(data.get("bars") or 0)
    except (KeyError, TypeError, ValueError, AttributeError):
        return None
    if edge not in EDGES or not 0 <= at <= 100 or not 0 <= bars <= 50:
        return None
    return {"edge": edge, "at": round(at, 1), "bars": round(bars, 1)}


# ------------------------------------------------------------------ on the TV
class Place(object):
    def __init__(self):
        self.applied = None
        self.restore = True             # Kodi may have closed mid-film last time
        self.sample = Sample()

    def asked(self, s, data):
        """A message from the phone."""
        place = read(data)
        if not s or not s.about or not place:
            return
        if not data.get("done"):
            return self.sample.show(place, SAMPLE_FOR)
        self.sample.show(place, SAMPLE_LAST)
        s.place = place
        stored = _load()
        places = stored.setdefault("places", {})
        places.pop(_key(s), None)
        places[_key(s)] = place         # the newest last
        for old in list(places)[:-KEEP]:
            del places[old]
        _save(stored)
        self.tick(s)

    def tick(self, s):
        """Make Kodi's settings fit what is playing, and the sample line go in time."""
        if not s or time.time() > self.sample.until:
            self.sample.hide()
        want = saved(s) if s and s.about else None
        if want and want != self.applied:
            self._apply(want)
        elif not want and (self.applied or self.restore):
            self._put_back()

    def _apply(self, place):
        stored = _load()
        if not stored.get("kodi"):
            stored["kodi"] = dict((k, (ku.jsonrpc("Settings.GetSettingValue", setting=k) or {}).get("value"))
                                  for k in (ALIGN, MARGIN))
            _save(stored)
        self._set(ALIGN, EDGES[place["edge"]])
        self._set(MARGIN, margin(place["at"]))
        self.applied, self.restore = place, True
        ku.log("subtitles: %s%% from the %s" % (place["at"], place["edge"]))

    def _put_back(self):
        stored = _load()
        kodi = stored.pop("kodi", None)
        if kodi:
            for key in (ALIGN, MARGIN):
                if kodi.get(key) is not None:
                    self._set(key, kodi[key])
            _save(stored)
        self.applied, self.restore = None, False

    @staticmethod
    def _set(key, value):
        # Kodi refuses a whole number for the margin.
        ku.jsonrpc("Settings.SetSettingValue", setting=key,
                   value=value if key == ALIGN else float(value) + (0.05 if float(value).is_integer() else 0))


class Sample(object):
    """A line over the film where the words would go."""

    def __init__(self):
        self.window = None              # kept: only the object that added a control can remove it
        self.controls = []
        self.until = 0.0

    def show(self, place, seconds):
        self.until = time.time() + seconds
        window = self.window = self.window or xbmcgui.Window(VIDEO_WINDOW)
        wide, tall = window.getWidth(), window.getHeight()
        w, h = int(wide * 0.34), int(tall * 0.06)
        gap = int(tall * place["at"] / 100.0)
        y = tall - gap - h if place["edge"] == "bottom" else gap
        x, y = (wide - w) // 2, min(max(y, 0), tall - h)
        if not self.controls:
            self.controls = [
                xbmcgui.ControlImage(x, y, w, h, ku.media_path("white.png"), colorDiffuse="FFE0B060"),
                xbmcgui.ControlLabel(x, y, w, h, "Subtitles go here", font="font13", textColor="FF1A1410",
                                     alignment=6)]        # centred both ways
            window.addControls(self.controls)
        for control in self.controls:
            control.setPosition(x, y)

    def hide(self):
        if self.controls:
            controls, self.controls = self.controls, []
            window, self.window = self.window, None
            try:
                window.removeControls(controls)
            except RuntimeError:
                pass                    # Kodi has already taken them away
