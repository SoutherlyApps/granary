"""Build the Kodi repository that GitHub Pages serves from docs/.

    python3 tools/build_repo.py

Friends add https://southerlyapps.github.io/granary/ as a file source in Kodi,
install repository.granary-<v>.zip from it, then install Granary from that
repository. Kodi then updates Granary whenever a newer version is listed here.

To release a new Granary version: bump the version (and <news>) in
plugin.video.granary/addon.xml, run this script, commit docs/ and push to main.

Layout (all generated):
  docs/index.html                          page + file listing Kodi can browse
  docs/repository.granary-<v>.zip          the repository add-on, to install first
  docs/repo/addons.xml, addons.xml.md5     what Kodi checks for updates
  docs/repo/<addon id>/<addon id>-<v>.zip  each add-on, plus its icon and fanart
"""

import hashlib
import os
import re
import shutil
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DOCS = os.path.join(ROOT, "docs")
REPO = os.path.join(DOCS, "repo")
BASE_URL = "https://southerlyapps.github.io/granary"
ADDONS = ["plugin.video.granary", "repository.granary"]
SKIP_DIRS = {"__pycache__", ".pytest_cache"}
SKIP_EXT = {".pyc", ".pyo"}


def addon_xml(addon_dir):
    with open(os.path.join(addon_dir, "addon.xml"), encoding="utf-8") as fh:
        return fh.read()


def version_of(xml):
    return re.search(r'<addon[^>]+version="([^"]+)"', xml).group(1)


def zip_addon(addon_id, out_zip):
    src = os.path.join(ROOT, addon_id)
    with zipfile.ZipFile(out_zip, "w", zipfile.ZIP_DEFLATED) as zf:
        for folder, dirs, files in os.walk(src):
            dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS)
            for name in sorted(files):
                if os.path.splitext(name)[1] in SKIP_EXT:
                    continue
                path = os.path.join(folder, name)
                zf.write(path, os.path.join(addon_id, os.path.relpath(path, src)))


def main():
    if os.path.isdir(REPO):
        shutil.rmtree(REPO)
    os.makedirs(REPO)
    for old in os.listdir(DOCS):
        if old.startswith("repository.granary-") and old.endswith(".zip"):
            os.remove(os.path.join(DOCS, old))

    entries, versions = [], {}
    for addon_id in ADDONS:
        src = os.path.join(ROOT, addon_id)
        xml = addon_xml(src)
        version = versions[addon_id] = version_of(xml)
        out_dir = os.path.join(REPO, addon_id)
        os.makedirs(out_dir)
        zip_addon(addon_id, os.path.join(out_dir, "%s-%s.zip" % (addon_id, version)))
        # Kodi fetches artwork at the paths addon.xml declares, relative to the add-on's folder here.
        for rel in re.findall(r"<(?:icon|fanart|screenshot)>([^<]+)</", xml):
            if os.path.exists(os.path.join(src, rel)):
                dest = os.path.join(out_dir, rel)
                os.makedirs(os.path.dirname(dest), exist_ok=True)
                shutil.copy(os.path.join(src, rel), dest)
        entries.append(re.sub(r"^<\?xml[^>]*\?>\s*", "", xml.strip()))

    addons = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<addons>\n%s\n</addons>\n' % "\n".join(entries)
    with open(os.path.join(REPO, "addons.xml"), "w", encoding="utf-8") as fh:
        fh.write(addons)
    with open(os.path.join(REPO, "addons.xml.md5"), "w") as fh:
        fh.write(hashlib.md5(addons.encode("utf-8")).hexdigest())

    repo_zip = "repository.granary-%s.zip" % versions["repository.granary"]
    shutil.copy(os.path.join(REPO, "repository.granary", repo_zip), os.path.join(DOCS, repo_zip))

    # Kodi reads the plain <a href> links of this page as a folder listing.
    with open(os.path.join(DOCS, "index.html"), "w", encoding="utf-8") as fh:
        fh.write("""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Granary for Silo - Kodi repository</title>
<style>body{font:16px/1.5 system-ui,sans-serif;max-width:640px;margin:2em auto;padding:0 16px}code{background:#eee;padding:2px 4px;border-radius:4px}</style>
</head><body>
<h1>Granary for Silo</h1>
<p>Kodi add-on for Silo media servers. Current version: <b>%(plugin)s</b>.</p>
<p><b>New here? <a href="getting-started.html">Getting started</a></b>: install, sign in, and finding your way.</p>
<ol>
<li>Kodi: <b>Settings &rarr; System &rarr; Add-ons</b>: turn on <b>Unknown sources</b>.</li>
<li><b>Settings &rarr; File manager &rarr; Add source</b>, enter <code>%(base)s/</code>, name it <code>granary</code>.</li>
<li><b>Settings &rarr; Add-ons &rarr; Install from zip file &rarr; granary</b> &rarr; <code>%(repo_zip)s</code>
(the repository add-on has its own version number; it installs the latest Granary next).</li>
<li><b>Install from repository &rarr; Granary repository &rarr; Video add-ons &rarr; Granary for Silo &rarr; Install</b>.</li>
</ol>
<p>Kodi then keeps Granary up to date by itself.</p>
<p><a href="%(repo_zip)s">%(repo_zip)s</a></p>
<p><a href="https://github.com/SoutherlyApps/granary">Source and issues on GitHub</a></p>
<p>Granary for Silo uses Trakt but is not endorsed or certified by Trakt. <a href="privacy.html">Privacy</a></p>
</body></html>
""" % {"plugin": versions["plugin.video.granary"], "base": BASE_URL, "repo_zip": repo_zip})
    print("repository built: Granary %s, repository %s" % (versions["plugin.video.granary"],
                                                          versions["repository.granary"]))


if __name__ == "__main__":
    main()
