import os
from urllib.parse import urlparse

from dotenv import load_dotenv

load_dotenv()

SPOTIFY_CLIENT_ID = os.environ["SPOTIFY_CLIENT_ID"]
SPOTIFY_CLIENT_SECRET = os.environ["SPOTIFY_CLIENT_SECRET"]
SPOTIFY_REDIRECT_URI = os.environ["SPOTIFY_REDIRECT_URI"]

# Derived once from SPOTIFY_REDIRECT_URI so /login can redirect onto the
# canonical host before touching the session (T1, docs/specs/small-fixes-T.md
# §1.2) -- localhost and 127.0.0.1 never share cookies, so reaching /login on
# the wrong one guarantees oauth_state is missing at /callback.
_parsed_redirect_uri = urlparse(SPOTIFY_REDIRECT_URI)
SPOTIFY_CANONICAL_HOST = (_parsed_redirect_uri.hostname or "").lower()
SPOTIFY_CANONICAL_ORIGIN = f"{_parsed_redirect_uri.scheme}://{_parsed_redirect_uri.netloc}"

# playlist-modify-private is the round-trip's write scope: it is used only to add
# to and clear the private "<Play History Loader>" scratch playlist, never any
# other playlist. Everything else here is read-only, including
# user-read-recently-played (scrobble.py's poller).
SPOTIFY_SCOPES = (
    "playlist-read-private playlist-read-collaborative user-library-read "
    "playlist-modify-private user-read-recently-played"
)

DB_PATH = os.environ.get("SYMR_DB_PATH", "symr.db")
SPOTIPY_CACHE_PATH = os.environ.get("SYMR_SPOTIPY_CACHE", ".spotipy_cache")
UPLOAD_ROOT = os.environ.get("SYMR_UPLOAD_ROOT", os.path.join("data", "streaming_history"))

APP_PORT = int(os.environ.get("SYMR_PORT", "45660"))
APP_DEBUG = os.environ.get("SYMR_DEBUG", "0") == "1"

# Upload ceiling for the streaming-history export zip (currently ~66 MB).
# Flask raises 413 past it, which app.py's HTTPException handler renders.
MAX_CONTENT_LENGTH = 150 * 1024 * 1024

# Signs the Flask session cookie that carries the OAuth state token. No
# fallback: a random key would silently invalidate every session on each
# restart, which breaks login on a service that restarts on its own.
SECRET_KEY = os.environ["SYMR_SECRET_KEY"]

# -- Accounts and sign-in (docs/specs/accounts-AB1.md §3.1) ---------------------
# auth.db is its own file beside symr.db (D5), so a sign-in never waits on a pull
# or a recompute holding symr.db's write lock. Production sets every one of these
# in symr.env; a dev checkout works from .env alone because the dev paths default
# here -- but only on a plain-HTTP origin, so a production container that lost its
# env file can never fall into dev mode (a mail outbox and a dev sign-in). The key
# file is dev-only too: in production a default would turn check()'s clean "not
# set" refusal into a PermissionError at startup, the container's /app being
# root-owned (found at Verify).
_DEV_CHECKOUT = SPOTIFY_CANONICAL_ORIGIN.startswith("http://")


def _dev_only(value):
    return value if _DEV_CHECKOUT else None


AUTH_DB = os.environ.get("SYMR_AUTH_DB") or os.path.join(os.path.dirname(DB_PATH), "auth.db")
AUTH_KEY_FILE = (os.environ.get("SYMR_AUTH_KEY_FILE")
                 or _dev_only(os.path.join("data", "auth-key")))
MAIL_FROM = os.environ.get("SYMR_MAIL_FROM") or "symr@fmje.dev"
SMTP2GO_KEY = os.environ.get("SYMR_SMTP2GO_KEY") or None
MAIL_OUTBOX = os.environ.get("SYMR_MAIL_OUTBOX") or _dev_only(os.path.join("data", "auth-outbox"))
DEV_LOGIN_FILE = (os.environ.get("SYMR_DEV_LOGIN_FILE")
                  or _dev_only(os.path.join("data", "auth-dev-login")))
SIGNUP_MODE = os.environ.get("SYMR_SIGNUP_MODE") or "owner"
