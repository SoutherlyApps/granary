"""Minimal stand-in for Kodi's xbmc module (tests only)."""
import time as _time

LOGDEBUG, LOGINFO, LOGWARNING, LOGERROR = 0, 1, 2, 3
LOGS = []
BUILTINS = []
JSONRPC_SETTINGS = {"debug.showloginfo": False}
JSONRPC_CALLS = []
KODI_SUBTITLES = []   # what Player.GetProperties(subtitles) returns
PLAYER_PROPS = {}     # anything else it returns
INFOLABELS = {"System.FriendlyName": "Kodi", "System.BuildVersionShort": "22.0",
              "System.BuildVersion": "22.0 (22.0.0) Git:test", "System.OSVersionInfo": "Android 11",
              "Container.FolderPath": "plugin://plugin.video.granary/"}
CONDITIONS = {}


def log(msg, level=LOGDEBUG):
    LOGS.append((level, msg))


def executebuiltin(cmd, wait=False):
    BUILTINS.append(cmd)


def getInfoLabel(label):
    return INFOLABELS.get(label, "")


def executeJSONRPC(raw):
    import json
    req = json.loads(raw)
    JSONRPC_CALLS.append(req)
    p = req.get("params") or {}
    if req["method"] == "Settings.GetSettingValue":
        return json.dumps({"id": 1, "jsonrpc": "2.0", "result": {"value": JSONRPC_SETTINGS.get(p["setting"])}})
    if req["method"] == "Settings.SetSettingValue":
        JSONRPC_SETTINGS[p["setting"]] = p["value"]
        return json.dumps({"id": 1, "jsonrpc": "2.0", "result": True})
    if req["method"] == "Player.GetActivePlayers":
        return json.dumps({"id": 1, "jsonrpc": "2.0", "result": [{"playerid": 1, "type": "video"}]})
    if req["method"] == "Player.GetProperties":
        return json.dumps({"id": 1, "jsonrpc": "2.0", "result": dict({"subtitles": KODI_SUBTITLES}, **PLAYER_PROPS)})
    return json.dumps({"id": 1, "jsonrpc": "2.0", "error": {"message": "unsupported"}})


def getCondVisibility(cond):
    return CONDITIONS.get(cond, False)


def getIPAddress():
    return "192.168.1.20"


def sleep(ms):
    pass


def getLocalizedString(i):
    return str(i)


class Monitor(object):
    def abortRequested(self):
        return False

    def waitForAbort(self, t=0):
        _time.sleep(t)
        return False


class Actor(object):
    def __init__(self, name="", role="", order=-1, thumbnail=""):
        self.name = name


class VideoStreamDetail(object):
    # Kodi 20's signature (no hdrType); Kodi 21 adds it and setHDRType.
    def __init__(self, width=0, height=0, aspect=0.0, duration=0, codec="", stereoMode="", language=""):
        self.width, self.height, self.aspect, self.duration = width, height, aspect, duration
        self.codec, self.hdrType = codec, ""

    def setHDRType(self, t):
        self.hdrType = t


class AudioStreamDetail(object):
    def __init__(self, channels=-1, codec="", language=""):
        self.channels, self.codec, self.language = channels, codec, language


class InfoTagVideo(object):
    def __init__(self):
        self.data = {}
        self.streams = {"video": [], "audio": []}

    def addVideoStream(self, s):
        self.streams["video"].append(s)

    def addAudioStream(self, s):
        self.streams["audio"].append(s)

    def setRating(self, *a):
        self.data["rating"] = a
        self.data.setdefault("ratings", []).append(a)

    def __getattr__(self, name):
        if name.startswith("set"):
            def setter(*a, **k):
                self.data[name[3:].lower()] = a[0] if len(a) == 1 else a
            return setter
        raise AttributeError(name)


class Player(object):
    """Scriptable player: tests set `position`, `file`, `playing`."""
    position = 0.0
    file = ""
    playing = False
    PLAYED = []

    def __init__(self):
        pass

    def play(self, item="", listitem=None, windowed=False, startpos=-1):
        Player.PLAYED.append(item)

    def getTime(self):
        if not Player.playing:
            raise RuntimeError("not playing")
        return Player.position

    def getPlayingFile(self):
        if not Player.playing:
            raise RuntimeError("not playing")
        return Player.file

    def isPlaying(self):
        return Player.playing

    def isPlayingVideo(self):
        return Player.playing

    TOTAL = 0.0

    def getTotalTime(self):
        if not Player.playing:
            raise RuntimeError("not playing")
        return Player.TOTAL

    def stop(self):
        Player.playing = False

    def pause(self):
        Player.CALLS.append(("pause",))

    AUDIO = []
    SUBS = []
    CALLS = []

    def showSubtitles(self, on):
        Player.CALLS.append(("showSubtitles", on))

    def getAvailableAudioStreams(self):
        return list(Player.AUDIO)

    def getAvailableSubtitleStreams(self):
        return list(Player.SUBS)

    def seekTime(self, t):
        Player.CALLS.append(("seekTime", t))
        Player.position = t

    def setAudioStream(self, i):
        Player.CALLS.append(("setAudioStream", i))

    def setSubtitleStream(self, i):
        Player.CALLS.append(("setSubtitleStream", i))
