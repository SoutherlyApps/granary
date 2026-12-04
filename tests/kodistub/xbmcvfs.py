import os


def translatePath(p):
    if p.startswith("special://logpath"):
        return os.environ.get("GRANARY_TEST_LOGPATH", "/tmp/granary-test-logs") + p[len("special://logpath"):]
    return p


def exists(p):
    return os.path.exists(p)


def delete(p):
    try:
        os.remove(p)
        return True
    except OSError:
        return False


def rename(a, b):
    try:
        os.replace(a, b)
        return True
    except OSError:
        return False


def copy(a, b):
    import shutil
    shutil.copyfile(a, b)
    return True


class File(object):
    def __init__(self, path, mode="r"):
        self.fh = open(path, "wb" if mode == "w" else "rb")

    def write(self, data):
        self.fh.write(bytes(data))
        return True

    def read(self, n=-1):
        return self.fh.read(n).decode("utf-8", "replace")

    def readBytes(self, n=-1):
        return bytearray(self.fh.read(n))

    def close(self):
        self.fh.close()
