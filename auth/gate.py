"""Who a request is, and whether it may go on.

Invariants: never runs SQL (it calls store.py). `resolve_principal` is the one
place a request becomes a principal; a new kind (an API key, an OAuth
client) is added there through `register_bearer`, nowhere else. The framework
layer calls `decide` for every request, before routing, so a route added later
is gated without anyone remembering to, and an unknown path answers exactly
like a known one.
"""

import hashlib
import hmac
from contextlib import closing
from dataclasses import dataclass
from urllib.parse import quote, urlparse

from auth import keys, settings, store

PENDING_LIFETIME = 600
#: Last-use times are written at most this often (seconds).
TOUCH_GAP = 60
#: A second factor counts as fresh for this long (CLAUDE.md, *Auth and public pages*). 15
#: minutes, not flow's 10 (owner's call at AD1's verify): onboarding's pages between the
#: sign-up's code and the Spotify app's secret take most people longer than 10.
FRESH_SECONDS = 900

# -- what answers without a principal (this repo edits these) -------------------

#: Exact paths. Everything else, a path that doesn't exist included, is gated.
ALLOWED_ALWAYS = frozenset({"/health", "/login", "/forgot"})
#: `/static/` is open because the sign-in pages need Bootstrap and everything
#: under it is in the public repo.
ALLOWED_PREFIXES = ("/login/", "/reset/", "/auth/static/", "/static/")
SIGNUP_PATH = "/signup"
DEV_PATHS = frozenset({"/dev-login"})
#: Only an account's own sign-in may reach these: no token, no dev sign-in.
ACCOUNT_PATH = "/account"
#: Under this prefix a refused request always gets 401 JSON, never a redirect.
API_PREFIX = "/api/"
#: The only place an API key reaches (accounts-AB3.md D4).
V1_PATH = "/api/v1"

SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})
#: Where a sign-in never goes back to.
_NOT_A_NEXT = ("/login", "/signup", "/forgot", "/reset")
#: The dev cookie is an HMAC of this with the dev secret: deterministic, so it
#: survives a restart; changing the secret file signs everyone out.
_DEV_LABEL = b"auth-dev-cookie-v1"

#: Every response, app-wide. Not `no-referrer`: a page served with it makes the
#: browser send `Origin: null` on its own form posts, which the origin check refuses.
SECURITY_HEADERS = {"X-Content-Type-Options": "nosniff", "Referrer-Policy": "same-origin"}


#: For a page that can show a secret (a key, a code, an invite link). `no-transform` keeps the
#: reverse proxy from compressing it: the size of a compressed page that holds both a secret and
#: text from its URL tells someone watching the traffic about the secret (BREACH).
NO_STORE = "no-store, no-transform"


#: The auth pages' own. The repo's pages choose their own policy. The inline
#: theme script is admitted by its hash (`settings.PAGE_SCRIPT_HASHES`), never by
#: `'unsafe-inline'`; `font-src` is Bootstrap Icons' font, which `default-src 'none'`
#: would otherwise block.
def _page_headers():
    script_src = " ".join(["'self'"] + [f"'{h}'" for h in settings.PAGE_SCRIPT_HASHES])
    return {
        "Cache-Control": NO_STORE,
        "Content-Security-Policy": (
            f"default-src 'none'; script-src {script_src}; style-src 'self'; "
            "img-src 'self' data:; font-src 'self'; connect-src 'self'; form-action 'self'; "
            "base-uri 'none'; frame-ancestors 'none'"),
    }


PAGE_HEADERS = _page_headers()


@dataclass(frozen=True)
class Principal:
    #: "user" (an account's sign-in), "dev", or a kind a bearer resolver adds.
    kind: str
    account_id: int | None = None
    sign_in_id: int | None = None
    #: A second factor was entered in the last FRESH_SECONDS on this sign-in.
    fresh: bool = False
    #: The raw cookie, when this request moved the sign-in's last use, so the
    #: response can refresh the cookie's Max-Age with it.
    renew: str | None = None
    #: What a bearer kind carries (a token's id and permissions, say).
    extra: object = None
    #: The signed-in account is the admin (accounts-AB2.md D12); set only for a user.
    is_admin: bool = False


class Auth:
    """What the running app knows about auth: built once at startup."""

    def __init__(self, cfg, key, mailer, dev_secret=None):
        self.settings = cfg
        self.key = key
        self.mailer = mailer
        #: The dev sign-in's secret, or None in production mode.
        self.dev_secret = dev_secret

    def conn(self):
        return closing(store.connect(self.settings.db_path))

    @property
    def origin(self):
        return self.settings.origin

    @property
    def rp_id(self):
        return urlparse(self.settings.origin).hostname

    @property
    def secure(self):
        return self.settings.origin.startswith("https://")

    @property
    def session_cookie(self):
        # __Host- makes the browser refuse the cookie unless it is Secure, has
        # Path=/ and no Domain; it can't be Secure on a plain-HTTP dev server.
        return f"__Host-{settings.COOKIE_BASE}" if self.secure else f"{settings.COOKIE_BASE}_session"

    @property
    def pending_cookie(self):
        return (f"__Host-{settings.COOKIE_BASE}-pending" if self.secure
                else f"{settings.COOKIE_BASE}_pending")

    @property
    def signup_cookie(self):
        return (f"__Host-{settings.COOKIE_BASE}-signup" if self.secure
                else f"{settings.COOKIE_BASE}_signup")

    @property
    def dev_cookie(self):
        return f"{settings.COOKIE_BASE}_dev"

    def dev_cookie_value(self):
        return hmac.new(self.dev_secret.encode("utf-8"), _DEV_LABEL, hashlib.sha256).hexdigest()

    def cookie_flags(self, max_age):
        # Lax, not Strict: Strict would sign people out on every link in from elsewhere.
        return dict(httponly=True, samesite="Lax", path="/", secure=self.secure, max_age=max_age)


# -- bearer kinds --------------------------------------------------------------------

#: prefix -> resolver(auth, conn, raw token) -> Principal or None.
BEARER_KINDS = {}


def register_bearer(prefix, resolver):
    """A kind of bearer token, told apart by its prefix (an API key's
    `symr_`). The prefix also makes a leaked token easy to search for."""
    BEARER_KINDS[prefix] = resolver


# -- the checks --------------------------------------------------------------------------

def is_account_path(path):
    return path == ACCOUNT_PATH or path.startswith(ACCOUNT_PATH + "/")


def is_v1_path(path):
    return path == V1_PATH or path.startswith(V1_PATH + "/")


def signup_open(auth):
    """Owner mode: only while no account exists, so the page goes away and
    nothing on the normal sign-in path carries sign-up logic. The other modes:
    always (an invite mode sign-up checks its invite)."""
    if auth.settings.signup_mode != "owner":
        return True
    with auth.conn() as conn:
        return not store.account_exists(conn)


def is_allowed_without_principal(auth, path):
    if path in ALLOWED_ALWAYS or path.startswith(ALLOWED_PREFIXES):
        return True
    if path == SIGNUP_PATH or path.startswith(SIGNUP_PATH + "/"):
        return signup_open(auth)
    return auth.dev_secret is not None and path in DEV_PATHS


def origin_ok(auth, method, headers):
    """The CSRF defence for everything that changes state, signed in or not
    (sign-in CSRF included): an `Origin` equal to the configured one or, with
    no `Origin`, `Sec-Fetch-Site: same-origin`. A bearer request is exempt: it
    carries no ambient credential for another site to ride."""
    if method.upper() in SAFE_METHODS:
        return True
    if (headers.get("authorization") or "")[:7].lower() == "bearer ":
        return True
    origin = headers.get("origin")
    if origin is not None:
        return origin == auth.origin
    return headers.get("sec-fetch-site") == "same-origin"


def safe_next(value, fallback="/"):
    """Where to go after signing in: a local path, else the fallback. `//x` and
    `/\\x` are other hosts to a browser; control characters could split a header."""
    if (not isinstance(value, str) or not value.startswith("/")
            or value.startswith(("//", "/\\")) or any(ord(c) < 32 or ord(c) == 127 for c in value)
            or len(value) > 2048 or value.startswith(_NOT_A_NEXT)):
        return fallback
    return value


def login_redirect(path):
    return "/login?next=" + quote(path, safe="/")


def resolve_principal(auth, headers, cookies):
    """The one place a request becomes a principal; None means unauthenticated.

    A request with an Authorization header is decided by it alone and never by
    a cookie: the origin check exempts bearer requests, so a bearer request
    must never also be able to use the browser's sign-in."""
    authorization = headers.get("authorization")
    if authorization is not None:
        scheme, _, token = authorization.partition(" ")
        if scheme.lower() != "bearer" or not token:
            return None
        if auth.dev_secret is not None and keys.same(token, auth.dev_secret):
            return Principal("dev")
        for prefix, resolver in BEARER_KINDS.items():
            if token.startswith(prefix):
                with auth.conn() as conn:
                    return resolver(auth, conn, token)
        return None
    if auth.dev_secret is not None:
        cookie = cookies.get(auth.dev_cookie, "")
        if cookie and keys.same(cookie, auth.dev_cookie_value()):
            return Principal("dev")
    raw = cookies.get(auth.session_cookie, "")
    return _user(auth, raw) if raw else None


def _user(auth, raw):
    with auth.conn() as conn:
        row = store.get_sign_in(conn, keys.digest(raw), settings.SIGN_IN_LIFETIME)
        if row is None:
            return None
        account = store.get_account(conn, row["account_id"])
        # A suspended account's sign-in is no principal at all (admin-portal-AF2.md
        # §6): suspending revokes them, and this keeps one that slipped through, on
        # an old cookie, reading as signed out.
        if account is None or account["suspended_at"] is not None:
            return None
        touched = store.touch_sign_in(conn, row["id"], TOUCH_GAP)
    fresh = (row["last_fresh_at"] is not None
             and row["last_fresh_at"] > store.later(-FRESH_SECONDS))
    return Principal("user", account_id=row["account_id"], sign_in_id=row["id"], fresh=fresh,
                     renew=raw if touched else None,
                     is_admin=bool(account["is_admin"]))


def decide(auth, method, path, headers, cookies):
    """(outcome, principal) for one request, before routing. The outcome is
    "go" (with the principal, or None on a public path), "forbidden" (403),
    "unauthenticated" (401) or "login" (303 to the sign-in page: a browser
    asking for a page, for a known and an unknown path alike)."""
    if not origin_ok(auth, method, headers):
        return "forbidden", None
    if is_allowed_without_principal(auth, path):
        return "go", None
    principal = resolve_principal(auth, headers, cookies)
    if principal is None:
        if (method.upper() == "GET" and not path.startswith(API_PREFIX)
                and "text/html" in (headers.get("accept") or "").lower()):
            return "login", None
        return "unauthenticated", None
    if is_account_path(path) and principal.kind != "user":
        return "forbidden", principal
    # Decided here, not in each route, so a route added later is closed to keys
    # by default (accounts-AB3.md D4).
    if principal.kind == "key" and not is_v1_path(path):
        return "forbidden", principal
    return "go", principal


def renews_cookie(auth, principal, set_cookie_headers):
    """The raw value to refresh the sign-in cookie with, or None. Skipped when
    the response already sets that cookie (signing out): a refresh would undo it."""
    if principal is None or not principal.renew:
        return None
    if any(h.startswith(auth.session_cookie + "=") for h in set_cookie_headers):
        return None
    return principal.renew
