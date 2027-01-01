"""Minimal stand-in for xbmcgui. Dialog answers come from RESPONSES (FIFO)."""
import xbmc

NOTIFICATION_INFO, NOTIFICATION_WARNING, NOTIFICATION_ERROR = "info", "warning", "error"
INPUT_ALPHANUM, INPUT_NUMERIC = 0, 1
ALPHANUM_HIDE_INPUT = 2
RESPONSES = []
SHOWN = []
NOTIFICATIONS = []


def _answer(kind, payload, default):
    SHOWN.append((kind, payload))
    if RESPONSES:
        return RESPONSES.pop(0)
    return default


class ListItem(object):
    def __init__(self, label="", label2="", path="", offscreen=False):
        self.label, self.label2, self.path = label, label2, path
        self.art, self.props, self.menu, self.subs = {}, {}, [], []
        self.tag = xbmc.InfoTagVideo()
        self.mime = None

    def getLabel(self):
        return self.label

    def setLabel(self, s):
        self.label = s

    def setLabel2(self, s):
        self.label2 = s

    def setArt(self, art):
        self.art.update(art)

    def setProperty(self, k, v):
        self.props[k] = v

    def getProperty(self, k):
        return self.props.get(k, "")

    def addContextMenuItems(self, items, replaceItems=False):
        self.menu.extend(items)

    def getVideoInfoTag(self):
        return self.tag

    def setPath(self, p):
        self.path = p

    def setMimeType(self, m):
        self.mime = m

    def setContentLookup(self, v):
        pass

    def setSubtitles(self, s):
        self.subs = list(s)


class Dialog(object):
    def select(self, heading, items, autoclose=0, preselect=-1, useDetails=False):
        labels = [(i.label, i.label2) if isinstance(i, ListItem) else (i, "") for i in items]
        return _answer("select", (heading, labels, preselect), preselect if preselect >= 0 else 0)

    def multiselect(self, heading, options, autoclose=0, preselect=None, useDetails=False):
        return _answer("multiselect", (heading, list(options)), None)

    def browse(self, type_, heading, shares, *a, **k):
        return _answer("browse", heading, "")

    def contextmenu(self, items):
        return _answer("contextmenu", list(items), 0)

    def input(self, heading, defaultt="", type=0, option=0, autoclose=0):
        return _answer("input", heading, defaultt)

    def yesno(self, heading, message, *a, **k):
        return _answer("yesno", message, True)

    def yesnocustom(self, heading, message, customlabel="", nolabel="", yeslabel="", *a, **k):
        return _answer("yesnocustom", message, 1)

    def ok(self, heading, message):
        SHOWN.append(("ok", message))
        return True

    def textviewer(self, heading, text, usemono=False):
        SHOWN.append(("textviewer", (heading, text)))

    def notification(self, heading, message, icon=None, time=0, sound=True):
        NOTIFICATIONS.append((icon, message))


class DialogProgress(object):
    def create(self, heading, message=""):
        SHOWN.append(("progress", message))

    def update(self, percent, message=""):
        if message:
            SHOWN.append(("progress", message))

    def iscanceled(self):
        return False

    def close(self):
        pass


class DialogProgressBG(object):
    OPEN = []

    def create(self, heading, message=""):
        SHOWN.append(("progressbg", "%s: %s" % (heading, message)))
        DialogProgressBG.OPEN.append(self)

    def update(self, percent=0, heading="", message=""):
        if message:
            SHOWN.append(("progressbg", message))

    def isFinished(self):
        return self not in DialogProgressBG.OPEN

    def close(self):
        if self in DialogProgressBG.OPEN:
            DialogProgressBG.OPEN.remove(self)


class Window(object):
    PROPS = {}
    CONTROLS = []       # what add-on code has put on any window

    def getWidth(self):
        return 1920

    def getHeight(self):
        return 1080

    def addControls(self, controls):
        Window.CONTROLS.extend(controls)

    def removeControls(self, controls):
        for c in controls:
            Window.CONTROLS.remove(c)

    def __init__(self, wid=10000):
        pass

    def setProperty(self, k, v):
        Window.PROPS[k] = v

    def getProperty(self, k):
        return Window.PROPS.get(k, "")

    def clearProperty(self, k):
        Window.PROPS.pop(k, None)


class Action(object):
    def __init__(self, action_id):
        self._id = action_id

    def getId(self):
        return self._id


class _Control(object):
    def setPosition(self, x, y):
        self.position = (x, y)

    def __init__(self, *args, **kwargs):
        self.args, self.kwargs = args, kwargs
        self.label = args[4] if len(args) > 4 and isinstance(args[4], str) else ""
        self.text = ""

    def setLabel(self, label):
        self.label = label

    def getLabel(self):
        return self.label

    def setText(self, text):
        self.text = text


class ControlImage(_Control):
    pass


class ControlLabel(_Control):
    pass


class ControlTextBox(_Control):
    pass


class WindowDialog(object):
    INSTANCES = []

    def __init__(self):
        self.controls = []
        self.shown = False
        WindowDialog.INSTANCES.append(self)

    def addControl(self, control):
        self.controls.append(control)

    def show(self):
        self.shown = True

    def close(self):
        self.shown = False


class _XMLControl(_Control):
    def setImage(self, path, useCache=True):
        self.image = path

    def setPercent(self, pct):
        self.percent = pct


OPEN_DIALOGS = []   # WindowXMLDialogs currently shown, for tests to inspect


class WindowXMLDialog(object):
    def __init__(self, xml_file, path="", skin="default", res="720p", *args, **kwargs):
        self.xml_file = xml_file
        self.controls = {}
        self.focus = None

    def getControl(self, cid):
        return self.controls.setdefault(cid, _XMLControl())

    def setFocusId(self, cid):
        self.focus = cid

    def show(self):
        OPEN_DIALOGS.append(self)
        self.onInit()

    def doModal(self):
        self.show()

    def close(self):
        if self in OPEN_DIALOGS:
            OPEN_DIALOGS.remove(self)

    def onInit(self):
        pass
