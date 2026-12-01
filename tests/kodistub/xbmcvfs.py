import os


def translatePath(p):
    if p.startswith("special://logpath"):
        return os.environ.get("GRANARY_TEST_LOGPATH", "/tmp/granary-test-logs") + p[len("special://logpath"):]
    return p


def exists(p):
    return os.path.exists(p)
