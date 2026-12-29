"""Accounts and sign-in as Symr wires them (docs/specs/accounts-AB1.md).

`tests/auth/` is flow-auth's own suite for the sign-in code; this file tests what
is Symr's: which routes the gate lets anonymous callers reach, how the Spotify
guard now sits behind it, the canonical-host redirect, owner-only sign-up, the
auth pages' headers and the navbar's account menu.

The `client` fixture is signed in as a real account; `anon_client` is nobody.
Both send the configured Origin, so a refusal here is the gate's authentication
answer and not its origin check (that is test_cross_site_writes.py).
"""

import base64
import dataclasses
import hashlib
import os
import re
from urllib.parse import parse_qs, urlsplit

import pytest

import app as app_module
import config
import routes_catalog
from auth import gate, settings
from test_routes import corpus, stub_jobs  # noqa: F401  -- fixtures, used by name

HTML = {"Accept": "text/html"}
UNAUTHENTICATED = {"error": "unauthenticated"}

# §4.6's allowlist rows, written out as literals rather than read back off
# `gate` -- a test that derives its expectation from the thing it tests moves
# with a mutant. `/signup` is open here only because no account exists yet (D1)
# and `/dev-login` only because the suite runs in dev mode.
PUBLIC_EXACT = {"/health", "/login", "/forgot", "/signup", "/dev-login"}
PUBLIC_PREFIXES = ("/login/", "/reset/", "/static/", "/auth/static/", "/signup/")


def _is_public(path):
    return path in PUBLIC_EXACT or path.startswith(PUBLIC_PREFIXES)


def _a_gate_refusal(resp):
    """The gate's own answer to a stranger: a redirect to sign-in, or its 401 JSON."""
    redirected = resp.status_code == 303 and resp.headers["Location"].startswith("/login?next=")
    return redirected or (resp.status_code == 401 and resp.get_json(silent=True) == UNAUTHENTICATED)


# -- The allowlist ------------------------------------------------------------------


def test_the_allowlist_equals_the_specs_as_a_set():
    # source: accounts-AB3.md §5 / Tests -- the allowlist is exactly three exact paths
    # and four prefixes, v1 gone from both (replaces AB1 §3.2's rows)
    assert gate.ALLOWED_ALWAYS == {"/health", "/login", "/forgot"}
    assert gate.ALLOWED_PREFIXES == ("/login/", "/reset/", "/auth/static/", "/static/")
    assert gate.DEV_PATHS == {"/dev-login"}


def test_every_catalog_route_refuses_a_stranger_unless_it_is_on_the_allowlist(
    anon_client, corpus, conn, stub_jobs, fake_spotify  # noqa: F811
):
    # source: accounts-AB1.md Tests 1 -- "for every case in routes_catalog.py, the
    # anonymous client gets through exactly when the route is in §4.6's allowlist
    # rows, and otherwise a 303 to /login?next=… or a 401 JSON; /callback in
    # particular is now refused anonymously". Replaces _PUBLIC_ENDPOINTS =
    # {"login", "callback", "static"}. The fake Spotify client is live, so a route
    # answering 200 here could only be answering because the gate let it.
    seen_public, seen_refused = set(), set()
    for case in routes_catalog.cases_for(conn):
        path = case.path.split("?")[0]
        headers = HTML if case.method == "GET" else {}
        kwargs = {"json": case.json} if case.json is not None else {}
        if case.form is not None:
            kwargs["data"] = case.form
        resp = anon_client.open(case.path, method=case.method, headers=headers, **kwargs)
        label = f"{case.method} {case.path}"
        if _is_public(path):
            assert not _a_gate_refusal(resp), label
            seen_public.add(path)
            continue
        assert _a_gate_refusal(resp), (label, resp.status_code)
        if case.method == "GET" and not path.startswith("/api/"):
            assert resp.headers["Location"] == f"/login?next={path}", label
        else:
            assert resp.status_code == 401 and resp.get_json() == UNAUTHENTICATED, label
        seen_refused.add(path)
    # The scan saw both sides, not an empty catalog -- and the two routes whose
    # old exemption this replaces.
    assert {"/health", "/login"} <= seen_public
    assert {"/callback", "/spotify/login", "/", "/api/snapshot/status", "/account",
            "/api/v1/tracks", "/api/v1/", "/api/v1/status"} <= seen_refused


def test_an_unknown_path_answers_exactly_like_a_gated_known_one(anon_client):
    # source: accounts-AB1.md §4.6 -- "any unknown path: gate -- answers exactly
    # like a gated known one", before any 404.
    known = anon_client.get("/playlists", headers=HTML)
    unknown = anon_client.get("/no/such/page", headers=HTML)
    assert known.status_code == unknown.status_code == 303
    assert known.headers["Location"] == "/login?next=/playlists"
    assert unknown.headers["Location"] == "/login?next=/no/such/page"

    known, unknown = anon_client.get("/api/canonical/queue"), anon_client.get("/api/no/such")
    assert known.status_code == unknown.status_code == 401
    assert known.get_json() == unknown.get_json() == UNAUTHENTICATED


def test_health_answers_anonymously_and_says_ok(anon_client):
    # source: accounts-AB1.md §4.6 / Tests -- "/health answers 200 anonymously"
    resp = anon_client.get("/health")
    assert resp.status_code == 200
    assert resp.get_data(as_text=True) == "ok"


def test_the_static_files_the_sign_in_pages_load_are_public(anon_client):
    # source: accounts-AB1.md §3.2 -- "/static/ is open because the sign-in pages
    # need Bootstrap"; §3.3 -- they render "Symr's style.css". The page names each
    # stylesheet; fetching each must work.
    page = anon_client.get("/login").get_data(as_text=True)
    hrefs = re.findall(r'<link rel="stylesheet" href="([^"]+)"', page)
    assert [h.partition("?")[0] for h in hrefs] == [
        "/static/css/vendor/bootstrap.min.css",
        "/static/css/vendor/bootstrap-icons.css",
        "/static/css/tokens.css",
        "/static/css/style.css",
    ]
    for href in hrefs:
        assert anon_client.get(href).status_code == 200, href


# -- /callback and the Spotify guard behind the gate ----------------------------------


def test_callback_is_refused_anonymously_and_never_reaches_the_token_exchange(
    anon_client, monkeypatch
):
    # source: accounts-AB1.md §4.5 / Tests 1 -- "/callback in particular is now
    # refused anonymously, and with a valid-looking state the token exchange is
    # never reached (spy)". The state is valid, so only the gate can be what
    # stops it; the spy is also what keeps a wrongly-passing gate from surfacing
    # as the blocked-socket error, which would read like a refusal.
    exchanges = []

    class _Manager:
        def get_access_token(self, code, as_dict=False):
            exchanges.append(code)

    monkeypatch.setattr(app_module, "get_auth_manager", lambda account_id=None: _Manager())
    with anon_client.session_transaction() as sess:
        sess["oauth_state"] = "the-real-state"

    resp = anon_client.get("/callback?state=the-real-state&code=a-code", headers=HTML)

    assert resp.status_code == 303 and resp.headers["Location"].startswith("/login?next=")
    assert exchanges == []


def test_a_signed_in_account_can_still_complete_the_spotify_exchange(client, monkeypatch):
    # source: accounts-AB1.md §4.5 -- "only a signed-in account can connect Symr's
    # Spotify": the positive control, without which the refusal above is
    # satisfied by a route that refuses everything. With no Spotify token, which
    # is exactly when the exchange is needed: with a live one the Spotify guard
    # lets /callback through whether or not it exempts it, and a guard that
    # didn't would bounce every reconnect back to /spotify/login (found at Verify).
    exchanges = []

    class _Manager:
        def get_access_token(self, code, as_dict=False):
            exchanges.append(code)

    monkeypatch.setattr(app_module, "get_auth_manager", lambda account_id=None: _Manager())
    monkeypatch.setattr(app_module, "get_spotify_client", lambda account_id=None: None)
    with client.session_transaction() as sess:
        sess["oauth_state"] = "the-real-state"

    resp = client.get("/callback?state=the-real-state&code=a-code")

    assert resp.status_code == 302
    assert exchanges == ["a-code"]


def test_internal_api_refuses_a_stranger_even_with_a_live_spotify_token(
    anon_client, fake_spotify, monkeypatch
):
    # source: accounts-AB1.md Tests 2 -- "Internal /api/* refuses an anonymous
    # caller even with a live Spotify token" (replaces "the guard passes whenever
    # a token exists"). `fake_spotify` is the live token: without it the two rules
    # could not be told apart. The spy proves nothing reached Spotify's client.
    asked = []
    real = app_module.get_spotify_client
    monkeypatch.setattr(app_module, "get_spotify_client", lambda account_id=None: asked.append(True) or real(account_id))

    resp = anon_client.get("/api/snapshot/status")

    assert resp.status_code == 401 and resp.get_json() == UNAUTHENTICATED
    assert asked == []


def test_signed_in_without_a_spotify_token_a_page_goes_to_spotify_and_an_api_call_gets_503(
    client, spotify_app, monkeypatch
):
    # source: accounts-AB1.md §4.5 / Tests 3 -- "a page redirects to /spotify/login;
    # an internal /api/* call answers 503 spotify_not_connected (replaces 401
    # not_authenticated)". 401 is the gate's alone now. With an app set up (the
    # `spotify_app` fixture), the page goes to Spotify to connect it.
    monkeypatch.setattr(app_module, "get_spotify_client", lambda account_id=None: None)

    page = client.get("/playlists")
    api = client.get("/api/snapshot/status")
    job = client.post("/api/snapshot/refresh")

    assert page.status_code == 302 and page.headers["Location"].endswith("/spotify/login")
    for resp in (api, job):
        assert resp.status_code == 503
        assert resp.get_json() == {"error": "spotify_not_connected", "detail": None}


def test_with_no_spotify_app_a_page_goes_to_settings_and_an_api_call_still_gets_503(client, monkeypatch):
    # source: accounts-AB2.md §6.3 / D10 -- "no app -> pages redirect to /settings;
    # the internal /api/* still answers 503 spotify_not_connected in both cases"
    monkeypatch.setattr(app_module, "get_spotify_client", lambda account_id=None: None)

    page = client.get("/playlists")
    api = client.get("/api/snapshot/status")

    assert page.status_code == 302 and page.headers["Location"].endswith("/settings")
    assert "Add a Spotify app here first." in client.get("/settings").get_data(as_text=True)
    assert api.status_code == 503
    assert api.get_json() == {"error": "spotify_not_connected", "detail": None}


def test_the_spotify_connection_endpoints_need_no_token_to_be_reached(client, spotify_app, monkeypatch):
    # source: accounts-AB1.md §4.5 -- the guard "skips exactly the endpoints that
    # exist to make the connection": signed in with no token, /spotify/login must
    # still redirect into Spotify and not loop back to itself.
    monkeypatch.setattr(app_module, "get_spotify_client", lambda account_id=None: None)

    resp = client.get("/spotify/login")

    assert resp.status_code == 302
    assert urlsplit(resp.headers["Location"]).netloc == "accounts.spotify.com"


def test_health_and_the_account_pages_need_no_spotify_connection(client, monkeypatch):
    # source: accounts-AB1.md §4.5 -- the guard "skips ... `health`, the auth
    # Blueprint": signed in with no token, the account page and /health still
    # answer, and an unknown path is a plain 404, not a redirect to Spotify.
    monkeypatch.setattr(app_module, "get_spotify_client", lambda account_id=None: None)

    assert client.get("/health").status_code == 200
    account = client.get("/account")
    assert account.status_code == 200 and "owner@example.test" in account.get_data(as_text=True)
    assert client.get("/no/such/page").status_code == 404


def test_v1_reads_still_get_the_score_backstop(client, monkeypatch):
    # source: accounts-AB1.md §4.1 -- refresh_scores is unchanged: it runs for v1,
    # whose reads need fresh scores, even though require_spotify skips v1. (An
    # exemption "following require_spotify's" would leave v1 serving stale ones.)
    import scoring

    calls = []
    monkeypatch.setattr(scoring, "ensure_fresh", lambda: calls.append(True))

    client.get("/api/v1/tracks")

    assert calls == [True]


def test_v1_does_not_ask_for_the_spotify_client(client, monkeypatch):
    # source: accounts-AB1.md §4.3 / Tests 4 -- v1 never asks for get_spotify_client(),
    # which can fire a token-refresh POST a v1 request must never cause.
    asked = []
    monkeypatch.setattr(app_module, "get_spotify_client", lambda account_id=None: asked.append(True))

    assert client.get("/api/v1/tracks").status_code == 200
    assert client.get("/api/v1/").status_code == 200
    assert asked == []


# -- Owner mode (D1) ---------------------------------------------------------------------


def test_signup_exists_only_until_the_first_account_does(app):
    # source: accounts-AB1.md D1 / Tests 5 -- "/signup answers with no account and
    # is gated once one exists". Two browsers on one app: the second sees the
    # change the first made.
    from conftest import _browser

    stranger = _browser(app)
    assert stranger.get("/signup").status_code == 200

    signed_in = _browser(app)
    from conftest import _make_owner  # noqa: F401
    _make_owner(app, signed_in)

    after = stranger.get("/signup", headers=HTML)
    assert after.status_code == 303 and after.headers["Location"] == "/login?next=/signup"


@pytest.mark.signup_check
def test_startup_refuses_open_signup(monkeypatch):
    # source: accounts-AB2.md §7 / Tests "Invites" -- "startup accepts `invite` and
    # still refuses `open`" (replaces AB1's "only `owner`"). Through create_app():
    # a check that exists but is never reached would pass a direct call to it.
    monkeypatch.setattr(config, "SIGNUP_MODE", "open")

    with pytest.raises(RuntimeError, match="SYMR_SIGNUP_MODE must be owner or invite"):
        app_module.create_app()


@pytest.mark.signup_check
def test_startup_accepts_invite_signup(monkeypatch):
    # source: accounts-AB2.md §7 / D11 -- invite mode is switched on
    monkeypatch.setattr(config, "SIGNUP_MODE", "invite")

    assert app_module.create_app() is not None


@pytest.mark.signup_check
def test_startup_accepts_owner_mode():
    # source: accounts-AB1.md D1 -- the positive control for the refusals above
    cfg = settings.Settings.from_config()
    assert cfg.signup_mode == "owner"
    cfg.check()


# -- Where Symr's values come from ------------------------------------------------------


def test_the_auth_settings_are_what_config_read_and_the_origin_is_the_spotify_one():
    # source: accounts-AB1.md §3.1 / D9 -- no SYMR_ORIGIN: the origin is
    # SPOTIFY_CANONICAL_ORIGIN, and each other value is config's, so an env var
    # that config reads reaches the auth layer.
    cfg = settings.Settings.from_config()
    assert cfg.origin == config.SPOTIFY_CANONICAL_ORIGIN
    assert cfg.db_path == config.AUTH_DB
    assert cfg.secret_key_file == config.AUTH_KEY_FILE
    assert cfg.mail_outbox == config.MAIL_OUTBOX
    assert cfg.dev_login_file == config.DEV_LOGIN_FILE
    assert cfg.mail_from == "symr@example.test"
    assert cfg.dev  # the suite runs the auth layer in dev mode


def test_changing_the_spotify_redirect_uri_changes_what_the_origin_check_accepts(monkeypatch):
    # source: accounts-AB1.md Tests -- "changing SPOTIFY_REDIRECT_URI changes what
    # the origin check accepts" (D9: AB4's move to symr.ca changes one value).
    monkeypatch.setattr(config, "SPOTIFY_CANONICAL_ORIGIN", "http://moved.example:9999")
    moved = app_module.create_app().test_client()

    new = moved.post("/forgot", data={"email": "a@b.cd"}, headers={"Origin": "http://moved.example:9999"})
    old = moved.post("/forgot", data={"email": "a@b.cd"}, headers={"Origin": "http://localhost:45660"})

    assert new.status_code != 403
    assert old.status_code == 403


def test_the_dev_defaults_never_apply_on_an_https_origin(monkeypatch):
    # source: accounts-AB1.md §3.1 / §5 -- a production container that lost its
    # env must not fall into dev mode (a mail outbox, a dev sign-in): the dev
    # paths default only on a plain-HTTP origin. So does the key file, or check()'s
    # "not set" refusal could never fire in production.
    import importlib

    import dotenv

    monkeypatch.setattr(dotenv, "load_dotenv", lambda *a, **k: None)
    monkeypatch.setenv("SPOTIFY_REDIRECT_URI", "https://symr.fmje.dev/callback")
    for name in ("SYMR_MAIL_OUTBOX", "SYMR_DEV_LOGIN_FILE", "SYMR_AUTH_DB", "SYMR_MAIL_FROM",
                 "SYMR_AUTH_KEY_FILE"):
        monkeypatch.delenv(name)
    try:
        reloaded = importlib.reload(config)
        assert reloaded.MAIL_OUTBOX is None and reloaded.DEV_LOGIN_FILE is None
        assert reloaded.AUTH_KEY_FILE is None
        # §3.1's table: auth.db beside symr.db (D5) and the one sender (D7), in
        # either mode.
        assert reloaded.AUTH_DB == os.path.join(os.path.dirname(reloaded.DB_PATH), "auth.db")
        assert reloaded.MAIL_FROM == "symr@fmje.dev"
        # ...and on a plain-HTTP origin they are set, so the check above can fail.
        monkeypatch.setenv("SPOTIFY_REDIRECT_URI", "http://127.0.0.1:45661/callback")
        reloaded = importlib.reload(config)
        assert reloaded.MAIL_OUTBOX == "data/auth-outbox"
        assert reloaded.DEV_LOGIN_FILE == "data/auth-dev-login"
        assert reloaded.AUTH_KEY_FILE == "data/auth-key"
    finally:
        monkeypatch.undo()
        importlib.reload(config)


# -- 40-day sign-ins (D4) -------------------------------------------------------------


@pytest.mark.parametrize("days, status", [(8, 200), (39, 200), (41, 401)])
def test_a_sign_in_lasts_forty_days(client, freezer, days, status):
    # source: accounts-AB1.md D4 / Tests -- "a sign-in last used 39 days ago is
    # accepted, 41 days refused -- a fixture at 8 days must pass, or the test can't
    # tell 40 from 7". Through create_app()'s own wiring, not a settings-level one.
    from datetime import timedelta

    freezer.tick(timedelta(days=days))

    assert client.get("/api/snapshot/status").status_code == status


def test_a_renewed_sign_in_cookie_is_set_for_forty_days_again(client, freezer):
    # source: accounts-AB1.md D4 -- "sliding (renewed on use, as flow-auth's
    # TOUCH_GAP already does)": the renewal's cookie carries the 40-day lifetime
    # too, or the browser drops a sign-in the server still honours.
    from datetime import timedelta

    freezer.tick(timedelta(days=8))  # past TOUCH_GAP, and past flow's own 7 days

    resp = client.get("/playlists")

    cookies = [h for h in resp.headers.getlist("Set-Cookie") if h.startswith("symr_session=")]
    assert len(cookies) == 1
    assert "Max-Age=3456000" in cookies[0]


def test_the_account_page_lists_a_sign_in_last_used_eight_days_ago(client, app):
    # source: accounts-AB1.md D4 -- a sign-in lasts 40 days, so one last used 8
    # days ago is still live and the account page must list it (with its Sign out),
    # or it can't be revoked from there. 8, not 39: it is what tells 40 from 7.
    from contextlib import closing

    from auth import accounts, store

    auth = app.extensions["auth"]
    with closing(store.connect(auth.settings.db_path)) as c:
        account_id = c.execute("SELECT id FROM auth_accounts").fetchone()[0]
        accounts.start_sign_in(c, account_id, "an older browser")
        other = c.execute("SELECT MAX(id) FROM auth_sign_ins").fetchone()[0]
        c.execute("UPDATE auth_sign_ins SET last_used_at = ? WHERE id = ?",
                  (store.later(-8 * 86400), other))

    page = client.get("/account").get_data(as_text=True)

    assert f'action="/account/sign-ins/{other}/revoke"' in page


# -- The canonical host (§4.2) -----------------------------------------------------------


@pytest.mark.parametrize("path", ["/login", "/spotify/login"])
def test_the_sign_in_pages_redirect_once_onto_the_canonical_host_keeping_path_and_query(
    anon_client, path
):
    # source: accounts-AB1.md §4.2 / Tests -- "GET /login and /spotify/login on a
    # non-canonical hostname redirect once to the canonical origin with path and
    # query kept". The sign-in cookie is per host, and the origin check compares
    # against the canonical origin.
    resp = anon_client.get(f"{path}?next=/playlists&x=1", base_url="http://127.0.0.1:45660")

    assert resp.status_code == 302
    target = urlsplit(resp.headers["Location"])
    assert f"{target.scheme}://{target.netloc}" == config.SPOTIFY_CANONICAL_ORIGIN
    assert target.path == path
    assert parse_qs(target.query) == {"next": ["/playlists"], "x": ["1"], "canonical": ["1"]}


def test_a_different_port_alone_does_not_redirect(anon_client):
    # source: accounts-AB1.md §4.2 / Tests -- "a different port alone does not
    # redirect (T §1.3)": hostname only, or fe-pro loops forever behind Caddy.
    resp = anon_client.get("/login", base_url="http://localhost:9999")

    assert resp.status_code == 200


def test_a_post_to_the_sign_in_is_never_redirected_onto_the_canonical_host(anon_client):
    # source: accounts-AB1.md §4.2 -- the hook covers "GET /login and GET
    # /spotify/login" only. A redirect answers a POST with a GET and loses the
    # form, so a sign-in posted from another host would silently go nowhere.
    resp = anon_client.post(
        "/login", data={"email": "a@b.cd", "password": "x"}, base_url="http://127.0.0.1:45660",
        headers={"Origin": config.SPOTIFY_CANONICAL_ORIGIN},
    )

    assert resp.status_code == 401  # the sign-in's own "wrong email or password"


def test_the_canonical_marker_stops_a_second_hop(anon_client):
    # source: accounts-AB1.md §4.2 / Tests -- "canonical=1 stops a second hop"
    resp = anon_client.get("/login?canonical=1", base_url="http://127.0.0.1:45660")

    assert resp.status_code == 200


def test_a_gated_page_on_the_wrong_host_still_ends_at_login(anon_client):
    # source: accounts-AB1.md §4.2 -- "a gated page on a non-canonical host has no
    # cookie, goes to /login, and lands on the canonical host": the gate answers
    # (a path-only redirect), the canonical-host hook does not touch a page.
    resp = anon_client.get("/playlists", headers=HTML, base_url="http://127.0.0.1:45660")

    assert resp.status_code == 303 and resp.headers["Location"] == "/login?next=/playlists"


# -- The auth pages' headers (§3.3) ---------------------------------------------------------


def _inline_script(html):
    return re.search(r"<script>(.*?)</script>", html, re.S).group(1)


def test_the_csp_admits_the_theme_script_by_the_hash_of_the_text_actually_rendered(anon_client):
    # source: accounts-AB1.md §3.3 / Tests -- "the CSP admits the theme script's
    # actual hash (the hash of the text the shell renders, so editing the script
    # without the hash fails) and font-src 'self', and never 'unsafe-inline'".
    resp = anon_client.get("/login")
    csp = resp.headers["Content-Security-Policy"]
    script = _inline_script(resp.get_data(as_text=True))
    digest = base64.b64encode(hashlib.sha256(script.encode()).digest()).decode()

    assert f"'sha256-{digest}'" in csp
    assert "localStorage" in script  # the text hashed is the theme script, not another
    assert "font-src 'self'" in csp
    assert "unsafe-inline" not in csp
    assert "default-src 'none'" in csp


def test_the_auth_pages_and_the_site_render_the_same_theme_script(anon_client, client):
    # source: accounts-AB1.md §3.3 -- "the same no-flash inline <head> script as
    # templates/base.html (one source, both templates render it)"
    auth_page = anon_client.get("/login").get_data(as_text=True)
    site_page = client.get("/playlists").get_data(as_text=True)

    assert _inline_script(auth_page) == _inline_script(site_page)


def test_the_auth_pages_carry_no_site_navbar(anon_client):
    # source: accounts-AB1.md §3.3 -- "no navbar, no search, no scoring banner"
    page = anon_client.get("/login").get_data(as_text=True)

    assert 'id="navbar"' not in page and "nav-search" not in page


def test_the_site_pages_get_the_app_wide_pair_and_no_csp(client):
    # source: accounts-AB1.md §3.3 -- "The site's own pages keep no CSP (unchanged);
    # they gain nosniff and Referrer-Policy: same-origin"
    resp = client.get("/playlists")

    assert resp.headers["X-Content-Type-Options"] == "nosniff"
    assert resp.headers["Referrer-Policy"] == "same-origin"
    assert "Content-Security-Policy" not in resp.headers


# -- The account menu (D6) -----------------------------------------------------------------


def test_the_account_menu_signs_out_the_current_sign_in(client, conn):
    # source: accounts-AB1.md §4.6 / Tests -- "The account menu renders for a
    # signed-in account and posts Sign out to the current sign-in's revoke route;
    # signing out then makes the next page request redirect to /login."
    import sqlite3

    auth_db = sqlite3.connect(config.AUTH_DB)
    ids = [r[0] for r in auth_db.execute("SELECT id FROM auth_sign_ins")]
    auth_db.close()
    assert len(ids) == 1
    page = client.get("/playlists").get_data(as_text=True)

    assert 'href="/account"' in page
    form = f'action="/account/sign-ins/{ids[0]}/revoke"'
    assert form in page

    out = client.post(f"/account/sign-ins/{ids[0]}/revoke")
    assert out.status_code == 303 and out.headers["Location"].startswith("/login")

    after = client.get("/playlists", headers=HTML)
    assert after.status_code == 303 and after.headers["Location"] == "/login?next=/playlists"


def test_the_dev_sign_in_gets_a_label_and_no_account_menu(app):
    # source: accounts-AB1.md §4.6 -- "With the dev sign-in (dev checkout only) the
    # icon shows a plain dev label instead, since /account refuses it."; home-new-look-F.md
    # §5.4 -- "The dev sign-in keeps its admin and dev links" in the account menu
    from conftest import _browser

    dev = _browser(app)
    secret = open(config.DEV_LOGIN_FILE).read().strip()
    assert dev.post("/dev-login", data={"secret": secret}).status_code == 200

    page = dev.get("/playlists").get_data(as_text=True)

    assert '<a class="menu-item" href="/dev-login">dev</a>' in page
    assert 'href="/account"' not in page
    assert "/revoke" not in page


def test_a_strangers_error_page_carries_no_account_menu(anon_client):
    # source: accounts-AB1.md §4.6 -- the menu is "shown for a signed-in account".
    # A missing file under the public /static/ is the one way a stranger gets the
    # site's own shell (error.html extends base.html), so it is what can show it.
    resp = anon_client.get("/static/no-such-file.css", headers=HTML)
    page = resp.get_data(as_text=True)

    assert resp.status_code == 404 and 'id="navbar"' in page
    assert "nav-account" not in page and 'href="/account"' not in page


# -- AE1 §8: the account pages wear the app's navbar -------------------------


ACCOUNT_PAGES = ("/account", "/account/keys", "/account/password", "/account/totp", "/account/fresh")


def test_the_account_pages_render_the_navbar_and_the_sign_in_pages_do_not(client, anon_client):
    # source: everyone-settings-AE1.md §8 -- /account, /account/keys and the
    # signed-in steps render inside the app shell with navbar and theme; sign-in,
    # sign-up, recovery and reset keep the bare shell, nobody being signed in.
    for path in ACCOUNT_PAGES:
        response = client.get(path)
        body = response.get_data(as_text=True)
        assert response.status_code == 200, path
        assert 'id="navbar"' in body and 'id="theme-toggle"' in body, path
        assert "js/theme.js" in body and "bootstrap.bundle.min.js" in body, path

    for path in ("/login", "/forgot", "/signup"):
        body = anon_client.get(path).get_data(as_text=True)
        assert 'id="navbar"' not in body, path


def test_the_account_pages_keep_the_auth_layers_csp_and_load_nothing_it_forbids(client):
    # source: everyone-settings-AE1.md §8 -- the pages keep PAGE_HEADERS' CSP, so
    # everything the navbar brings must satisfy it: no inline script beyond the
    # one hashed theme script, no inline style, nothing off-site.
    import re

    from auth import gate

    for path in ACCOUNT_PAGES:
        response = client.get(path)
        body = response.get_data(as_text=True)
        assert response.headers["Content-Security-Policy"] == gate.PAGE_HEADERS["Content-Security-Policy"], path
        inline = re.findall(r"<script(?![^>]*\bsrc=)[^>]*>", body)
        assert len(inline) == 1, (path, inline)
        assert " style=" not in body and "<style" not in body, path
        assert not re.findall(r'(?:src|href)="https?://', body), path
        # The search box's dropdown draws off-site covers, which img-src forbids.
        assert 'id="nav-search-form"' not in body, path
