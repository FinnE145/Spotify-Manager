"""Per-account v1 API keys (docs/specs/accounts-AB3.md): v1 closed to strangers, what
a key may and may not do, the cookie's rules on v1, and a key's life through the
real account page.

The shape of most of these: the fixture is one a wrong implementation would pass
for the wrong reason -- a read-only key whose write would also succeed, a request
whose refusal would equally be a 404, an anonymous call that would have caused a
write if it had got through.
"""

import json
import os
import re
from contextlib import closing
from datetime import timedelta

import pytest

import app as app_module
import config
import conftest
import entities
import resources
import routes_catalog
from api_lib import build
from auth import accounts, api_keys, gate, keys, store
from auth_helpers import outbox_mails
from builders import make_generation, make_playlist, make_track
from conftest import bearer, make_api_key
from fakes import spotify_album, spotify_artist, spotify_track
from test_routes import corpus, stub_jobs  # noqa: F401  -- fixtures, used by name

A = conftest.TEST_ACCOUNT_ID
UNAUTHENTICATED = {"error": "unauthenticated"}
FORBIDDEN = {"error": "forbidden"}
CROSS_SITE = {"Sec-Fetch-Site": "cross-site"}
SAME_ORIGIN = {"Sec-Fetch-Site": "same-origin"}

# Answered without credentials by design; a key on these is just a visitor.
_PUBLIC_EXACT = {"/health", "/login", "/forgot", "/signup", "/dev-login"}
_PUBLIC_PREFIXES = ("/login/", "/reset/", "/static/", "/auth/static/", "/signup/")


def _public(path):
    return path in _PUBLIC_EXACT or path.startswith(_PUBLIC_PREFIXES)


def _is_v1(path):
    return path == "/api/v1" or path.startswith("/api/v1/")


def _auth_db_bytes(app):
    path = app.extensions["auth"].settings.db_path
    blobs = []
    for suffix in ("", "-wal", "-journal"):
        if os.path.exists(path + suffix):
            with open(path + suffix, "rb") as fh:
                blobs.append(fh.read())
    return b"".join(blobs)


def _key_rows(app):
    with closing(store.connect(app.extensions["auth"].settings.db_path)) as c:
        return [dict(r) for r in c.execute("SELECT * FROM auth_api_keys ORDER BY id")]


def _second_account(app):
    with closing(store.connect(app.extensions["auth"].settings.db_path)) as c:
        account_id = store.create_account(
            c, "b@example.test", "b@example.test",
            accounts.hash_password("another long passphrase"), accounts.new_passkey_handle())
    assert account_id == 2
    return account_id


# -- v1 is closed ----------------------------------------------------------------------------


def test_every_v1_route_the_index_and_an_unknown_v1_path_are_401_without_credentials(
    anon_client, admin_account, corpus, conn, stub_jobs  # noqa: F811
):
    # source: accounts-AB3.md Tests -- "every v1 route in routes_catalog.py, the index and an
    # unknown /api/v1/nope answer 401 {"error": "unauthenticated"} with no credentials"
    seen = 0
    for case in routes_catalog.cases_for(conn):
        if _is_v1(case.path.split("?")[0]):
            resp = routes_catalog.issue(anon_client, case)
            assert (resp.status_code, resp.get_json()) == (401, UNAUTHENTICATED), case.slug
            seen += 1
    assert seen > 25
    for path in ("/api/v1", "/api/v1/", "/api/v1/nope", "/api/v1/nope/deeper"):
        resp = anon_client.get(path, headers={"Accept": "text/html"})
        assert (resp.status_code, resp.get_json()) == (401, UNAUTHENTICATED), path


def test_an_unauthenticated_v1_call_causes_nothing(app, anon_client, admin_account, conn, fake_spotify,
                                                   recompute_calls, build_calls, monkeypatch):
    # source: accounts-AB3.md §8 / Tests -- a v1 request without valid credentials causes no
    # Spotify request, no database write, no recompute or rebuild
    make_track(conn, "t-loose", name="Loose", artists=[])  # no group yet: a catch-up would write
    conn.commit()
    asked = []
    for module in (app_module, resources, entities):
        monkeypatch.setattr(module, "get_spotify_client", lambda account_id=None: asked.append(1))
    counts = "SELECT (SELECT COUNT(*) FROM track_group), (SELECT COUNT(*) FROM wanted_uri), " \
             "(SELECT COUNT(*) FROM api_request)"
    before = tuple(conn.execute(counts).fetchone())

    anon_client.get("/api/v1/tracks")
    anon_client.get("/api/v1/albums/al-x?spotify_request=1&queue_unowned=1")
    anon_client.patch("/api/v1/playlists/pl-1", json={"excluded": True})
    anon_client.post("/api/v1/generations/pending/confirm", json={"playlist_id": "x"})

    assert asked == [] and fake_spotify.calls == []
    assert recompute_calls == [] and build_calls == []
    assert tuple(conn.execute(counts).fetchone()) == before
    # The fixture is live: the same catch-up does write once someone is let in.
    conftest_key = bearer(make_api_key(app, A))
    anon_client.get("/api/v1/tracks", headers=conftest_key)
    assert conn.execute("SELECT COUNT(*) FROM track_group").fetchone()[0] > before[0]


def test_unknown_revoked_expired_and_malformed_keys_are_the_same_401(app, anon_client, admin_account, freezer):
    # source: accounts-AB3.md §3 / Tests -- "unknown, revoked and expired keys are
    # indistinguishable: same status and body; a malformed header likewise"
    revoked = make_api_key(app, A, name="revoked")
    expired = make_api_key(app, A, name="expired", days=1)
    with closing(store.connect(app.extensions["auth"].settings.db_path)) as c:
        assert api_keys.revoke_key(c, A, _key_rows(app)[0]["id"])
    freezer.tick(timedelta(days=2))
    unknown = api_keys.KEY_PREFIX + keys.new_token()

    answers = []
    for header in (f"Bearer {unknown}", f"Bearer {revoked}", f"Bearer {expired}", "Bearer",
                   "Bearer ", "Basic abc", "bearer", f"Token {unknown}", "Bearer symr_"):
        resp = anon_client.get("/api/v1/tracks", headers={"Authorization": header})
        answers.append((resp.status_code, resp.get_data()))
    assert len(set(answers)) == 1  # one status, one body, whichever way it was wrong
    assert json.loads(answers[0][1]) == UNAUTHENTICATED and answers[0][0] == 401


def test_a_bad_key_beside_a_valid_cookie_is_401(client):
    # source: accounts-AB3.md §5 / CLAUDE.md Auth -- "A request with an Authorization header is
    # decided by it alone, never by a cookie"
    assert client.get("/api/v1/tracks").status_code == 200
    resp = client.get("/api/v1/tracks", headers={"Authorization": "Bearer symr_nope"})
    assert (resp.status_code, resp.get_json()) == (401, UNAUTHENTICATED)


def test_the_valid_key_works_and_acts_for_its_account(app, anon_client, admin_account, conn):
    # source: accounts-AB3.md §1 -- a v1 request is answered for an API key
    resp = anon_client.get("/api/v1/status", headers=bearer(make_api_key(app, A)))
    assert resp.status_code == 200 and "spotify_authenticated" in resp.get_json()


# -- a key reaches only v1 (D4) ---------------------------------------------------------------


def test_a_key_is_403_on_every_route_outside_v1_and_on_an_unknown_path(
    app, anon_client, admin_account, corpus, conn, stub_jobs  # noqa: F811
):
    # source: accounts-AB3.md D4 / Tests -- "a valid key on every non-v1 route of
    # routes_catalog.py (pages, internal /api/*, /account, /account/keys, /settings) and on an
    # unknown path is 403, before routing"
    key = bearer(make_api_key(app, A, write=True, spend=True))
    seen = set()
    for case in routes_catalog.cases_for(conn):
        path = case.path.split("?")[0]
        if _is_v1(path) or _public(path):
            continue
        resp = routes_catalog.issue(anon_client, case, headers=key)
        assert (resp.status_code, resp.get_json(silent=True)) == (403, FORBIDDEN), case.slug
        seen.add(path)
    assert {"/", "/settings", "/account", "/account/keys", "/api/snapshot/status"} <= seen
    for path in ("/no/such/page", "/api/no/such", "/api/v1x", "/api/v10/tracks", "/api/v1.json"):
        resp = anon_client.get(path, headers=key)
        assert (resp.status_code, resp.get_json(silent=True)) == (403, FORBIDDEN), path
    assert anon_client.get("/api/v1/tracks", headers=key).status_code == 200
    # The bare prefix is v1 too: Flask's own redirect to the index, not the gate's 403.
    assert anon_client.get("/api/v1", headers=key).status_code == 308


def test_a_key_cannot_make_list_or_revoke_keys(app, anon_client, admin_account):
    # source: accounts-AB3.md D3 -- "a key can never make, list or revoke keys"
    key = bearer(make_api_key(app, A, write=True, spend=True))
    victim = make_api_key(app, A, name="victim")
    victim_id = _key_rows(app)[1]["id"]

    assert anon_client.get("/account/keys", headers=key).status_code == 403
    assert anon_client.post("/account/keys", headers=key,
                            data={"name": "n", "access": "write", "expiry": "never"}).status_code == 403
    assert anon_client.post(f"/account/keys/{victim_id}/revoke", headers=key).status_code == 403
    assert len(_key_rows(app)) == 2 and _key_rows(app)[1]["revoked_at"] is None
    assert anon_client.get("/api/v1/tracks", headers=bearer(victim)).status_code == 200


# -- the permission check (§4) ----------------------------------------------------------------


@pytest.mark.parametrize("kind, write, spend, expected", [
    ("key", False, False, (True, False, False)),
    ("key", True, False, (True, True, False)),
    ("key", False, True, (True, False, True)),
    ("key", True, True, (True, True, True)),
    ("user", None, None, (True, True, True)),
    ("dev", None, None, (True, True, True)),
    ("machine", None, None, (False, False, False)),
])
def test_permits_is_the_spec_table(kind, write, spend, expected):
    # source: accounts-AB3.md §4 -- the table, written out: (kind, can_write, can_spend) -> (read, write, spend)
    extra = api_keys.Key(1, "k", write, spend) if kind == "key" else None
    who = gate.Principal(kind, account_id=1, extra=extra)
    assert tuple(api_keys.permits(who, need) for need in ("read", "write", "spend")) == expected


def test_permits_refuses_nobody_and_an_unknown_need():
    # source: accounts-AB3.md §4 -- "anything else: no, no, no"
    assert [api_keys.permits(None, need) for need in ("read", "write", "spend")] == [False] * 3
    with pytest.raises(ValueError):
        api_keys.permits(gate.Principal("user", account_id=1), "admin")


def _exclude(conn):
    make_playlist(conn, "pl-1", "One")

    def probe(c):
        return c.execute("SELECT excluded FROM snapshot WHERE playlist_id = 'pl-1'").fetchone()[0]
    return "PATCH", "/api/v1/playlists/pl-1", {"json": {"excluded": True}}, probe


def _confirm(conn):
    make_generation(conn, 37)
    make_playlist(conn, "pl-new", "v38.0.0")
    return ("POST", "/api/v1/generations/pending/confirm", {"json": {"playlist_id": "pl-new"}},
            lambda c: c.execute("SELECT COUNT(*) FROM generation").fetchone()[0])


def _decline(conn):
    make_generation(conn, 37)
    make_playlist(conn, "pl-new", "v38.0.0")
    return ("POST", "/api/v1/generations/pending/decline", {"json": {"playlist_id": "pl-new"}},
            lambda c: c.execute("SELECT generation_declined FROM snapshot "
                                "WHERE playlist_id = 'pl-new'").fetchone()[0])


def _pin(conn):
    lib = build(conn)
    zeb = lib["groups"]["zeb"]["song"]
    return ("PUT", f"/api/v1/songs/{zeb}/representative", {"json": {"track_id": "t-zeb-live"}},
            lambda c: c.execute("SELECT representative_track_id FROM canonical_group WHERE id = ?",
                                (zeb,)).fetchone()[0])


def _queue(conn):
    build(conn)
    items = [{"id": "t-unowned", "name": "Not Mine", "uri": "spotify:track:t-unowned",
              "duration_ms": 1000, "track_number": 1, "disc_number": 1}]
    conn.execute("UPDATE album SET tracklist_json = ?, tracklist_pulled_at = '2026-01-01T00:00:00Z' "
                 "WHERE album_id = 'al-z'", (json.dumps(items),))
    conn.commit()
    return ("GET", "/api/v1/albums/al-z?queue_unowned=1", {},
            lambda c: c.execute("SELECT COUNT(*) FROM wanted_uri").fetchone()[0])


@pytest.mark.parametrize("setup", [_exclude, _confirm, _decline, _pin, _queue])
def test_a_read_only_key_changes_nothing_and_a_read_write_key_does(app, anon_client, admin_account, conn, setup):
    # source: accounts-AB3.md D1 / Tests -- "a read-only key gets 403 key_read_only on each of
    # the three writes and on queue_unowned=1, and the database is unchanged; a
    # read-and-write key succeeds at each"
    method, path, kwargs, probe = setup(conn)
    before = probe(conn)
    read_only = bearer(make_api_key(app, A, name="ro"))
    read_write = bearer(make_api_key(app, A, name="rw", write=True))

    refused = anon_client.open(path, method=method, headers=read_only, **kwargs)

    assert refused.status_code == 403
    assert refused.get_json()["error"] == "key_read_only"
    assert probe(conn) == before
    done = anon_client.open(path, method=method, headers=read_write, **kwargs)
    assert done.status_code == 200
    assert probe(conn) != before  # the probe can see the write, so the refusal above was real


def test_a_write_key_without_the_spotify_switch_is_not_thereby_allowed_to_spend(
    app, anon_client, admin_account, conn, fake_spotify
):
    # source: accounts-AB3.md D1 -- the two permissions are separate
    build(conn)
    key = bearer(make_api_key(app, A, write=True))
    resp = anon_client.get("/api/v1/albums/al-z?spotify_request=1", headers=key)
    assert resp.status_code == 403 and resp.get_json()["error"] == "key_cannot_spend"
    assert fake_spotify.calls == []


@pytest.mark.parametrize("path", ["/api/v1/albums/al-z", "/api/v1/artists/ar-alpha"])
def test_a_key_without_the_switch_cannot_spend_and_one_with_it_fetches_once(
    app, anon_client, admin_account, conn, fake_spotify, path
):
    # source: accounts-AB3.md D1 / Tests -- "a key without the switch gets 403 key_cannot_spend
    # on spotify_request=1 for album and artist and the fetch is not called; with the switch it
    # fetches once"
    build(conn)
    fake_spotify.add_album(spotify_album("al-z", tracks={"items": [spotify_track("t-zeb")], "next": None}))
    fake_spotify.add_artist(spotify_artist("ar-alpha", images=[{"url": "big", "width": 1, "height": 1}]))
    plain = bearer(make_api_key(app, A, name="plain"))
    spender = bearer(make_api_key(app, A, name="spender", spend=True))

    refused = anon_client.get(path + "?spotify_request=1", headers=plain)
    assert refused.status_code == 403 and refused.get_json()["error"] == "key_cannot_spend"
    assert fake_spotify.calls == []

    allowed = anon_client.get(path + "?spotify_request=1", headers=spender)
    assert allowed.status_code == 200
    assert len(fake_spotify.calls) == 1


def test_a_malformed_spotify_request_value_is_still_the_400(app, anon_client, admin_account, conn, fake_spotify):
    # source: accounts-AB3.md §4 -- "checked right after parse_args (so a malformed value is
    # still the 400 Z1 documents)": a key that may not spend gets the 400, not the 403
    build(conn)
    key = bearer(make_api_key(app, A))
    resp = anon_client.get("/api/v1/albums/al-z?spotify_request=maybe", headers=key)
    assert resp.status_code == 400 and resp.get_json()["error"] == "invalid_parameter"
    assert fake_spotify.calls == []


def test_with_both_options_spend_is_asked_first(app, anon_client, admin_account, conn):
    # source: accounts-AB3.md §4 -- "Both present: both checked, spend first"
    build(conn)
    neither = bearer(make_api_key(app, A, name="neither"))
    spend_only = bearer(make_api_key(app, A, name="s", spend=True))
    url = "/api/v1/albums/al-z?spotify_request=1&queue_unowned=1"
    assert anon_client.get(url, headers=neither).get_json()["error"] == "key_cannot_spend"
    assert anon_client.get(url, headers=spend_only).get_json()["error"] == "key_read_only"


def test_the_index_documents_the_header_the_permissions_and_the_three_refusals(app, anon_client, admin_account):
    # source: accounts-AB3.md §4 -- "The index gains a short authentication note: the header,
    # the two permissions and these three slugs"
    resp = anon_client.get("/api/v1/", headers=bearer(make_api_key(app, A)))
    note = resp.get_json()["authentication"]
    assert "Authorization: Bearer symr_" in note["header"]
    assert set(note["errors"]) == {"key_read_only", "key_cannot_spend", "cross_site_request"}
    assert set(note["permissions"]) == {"access", "spotify_requests"}


# -- the cookie (D5, D6) ----------------------------------------------------------------------


def test_a_signed_in_browser_reads_v1_and_makes_every_write(client, conn):
    # source: accounts-AB3.md D5 / Tests -- "a signed-in client reads v1 and makes the three writes"
    for setup in (_exclude, _confirm, _pin):
        method, path, kwargs, probe = setup(conn)
        before = probe(conn)
        resp = client.open(path, method=method, **kwargs)
        assert resp.status_code == 200, (path, resp.get_data(as_text=True))
        assert probe(conn) != before


@pytest.mark.parametrize("headers", [CROSS_SITE, {"Sec-Fetch-Site": "same-site"}, {}])
def test_a_cookie_may_not_spend_or_queue_from_anywhere_but_symrs_own_pages(
    client, conn, fake_spotify, headers
):
    # source: accounts-AB3.md D6 / Tests -- "spotify_request=1 / queue_unowned=1 with
    # Sec-Fetch-Site: cross-site, same-site or none at all is 403 cross_site_request with no
    # fetch and no queued row"
    _queue(conn)
    fake_spotify.add_album(spotify_album("al-z", tracks={"items": [spotify_track("t-zeb")], "next": None}))
    for query in ("spotify_request=1", "queue_unowned=1", "spotify_request=1&queue_unowned=1"):
        resp = client.get(f"/api/v1/albums/al-z?{query}", headers=headers)
        assert resp.status_code == 403, query
        assert resp.get_json()["error"] == "cross_site_request"
    assert client.get("/api/v1/artists/ar-alpha?spotify_request=1", headers=headers).status_code == 403
    assert fake_spotify.calls == []
    assert conn.execute("SELECT COUNT(*) FROM wanted_uri").fetchone()[0] == 0


@pytest.mark.parametrize("site", ["same-origin", "none"])
def test_a_cookie_may_spend_and_queue_from_its_own_pages_or_the_address_bar(
    client, conn, fake_spotify, site
):
    # source: accounts-AB3.md D6 -- "answered only when Sec-Fetch-Site is same-origin or none"
    _queue(conn)
    fake_spotify.add_album(spotify_album("al-z", tracks={"items": [spotify_track("t-zeb")], "next": None}))
    resp = client.get("/api/v1/albums/al-z?spotify_request=1&queue_unowned=1",
                      headers={"Sec-Fetch-Site": site})
    assert resp.status_code == 200
    assert len(fake_spotify.calls) == 1


def test_a_plain_cookie_read_needs_no_fetch_metadata(client):
    # source: accounts-AB3.md D6 -- only the two options that act on a GET are guarded
    assert client.get("/api/v1/tracks", headers=CROSS_SITE).status_code == 200


def test_a_key_needs_no_fetch_metadata_to_spend(app, anon_client, admin_account, conn, fake_spotify):
    # source: accounts-AB3.md D6 -- "A key needs no such check (no ambient credential)"
    build(conn)
    fake_spotify.add_album(spotify_album("al-z", tracks={"items": [spotify_track("t-zeb")], "next": None}))
    key = bearer(make_api_key(app, A, spend=True))
    resp = anon_client.get("/api/v1/albums/al-z?spotify_request=1", headers={**key, **CROSS_SITE})
    assert resp.status_code == 200
    assert len(fake_spotify.calls) == 1


# -- a key's life, through the real page ------------------------------------------------------


def _make(client, **fields):
    form = {"name": "desk-music", "access": "read", "expiry": "never", **fields}
    return client.post("/account/keys", data={k: v for k, v in form.items() if v is not None})


def test_making_a_key_needs_a_fresh_second_factor_and_writes_nothing_without_one(app, client, freezer):
    # source: accounts-AB3.md §3 / Tests -- "a sign-in without a fresh second factor is sent to
    # the fresh check and no row is written"
    freezer.tick(timedelta(minutes=16))
    page = client.get("/account/keys")
    made = _make(client)
    for resp in (page, made):
        assert resp.status_code == 303
        assert resp.headers["Location"] == "/account/fresh?next=/account/keys"
    assert _key_rows(app) == []


def test_a_made_key_is_shown_once_stored_hashed_and_announced_by_mail(app, client):
    # source: accounts-AB3.md §3 / Tests -- "the made key is shown once, a second GET
    # /account/keys doesn't contain it, and its raw value appears nowhere in auth.db's bytes;
    # the security email is in the outbox"
    resp = _make(client, name="desk-music", spend="1")
    assert resp.status_code == 200
    body = resp.get_data(as_text=True)
    raw = re.search(r"<code[^>]*>(symr_[A-Za-z0-9_-]{43})</code>", body).group(1)
    assert resp.headers["Cache-Control"] == "no-store, no-transform"

    assert raw not in client.get("/account/keys").get_data(as_text=True)
    assert raw.encode() not in _auth_db_bytes(app)
    assert keys.digest(raw).encode() in _auth_db_bytes(app)
    (row,) = _key_rows(app)
    assert (row["name"], row["can_write"], row["can_spend"], row["expires_at"], row["account_id"]) == (
        "desk-music", 0, 1, None, A)
    mails = outbox_mails(config.MAIL_OUTBOX)
    assert [m[1] for m in mails] == ["Symr security"]
    assert "An API key was made: desk-music" in mails[0][2]
    assert raw not in mails[0][2]


def test_the_made_key_works_and_has_exactly_what_the_form_chose(app, client, anon_client):
    # source: accounts-AB3.md §6 -- name, access, the Spotify checkbox and the expiry are what
    # the key is made with
    cases = [("ro", "read", None, "never"), ("rw", "write", "1", "30"), ("year", "read", "1", "365"),
             ("q", "write", None, "90")]
    for name, access, spend, expiry in cases:
        resp = _make(client, name=name, access=access, spend=spend, expiry=expiry)
        raw = re.search(r"(symr_[A-Za-z0-9_-]{43})", resp.get_data(as_text=True)).group(1)
        assert anon_client.get("/api/v1/tracks", headers=bearer(raw)).status_code == 200
    rows = _key_rows(app)
    assert [(r["name"], r["can_write"], r["can_spend"]) for r in rows] == [
        ("ro", 0, 0), ("rw", 1, 1), ("year", 0, 1), ("q", 1, 0)]
    assert [r["expires_at"] for r in rows] == [
        None, "2026-07-15T12:00:00Z", "2027-06-15T12:00:00Z", "2026-09-13T12:00:00Z"]


@pytest.mark.parametrize("fields", [
    {"access": "admin"}, {"access": None}, {"expiry": "7"}, {"expiry": None},
    {"name": "x" * 101}, {"name": "   "}, {"spend": "2"}, {"spend": "on"},
])
def test_an_out_of_list_choice_a_long_name_or_an_empty_one_is_a_400_and_writes_nothing(
    app, client, fields
):
    # source: accounts-AB3.md §6 / Tests -- "an out-of-list access, expiry or a 101-character
    # name is a 400 writing nothing"
    resp = _make(client, **fields)
    assert resp.status_code == 400
    assert not re.search(r"symr_[A-Za-z0-9_-]{43}", resp.get_data(as_text=True))
    assert _key_rows(app) == []
    assert outbox_mails(config.MAIL_OUTBOX) == []


def test_a_name_of_exactly_a_hundred_characters_is_accepted(app, client):
    # source: accounts-AB3.md §6 -- "name (1-100 characters)"
    assert _make(client, name="x" * 100).status_code == 200
    assert _make(client, name="y").status_code == 200
    assert len(_key_rows(app)) == 2


def _form_as_a_browser_sends_it(body, tick=()):
    """The make-key form's fields as a browser submits them untouched, plus the
    checkboxes named in `tick`: a checked radio's value, a ticked checkbox's own
    `value`, a select's first option. Reads the page, so the defaults and the
    checkbox's value are what the template renders, not what a test assumes."""
    form = body[body.index('action="/account/keys"'):].split("</form>")[0]
    fields = {"name": "desk-music"}
    for tag in re.findall(r"<input[^>]*>", form):
        name = re.search(r'name="([^"]+)"', tag)
        value = re.search(r'value="([^"]*)"', tag)
        if name is None or 'type="text"' in tag:
            continue
        if 'type="radio"' in tag and " checked" in tag:
            fields[name.group(1)] = value.group(1)
        if 'type="checkbox"' in tag and name.group(1) in tick:
            fields[name.group(1)] = value.group(1) if value else "on"
    select = re.search(r'<select[^>]*name="([^"]+)"[^>]*>\s*<option value="([^"]*)"', form)
    fields[select.group(1)] = select.group(2)
    return fields


def test_the_form_as_rendered_makes_a_read_only_never_expiring_key_and_its_checkbox_is_accepted(
    app, client
):
    # source: accounts-AB3.md §6 -- "access (radio, *Read only* checked), *Can make Spotify
    # requests* (checkbox, unchecked), expiry (select: Never / ...)"; the checkbox's own value
    # must be one the server takes, or ticking it would 400 every key
    page = client.get("/account/keys").get_data(as_text=True)
    assert client.post("/account/keys", data=_form_as_a_browser_sends_it(page)).status_code == 200
    resp = client.post("/account/keys", data=_form_as_a_browser_sends_it(page, tick={"spend"}))
    assert resp.status_code == 200
    assert [(r["can_write"], r["can_spend"], r["expires_at"]) for r in _key_rows(app)] == [
        (0, 0, None), (0, 1, None)]


def test_a_name_is_stored_without_its_surrounding_spaces(app, client):
    # source: accounts-AB3.md §6 -- "name (1-100 characters)", checked on the trimmed name, so
    # the trimmed name is the one kept
    _make(client, name="  desk-music  ")
    assert [r["name"] for r in _key_rows(app)] == ["desk-music"]


def test_a_failed_security_email_is_shown_and_never_undoes_the_key(app, client, monkeypatch):
    # source: accounts-AB3.md §3 -- "a failed send is shown on the page (flows.MAIL_FAILED) and
    # never undoes the key"
    class Failing:
        def send(self, *args, **kwargs):
            return False

    monkeypatch.setattr(app.extensions["auth"], "mailer", Failing())
    resp = _make(client)
    assert resp.status_code == 200
    body = resp.get_data(as_text=True)
    assert "send the security email." in body
    assert re.search(r"symr_[A-Za-z0-9_-]{43}", body) and len(_key_rows(app)) == 1


def test_the_keys_page_lists_each_key_with_its_choices(client):
    # source: accounts-AB3.md §6 -- the list: name, access, Spotify requests, created, last
    # used, expiry
    _make(client, name="reader", access="read", expiry="never")
    _make(client, name="writer", access="write", spend="1", expiry="30")
    body = client.get("/account/keys").get_data(as_text=True)
    writer_row = body[body.index("writer"):].split("</tr>")[0]
    reader_row = body[body.index("reader"):].split("</tr>")[0]
    assert "Read only" in reader_row and "Read and write" not in reader_row
    assert "Never" in reader_row and "No</td>" in reader_row
    assert "Read and write" in writer_row and "Yes</td>" in writer_row
    assert "2026-07-15 12:00 UTC" in writer_row
    # The writer expires, so this "Never" can only be its last-used cell (the reader's
    # "Never" above is satisfied by its expiry alone).
    assert "<td>Never</td>" in writer_row
    assert body.index("writer") < body.index("reader")  # newest first


def test_revoking_needs_no_fresh_check_and_the_key_stops_working(app, client, anon_client, freezer):
    # source: accounts-AB3.md §3 / §6 / Tests -- "Revoking needs no fresh check"; a revoked
    # key is refused like an unknown one
    raw = make_api_key(app, A, name="gone")
    key_id = _key_rows(app)[0]["id"]
    assert anon_client.get("/api/v1/tracks", headers=bearer(raw)).status_code == 200
    freezer.tick(timedelta(minutes=16))

    resp = client.post(f"/account/keys/{key_id}/revoke")

    assert resp.status_code == 303 and resp.headers["Location"] == "/account/keys?msg=key_revoked"
    assert anon_client.get("/api/v1/tracks", headers=bearer(raw)).status_code == 401
    assert _key_rows(app)[0]["revoked_at"] is not None
    assert client.post(f"/account/keys/{key_id}/revoke").status_code == 404  # already revoked


def test_the_page_says_a_key_was_revoked_and_no_longer_lists_it(app, client):
    # source: accounts-AB3.md §6 -- redirects to /account/keys?msg=key_revoked, which lists only
    # unrevoked keys
    make_api_key(app, A, name="doomed")
    make_api_key(app, A, name="keeper")
    client.post(f"/account/keys/{_key_rows(app)[0]['id']}/revoke")
    body = client.get("/account/keys?msg=key_revoked").get_data(as_text=True)
    assert "Key revoked." in body and "keeper" in body and "doomed" not in body


def test_revoking_another_accounts_key_is_404_and_the_key_still_works(app, client, anon_client):
    # source: accounts-AB3.md §6 / Tests -- "revoking another account's key is 404 and that
    # key still works"
    other = _second_account(app)
    raw = make_api_key(app, other, name="theirs")
    key_id = _key_rows(app)[0]["id"]

    resp = client.post(f"/account/keys/{key_id}/revoke")

    assert resp.status_code == 404
    assert _key_rows(app)[0]["revoked_at"] is None
    assert anon_client.get("/api/v1/status", headers=bearer(raw)).status_code == 200


def test_the_page_lists_only_the_signed_in_accounts_keys(app, client):
    # source: accounts-AB3.md §3 -- a key belongs to one account
    make_api_key(app, A, name="mine")
    make_api_key(app, _second_account(app), name="theirs")
    body = client.get("/account/keys").get_data(as_text=True)
    assert "mine" in body and "theirs" not in body


def test_last_used_moves_on_first_use_and_not_again_within_a_minute(app, anon_client, admin_account, freezer):
    # source: accounts-AB3.md §3 / Tests -- "last_used_at moves on first use and not again
    # within 60 s"
    key = bearer(make_api_key(app, A))
    assert _key_rows(app)[0]["last_used_at"] is None

    anon_client.get("/api/v1/status", headers=key)
    first = _key_rows(app)[0]["last_used_at"]
    assert first == "2026-06-15T12:00:00Z"

    freezer.tick(timedelta(seconds=30))
    anon_client.get("/api/v1/status", headers=key)
    assert _key_rows(app)[0]["last_used_at"] == first

    freezer.tick(timedelta(seconds=40))
    anon_client.get("/api/v1/status", headers=key)
    assert _key_rows(app)[0]["last_used_at"] == "2026-06-15T12:01:10Z"


def test_a_key_expires_when_the_clock_passes_its_expiry(app, anon_client, client, freezer):
    # source: accounts-AB3.md D2 / Tests -- "An expired key (clock moved past expires_at) is 401"
    key = bearer(make_api_key(app, A, days=30))
    freezer.tick(timedelta(days=29, hours=23))
    assert anon_client.get("/api/v1/status", headers=key).status_code == 200
    freezer.tick(timedelta(hours=2))
    assert anon_client.get("/api/v1/status", headers=key).status_code == 401
    with closing(store.connect(app.extensions["auth"].settings.db_path)) as c:
        store.mark_fresh(c, 1)  # the sign-in is 30 days old; the page wants a fresh check
    body = client.get("/account/keys").get_data(as_text=True)
    assert "Expired" in body


def test_deleting_an_account_takes_its_keys_with_it(app, admin_account):
    # source: accounts-AB3.md §3 -- "ON DELETE CASCADE, so AB4's account deletion takes its keys"
    other = _second_account(app)
    make_api_key(app, other)
    with closing(store.connect(app.extensions["auth"].settings.db_path)) as c:
        c.execute("DELETE FROM auth_accounts WHERE id = ?", (other,))
    assert _key_rows(app) == []


# -- never edited ------------------------------------------------------------------------------


def test_the_only_key_routes_are_list_make_and_revoke(app):
    # source: accounts-AB3.md §3 / Tests -- "no route under /account/keys other than the three of
    # §6 exists (read off app.url_map)"
    found = sorted((rule.rule, tuple(sorted(rule.methods - {"HEAD", "OPTIONS"})))
                   for rule in app.url_map.iter_rules() if rule.rule.startswith("/account/keys"))
    assert found == [
        ("/account/keys", ("GET",)),
        ("/account/keys", ("POST",)),
        ("/account/keys/<int:key_id>/revoke", ("POST",)),
    ]


def test_the_account_page_links_to_the_keys(client):
    # source: accounts-AB3.md §6 -- "Linked from /account as API keys through flows.ACCOUNT_LINKS"
    body = client.get("/account").get_data(as_text=True)
    assert 'href="/account/keys">API keys</a>' in body
