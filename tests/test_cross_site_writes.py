"""The origin check on every state-changing request (docs/specs/accounts-AB1.md
§4.4), which replaced docs/specs/cross-site-writes.md's hook.

Every rejection asserts the side effect did not happen, and every pass asserts
the handler actually ran -- a status code alone cannot tell a working check
from a missing one. The spy on `roundtrip.start` is the one that matters most:
that endpoint starts the only job that writes to the real Spotify library.

The `client` fixture sends the canonical Origin by default, as a browser does
on a form post, so a test of what happens *without* it removes it first.
"""

import pytest

import app as app_module
import config
import generations
import roundtrip
import scoring

ROUNDTRIP_START = "/api/roundtrip/start"
ORIGIN = config.SPOTIFY_CANONICAL_ORIGIN  # http://localhost:45660 under test
REFUSED = {"error": "forbidden"}


@pytest.fixture
def starts(monkeypatch):
    """Records every roundtrip.start() call instead of starting the job."""
    calls = []

    def _spy(**kwargs):
        calls.append(kwargs)
        return True

    monkeypatch.setattr(roundtrip, "start", _spy)
    return calls


@pytest.fixture
def confirms(monkeypatch):
    """Records every generations.confirm_generation() call, and keeps the
    route's inline recompute out of it."""
    calls = []
    monkeypatch.setattr(
        generations, "confirm_generation", lambda conn, playlist_id: calls.append(playlist_id)
    )
    monkeypatch.setattr(scoring, "recompute", lambda conn: None)
    return calls


def _refused(resp):
    return resp.status_code == 403 and resp.get_json() == REFUSED


def _without_origin(client):
    client.environ_base.pop("HTTP_ORIGIN")
    return client


# -- Origin, when present, must equal the configured origin exactly --------------


def test_the_configured_origin_passes_and_the_handler_runs(client, starts, advanced_on):
    # source: accounts-AB1.md §4.4 -- "Origin, when present, must equal the
    # configured origin exactly". The handler must actually run.
    resp = client.post(ROUNDTRIP_START, headers={"Origin": ORIGIN})

    assert resp.get_json() == {"started": True}
    assert starts == [{"reconcile_only": False}]


def test_the_right_host_with_the_wrong_scheme_is_refused(client, starts):
    # source: accounts-AB1.md §4.4 / Tests -- "with the right host but the wrong
    # scheme is refused" (replaces cross-site-writes §2.3's scheme-blind match,
    # which passed this). Derived from the configured origin, so a change of
    # SPOTIFY_REDIRECT_URI's scheme keeps this test meaning the same thing.
    other_scheme = "https://" + ORIGIN.split("://")[1]
    resp = client.post(ROUNDTRIP_START, headers={"Origin": other_scheme})

    assert _refused(resp)
    assert starts == []


@pytest.mark.parametrize(
    "origin",
    [
        "https://evil.example",
        # A sibling under the same registrable domain is still another origin.
        "https://other.fmje.dev",
        # The same host on another port.
        "http://localhost:8080",
        "null",
        # Does not parse at all: a 403, never a 500.
        "http://[::1",
    ],
)
def test_any_other_origin_is_refused(client, starts, origin):
    # source: accounts-AB1.md §4.4 -- anything but the configured origin
    resp = client.post(ROUNDTRIP_START, headers={"Origin": origin})

    assert _refused(resp)
    assert starts == []


def test_a_foreign_origin_is_refused_whatever_sec_fetch_site_says(client, starts):
    # source: accounts-AB1.md §4.4 -- when Origin is present it decides alone
    # (cross-site-writes §2.2's "Sec-Fetch-Site decides alone" is replaced). An
    # implementation that lets same-origin Fetch Metadata win passes this.
    resp = client.post(
        ROUNDTRIP_START,
        headers={"Sec-Fetch-Site": "same-origin", "Origin": "https://evil.example"},
    )

    assert _refused(resp)
    assert starts == []


# -- With no Origin, only Sec-Fetch-Site: same-origin passes ----------------------


def test_same_origin_fetch_metadata_passes_without_an_origin(client, starts, advanced_on):
    # source: accounts-AB1.md §4.4 / Tests -- "same-origin passes"
    resp = _without_origin(client).post(ROUNDTRIP_START, headers={"Sec-Fetch-Site": "same-origin"})

    assert resp.get_json() == {"started": True}
    assert starts == [{"reconcile_only": False}]


@pytest.mark.parametrize("value", ["none", "same-site", "cross-site", ""])
def test_any_other_fetch_metadata_is_refused_without_an_origin(client, starts, value):
    # source: accounts-AB1.md §4.4 / Tests -- "`Sec-Fetch-Site: none` is
    # refused" (replaces cross-site-writes §2.2, which passed it); same-site and
    # an empty header are refused too.
    resp = _without_origin(client).post(ROUNDTRIP_START, headers={"Sec-Fetch-Site": value})

    assert _refused(resp)
    assert starts == []


def test_neither_header_is_refused(client, starts):
    # source: accounts-AB1.md §4.3 / §4.4 -- "neither header no longer passes"
    # (replaces cross-site-writes §2.4): curl or a script is not a browser page.
    resp = _without_origin(client).post(ROUNDTRIP_START)

    assert _refused(resp)
    assert starts == []


def test_a_cross_site_delete_leaves_the_row_in_place(client, conn):
    # source: accounts-AB1.md §4.4 -- everything but GET/HEAD/OPTIONS is
    # checked, not just POST. An implementation guarding only POST lets this
    # DELETE through.
    label_id = client.post("/api/label", json={"text": "keep me", "x": 1, "y": 2}).get_json()["id"]

    resp = client.delete(f"/api/label/{label_id}", headers={"Origin": "https://evil.example"})

    assert _refused(resp)
    assert conn.execute("SELECT text FROM label WHERE id = ?", (label_id,)).fetchone()[0] == "keep me"


def test_a_cross_site_form_post_is_refused_and_confirms_nothing(client, confirms):
    # source: accounts-AB1.md §4.4 -- the gate answers 403 for a page's form
    # post too (JSON: the gate has no error page), and the generation is never confirmed.
    resp = client.post(
        "/generations/confirm",
        data={"playlist_id": "p1", "decision": "yes", "return_to": "generations_page"},
        headers={"Origin": "https://evil.example"},
    )

    assert _refused(resp)
    assert confirms == []


def test_a_same_origin_form_post_still_confirms(client, confirms):
    # source: accounts-AB1.md §4.4 -- the plain HTML form POST from Symr's own
    # page must keep working.
    resp = client.post(
        "/generations/confirm",
        data={"playlist_id": "p1", "decision": "yes", "return_to": "generations_page"},
        headers={"Origin": ORIGIN},
    )

    assert resp.status_code == 302
    assert resp.headers["Location"].endswith("/generations")
    assert confirms == ["p1"]


# -- What is not checked, and who is ----------------------------------------------


def test_cross_site_reads_pass(client, starts, advanced_on):
    # source: accounts-AB1.md §4.4 -- GET, HEAD and OPTIONS are never refused.
    # An implementation checking every method refuses these.
    got = client.get("/api/roundtrip/status", headers={"Sec-Fetch-Site": "cross-site"})
    head = client.head("/api/roundtrip/status", headers={"Origin": "https://evil.example"})
    options = client.options(ROUNDTRIP_START, headers={"Origin": "https://evil.example"})

    assert got.status_code == 200 and got.get_json()["active_job"] is None
    assert head.status_code == 200
    assert options.status_code == 200
    assert "POST" in options.headers["Allow"]
    assert starts == []


def test_a_signed_out_browser_is_refused_too(anon_client):
    # source: accounts-AB1.md §4.4 -- the check covers a write "signed in or not"
    # (sign-in CSRF): a foreign page may not post a sign-in either.
    resp = anon_client.post(
        "/login", data={"email": "a@b.cd", "password": "x"}, headers={"Origin": "https://evil.example"}
    )

    assert _refused(resp)


@pytest.mark.parametrize("path", ["/api/no-such-route", "/api/roundtrip/status"])
def test_a_cross_site_write_to_no_route_or_a_get_only_route_is_403(client, path):
    # source: accounts-AB1.md §4.1 -- the gate runs before routing raises its
    # 404/405, so a cross-site write is a 403 whatever it targets. An
    # implementation skipping requests with no matched endpoint answers 404 / 405.
    resp = client.post(path, headers={"Origin": "https://evil.example"})

    assert _refused(resp)


def test_a_refused_request_never_reaches_the_spotify_guard_or_the_score_backstop(
    client, starts, monkeypatch
):
    # source: accounts-AB1.md §5 -- "Nothing reaches Spotify for a request nobody
    # signed in for": the gate runs before require_spotify (whose
    # get_spotify_client() can fire a token-refresh POST) and before
    # refresh_scores (ensure_fresh can enqueue a recompute). With the gate placed
    # after either, the matching spy records a call.
    client_calls, fresh_calls = [], []

    def _no_token():
        client_calls.append(True)
        return None

    monkeypatch.setattr(app_module, "get_spotify_client", _no_token)
    monkeypatch.setattr(scoring, "ensure_fresh", lambda: fresh_calls.append(True))

    resp = client.post(ROUNDTRIP_START, headers={"Origin": "https://evil.example"})

    assert _refused(resp)
    assert client_calls == []
    assert fresh_calls == []
    assert starts == []


def test_the_auth_origin_is_the_spotify_canonical_origin(app):
    # source: accounts-AB1.md D9 -- the origin is derived from SPOTIFY_REDIRECT_URI,
    # not a second setting, so changing one changes what the origin check accepts.
    assert app.extensions["auth"].origin == config.SPOTIFY_CANONICAL_ORIGIN
    assert config.SPOTIFY_CANONICAL_ORIGIN == "http://localhost:45660"
