import os

LOGPATH = os.environ.get("GRANARY_TEST_LOGPATH", "/tmp/granary-test-logs")


def translatePath(p):
    if p.startswith("special://logpath"):
        return LOGPATH + p[len("special://logpath"):]
    return p


def exists(p):
    return os.path.exists(p)
