"""What this repo sets: constants edited in place, and the configuration read
from the environment.

The constants are this repo's to change (it owns its copy); the environment
holds only what differs between dev and production. `Settings.check()` refuses
to start on a configuration that can't be right, naming the variable and never
a value.
"""

import os
import re
from dataclasses import dataclass, field

# -- edited per repo ----------------------------------------------------------

#: The name in mail subjects, the authenticator app's entry and the passkey prompt.
APP_NAME = "Example"
#: The environment variables are this prefix plus ORIGIN, DB, SECRET_KEY_FILE, ...
ENV_PREFIX = "EXAMPLE_"
#: The sign-in cookie's name; `__Host-` is added on HTTPS.
COOKIE_BASE = "example"
#: The last line of every security email: what to do if it wasn't you.
SECURITY_FOOTER = "If this wasn't you, reset your password and contact the site's owner."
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

# -- configuration from the environment ---------------------------------------

_ORIGIN = re.compile(r"https?://[^/\s?#]+")


@dataclass(frozen=True)
class Settings:
    db_path: str
    #: The site's origin exactly as a browser sends it in `Origin`, e.g. https://x.fmje.dev.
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
    def from_env(cls, prefix=None):
        prefix = ENV_PREFIX if prefix is None else prefix

        def env(name):
            return os.environ.get(prefix + name) or None

        db_path = env("DB")
        if not db_path:
            raise RuntimeError(f"{prefix}DB is not set")
        return cls(db_path, env("ORIGIN"), env("SECRET_KEY_FILE"), env("SMTP2GO_KEY"),
                   env("MAIL_FROM"), env("MAIL_OUTBOX"), env("DEV_LOGIN_FILE"),
                   env("SIGNUP_MODE") or "owner")

    def check(self, prefix=None):
        """Refuse to start on a configuration that can't be right."""
        p = ENV_PREFIX if prefix is None else prefix
        if not self.origin or not _ORIGIN.fullmatch(self.origin):
            raise RuntimeError(f"{p}ORIGIN must be set, as scheme://host[:port] with no path")
        if not self.secret_key_file:
            raise RuntimeError(f"{p}SECRET_KEY_FILE is not set")
        if self.signup_mode not in SIGNUP_MODES:
            raise RuntimeError(f"{p}SIGNUP_MODE must be one of {', '.join(SIGNUP_MODES)}")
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
