"""Cover palettes, fetched and stored (docs/specs/home-new-look-F.md §6.2, §6.3).

**The only module that downloads an image**, and the only writer of `cover_palette`.
A coalescing worker like `scoring`'s and not a job, so it never takes the job slot:
asked for urls, it fetches those with no row (or whose retry is due), one at a time.
A page never waits on it; a palette that is not there yet means the brand colours for
that view. These are not Web API requests: no quota, no token, not in `api_request`.

The url comes from Spotify's data, so it is not trusted: https only, a Spotify image
host, no redirects, a size cap and Pillow's pixel limit before anything is decoded.
"""

import io
import json
import logging
import re
import threading
from datetime import datetime, timedelta, timezone
from urllib.parse import urlsplit

import requests
from PIL import Image

import cover_colours
import db
import jobs

log = logging.getLogger(__name__)

TIMEOUT_SECONDS = 10
MAX_BYTES = 5 * 1024 * 1024
RETRY_AFTER = timedelta(days=1)

_HOSTS = frozenset({"i.scdn.co", "mosaic.scdn.co"})
_CDN_HOST = re.compile(r"image-cdn-[a-z0-9-]+\.spotifycdn\.com")


class _Final(Exception):
    """This url will never give a palette."""


class _Retry(Exception):
    """It may give one later."""


def allowed(url):
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:
        return False
    host = parts.hostname or ""
    return (parts.scheme == "https" and parts.username is None and port in (None, 443)
            and (host in _HOSTS or _CDN_HOST.fullmatch(host) is not None))


def _download(url):
    if not allowed(url):
        raise _Final("not a Spotify image address")
    try:
        with requests.get(url, timeout=TIMEOUT_SECONDS, allow_redirects=False, stream=True) as response:
            if 400 <= response.status_code < 500:
                raise _Final(f"HTTP {response.status_code}")
            if response.status_code != 200:
                raise _Retry(f"HTTP {response.status_code}")
            body = bytearray()
            for chunk in response.iter_content(65536):
                body += chunk
                if len(body) > MAX_BYTES:
                    raise _Retry("image too large")
    except requests.RequestException as e:
        raise _Retry(type(e).__name__) from e
    return bytes(body)


def _analyse(body):
    try:
        image = Image.open(io.BytesIO(body))
        # The header only, so far: refuse before decoding what would not fit.
        if image.width * image.height > Image.MAX_IMAGE_PIXELS:
            raise _Final("image has too many pixels")
        image = image.convert("RGB")
    except _Final:
        raise
    except Exception as e:
        raise _Final("not an image") from e
    return cover_colours.palette_v(image, mode="light")["cols"], cover_colours.edge_flags(image)


def _stamp(moment):
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def _due(conn, url):
    row = conn.execute("SELECT error, retry_after FROM cover_palette WHERE image_url = ?", (url,)).fetchone()
    if row is None:
        return True
    return bool(row["error"] and row["retry_after"] and row["retry_after"] <= jobs.now_iso())


def fetch(conn, url):
    """Fetches one url if it is due and stores what came of it. Commits."""
    if not _due(conn, url):
        return
    light, edges, error, retry_after = None, {}, None, None
    try:
        light, edges = _analyse(_download(url))
    except _Final as e:
        error = str(e)
    except Exception as e:
        # Anything else, a bug of ours included, is tried again tomorrow and said.
        if not isinstance(e, _Retry):
            log.exception("cover palette failed")
        error = str(e) if isinstance(e, _Retry) else type(e).__name__
        retry_after = _stamp(datetime.now(timezone.utc) + RETRY_AFTER)
    conn.execute(
        "INSERT OR REPLACE INTO cover_palette (image_url, fetched_at, error, retry_after, "
        "light_json, edge_light, edge_dark) VALUES (?, ?, ?, ?, ?, ?, ?)",
        (url, jobs.now_iso(), error, retry_after, json.dumps(light) if light else None,
         int(edges.get("light", False)), int(edges.get("dark", False))),
    )
    conn.commit()


def palettes(conn, urls):
    """{url: {"light": [five hex], "edge_light": bool, "edge_dark": bool}} for the urls
    that have a palette. Reads only; works on an account connection, the table being
    the attached catalog's."""
    urls = [u for u in dict.fromkeys(urls) if u]
    out = {}
    for start in range(0, len(urls), 500):
        chunk = urls[start:start + 500]
        rows = conn.execute(
            "SELECT image_url, light_json, edge_light, edge_dark FROM cover_palette "
            f"WHERE light_json IS NOT NULL AND image_url IN ({','.join('?' * len(chunk))})", chunk)
        for row in rows:
            out[row["image_url"]] = {"light": json.loads(row["light_json"]),
                                     "edge_light": bool(row["edge_light"]), "edge_dark": bool(row["edge_dark"])}
    return out


# -- the worker ----------------------------------------------------------------

_lock = threading.Lock()
_pending = {}  # url -> None, in the order asked
_alive = False


def request(urls):
    """Asks for these covers and returns at once."""
    global _alive
    with _lock:
        _pending.update(dict.fromkeys(u for u in urls if u))
        if _alive or not _pending:
            return
        _alive = True
    try:
        threading.Thread(target=_worker, daemon=True).start()
    except Exception:
        with _lock:
            _alive = False
        raise


def _worker():
    global _alive
    idle = False
    try:
        while True:
            with _lock:
                if not _pending:
                    # Down under the same lock that saw nothing pending, or an ask
                    # landing in between would be left with no worker.
                    _alive = False
                    idle = True
                    return
                url = next(iter(_pending))
                del _pending[url]
            try:
                conn = db.connect_catalog()
                try:
                    fetch(conn, url)
                finally:
                    conn.close()
            except Exception:
                log.exception("cover fetch failed")
    finally:
        if not idle:
            with _lock:
                _alive = False


def reset_state():
    global _alive
    with _lock:
        _pending.clear()
        _alive = False
