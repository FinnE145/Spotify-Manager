"""The admin portal (docs/specs/admin-portal-AF2.md): its gate, every action and the log
each one writes, suspension seen from the app, the catalog exceptions, auto-group's page,
the accounts page and Symr Stats.

The owner is account 1 and an admin with a fresh sign-in (the `client` fixture); `_second`
makes account 2, a plain account with a sign-in of its own."""

import dataclasses
import os
import re
from contextlib import closing

import admin
import autorefresh
import builders
import canonical_autogroup
import conftest
import db
import decisions
import roundtrip
import routes_catalog
import scrobble
import snapshot
from auth import accounts as auth_accounts
from auth import keys, store
from conftest import bearer, make_api_key
from test_decisions import b, cat, decide, tracks, together  # noqa: F401  (fixtures)
from test_per_account import _second
from test_roundtrip import uri
from test_routes import corpus, stub_jobs  # noqa: F401  (fixtures)


def _auth(app):
    return closing(store.connect(app.extensions["auth"].settings.db_path))


def log_rows(app):
    with _auth(app) as c:
        return [tuple(r) for r in c.execute(
            "SELECT action, actor_id, dev, target_id, detail FROM auth_admin_log ORDER BY id")]


def make_stale(app):
    """No sign-in has a second factor in the last fifteen minutes."""
    with _auth(app) as c:
        c.execute("UPDATE auth_sign_ins SET last_fresh_at = NULL")


def admin_cases(conn):
    return [c for c in routes_catalog.cases_for(conn) if c.admin]


def dev_client(app):
    dev = conftest._browser(app)
    secret = open(os.environ["SYMR_DEV_LOGIN_FILE"]).read().strip()
    assert dev.post("/dev-login", data={"secret": secret}).status_code == 200
    return dev


def make_account(app, email):
    with _auth(app) as c:
        return store.create_account(c, email, email, auth_accounts.hash_password("x" * 20),
                                    auth_accounts.new_passkey_handle())


def invite_mode(app):
    auth = app.extensions["auth"]
    auth.settings = dataclasses.replace(auth.settings, signup_mode="invite")


# -- The gate (§3) ------------------------------------------------------------------------


def test_every_admin_route_is_a_plain_404_for_a_signed_in_non_admin(app, client, corpus, conn, stub_jobs):  # noqa: F811
    # source: admin-portal-AF2.md §3 -- "Not an admin: 404, the description an unknown page
    # gets"; §14 -- and nothing happened
    other = _second(app)
    unknown = re.search(r'role="alert">(.*?)</div>', other.get("/no-such-page").get_data(as_text=True), re.S).group(1)
    assert "not found on the server" in unknown
    cases = admin_cases(conn)
    assert len(cases) == 25

    for case in cases:
        resp = routes_catalog.issue(other, case)
        assert resp.status_code == 404, case.slug
        assert re.search(r'role="alert">(.*?)</div>', resp.get_data(as_text=True), re.S).group(1) == unknown, case.slug

    assert log_rows(app) == []
    assert conn.execute("SELECT COUNT(*) FROM contribution_off").fetchone()[0] == 0


def test_nobody_reaches_the_portal_and_a_key_is_forbidden(app, admin_account, anon_client, corpus, conn):  # noqa: F811
    # source: admin-portal-AF2.md §3 -- "Anonymous requests never reach it ... keys never
    # reach it (the auth gate's 403)"
    key = bearer(make_api_key(app, 1, write=True, spend=True))
    for case in admin_cases(conn):
        assert routes_catalog.issue(anon_client, case).status_code == 401, case.slug
        assert routes_catalog.issue(anon_client, case, headers=key).status_code == 403, case.slug
    assert log_rows(app) == []


def test_a_page_asks_for_the_fresh_factor_and_comes_back_to_where_it_was(app, client, corpus, conn):  # noqa: F811
    # source: admin-portal-AF2.md §3 -- "a GET redirects to /account/fresh?next=<the path
    # with its query>"
    make_stale(app)

    plain = client.get("/admin/accounts")
    paged = client.get("/admin/log?page=2")

    assert plain.status_code == 302 and plain.headers["location"] == "/account/fresh?next=%2Fadmin%2Faccounts"
    assert paged.headers["location"] == "/account/fresh?next=%2Fadmin%2Flog%3Fpage%3D2"


def test_a_form_post_without_a_fresh_factor_goes_to_the_portal_and_does_nothing(
        app, client, corpus, conn, autogroup_calls, stub_jobs):  # noqa: F811
    # source: admin-portal-AF2.md §3 -- "any other method redirects to /account/fresh?next=/admin
    # without doing anything"; §14 -- assert the state is unchanged, not only the status
    _second(app)
    make_account(app, "c@example.test")
    invite_mode(app)
    with _auth(app) as c:
        c.execute("UPDATE auth_sign_ins SET last_fresh_at = NULL")
    conn.execute("INSERT INTO roundtrip_failed_uri (requested_uri, state) VALUES ('spotify:track:x', 'dead')")
    conn.execute("INSERT INTO track_isrc_absent (track_id) SELECT track_id FROM track LIMIT 1")
    conn.commit()

    for case in [c for c in admin_cases(conn) if c.method == "POST"]:
        resp = routes_catalog.issue(client, case)
        assert resp.status_code == 302, case.slug
        assert resp.headers["location"] == "/account/fresh?next=%2Fadmin", case.slug

    assert log_rows(app) == []
    assert autogroup_calls == []
    with _auth(app) as c:
        assert c.execute("SELECT COUNT(*) FROM auth_accounts WHERE suspended_at IS NOT NULL").fetchone()[0] == 0
        assert c.execute("SELECT COUNT(*) FROM auth_invites").fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM roundtrip_failed_uri").fetchone()[0] == 1
    assert conn.execute("SELECT COUNT(*) FROM track_isrc_absent").fetchone()[0] == 1


def test_a_fresh_admin_and_the_dev_sign_in_get_every_page(app, client, corpus, conn):  # noqa: F811
    # source: admin-portal-AF2.md §3/§14 -- answers for a fresh admin and for the dev sign-in,
    # which is always fresh
    dev = dev_client(app)
    make_stale(app)
    with _auth(app) as c:
        c.execute("UPDATE auth_sign_ins SET last_fresh_at = ?", (store.now(),))
    pages = [c for c in admin_cases(conn) if c.method == "GET" and c.endpoint != "admin_index"]
    assert {c.endpoint for c in pages} == {
        "admin_accounts", "admin_account", "admin_invites", "admin_autogroup", "admin_exceptions", "admin_errors",
        "admin_log", "admin_visuals", "admin_visuals_preview", "admin_requests", "admin_home_cards"}

    for who in (client, dev):
        for case in pages:
            resp = routes_catalog.issue(who, case)
            assert resp.status_code == 200, case.slug
            # source: CLAUDE.md Auth -- security done fully; the portal holds every account's
            # address, so no page of it is stored (verify finding, 2026-12-12)
            assert resp.headers.get("Cache-Control") == "no-store, no-transform", case.slug
        front = routes_catalog.issue(who, next(c for c in admin_cases(conn) if c.endpoint == "admin_index"))
        assert front.status_code == 302 and front.headers["location"] == "/admin/accounts"


def test_the_dev_sign_in_is_not_asked_for_a_factor(app, client, corpus, conn):  # noqa: F811
    # source: admin-portal-AF2.md §2 -- "it is always fresh: it has no second factor"
    dev = dev_client(app)
    make_stale(app)
    assert dev.get("/admin/log").status_code == 200


def test_an_admin_with_no_spotify_connection_still_reaches_the_portal(client, corpus, conn, monkeypatch):  # noqa: F811
    # source: admin-portal-AF2.md §3 -- "require_spotify skips /admin ... an admin without one
    # must still reach it"
    import app as app_module
    monkeypatch.setattr(app_module, "get_spotify_client", lambda account_id=None: None)
    assert client.get("/playlists").headers["Location"].endswith("/settings")  # the guard is on

    for case in admin_cases(conn):
        if case.method == "GET" and case.endpoint != "admin_index":
            assert routes_catalog.issue(client, case).status_code == 200, case.slug
    assert client.post("/admin/auto-group/run").headers["Location"].endswith("/admin/auto-group")


def test_every_admin_rule_in_the_app_is_in_the_catalog_flagged_admin(app):
    # source: admin-portal-AF2.md §14 -- "A test checks every /admin rule in app.url_map
    # carries Case.admin, so a new admin route can't escape"
    flagged = {(c.endpoint, c.method) for c in routes_catalog.CASES if c.admin}
    rules = {
        (rule.endpoint, method)
        for rule in app.url_map.iter_rules() if rule.rule.startswith("/admin")
        for method in rule.methods - {"HEAD", "OPTIONS"}
    }
    assert rules and rules == flagged


def test_the_account_menu_offers_admin_to_an_admin_only(app, client):
    # source: admin-portal-AF2.md §4 -- "Admin between Account and Sign out, shown only to an
    # admin. The dev sign-in ... gets a plain admin link beside its dev label"
    other = _second(app)
    assert 'href="/admin"' in client.get("/").get_data(as_text=True)
    assert 'href="/admin"' not in other.get("/").get_data(as_text=True)
    assert 'href="/admin"' in dev_client(app).get("/").get_data(as_text=True)


# -- Accounts (§5.1, §5.2) --------------------------------------------------------------------


def _row(body, email):
    return re.search(rf"<tr>(?:(?!</tr>).)*{re.escape(email)}.*?</tr>", body, re.S).group(0)


def test_the_accounts_page_says_what_each_account_is(app, client, conn, cat):
    # source: admin-portal-AF2.md §5.1 -- badges with a word each; "an account with no account
    # file yet shows — for the library figures, not an error"
    _second(app)
    make_account(app, "c@example.test")
    with _auth(app) as c:
        store.set_suspended(c, 2, True)
    db.set_contributing(cat, 3, False)
    cat.commit()
    assert not os.path.exists(db.account_path(3))

    body = client.get("/admin/accounts").get_data(as_text=True)

    owner, suspended, quiet = (_row(body, e) for e in ("owner@example.test", "b@example.test", "c@example.test"))
    def badge(row, word):
        return f"</i> {word}</span>" in row  # the badge itself, not a path or a class
    assert badge(owner, "admin") and not badge(owner, "suspended") and not badge(owner, "contributing off")
    assert badge(suspended, "suspended") and not badge(suspended, "admin")
    assert badge(quiet, "contributing off") and not badge(quiet, "suspended")
    assert "—" in quiet and "not connected" not in quiet
    # Every library figure is the dash (Spotify, tracks, last pull, scrobbler, requests),
    # plus the last sign-in's: six, so a single dash elsewhere cannot pass for them.
    assert quiet.count(">—</td>") == 6
    assert not os.path.exists(db.account_path(3))  # looking at it made no file


def test_the_accounts_page_counts_tracks_with_separators_and_shows_the_latest_sign_in(app, client, monkeypatch):
    # source: admin-portal-AF2.md §5 -- "Every count renders with thousands separators"; §5.1
    # "last sign-in (the latest last_used_at of its sign-ins)"
    monkeypatch.setattr(admin, "library_track_count", lambda conn: 12345)
    quiet = make_account(app, "c@example.test")
    with _auth(app) as c:
        for when in ("2026-04-01T00:00:00Z", "2026-05-01T00:00:00Z", "2026-03-01T00:00:00Z"):
            c.execute(
                "INSERT INTO auth_sign_ins (account_id, token_hash, created_at, last_used_at) VALUES (?, ?, ?, ?)",
                (quiet, keys.digest(when), when, when))

    body = client.get("/admin/accounts").get_data(as_text=True)

    assert "12,345" in _row(body, "owner@example.test")
    row = _row(body, "c@example.test")
    assert "2026-05-01T00:00:00Z" in row
    assert "2026-04-01T00:00:00Z" not in row and "2026-03-01T00:00:00Z" not in row


def test_the_accounts_page_reads_each_accounts_own_figures(app, client, conn):
    # source: admin-portal-AF2.md §5.1 -- tracks in library, last pull, scrobbler, automatic
    # refresh, requests (24h · 7d), with thousands separators
    _second(app)
    for track_id in ("t1", "t2"):
        builders.make_membership(conn, playlist_id="p1", track_id=track_id)
    builders.make_membership(conn, playlist_id="p1", track_id="t3", removed_at="2026-01-01T00:00:00Z")
    db.set_meta(conn, "last_refresh_at", "2026-02-01T00:00:00Z")
    db.set_meta(conn, "last_full_pull_at", "2026-03-01T00:00:00Z")
    db.set_meta(conn, "autorefresh_failed_at", "2026-03-02T00:00:00Z")
    db.set_meta(conn, "autorefresh_error", "rate limited")
    conn.execute("INSERT INTO scrobble_poll (started_at, error) VALUES ('2026-03-03T00:00:00Z', 'not_authenticated')")
    conn.executemany(
        "INSERT INTO api_request (ts, host, method, path, status) VALUES (?, 'api.spotify.com', 'GET', '/x', 200)",
        [(builders.days_ago(0, hours=1),)] * 1234 + [(builders.days_ago(3),)] * 10)
    conn.commit()

    owner = _row(client.get("/admin/accounts").get_data(as_text=True), "owner@example.test")

    assert re.search(r">\s*2\s*</td>", owner)                        # live tracks, the removed one not counted
    assert "2026-03-01T00:00:00Z" in owner                          # the later of the two pulls
    assert "2026-02-01T00:00:00Z" not in owner
    assert "not_authenticated" in owner and "rate limited" in owner
    assert "1,234 · 1,244" in owner.replace("&middot;", "·")
    other = _row(client.get("/admin/accounts").get_data(as_text=True), "b@example.test")
    assert "1,234" not in other and "not_authenticated" not in other


def test_one_account_page_has_its_figures_and_an_unknown_one_is_404(app, client, conn):
    # source: admin-portal-AF2.md §5.2 -- "The same figures for one account ... An unknown id is 404"
    _second(app)
    page = client.get("/admin/accounts/2")
    assert page.status_code == 200 and "b@example.test" in page.get_data(as_text=True)
    assert client.get("/admin/accounts/99").status_code == 404


# -- Suspension (§5.2, §6) -----------------------------------------------------------------------


def test_suspending_ends_the_sign_ins_and_the_keys_and_is_logged(app, client, conn):
    # source: admin-portal-AF2.md §6 -- sign-ins ended, keys resolve to nothing; §8 `suspended`
    other = _second(app)
    key = bearer(make_api_key(app, 2))
    assert other.get("/settings").status_code == 200
    assert client.get("/api/v1/playlists", headers=key).status_code == 200

    resp = client.post("/admin/accounts/2/suspend")

    assert resp.status_code == 302 and resp.headers["location"] == "/admin/accounts/2"
    assert other.get("/settings").status_code == 401
    assert client.get("/api/v1/playlists", headers=key).status_code == 401
    assert log_rows(app) == [("suspended", 1, 0, 2, "")]
    assert "Account suspended." in client.get("/admin/accounts/2").get_data(as_text=True)


def test_unsuspending_clears_it_and_is_logged(app, client):
    # source: admin-portal-AF2.md §6 -- "Unsuspending clears suspended_at and records the log row"
    _second(app)
    client.post("/admin/accounts/2/suspend")

    resp = client.post("/admin/accounts/2/unsuspend")

    assert resp.status_code == 302
    with _auth(app) as c:
        assert store.account_suspended(c, 2) is False
    assert log_rows(app) == [("suspended", 1, 0, 2, ""), ("unsuspended", 1, 0, 2, "")]


def test_an_admin_account_cannot_be_suspended_and_nothing_is_written(app, client):
    # source: admin-portal-AF2.md §5.2 -- "Not offered for the admin's own account or any
    # admin account, and the route refuses them too (400, nothing written)"
    other = _second(app)
    with _auth(app) as c:
        store.set_admin(c, 2)

    own = client.post("/admin/accounts/1/suspend")
    another = client.post("/admin/accounts/2/suspend")

    assert own.status_code == 400 and another.status_code == 400
    with _auth(app) as c:
        assert store.account_suspended(c, 1) is False and store.account_suspended(c, 2) is False
    assert log_rows(app) == []
    assert other.get("/settings").status_code == 200
    assert "Suspend" not in client.get("/admin/accounts/2").get_data(as_text=True)
    assert "Suspend" not in client.get("/admin/accounts/1").get_data(as_text=True)


def test_suspending_an_unknown_account_is_404_and_a_repeat_is_not_logged(app, client):
    # source: admin-portal-AF2.md §3 table -- unknown id 404; §8 one row per action
    _second(app)
    assert client.post("/admin/accounts/99/suspend").status_code == 404
    client.post("/admin/accounts/2/suspend")
    client.post("/admin/accounts/2/suspend")
    assert log_rows(app) == [("suspended", 1, 0, 2, "")]


def test_a_suspended_account_is_left_out_of_the_background_visits(app, client):
    # source: admin-portal-AF2.md §6 -- "the scrobbler, the automatic refresh and with it the
    # automatic round-trip visit only accounts that aren't suspended (scrobble.account_ids,
    # which autorefresh reuses)"
    _second(app)
    assert scrobble.account_ids() == [1, 2]
    client.post("/admin/accounts/2/suspend")
    assert scrobble.account_ids() == [1]
    assert autorefresh.account_ids() == [1]
    client.post("/admin/accounts/2/unsuspend")
    assert scrobble.account_ids() == [1, 2]


def test_contributing_through_the_portal_rejects_anything_but_on_or_off(app, client, cat):
    # source: admin-portal-AF2.md §11 table -- "(on/off; anything else 400)"
    _second(app)
    assert client.post("/admin/accounts/2/contribute", data={"state": "maybe"}).status_code == 400
    assert client.post("/admin/accounts/2/contribute", data={}).status_code == 400
    assert client.post("/admin/accounts/99/contribute", data={"state": "off"}).status_code == 404
    assert cat.execute("SELECT COUNT(*) FROM contribution_off").fetchone()[0] == 0

    resp = client.post("/admin/accounts/2/contribute", data={"state": "off"})

    assert resp.status_code == 302
    assert cat.execute("SELECT account_id FROM contribution_off").fetchall()[0][0] == 2
    assert log_rows(app) == [("contribute_off", 1, 0, 2, "")]


def test_the_dev_sign_in_logs_as_dev_acting_as_the_lowest_admin(app, client):
    # source: admin-portal-AF2.md §8 -- "whether it was the dev sign-in"; §2 -- it keeps
    # acting as the lowest-id admin account
    _second(app)
    dev_client(app).post("/admin/accounts/2/suspend")
    assert log_rows(app) == [("suspended", 1, 1, 2, "")]


# -- Invites (§5.3, §10.1) ---------------------------------------------------------------------


def test_making_an_invite_shows_the_link_once_and_logs_only_its_id(app, client):
    # source: admin-portal-AF2.md §5.3/§8 -- the link shown once; "an invite's row holds the
    # invite's id, never its link or code"
    invite_mode(app)

    made = client.post("/admin/invites")

    body = made.get_data(as_text=True)
    raw = re.search(r"/signup\?invite=([\w-]+)", body).group(1)
    assert made.status_code == 200
    # source: the auth layer sent no-store on this link when /account showed it (PAGE_HEADERS)
    assert made.headers.get("Cache-Control") == "no-store, no-transform"
    with _auth(app) as c:
        invite_id = c.execute("SELECT id FROM auth_invites").fetchone()[0]
    assert log_rows(app) == [("invite_made", 1, 0, None, str(invite_id))]
    assert raw not in repr(log_rows(app))
    again = client.get("/admin/invites").get_data(as_text=True)
    assert raw not in again and "owner@example.test" in again


def test_the_page_lists_every_makers_open_invites_and_revokes_anothers(app, client):
    # source: admin-portal-AF2.md §5.3 -- "Every open invite, whoever made it (an admin can
    # revoke another admin's)"
    invite_mode(app)
    _second(app)
    with _auth(app) as c:
        store.set_admin(c, 2)
        mine = store.insert_invite(c, 1, keys.digest("mine"), 3600)
        theirs = store.insert_invite(c, 2, keys.digest("theirs"), 3600)
        spent = store.insert_invite(c, 1, keys.digest("spent"), 3600)
        store.revoke_invite(c, spent)
        expired = store.insert_invite(c, 1, keys.digest("old"), -5)
    body = client.get("/admin/invites").get_data(as_text=True)
    assert f"/admin/invites/{mine}/revoke" in body and f"/admin/invites/{theirs}/revoke" in body
    assert f"/admin/invites/{spent}/revoke" not in body and f"/admin/invites/{expired}/revoke" not in body
    assert "b@example.test" in body

    resp = client.post(f"/admin/invites/{theirs}/revoke")

    assert resp.status_code == 302
    with _auth(app) as c:
        assert store.invite_valid(c, keys.digest("theirs")) is False
        assert store.invite_valid(c, keys.digest("mine")) is True
    assert log_rows(app) == [("invite_revoked", 1, 0, None, str(theirs))]
    assert client.post(f"/admin/invites/{theirs}/revoke").status_code == 404
    # An expired invite is not open either: nothing to revoke, nothing logged.
    assert client.post(f"/admin/invites/{expired}/revoke").status_code == 404
    assert len(log_rows(app)) == 1


def test_outside_invite_mode_the_page_offers_nothing(app, client):
    # source: admin-portal-AF2.md §5.3 -- "Outside invite mode the page lists nothing and has
    # no button, only the line `Sign-up mode is not invite.`"
    with _auth(app) as c:
        store.insert_invite(c, 1, keys.digest("x"), 3600)

    body = client.get("/admin/invites").get_data(as_text=True)

    assert "Sign-up mode is not invite." in body and "Make an invite" not in body and "Revoke" not in body
    assert client.post("/admin/invites").status_code == 404
    assert client.post("/admin/invites/1/revoke").status_code == 404
    assert log_rows(app) == []


def test_account_no_longer_has_invites(app, client):
    # source: admin-portal-AF2.md §10.1 -- "The invites block goes, and with it
    # POST /account/invites, POST /account/invites/<id>/revoke"
    invite_mode(app)
    assert "Invites" not in client.get("/account").get_data(as_text=True)
    assert client.post("/account/invites").status_code == 404
    assert client.post("/account/invites/1/revoke").status_code == 404


# -- Catalog exceptions (§5.5) --------------------------------------------------------------------


def test_clearing_one_failed_uri_puts_it_back_into_the_work_list(app, client, conn):
    # source: admin-portal-AF2.md §5.5 -- "A cleared uri goes back into the round-trip's work
    # list of every account that played it"; §8 `failed_uri_cleared` with the uri
    for name in ("dead", "review"):
        builders.make_play(conn, uri=uri(name))
    roundtrip._fail_uris(conn, [uri("dead")], roundtrip.STATE_DEAD)
    roundtrip._fail_uris(conn, [uri("review")], roundtrip.STATE_NEEDS_REVIEW)
    conn.commit()
    assert set(roundtrip._work_list(conn)) == set()

    resp = client.post("/admin/exceptions/failed/clear", data={"uri": uri("dead")})

    assert resp.status_code == 302
    assert set(roundtrip._work_list(conn)) == {uri("dead")}
    assert log_rows(app) == [("failed_uri_cleared", 1, 0, None, uri("dead"))]


def test_clear_all_failed_empties_the_list_and_logs_how_many(app, client, conn):
    # source: admin-portal-AF2.md §5.5/§8 -- `failed_uris_cleared_all`, detail how many
    for name in ("a", "b", "c"):
        builders.make_play(conn, uri=uri(name))
    roundtrip._fail_uris(conn, [uri("a"), uri("b"), uri("c")], roundtrip.STATE_DEAD)
    conn.commit()

    client.post("/admin/exceptions/failed/clear", data={"all": "1"})

    assert conn.execute("SELECT COUNT(*) FROM roundtrip_failed_uri").fetchone()[0] == 0
    assert set(roundtrip._work_list(conn)) == {uri("a"), uri("b"), uri("c")}
    assert log_rows(app) == [("failed_uris_cleared_all", 1, 0, None, "3")]


def test_a_clear_names_a_known_row_or_all_and_nothing_else(app, client, conn):
    # source: admin-portal-AF2.md §11 -- "A clear naming an unknown uri or track is 404; a
    # POST with neither or both of its arguments is 400"
    roundtrip._fail_uris(conn, [uri("a")], roundtrip.STATE_DEAD)
    conn.execute("INSERT INTO track_isrc_absent (track_id) VALUES (?)",
                 (builders.make_track(conn, "t-absent"),))
    conn.commit()

    for path, field in (("failed", "uri"), ("isrc", "track")):
        url = f"/admin/exceptions/{path}/clear"
        assert client.post(url, data={}).status_code == 400
        assert client.post(url, data={field: "x", "all": "1"}).status_code == 400
        assert client.post(url, data={field: "nothing-like-it"}).status_code == 404

    assert conn.execute("SELECT COUNT(*) FROM roundtrip_failed_uri").fetchone()[0] == 1
    assert conn.execute("SELECT COUNT(*) FROM track_isrc_absent").fetchone()[0] == 1
    assert log_rows(app) == []


def test_clearing_a_no_isrc_track_puts_it_back_on_the_isrc_arm(app, client, conn):
    # source: admin-portal-AF2.md §5.5 -- "A cleared track goes back onto the round-trip's ISRC
    # arm for every account that played it"; §8 `isrc_absent_cleared` with the track id
    track_id = builders.make_track(conn, "t-one")
    other = builders.make_track(conn, "t-two")
    for t in (track_id, other):
        builders.make_play(conn, uri=uri(t))
        conn.execute("INSERT INTO track_isrc_absent (track_id) VALUES (?)", (t,))
    conn.commit()
    assert roundtrip.counts(conn)["incomplete_isrc_uris"] == 0

    client.post("/admin/exceptions/isrc/clear", data={"track": track_id})

    assert roundtrip.counts(conn)["incomplete_isrc_uris"] == 1
    assert log_rows(app) == [("isrc_absent_cleared", 1, 0, None, "t-one")]
    client.post("/admin/exceptions/isrc/clear", data={"all": "1"})
    assert roundtrip.counts(conn)["incomplete_isrc_uris"] == 2
    assert log_rows(app)[-1] == ("isrc_absent_cleared_all", 1, 0, None, "1")


def test_settling_marks_every_catalog_track_with_a_uri_and_no_isrc_including_unseen_ones(app, client, conn, b):  # noqa: F811
    # source: admin-portal-AF2.md §5.5 -- "marks every catalog track with a uri and no ISRC ...
    # It replaces the per-account settle ... the admin acts on the whole catalog"; §14
    # "including one no account can see"
    builders.make_track(conn, "t-mine")
    builders.make_track(conn, "t-has-isrc", isrc="GBAAA0000001")
    builders.make_track(conn, "t-no-uri", uri=None)
    builders.make_track(conn, "t-settled")
    conn.execute("INSERT INTO track_isrc_absent (track_id) VALUES ('t-settled')")
    conn.commit()
    builders.make_track(b, "t-unseen")
    b.commit()
    db.ENFORCE_VISIBILITY = True
    try:
        page = client.get("/admin/exceptions").get_data(as_text=True)
        assert "2 catalog tracks" in page

        client.post("/admin/exceptions/isrc/settle")
    finally:
        db.ENFORCE_VISIBILITY = False

    assert {r[0] for r in conn.execute("SELECT track_id FROM track_isrc_absent")} == {
        "t-mine", "t-unseen", "t-settled"}
    assert log_rows(app) == [("isrc_settled_all", 1, 0, None, "2")]


def test_the_exceptions_page_names_a_no_isrc_track_no_account_can_see(app, client, conn, b):  # noqa: F811
    # source: admin-portal-AF2.md §5.5 -- "the track (name and artists read from the catalog
    # directly, not through any account's visibility, with the track id)"
    builders.make_track(b, "t-unseen", name="Unseen Song", artists=["ar-u"])
    b.execute("INSERT INTO track_isrc_absent (track_id) VALUES ('t-unseen')")
    b.commit()
    db.ENFORCE_VISIBILITY = True
    try:
        body = client.get("/admin/exceptions").get_data(as_text=True)
    finally:
        db.ENFORCE_VISIBILITY = False
    assert "Unseen Song" in body and "t-unseen" in body


def test_both_exception_lists_are_newest_first(client, conn):
    # source: admin-portal-AF2.md §5.5 -- "The two catalog-wide lists ... newest first"
    for name, when in (("u-old", "2026-01-01T00:00:00Z"), ("u-new", "2026-02-01T00:00:00Z")):
        conn.execute("INSERT INTO catalog.roundtrip_failed_uri (requested_uri, state, failed_at) "
                     "VALUES (?, 'dead', ?)", (uri(name), when))
    for track_id, when in (("t-old", "2026-01-01T00:00:00Z"), ("t-new", "2026-02-01T00:00:00Z")):
        builders.make_track(conn, track_id)
        conn.execute("INSERT INTO track_isrc_absent (track_id, confirmed_at) VALUES (?, ?)", (track_id, when))
    conn.commit()

    body = client.get("/admin/exceptions").get_data(as_text=True)

    assert body.index(uri("u-new")) < body.index(uri("u-old"))
    assert body.index("<code>t-new</code>") < body.index("<code>t-old</code>")


def test_the_round_trip_page_has_no_clear_controls_and_the_routes_are_gone(client, conn, advanced_on):
    # source: admin-portal-AF2.md §10.2 -- both catalog-wide controls move to the portal
    body = client.get("/advanced/round-trip").get_data(as_text=True)
    assert "roundtrip-clear-failures-btn" not in body and "incomplete-isrc-clear-btn" not in body
    assert client.post("/api/roundtrip/clear-failures").status_code == 404
    assert client.post("/api/roundtrip/incomplete-isrc/clear").status_code == 404
    assert "listening-clear-btn" in body  # the per-account controls that stay


# -- Auto-group (§5.4) ----------------------------------------------------------------------------


def test_run_now_asks_for_a_run_flashes_and_logs(app, client, autogroup_calls):
    # source: admin-portal-AF2.md §5.4 -- "asks canonical_autogroup.request_run() ... the page
    # flashes `Auto-group run requested.`"; §8 `autogroup_run`
    resp = client.post("/admin/auto-group/run")

    assert resp.status_code == 302 and autogroup_calls == [True]
    assert log_rows(app) == [("autogroup_run", 1, 0, None, "")]
    assert "Auto-group run requested." in client.get("/admin/auto-group").get_data(as_text=True)


def test_the_page_shows_the_decisions_in_effect_and_the_run_log(app, client, cat, monkeypatch):
    # source: admin-portal-AF2.md §5.4 -- certain and guessed counts, whether a run is in
    # progress, and `catalog.auto_group_run` newest first
    for certain in (1, 1, 0):
        cat.execute("INSERT INTO shared_group_decision (source, certain) VALUES ('auto', ?)", (certain,))
    cat.execute("INSERT INTO auto_group_run (started_at, finished_at, groups, tracks, changed) "
                "VALUES ('2026-01-01T00:00:00Z', '2026-01-01T00:00:05Z', 7, 1500, 1)")
    cat.execute("INSERT INTO auto_group_run (started_at, error) VALUES ('2026-01-02T00:00:00Z', 'boom')")
    cat.commit()
    monkeypatch.setattr(canonical_autogroup, "running", lambda: True)

    body = client.get("/admin/auto-group").get_data(as_text=True)

    assert "2 certain, 1 guessed" in body
    assert "A run is in progress." in body
    assert "1,500" in body and "boom" in body
    assert body.index("2026-01-02T00:00:00Z") < body.index("2026-01-01T00:00:00Z")


def test_the_page_says_a_run_is_in_progress_while_the_worker_is_alive(client, monkeypatch):
    # source: admin-portal-AF2.md §5.4 -- "Whether a run is in progress"; read off the
    # worker itself (canonical_autogroup.running), not patched over as above
    monkeypatch.setattr(canonical_autogroup, "_alive", True)
    assert "A run is in progress." in client.get("/admin/auto-group").get_data(as_text=True)
    monkeypatch.setattr(canonical_autogroup, "_alive", False)
    assert "No run in progress." in client.get("/admin/auto-group").get_data(as_text=True)


def test_the_run_log_pages_fifty_at_a_time(client, cat):
    # source: admin-portal-AF2.md §5.4 -- "newest first, 50 a page"
    cat.executemany("INSERT INTO auto_group_run (started_at, groups) VALUES (?, ?)",
                    [(f"2026-01-01T00:{n // 60:02d}:{n % 60:02d}Z", n) for n in range(51)])
    cat.commit()

    first = client.get("/admin/auto-group").get_data(as_text=True)
    second = client.get("/admin/auto-group?page=2").get_data(as_text=True)

    assert "Page 1 of 2" in first and first.count("<tr>") == 51          # header row + 50
    assert second.count("<tr>") == 2 and "2026-01-01T00:00:00Z" in second
    assert "Page 2 of 2" in client.get("/admin/auto-group?page=99").get_data(as_text=True)


# -- The log (§5.6, §8) ------------------------------------------------------------------------------


def test_the_log_page_says_who_did_what_to_whom(app, client):
    # source: admin-portal-AF2.md §5.6 -- "when, by (the admin's email, marked dev for the dev
    # sign-in), the action in words, the target account's email if any, the detail"
    _second(app)
    with _auth(app) as c:
        store.log_admin(c, 1, False, "suspended", 2, "")
        store.log_admin(c, 1, True, "failed_uri_cleared", None, "spotify:track:abc")

    body = client.get("/admin/log").get_data(as_text=True)

    newest, oldest = (_row(body, t) for t in ("spotify:track:abc", "Suspended an account"))
    assert "Cleared a failed URI" in newest and "dev" in newest and "owner@example.test" in newest
    assert "b@example.test" in oldest and "dev" not in oldest.replace("Suspended", "")
    assert body.index("spotify:track:abc") < body.index("Suspended an account")


def test_the_log_is_never_swallowed_when_it_cannot_be_written(app, client, monkeypatch):
    # source: admin-portal-AF2.md §8 -- "a failed log write is an error the page shows, never swallowed"
    _second(app)

    def broken(*args, **kwargs):
        raise RuntimeError("log write failed")
    monkeypatch.setattr(store, "log_admin", broken)

    resp = client.post("/admin/auto-group/run")

    assert resp.status_code == 500 and "log write failed" in resp.get_data(as_text=True)


def test_the_log_pages_fifty_at_a_time(app, client):
    # source: admin-portal-AF2.md §5.6 -- "newest first, 50 a page"
    with _auth(app) as c:
        for n in range(51):
            store.log_admin(c, 1, False, "autogroup_run", None, f"entry-{n:02d}")

    first = client.get("/admin/log").get_data(as_text=True)
    second = client.get("/admin/log?page=2").get_data(as_text=True)

    assert "entry-50" in first and "entry-01" in first and "entry-00" not in first
    assert "entry-00" in second and "entry-01" not in second and "Page 2 of 2" in second


# -- Symr Stats (§9) ----------------------------------------------------------------------------------


def _stat(body, label):
    return re.search(rf"<th>{re.escape(label)}</th>\s*<td>([^<]*)</td>", body).group(1)


def test_catalog_totals_count_what_the_account_cannot_see(app, client, conn, b, advanced_on):
    # source: admin-portal-AF2.md §9 -- "Catalog: tracks, albums and artists in the whole
    # catalog (past the visibility views) ... This account: ... tracks in library"; §14
    builders.make_membership(conn, playlist_id="p1", track_id="t-mine")
    # Liked Songs is not a playlist here: "playlists (followed)", §9.
    builders.make_playlist(conn, snapshot.LIKED_PLAYLIST_ID)
    builders.make_track(b, "t-unseen-1")
    builders.make_track(b, "t-unseen-2")
    conn.commit()
    b.commit()
    db.ENFORCE_VISIBILITY = True
    try:
        body = client.get("/advanced/stats").get_data(as_text=True)
    finally:
        db.ENFORCE_VISIBILITY = False

    assert _stat(body, "Tracks") == "3"
    assert _stat(body, "Tracks in library") == "1"
    assert _stat(body, "Albums") == "3"
    assert _stat(body, "Artists") == "3"
    assert _stat(body, "Playlists") == "1"


def test_the_account_figures_and_the_decisions_in_effect(app, client, conn, b, cat, advanced_on):
    # source: admin-portal-AF2.md §9 -- shared decisions in effect (certain, guessed, hand
    # grouping, hand alias; hidden ones left out), plus the account's own, contributed, inherited
    tracks(conn, "t1", "t2", "t3", "t4")
    decide(conn, together("t1", "t2"))
    decide(b, together("t3", "t4"))
    for certain in (1, 0, 0):
        cat.execute("INSERT INTO shared_group_decision (source, certain) VALUES ('auto', ?)", (certain,))
    cat.execute("INSERT INTO shared_alias_decision (account_id, kind, artist_id_a, artist_id_b) "
                "VALUES (2, 'same', 'a1', 'a2')")
    cat.commit()
    builders.make_play(conn, uri=uri("t1"))
    builders.make_play(conn, uri=uri("t1"), ts=builders.days_ago(2))
    conn.commit()

    body = client.get("/advanced/stats").get_data(as_text=True)

    assert (_stat(body, "Certain auto decisions"), _stat(body, "Guessed auto decisions")) == ("1", "2")
    assert (_stat(body, "Hand grouping decisions"), _stat(body, "Hand alias decisions")) == ("2", "1")
    assert (_stat(body, "Own grouping decisions"), _stat(body, "Own alias decisions")) == ("1", "0")
    assert (_stat(body, "Contributed"), _stat(body, "Inherited")) == ("1", "2")
    assert _stat(body, "Plays") == "2"

    db.set_contributing(cat, 2, False)
    cat.commit()
    hidden = client.get("/advanced/stats").get_data(as_text=True)
    assert (_stat(hidden, "Hand grouping decisions"), _stat(hidden, "Hand alias decisions")) == ("1", "0")
    assert _stat(hidden, "Inherited") == "0"


def test_contributed_and_inherited_read_off_when_their_switch_is(app, client, conn, cat, advanced_on):
    # source: admin-portal-AF2.md §9 -- "contributed (its shared rows, or `off` when its
    # contributing is off), inherited (... or `off` when its inherit switch is off)"
    assert _stat(client.get("/advanced/stats").get_data(as_text=True), "Contributed") == "0"
    db.set_contributing(cat, 1, False)
    cat.commit()
    decisions.set_inherit(conn, False)
    conn.commit()

    body = client.get("/advanced/stats").get_data(as_text=True)

    assert _stat(body, "Contributed") == "off" and _stat(body, "Inherited") == "off"


def test_the_requests_line_is_on_stats_with_separators_and_gone_from_the_sidebar(client, conn, advanced_on):
    # source: admin-portal-AF2.md §9 -- "The requests line leaves the Advanced sidebar; this
    # page is its home"; CLAUDE.md -- counts over 999 carry separators
    conn.executemany(
        "INSERT INTO api_request (ts, host, method, path, status) VALUES (?, 'api.spotify.com', 'GET', '/x', 200)",
        [(builders.days_ago(0, hours=1),)] * 1234)
    conn.commit()

    stats = client.get("/advanced/stats").get_data(as_text=True)
    other = client.get("/advanced/scoring").get_data(as_text=True)

    assert _stat(stats, "Requests").replace("&middot;", "·") == "1,234 in 24h · 1,234 in 7d"
    assert "Requests:" not in other and "1,234" not in other
    assert "Symr Stats" in other  # the sidebar lists the page itself
