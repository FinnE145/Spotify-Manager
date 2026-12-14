"""The only place an authed Spotify client is built, and the only place that reads
or writes an account's `spotify_app` row (docs/specs/accounts-AB2.md §6.1).

Every account has its own Spotify developer app: client id, client secret and
token. The id is not a secret and is shown; the secret and the token are encrypted
with the key in SYMR_AUTH_KEY_FILE (auth/keys.py) -- never in a database or a
backup -- and bound to the account and the field (the AAD), so a ciphertext copied
into another account's row or another column does not open. Nothing decrypted
leaves this module except into the Spotify client itself: never a page, a log, a
response or an error message.

Both sessions it builds are api_log.LoggingSession for that account, so a request
and a token refresh are counted against the account whose credentials made them."""

import json

import requests
import spotipy
from cryptography.exceptions import InvalidTag
from spotipy.cache_handler import CacheHandler
from spotipy.oauth2 import SpotifyOAuth
from urllib3.util import Retry

import api_log
import config
import db
from auth import keys

_key_cache = None


def _key():
    global _key_cache
    if _key_cache is None:
        if not config.AUTH_KEY_FILE:
            raise RuntimeError("SYMR_AUTH_KEY_FILE is not set: Spotify credentials cannot be sealed")
        _key_cache = keys.load_key(config.AUTH_KEY_FILE)
    return _key_cache


def reset_key():
    """Forgets the loaded key: for a test that points the key file elsewhere."""
    global _key_cache
    _key_cache = None


def _aad(account_id, field):
    return f"symr-spotify-v1:{int(account_id)}:{field}".encode("ascii")


def _seal(account_id, field, text):
    return keys.encrypt(_key(), text, aad=_aad(account_id, field))


def _open(account_id, field, sealed):
    return keys.decrypt(_key(), sealed, aad=_aad(account_id, field))


# -- The row ------------------------------------------------------------------


def _row(conn):
    return conn.execute("SELECT * FROM spotify_app WHERE id = 1").fetchone()


def app_status(conn):
    """What /settings may show: the id, whether a secret and a token are set, and
    who the token is for. Never a secret or a token."""
    row = _row(conn)
    if row is None:
        return {"client_id": None, "secret_set": False, "connected": False, "user_name": None}
    return {
        "client_id": row["client_id"],
        "secret_set": bool(row["client_secret_enc"]),
        "connected": bool(row["token_enc"]),
        "user_name": row["spotify_user_name"],
    }


def has_app(conn):
    """True when the account has an id and a secret to build a client from."""
    row = _row(conn)
    return bool(row and row["client_id"] and row["client_secret_enc"])


def app_problem(client_id, client_secret):
    """What is wrong with a typed client id and secret: `client_id`, `client_secret`, or
    None. The one check `/settings` and onboarding share, so a credential one accepts the
    other does too. Callers strip the text first."""
    if not (client_id.isalnum() and 1 <= len(client_id) <= 64):
        return "client_id"
    if not 1 <= len(client_secret) <= 128:
        return "client_secret"
    return None


def set_app(conn, client_id, client_secret):
    """Stores the account's app, sealing the secret. Replacing it drops the token:
    one issued for another app does not refresh under this one. Commits."""
    conn.execute(
        "INSERT INTO spotify_app (id, client_id, client_secret_enc) VALUES (1, ?, ?) "
        "ON CONFLICT(id) DO UPDATE SET client_id = excluded.client_id, "
        "client_secret_enc = excluded.client_secret_enc, token_enc = NULL, "
        "spotify_user_id = NULL, spotify_user_name = NULL",
        (client_id, _seal(conn.account_id, "secret", client_secret)),
    )
    conn.commit()


def clear_app(conn):
    """Removes the app and with it the token. Commits."""
    conn.execute("DELETE FROM spotify_app WHERE id = 1")
    conn.commit()


def disconnect(conn):
    """Forgets the token (and who it was for) and keeps the app. Commits."""
    conn.execute(
        "UPDATE spotify_app SET token_enc = NULL, spotify_user_id = NULL, "
        "spotify_user_name = NULL WHERE id = 1"
    )
    conn.commit()


def set_user(conn, user_id, user_name):
    conn.execute(
        "UPDATE spotify_app SET spotify_user_id = ?, spotify_user_name = ? WHERE id = 1",
        (user_id, user_name),
    )
    conn.commit()


def spotify_user_id(conn):
    row = _row(conn)
    return row["spotify_user_id"] if row else None


def put_app_for_migration(conn, client_id, client_secret, token):
    """The migration's one write: the owner's environment app and spotipy token
    into the owner's account. Commits."""
    set_app(conn, client_id, client_secret)
    conn.execute(
        "UPDATE spotify_app SET token_enc = ? WHERE id = 1",
        (_seal(conn.account_id, "token", json.dumps(token)),),
    )
    conn.commit()


# -- spotipy's token cache, in the row ---------------------------------------------


class AccountTokenCache(CacheHandler):
    """spotipy's CacheHandler over the account's encrypted token column, so a token
    never touches a file. Each call opens its own short connection: spotipy calls
    these from whatever thread is making a request, and a token save must never
    wait on a write transaction this thread is itself holding (jobs hold none
    across a Spotify request, accounts-AB2.md §3.3)."""

    def __init__(self, account_id):
        self.account_id = account_id

    def get_cached_token(self):
        conn = db.connect(self.account_id)
        try:
            row = _row(conn)
        finally:
            conn.close()
        if row is None or not row["token_enc"]:
            return None
        try:
            return json.loads(_open(self.account_id, "token", row["token_enc"]))
        except InvalidTag:
            return None

    def save_token_to_cache(self, token_info):
        conn = db.connect(self.account_id)
        try:
            conn.execute(
                "UPDATE spotify_app SET token_enc = ? WHERE id = 1",
                (_seal(self.account_id, "token", json.dumps(token_info)),),
            )
            conn.commit()
        finally:
            conn.close()


# -- Building the clients -----------------------------------------------------


class NoSpotifyApp(Exception):
    """The account has no Spotify app set up (or no secret for it)."""


def get_auth_manager(account_id):
    conn = db.connect(account_id)
    try:
        row = _row(conn)
    finally:
        conn.close()
    if row is None or not row["client_id"] or not row["client_secret_enc"]:
        raise NoSpotifyApp(f"account {account_id} has no Spotify app")
    # A second, separate LoggingSession with spotipy's default adapters --
    # sharing the API client's session would silently apply its GET-only
    # retry policy to the token-refresh POSTs (docs/specs/partial-pulls-J.md
    # §4.1).
    return SpotifyOAuth(
        client_id=row["client_id"],
        client_secret=_open(account_id, "secret", row["client_secret_enc"]),
        redirect_uri=config.SPOTIFY_REDIRECT_URI,
        scope=config.SPOTIFY_SCOPES,
        cache_handler=AccountTokenCache(account_id),
        requests_session=api_log.LoggingSession(account_id),
    )


def get_spotify_client(account_id):
    """Returns an authenticated Spotipy client for the account, or None if it has
    no app or no valid token."""
    try:
        auth_manager = get_auth_manager(account_id)
    except NoSpotifyApp:
        return None
    token_info = auth_manager.cache_handler.get_cached_token()
    if not auth_manager.validate_token(token_info):
        return None

    # Spotipy's default retry setup still auto-retries 429s and blocks for
    # however long Retry-After says (urllib3 treats 429 specially via its
    # hardcoded RETRY_AFTER_STATUS_CODES, independent of status_forcelist).
    # An app-level quota block can carry an hours-long Retry-After, so we
    # build our own session with respect_retry_after_header=False: retry
    # transient 5xx a few times, but let a 429 raise immediately so
    # snapshot.py's own _call() can fail fast on a long wait.
    session = api_log.LoggingSession(account_id)
    retry = Retry(
        total=3,
        connect=None,
        read=False,
        # GET only. urllib3 cannot know whether a write that 5xx'd was applied
        # before the error, so replaying one can duplicate it -- and a silently
        # duplicated playlist write is exactly the kind of thing that desyncs
        # the round-trip from what it thinks it wrote. Nothing outside
        # roundtrip.py issues a non-GET anyway, so this costs the reads
        # nothing. (Spotipy's token refresh POSTs through SpotifyOAuth's own
        # session, not this one, so it is unaffected.)
        allowed_methods=frozenset(["GET"]),
        status=3,
        backoff_factor=0.3,
        status_forcelist=(500, 502, 503, 504),
        respect_retry_after_header=False,
    )
    adapter = requests.adapters.HTTPAdapter(max_retries=retry)
    session.mount("http://", adapter)
    session.mount("https://", adapter)

    return spotipy.Spotify(auth_manager=auth_manager, requests_session=session)
