"""Package the add-on as an installable Kodi zip in dist/.

    python3 tools/build_zip.py

Install on Kodi: Settings > Add-ons > Install from zip file.
"""

import os
import re
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ADDON = "plugin.video.granary"
SRC = os.path.join(ROOT, ADDON)
SKIP_DIRS = {"__pycache__", ".pytest_cache"}
SKIP_EXT = {".pyc", ".pyo"}


def version():
    with open(os.path.join(SRC, "addon.xml"), encoding="utf-8") as fh:
        return re.search(r'<addon[^>]+version="([^"]+)"', fh.read()).group(1)


def main():
    out_dir = os.path.join(ROOT, "dist")
    os.makedirs(out_dir, exist_ok=True)
    for old in os.listdir(out_dir):
        if old.startswith(ADDON + "-") and old.endswith(".zip"):
            os.remove(os.path.join(out_dir, old))
    out = os.path.join(out_dir, "%s-%s.zip" % (ADDON, version()))
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zf:
        for folder, dirs, files in os.walk(SRC):
            dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS)
            for name in sorted(files):
                if os.path.splitext(name)[1] in SKIP_EXT:
                    continue
                path = os.path.join(folder, name)
                arc = os.path.join(ADDON, os.path.relpath(path, SRC))
                zf.write(path, arc)
    print(out)


if __name__ == "__main__":
    main()
