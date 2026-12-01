"""Minimal stand-in for xbmcplugin; records the last directory / resolved item."""
SORT_METHOD_UNSORTED = 0
SORT_METHOD_LABEL_IGNORE_THE = 1
SORT_METHOD_VIDEO_YEAR = 2
SORT_METHOD_DATEADDED = 3
SORT_METHOD_EPISODE = 4

DIR = {"items": [], "content": None, "ended": None, "category": None}
RESOLVED = []


def reset():
    DIR.update(items=[], content=None, ended=None, category=None)
    del RESOLVED[:]


def addDirectoryItems(handle, items, total=0):
    DIR["items"].extend(items)
    return True


def addDirectoryItem(handle, url, listitem, isFolder=False, totalItems=0):
    DIR["items"].append((url, listitem, isFolder))
    return True


def setContent(handle, c):
    DIR["content"] = c


def setPluginCategory(handle, c):
    DIR["category"] = c


def addSortMethod(handle, m, *a, **k):
    pass


def endOfDirectory(handle, succeeded=True, updateListing=False, cacheToDisc=True):
    DIR["ended"] = succeeded


def setResolvedUrl(handle, succeeded, listitem):
    RESOLVED.append((succeeded, listitem))
