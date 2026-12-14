"""What this repo sets: constants edited in place, and the configuration read
from the environment.

The constants are this repo's to change (it owns its copy); the environment
holds only what differs between dev and production. `Settings.check()` refuses
to start on a configuration that can't be right, naming the variable and never
a value.
"""

import base64
import hashlib
import re
from dataclasses import dataclass, field
from pathlib import Path

# -- edited per repo ----------------------------------------------------------

#: The name in mail subjects, the authenticator app's entry and the passkey prompt.
APP_NAME = "Symr"
#: The environment variables are this prefix plus AUTH_DB, AUTH_KEY_FILE, MAIL_FROM, ...
#: (read by config.py; this prefix names them in `check()`'s refusals).
ENV_PREFIX = "SYMR_"
#: The sign-in cookie's name; `__Host-` is added on HTTPS. Not `symr`'s own
#: Flask `session`, which keeps carrying the Spotify OAuth state.
COOKIE_BASE = "symr"
#: The last line of every security email: what to do if it wasn't you.
SECURITY_FOOTER = "If this wasn't you, reset your password from the sign-in page, then tell the site's owner."
#: How long a sign-in lasts from its last use (seconds). 40 days (AB1 D4): Symr
#: is lower-consequence than a deploy tool, and someone may open it once a month.
SIGN_IN_LIFETIME = 40 * 24 * 3600


def _theme_script_hash():
    """The CSP hash of the one inline script the auth pages carry: the site's
    no-flash theme script, which `templates/base.html` and `auth/base.html` both
    render from this one file. Computed once from the file itself, so editing the
    script can't leave a stale hash behind. Jinja drops one trailing newline from
    an included template, and the browser hashes the text between the tags."""
    text = (Path(__file__).parent / "templates" / "auth" / "theme_init.js").read_text()
    if text.endswith("\n"):
        text = text[:-1]
    return "sha256-" + base64.b64encode(hashlib.sha256(text.encode()).digest()).decode()


#: CSP hashes of the inline scripts the auth pages carry (gate's PAGE_HEADERS).
#: Never `'unsafe-inline'`.
PAGE_SCRIPT_HASHES = (_theme_script_hash(),)
#: The version of the privacy text a sign-up agrees to (docs/specs/onboarding-AD1.md §3.1,
#: §12). Stored on the account beside the time; the legal pages (AH) can ask again when it
#: changes. Bump it with any change to what the privacy slide says.
PRIVACY_VERSION = "2026-12-14"
#: Security emails say when, in this time zone (UTC when the box has no tz data).
TIME_ZONE = "America/Toronto"
#: Bound into the TOTP secret's encryption. Changing it makes every stored
#: secret unreadable, so a repo moving onto this code keeps its old value
#: (switchyard's is b"switchyard-totp").
TOTP_AAD = b"auth-totp"

#: "owner": sign-up exists only until the first account does (switchyard).
#: "invite": sign-up needs an invite link an account made.
#: "open": anyone can sign up.
SIGNUP_MODES = ("owner", "invite", "open")
#: The modes `check()` accepts. AB2 splits the data per account and switches
#: invites on, made by an admin on the portal (docs/specs/admin-portal-AF2.md §5.3); "open" waits for AB4.
ALLOWED_SIGNUP_MODES = ("owner", "invite")

# -- configuration from the environment ---------------------------------------

_ORIGIN = re.compile(r"https?://[^/\s?#]+")


@dataclass(frozen=True)
class Settings:
    db_path: str
    #: The site's origin exactly as a browser sends it in `Origin`, e.g. https://x.fmje.dev.
    #: Not its own variable: it is `config.SPOTIFY_CANONICAL_ORIGIN` (AB1 D9), so the
    #: Spotify redirect URI is the one place a move of domain is made.
    origin: str | None = None
    #: 32 random bytes as hex; the TOTP secrets are encrypted with it. Made when missing.
    secret_key_file: str | None = None
    # Not in repr: a Settings reaches tracebacks and logs.
    smtp2go_key: str | None = field(default=None, repr=False)
    mail_from: str | None = None
    #: Dev only: mail is written here as files and never sent.
    mail_outbox: str | None = None
    #: Dev mode when set (the dev sign-in's secret file); production when None.
    dev_login_file: str | None = None
    signup_mode: str = "owner"

    @property
    def dev(self):
        return self.dev_login_file is not None

    @classmethod
    def from_config(cls):
        """Symr's settings, as `config.py` read them from the environment (and
        defaulted them for a dev checkout). Imported here: config reads the
        Spotify credentials at import, which nothing but the running app has."""
        import config
        return cls(config.AUTH_DB, config.SPOTIFY_CANONICAL_ORIGIN, config.AUTH_KEY_FILE,
                   config.SMTP2GO_KEY, config.MAIL_FROM, config.MAIL_OUTBOX,
                   config.DEV_LOGIN_FILE, config.SIGNUP_MODE)

    def check(self, prefix=None):
        """Refuse to start on a configuration that can't be right."""
        p = ENV_PREFIX if prefix is None else prefix
        if not self.origin or not _ORIGIN.fullmatch(self.origin):
            raise RuntimeError("SPOTIFY_REDIRECT_URI must give the site's origin, as "
                               "scheme://host[:port] (the sign-in's origin is derived from it)")
        if not self.secret_key_file:
            raise RuntimeError(f"{p}AUTH_KEY_FILE is not set")
        if self.signup_mode not in SIGNUP_MODES:
            raise RuntimeError(f"{p}SIGNUP_MODE must be one of {', '.join(SIGNUP_MODES)}")
        if self.signup_mode not in ALLOWED_SIGNUP_MODES:
            raise RuntimeError(f"{p}SIGNUP_MODE must be {' or '.join(ALLOWED_SIGNUP_MODES)}: "
                               "open sign-up waits for AB4")
        if not self.mail_from:
            raise RuntimeError(f"{p}MAIL_FROM is not set")
        if self.dev:
            if not self.mail_outbox:
                raise RuntimeError(f"{p}MAIL_OUTBOX is not set (dev mode)")
        else:
            if not self.smtp2go_key:
                raise RuntimeError(f"{p}SMTP2GO_KEY is not set (production mode)")
            if self.mail_outbox:
                raise RuntimeError(f"{p}MAIL_OUTBOX is set, but it is for dev mode only")
