"""The gate: what answers without signing in, cross-site requests, bearer
requests, `next`, the headers, and the settings refused at startup."""

import pytest
from flask import Flask

from auth import flask_layer, gate, settings
from auth.settings import Settings
from auth_helpers import DEV_ORIGIN, PROD_ORIGIN, sign_in, sign_up
from auth_fixtures import client_for, dev_settings, make_app, prod_settings

#: The rule's short list, exactly (CLAUDE.md, Auth and public pages: "a test keeps it that short").
#: Symr's addition (accounts-AB1.md §3.2): the static files the sign-in pages load. v1 left
#: the list in AB3 (§5): it answers for an API key or a sign-in.
PUBLIC = {"/health", "/login", "/forgot"}
PUBLIC_PREFIXES = ("/login/", "/reset/", "/auth/static/", "/static/")


def _rules(app):
    for rule in app.url_map.iter_rules():
        path = rule.rule
        for name in rule.arguments:
            path = path.replace(f"<int:{name}>", "1").replace(f"<{name}>", "x")
            path = path.replace(f"<path:{name}>", "x")
        yield path, rule.methods - {"HEAD", "OPTIONS"}


def test_the_allowlist_is_exactly_the_short_list():
    # source: CLAUDE.md Auth and public pages -- "What answers without signing in is a short list"
    assert gate.ALLOWED_ALWAYS == PUBLIC
    assert gate.ALLOWED_PREFIXES == PUBLIC_PREFIXES
    assert gate.DEV_PATHS == {"/dev-login"}


def test_every_route_not_on_the_allowlist_refuses_without_credentials(prod_app, prod_client):
    # source: CLAUDE.md Auth and public pages -- "A test lists the gate's allowlist and checks every other route against it"
    checked = set()
    for path, methods in _rules(prod_app):
        public = path in PUBLIC or path.startswith(PUBLIC_PREFIXES) or path.startswith("/signup")
        if public:
            continue
        for method in methods:
            response = prod_client.open(path, method=method)
            assert response.status_code == 401, (method, path, response.status_code)
            assert response.get_json() == {"error": "unauthenticated"}
            checked.add(path)
    # The scan saw the account pages and the stand-in routes, not an empty map.
    assert {"/account", "/account/totp", "/account/fresh", "/api/things", "/"} <= checked


def test_an_unknown_path_answers_exactly_like_a_known_one(prod_client):
    # source: CLAUDE.md Auth and public pages -- "an unknown path answers exactly like a known one (401, or a redirect to sign-in for a page) before any 404"
    known, unknown = prod_client.get("/account"), prod_client.get("/no-such-page")
    assert (known.status_code, known.get_json()) == (unknown.status_code, unknown.get_json()) == (
        401, {"error": "unauthenticated"})
    html = {"Accept": "text/html"}
    known, unknown = prod_client.get("/account", headers=html), prod_client.get("/nope", headers=html)
    assert known.status_code == unknown.status_code == 303
    assert known.headers["location"] == "/login?next=/account"
    assert unknown.headers["location"] == "/login?next=/nope"


def test_an_api_path_never_redirects(prod_client):
    # source: login-O "The gate after O" -- a GET under /api/ gets 401, even asking for HTML
    response = prod_client.get("/api/things", headers={"Accept": "text/html"})
    assert response.status_code == 401


def test_the_public_paths_answer_without_credentials(prod_client):
    # source: login-O "The gate after O" -- health, the sign-in pages, the passkey script
    assert prod_client.get("/health").status_code == 200
    assert prod_client.get("/login").status_code == 200
    assert prod_client.get("/forgot").status_code == 200
    assert prod_client.get("/reset/whatever").status_code == 400
    assert prod_client.get("/auth/static/passkey.js").status_code == 200


def test_the_dev_sign_in_is_dev_only(prod_client, dev_client, tmp_path):
    # source: login-O "Principals" -- dev is dev mode only
    assert prod_client.get("/dev-login").status_code == 401
    assert dev_client.get("/dev-login").status_code == 200
    secret = open(tmp_path / "dev" / "login-secret").read().strip()
    assert dev_client.post("/dev-login", data={"secret": "wrong"}).status_code == 401
    assert dev_client.post("/dev-login", data={"secret": secret}).status_code == 200
    assert dev_client.get("/api/things").get_json() == {"kind": "dev", "account": None}


def test_the_dev_sign_in_page_offers_sign_out_while_signed_in_and_links_to_the_sign_in_page(
    dev_client, tmp_path
):
    # source: login-O "Principals" -- the dev page shows a signed-in dev sign-in its sign-out;
    # owner at AE1 verify, 2026-12-11 -- it was always drawn signed out (auth/base.html's own
    # `signed_in` shadowed the page's), and it links to the regular sign-in page
    secret = open(tmp_path / "dev" / "login-secret").read().strip()
    signed_out = dev_client.get("/dev-login").get_data(as_text=True)
    assert 'value="signout"' not in signed_out and 'name="secret"' in signed_out
    assert 'href="/login"' in signed_out

    dev_client.post("/dev-login", data={"secret": secret})
    signed_in = dev_client.get("/dev-login").get_data(as_text=True)
    assert 'value="signout"' in signed_in and 'name="secret"' not in signed_in

    dev_client.post("/dev-login", data={"action": "signout"})
    assert dev_client.get("/api/things").status_code == 401
    assert 'name="secret"' in dev_client.get("/dev-login").get_data(as_text=True)


def test_the_dev_principal_never_reaches_an_account_page(dev_client, tmp_path):
    # source: login-O "The gate after O" -- account pages need an account's own sign-in; dev gets 403
    secret = open(tmp_path / "dev" / "login-secret").read().strip()
    bearer = {"Authorization": f"Bearer {secret}"}
    assert dev_client.get("/api/things", headers=bearer).status_code == 200
    assert dev_client.get("/account", headers=bearer).status_code == 403


def test_a_bearer_request_is_decided_by_the_header_alone(prod_app, prod_client, mailbox):
    # source: CLAUDE.md Auth and public pages -- "A request with an Authorization header is decided by it alone, never by a cookie"
    sign_up(prod_client, mailbox)
    assert prod_client.get("/api/things").status_code == 200
    bad = prod_client.get("/api/things", headers={"Authorization": "Bearer nonsense"})
    assert bad.status_code == 401
    assert prod_client.get("/api/things", headers={"Authorization": "Basic abc"}).status_code == 401


@pytest.mark.parametrize("headers", [
    {"Origin": "https://evil.example"},
    {"Origin": "null"},
    {"Origin": None},
    {"Origin": None, "Sec-Fetch-Site": "cross-site"},
])
def test_a_cross_site_post_is_refused_signed_in_or_not(prod_client, mailbox, headers):
    # source: CLAUDE.md Auth and public pages -- "every request whose method isn't GET, HEAD or OPTIONS carries an Origin equal to the configured origin, or Sec-Fetch-Site: same-origin, or is refused"
    prod_client.environ_base.pop("HTTP_ORIGIN")
    sent = {k: v for k, v in headers.items() if v is not None}
    assert prod_client.post("/login", data={"email": "a@b.cd", "password": "x"},
                            headers=sent).status_code == 403
    prod_client.environ_base["HTTP_ORIGIN"] = PROD_ORIGIN
    sign_up(prod_client, mailbox)
    prod_client.environ_base.pop("HTTP_ORIGIN")
    response = prod_client.post("/api/things", headers=sent)
    assert response.status_code == 403 and response.get_json() == {"error": "forbidden"}


def test_same_origin_fetch_metadata_passes_without_an_origin(prod_client, mailbox):
    # source: CLAUDE.md Auth and public pages -- "or Sec-Fetch-Site: same-origin"
    sign_up(prod_client, mailbox)
    prod_client.environ_base.pop("HTTP_ORIGIN")
    assert prod_client.post("/api/things", headers={"Sec-Fetch-Site": "same-origin"}).status_code == 201


def test_a_bearer_post_is_exempt_from_the_origin_check(dev_client, tmp_path):
    # source: CLAUDE.md Auth and public pages -- "bearer requests are exempt"
    dev_client.get("/dev-login")
    secret = open(tmp_path / "dev" / "login-secret").read().strip()
    dev_client.environ_base.pop("HTTP_ORIGIN")
    response = dev_client.post("/api/things", headers={"Authorization": f"Bearer {secret}",
                                                       "Origin": "https://evil.example"})
    assert response.status_code == 201


@pytest.mark.parametrize("value", [
    "//evil.example", "/\\evil.example", "https://evil.example", "evil", "/a\r\nSet-Cookie: x",
    "/login", "/signup", "/reset/abc", "", None,
])
def test_next_goes_only_to_a_local_path(value):
    # source: CLAUDE.md Auth and public pages -- "`next` is followed only if it's a local path: it starts with /, and not // or /\"
    # source: accounts-AB1.md §3.2 -- the fallback is "/", not "/account" (replaces flow-auth's)
    assert gate.safe_next(value) == "/"


def test_next_keeps_a_local_path():
    # source: CLAUDE.md Auth and public pages -- "`next` is followed only if it's a local path"
    assert gate.safe_next("/things/3?tab=a") == "/things/3?tab=a"


def test_a_sign_in_follows_a_local_next(prod_client, mailbox):
    # source: login-O "The gate after O" -- next is followed after signing in
    sign_up(prod_client, mailbox)
    prod_client.post("/account/sign-ins/revoke-all")
    done = sign_in(prod_client, mailbox, next_="/api/things")
    assert done.headers["location"] == "/api/things"


def test_the_headers(prod_client, mailbox):
    # source: CLAUDE.md Auth and public pages -- "Referrer-Policy: same-origin, never no-referrer"; login-O departures: no-store, nosniff, CSP on pages
    page = prod_client.get("/login")
    assert page.headers["Referrer-Policy"] == "same-origin"
    assert page.headers["X-Content-Type-Options"] == "nosniff"
    assert page.headers["Cache-Control"] == "no-store, no-transform"
    assert "script-src 'self'" in page.headers["Content-Security-Policy"]
    assert "frame-ancestors 'none'" in page.headers["Content-Security-Policy"]
    assert "font-src 'self'" in page.headers["Content-Security-Policy"]
    # The repo's own pages get the app-wide pair, and choose the rest themselves.
    sign_up(prod_client, mailbox)
    home = prod_client.get("/")
    assert home.headers["Referrer-Policy"] == "same-origin"
    assert "Content-Security-Policy" not in home.headers


def test_an_inline_script_is_admitted_by_its_hash_only(monkeypatch):
    # source: settings.PAGE_SCRIPT_HASHES -- "Never 'unsafe-inline'"
    monkeypatch.setattr(gate.settings, "PAGE_SCRIPT_HASHES", ("sha256-abc=",))
    csp = gate._page_headers()["Content-Security-Policy"]
    assert "script-src 'self' 'sha256-abc='; style-src" in csp
    assert "unsafe-inline" not in csp


def test_the_gate_runs_before_the_repos_own_hooks(tmp_path):
    # source: flask_layer -- "First of the app's before_request hooks, whenever init_app is called"
    app = Flask(__name__)
    ran = []

    @app.before_request
    def repo_hook():
        ran.append(1)

    flask_layer.init_app(app, prod_settings(tmp_path))
    response = client_for(app, PROD_ORIGIN).get("/anything")
    assert response.status_code == 401 and ran == []


@pytest.mark.parametrize("change, variable", [
    (dict(origin=None), "SPOTIFY_REDIRECT_URI"),
    (dict(origin="https://x.example/path"), "SPOTIFY_REDIRECT_URI"),
    (dict(secret_key_file=None), "AUTH_KEY_FILE"),
    (dict(smtp2go_key=None), "SMTP2GO_KEY"),
    (dict(mail_outbox="/tmp/outbox"), "MAIL_OUTBOX"),
    (dict(mail_from=None), "MAIL_FROM"),
    (dict(signup_mode="anyone"), "SIGNUP_MODE"),
])
def test_production_refuses_a_bad_configuration(tmp_path, change, variable):
    # source: CLAUDE.md Auth and public pages -- "Startup refuses bad config: in production a missing origin, key file or mail key, or an outbox set"
    cfg = prod_settings(tmp_path)
    bad = Settings(**{**cfg.__dict__, **change})
    with pytest.raises(RuntimeError, match=variable):
        make_app(bad)


def test_a_repo_can_narrow_the_signup_modes_it_accepts(tmp_path, monkeypatch):
    # source: settings.ALLOWED_SIGNUP_MODES -- a mode the repo can't support yet is refused by this list, not by deleting its code
    monkeypatch.setattr(settings, "ALLOWED_SIGNUP_MODES", ("owner",))
    make_app(prod_settings(tmp_path, "owner"))
    with pytest.raises(RuntimeError, match="SIGNUP_MODE"):
        make_app(prod_settings(tmp_path, "invite"))


def test_dev_mode_refuses_to_start_without_an_outbox(tmp_path):
    # source: login-O departures -- Config.check() refuses dev without an outbox
    cfg = dev_settings(tmp_path)
    with pytest.raises(RuntimeError, match="MAIL_OUTBOX"):
        make_app(Settings(**{**cfg.__dict__, "mail_outbox": None}))


def test_the_smtp2go_key_is_kept_out_of_the_settings_repr(tmp_path):
    # source: CLAUDE.md Auth and public pages -- "A raw token, code, password or secret never reaches a query, a log or a backup"
    assert "api-key-for-tests" not in repr(prod_settings(tmp_path))


def test_dev_origin_is_plain_http_and_its_cookie_is_not_secure(dev_client):
    # source: CLAUDE.md Auth and public pages -- "on HTTPS Secure with a __Host- name"; dev serves plain HTTP
    assert DEV_ORIGIN.startswith("http://")
    response = dev_client.post("/signup", data={"premium": "yes", "agree": "1", "email": "a@example.test",
                                                "password": "x" * 12, "again": "x" * 12})
    cookie = response.headers["Set-Cookie"]
    assert cookie.startswith("symr_signup=") and "Secure" not in cookie
