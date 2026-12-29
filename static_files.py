"""How long a browser keeps the files under static/. Every static URL the templates build carries `?v=`, a hash of that
file's content, and a response is kept for a year only when the `v` asked for is the hash of
what is being served. Any other request (no `v`, or one from before a deploy) gets Flask's
`no-cache`, so a page can never be left on an old stylesheet or script: a changed file has a
new URL, and an old URL is never kept with new content under it.

Imports nothing project-level. `init_app` is its one entry point."""

import hashlib
import os

from flask import request
from werkzeug.utils import safe_join

#: `private` because the sign-in layer may refresh its cookie on any response, this one
#: included, and a cache shared between people must not keep that.
KEEP = "private, max-age=31536000, immutable"

#: Fonts are asked for by the stylesheets, whose `url()` can't carry a hash, and a preload has
#: to name exactly the URL the stylesheet does or the font is downloaded twice. So they are kept
#: under their plain name: a changed font needs a new file name (Bootstrap Icons' carries its own `?hash`).
FONT_FOLDERS = ("fonts/", "css/vendor/fonts/")

#: path -> (mtime_ns, size, hash). The stat is what lets a dev server see an edit.
_hashes = {}


def version(folder, name):
    """The content hash of a file under `folder`, or None if there is no such file."""
    path = safe_join(folder, name)
    if path is None:
        return None
    try:
        stat = os.stat(path)
        seen = _hashes.get(path)
        if seen is None or seen[:2] != (stat.st_mtime_ns, stat.st_size):
            with open(path, "rb") as f:
                seen = (stat.st_mtime_ns, stat.st_size, hashlib.sha256(f.read()).hexdigest()[:16])
            _hashes[path] = seen
    except OSError:
        return None
    return seen[2]


def init_app(app):
    """Call it after the Blueprints are registered: each one's static folder is included."""
    folders = {"static": app.static_folder}
    for name, blueprint in app.blueprints.items():
        if blueprint.has_static_folder:
            folders[f"{name}.static"] = blueprint.static_folder

    @app.url_defaults
    def add_version(endpoint, values):
        name = values.get("filename")
        if endpoint in folders and name and not name.startswith(FONT_FOLDERS):
            v = version(folders[endpoint], name)
            if v is not None:
                values.setdefault("v", v)

    @app.after_request
    def keep(response):
        # 304 too: it replaces the headers the browser stored with the file.
        if request.endpoint in folders and response.status_code in (200, 304):
            name = request.view_args["filename"]
            v = version(folders[request.endpoint], name)
            if name.startswith(FONT_FOLDERS) or (v is not None and request.args.get("v") == v):
                response.headers["Cache-Control"] = KEEP
        return response
