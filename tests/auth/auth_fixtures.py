"""The auth suite's fixtures: a Flask app with the auth layer on a scratch
database, in dev or production mode and any sign-up mode.

The clients send the configured Origin by default, as a browser does for a
form post: the cross-site check refuses a state-changing request without one,
and the tests of that refusal remove or change it explicitly.

flow-auth's copy of this is `tests/auth/conftest.py`. Symr has a conftest of its
own at `tests/conftest.py`, and two modules both named `conftest` cannot be
imported side by side, so this is a plain module that the root conftest imports
(its fixtures land in that namespace, which is where pytest looks). The root's
socket block and `sqlite3.connect` guard stay in force over all of it, which is
why `no_network` is gone and why every database here sits under the run's temp
directory (the root conftest's `tmp_path`).
"""

from datetime import datetime, timedelta, timezone

import pytest
from argon2 import PasswordHasher
from flask import Flask

from auth import accounts, flask_layer, flows, gate, settings, store
from auth.settings import Settings
from auth_helpers import DEV_ORIGIN, PROD_ORIGIN, MailBox


@pytest.fixture(autouse=True)
def cheap_hashing(request, monkeypatch):
    # Argon2id at its real cost is ~50 ms and 64 MB a hash, and most tests sign
    # in at least once; a mutation run multiplies that. Tests of the real
    # parameters ask for them with the marker.
    if request.node.get_closest_marker("real_hashing"):
        return
    cheap = PasswordHasher(time_cost=1, memory_cost=8, parallelism=1)
    monkeypatch.setattr(accounts, "_hasher", cheap)
    monkeypatch.setattr(accounts, "_DUMMY_HASH", cheap.hash("not-a-real-password"))


@pytest.fixture(autouse=True)
def clean_registries(monkeypatch):
    # An extension registers itself in module-level tables; each test starts
    # from the core's own. (AB3's api_keys extension registers its bearer kind and account
    # link when create_app() installs it.)
    monkeypatch.setattr(gate, "BEARER_KINDS", {})
    monkeypatch.setattr(flows, "ACCOUNT_LINKS", [])
    monkeypatch.setattr(flows, "MESSAGES", dict(flows.MESSAGES))


@pytest.fixture(autouse=True)
def every_signup_mode_is_allowed(request, monkeypatch):
    # Symr starts only in owner mode until AB2 (settings.ALLOWED_SIGNUP_MODES), but
    # the invite and open code is still flow-auth's and still tested. A test of
    # the refusal itself asks to keep the real list with the marker.
    if request.node.get_closest_marker("signup_check"):
        return
    monkeypatch.setattr(settings, "ALLOWED_SIGNUP_MODES", settings.SIGNUP_MODES)


class Clock:
    def __init__(self):
        self.now = datetime(2026, 12, 8, 12, 0, 0, tzinfo=timezone.utc)

    def advance(self, seconds):
        self.now += timedelta(seconds=seconds)


@pytest.fixture
def clock(monkeypatch):
    """A frozen clock for everything that asks store.utcnow()."""
    frozen = Clock()
    monkeypatch.setattr(store, "utcnow", lambda: frozen.now)
    return frozen


@pytest.fixture
def mailbox():
    return MailBox()


@pytest.fixture
def db_path(tmp_path):
    return str(tmp_path / "t.db")


@pytest.fixture
def outbox(tmp_path):
    return str(tmp_path / "outbox")


def dev_settings(tmp_path, mode="owner"):
    return Settings(str(tmp_path / "t.db"), DEV_ORIGIN, str(tmp_path / "dev" / "secret-key"),
                    mail_from="Example <example@example.test>",
                    mail_outbox=str(tmp_path / "outbox"),
                    dev_login_file=str(tmp_path / "dev" / "login-secret"), signup_mode=mode)


def prod_settings(tmp_path, mode="owner"):
    return Settings(str(tmp_path / "t.db"), PROD_ORIGIN, str(tmp_path / "data" / "secret-key"),
                    "api-key-for-tests", "Example <example@example.test>", signup_mode=mode)


def make_app(cfg, mailbox=None, extensions=()):
    app = Flask(__name__)

    @app.get("/health")
    def health():
        return {"ok": True}

    # Stand-ins for the repo's own routes, so the gate is tested over a page
    # and an API path it knows nothing about.
    @app.get("/")
    def home():
        return "home"

    @app.get("/api/things")
    def things():
        who = flask_layer.principal()
        return {"kind": who.kind, "account": who.account_id}

    @app.post("/api/things")
    def make_thing():
        return {"ok": True}, 201

    flask_layer.init_app(app, cfg, mailbox.transport if mailbox else None, extensions)
    return app


def client_for(app, origin):
    """A browser: its own cookie jar, sending the site's Origin."""
    client = app.test_client()
    scheme, host = origin.split("://")
    client.environ_base.update({"HTTP_ORIGIN": origin, "HTTP_HOST": host,
                                "wsgi.url_scheme": scheme})
    return client


@pytest.fixture
def dev_app(tmp_path):
    return make_app(dev_settings(tmp_path))


@pytest.fixture
def dev_client(dev_app):
    return client_for(dev_app, DEV_ORIGIN)


@pytest.fixture
def prod_app(tmp_path, mailbox):
    return make_app(prod_settings(tmp_path), mailbox)


@pytest.fixture
def prod_client(prod_app):
    # https, so the Secure cookies the app sets are sent back.
    return client_for(prod_app, PROD_ORIGIN)
