"""Per-account data on a shared catalog (docs/specs/accounts-AB2.md §3, §6, §8, §10).

Two accounts here are two real accounts in auth.db with their own files: account 1
is the signed-in `client` and account 2 is made by `_second`. Visibility is on
(`db.ENFORCE_VISIBILITY`) wherever a test is about what one account can see, since
the rest of the suite builds a one-account world and turns it off.
"""

import os
import re
import threading
from contextlib import closing

import pytest

import api_log
import builders
import canonical
import conftest
import db
import jobs
import roundtrip
import routes_catalog
import scoring
import snapshot
import spotify_client
import backfill
from auth import accounts, store

A = conftest.TEST_ACCOUNT_ID
B = 2


def _second(app):
    """Account 2, signed in, with a Spotify app and a token of its own."""
    auth = app.extensions["auth"]
    with closing(store.connect(auth.settings.db_path)) as c:
        account_id = store.create_account(
            c, "b@example.test", "b@example.test",
            accounts.hash_password("another long passphrase"), accounts.new_passkey_handle(),
        )
        raw = accounts.start_sign_in(c, account_id, "pytest")
    assert account_id == B
    browser = conftest._browser(app)
    browser.set_cookie(auth.session_cookie, raw)
    with closing(db.connect(B)) as conn:
        spotify_client.put_app_for_migration(
            conn, "b-client-id", "b-client-secret",
            {"access_token": "t", "refresh_token": "r", "expires_at": 9999999999},
        )
    return browser


def _library_of_a(conn):
    """A small library whose names are unmistakable in a page."""
    builders.make_artist(conn, "ar-zebra", name="Zebra Quartet")
    album = builders.make_album(conn, "al-zebra", name="Mango Records Volume", artists=["ar-zebra"])
    t1 = builders.make_track(conn, "t-zebra-1", name="Zebra Anthem", album_id=album, artists=["ar-zebra"])
    t2 = builders.make_track(conn, "t-zebra-2", name="Zebra Lullaby", album_id=album, artists=["ar-zebra"])
    builders.make_group(conn, [t1, t2])
    playlist = builders.make_playlist(conn, "p-zebra", name="Quiet Hours Playlist")
    builders.make_membership(conn, playlist_id=playlist, track_id=t1, added_at=builders.days_ago(10))
    builders.make_membership(conn, playlist_id=playlist, track_id=t2, added_at=builders.days_ago(5))
    gen = builders.make_playlist(conn, "p-zebra-gen", name="v1.0.0")
    builders.make_generation(conn, ordinal=1, playlist_id=gen)
    builders.make_membership(conn, playlist_id=gen, track_id=t1, added_at=builders.days_ago(10))
    builders.make_play(conn, track_id=t1, ts=builders.days_ago(1))
    builders.make_card(conn, x=10, y=10, display_name="Zebra Card")
    builders.make_label(conn, x=0, y=0, text="Zebra Label")
    canonical.ensure_track_groups(conn)
    scoring.recompute(conn)
    conn.commit()


# -- Storage -------------------------------------------------------------------------


def test_the_two_schemas_share_no_table_name():
    # source: accounts-AB2.md §3.2 -- "a test asserts the two schemas share no name"
    assert db.table_names(db.CATALOG_SCHEMA) & db.table_names(db.ACCOUNT_SCHEMA) == frozenset()


def test_no_account_table_references_a_catalog_table():
    # source: accounts-AB2.md §3.2 -- foreign keys cannot cross files
    targets = set(re.findall(r"REFERENCES\s+(\w+)", db.ACCOUNT_SCHEMA))
    assert targets <= db.table_names(db.ACCOUNT_SCHEMA)
    assert not targets & db.table_names(db.CATALOG_SCHEMA)


def test_an_account_file_holds_none_of_the_catalogs_tables_and_the_reverse():
    # source: accounts-AB2.md §3.2 -- D2's tables are the catalog's, nothing else is
    with closing(db.connect(A)) as conn:
        names = {r[0] for r in conn.execute("SELECT name FROM main.sqlite_master WHERE type = 'table'")}
        catalog = {r[0] for r in conn.execute("SELECT name FROM catalog.sqlite_master WHERE type = 'table'")}
    assert {"track", "album", "artist", "track_artist", "album_artist"} <= catalog
    assert not names & {"track", "album", "artist", "track_artist", "album_artist"}
    assert {"membership", "play", "snapshot", "spotify_app"} <= names
    assert not catalog & {"membership", "play", "snapshot", "spotify_app"}


# -- Visibility ----------------------------------------------------------------------


def test_each_visibility_rule_admits_exactly_its_tracks_and_stops_after_one_step(app):
    # source: accounts-AB2.md §8 -- own tracks, the same album, a credited artist
    # (alias-resolved); "one step ... never chained"
    with closing(db.connect(B)) as conn:
        # own: a removed membership, a followed playlist, Liked Songs, a play, a wanted uri
        for name, in_playlist in (("removed", "pl-own"), ("followed", "pl-follow"), ("liked", snapshot.LIKED_PLAYLIST_ID)):
            builders.make_track(conn, f"t-{name}", name=name, album_id=f"al-{name}", artists=[f"ar-{name}"])
            builders.make_membership(conn, in_playlist, f"t-{name}",
                                     removed_at="2026-01-02T00:00:00+00:00" if name == "removed" else None)
        builders.make_track(conn, "t-played", name="played", album_id="al-played", artists=["ar-played"])
        builders.make_play(conn, track_id="t-played")
        builders.make_track(conn, "t-wanted", name="wanted", album_id="al-wanted", artists=["ar-wanted"])
        conn.execute("INSERT INTO wanted_uri (uri, source, album_id) VALUES "
                     "((SELECT uri FROM track WHERE track_id = 't-wanted'), 'album', 'al-wanted')")
        # one step out: same album as `removed`, same artist as `followed` (through an alias)
        builders.make_track(conn, "t-same-album", name="x", album_id="al-removed", artists=["ar-stranger-1"])
        builders.make_track(conn, "t-same-artist", name="y", album_id="al-other-1", artists=["ar-followed-dup"])
        conn.execute("INSERT INTO artist_alias (artist_id, canonical_artist_id) VALUES ('ar-followed-dup', 'ar-followed')")
        # the other direction of an alias: the account's own track credits the duplicate id
        builders.make_track(conn, "t-own-alias", name="a", album_id="al-own-alias", artists=["ar-dup2"])
        builders.make_membership(conn, "pl-follow", "t-own-alias")
        conn.execute("INSERT INTO artist_alias (artist_id, canonical_artist_id) VALUES ('ar-dup2', 'ar-canon2')")
        builders.make_track(conn, "t-via-canonical", name="b", album_id="al-other-3", artists=["ar-canon2"])
        # two steps: shares an artist with a track that is only visible by album, and
        # shares an album with a track that is only visible by artist
        builders.make_track(conn, "t-two-steps-artist", name="z", album_id="al-other-2", artists=["ar-stranger-1"])
        builders.make_track(conn, "t-two-steps-album", name="w", album_id="al-other-1", artists=["ar-stranger-2"])
        builders.make_track(conn, "t-unrelated", name="q", album_id="al-unrelated", artists=["ar-unrelated"])
        conn.commit()

    db.ENFORCE_VISIBILITY = True
    with closing(db.connect(B)) as conn:
        visible = {r[0] for r in conn.execute("SELECT track_id FROM track")}
        albums = {r[0] for r in conn.execute("SELECT album_id FROM album")}
    assert visible == {"t-removed", "t-followed", "t-liked", "t-played", "t-wanted",
                       "t-same-album", "t-same-artist", "t-own-alias", "t-via-canonical"}
    assert "t-two-steps-artist" not in visible
    assert "t-two-steps-album" not in visible
    assert "t-unrelated" not in visible
    assert "al-unrelated" not in albums and "al-other-2" not in albums


def test_another_accounts_library_is_invisible_to_an_account_with_none(app):
    # source: accounts-AB2.md §10 -- one account's data never reaches another's
    with closing(db.connect(A)) as conn:
        _library_of_a(conn)
    db.ENFORCE_VISIBILITY = True
    with closing(db.connect(B)) as conn:
        assert conn.execute("SELECT COUNT(*) FROM track").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM album").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM artist").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM track_artists").fetchone()[0] == 0
    with closing(db.connect(A)) as conn:
        assert conn.execute("SELECT COUNT(*) FROM track").fetchone()[0] == 2


def test_an_invisible_track_page_is_byte_identical_to_an_unknown_ones(app, client, conn):
    # source: accounts-AB2.md §8 -- "an invisible id's response is byte-identical to an
    # unknown id's"
    _library_of_a(conn)
    other = _second(app)
    db.ENFORCE_VISIBILITY = True
    invisible = other.get("/track/t-zebra-1")
    unknown = other.get("/track/t-no-such-track")
    assert invisible.status_code == unknown.status_code == 404
    assert invisible.data.replace(b"t-zebra-1", b"X") == unknown.data.replace(b"t-no-such-track", b"X")
    assert client.get("/track/t-zebra-1").status_code == 200


def test_every_get_route_answers_for_another_account_without_the_first_ones_data(app, client, conn):
    """A sweep, not a sample: a route added later is covered by default because the
    catalog is checked against `app.url_map` both ways. v1 is exempt on purpose: it
    acts as the admin account whoever calls it (D9)."""
    # source: accounts-AB2.md Tests -- "every route in routes_catalog.py answers for
    # account B without any of account A's ids, names or counts"
    _library_of_a(conn)
    cases = [c for c in routes_catalog.cases_for(conn)
             if c.method == "GET" and not c.path.startswith("/api/v1")]
    other = _second(app)
    db.ENFORCE_VISIBILITY = True
    seen = 0
    for case in cases:
        resp = routes_catalog.issue(other, case)
        assert resp.status_code < 500, f"{case.slug} -> {resp.status_code}"
        body = resp.get_data(as_text=True)
        for secret in ("Zebra", "Mango Records", "Quiet Hours"):
            assert secret not in body, f"{case.slug} showed account A's {secret!r}"
        seen += 1
    assert seen > 40


def test_search_for_another_accounts_artist_finds_nothing(app, client, conn):
    # source: accounts-AB2.md §10 -- nothing of another account's in a search result
    _library_of_a(conn)
    other = _second(app)
    db.ENFORCE_VISIBILITY = True
    assert "Zebra" in client.get("/api/search?q=zebra").get_data(as_text=True)
    assert "Zebra" not in other.get("/api/search?q=zebra").get_data(as_text=True)
    assert "Zebra" not in other.get("/search?q=zebra").get_data(as_text=True)


# -- Stable by-track links -----------------------------------------------------------


def test_by_track_lands_on_the_group_in_the_viewers_own_account(app, client, conn):
    # source: accounts-AB2.md §8.1 -- two accounts with different groupings of one
    # track land on different ids
    _library_of_a(conn)
    other = _second(app)
    with closing(db.connect(B)) as cb:
        # B's own library holds the same catalog track in a different, later group
        builders.make_membership(cb, "pl-b", "t-b-filler")
        builders.make_group(cb, ["t-b-filler"])
        builders.make_membership(cb, "pl-b", "t-zebra-2")
        builders.make_group(cb, ["t-zebra-2"])
        canonical.ensure_track_groups(cb)
        cb.commit()
        b_song = cb.execute("SELECT song_id FROM track_group WHERE track_id = 't-zebra-2'").fetchone()[0]
    a_song = conn.execute("SELECT song_id FROM track_group WHERE track_id = 't-zebra-2'").fetchone()[0]
    db.ENFORCE_VISIBILITY = True
    a_resp = client.get("/song/by-track/t-zebra-2")
    b_resp = other.get("/song/by-track/t-zebra-2")
    assert a_resp.status_code == b_resp.status_code == 302
    assert a_resp.headers["Location"].endswith(f"/song/{a_song}")
    assert b_resp.headers["Location"].endswith(f"/song/{b_song}")
    assert a_song != b_song


@pytest.mark.parametrize("tier", ["song", "version", "recording", "release"])
def test_each_tier_has_a_by_track_route_and_it_redirects_to_that_tier(client, conn, tier):
    # source: accounts-AB2.md §8.1 -- one route per tier
    _library_of_a(conn)
    resp = client.get(f"/{tier}/by-track/t-zebra-1")
    assert resp.status_code == 302
    assert re.search(rf"/{tier}/\d+$", resp.headers["Location"])


def test_a_by_track_link_for_an_unknown_or_invisible_track_answers_as_an_unknown_group(app, client, conn):
    # source: accounts-AB2.md §8.1 -- "an invisible or unknown track answers as an
    # unknown id does"
    _library_of_a(conn)
    other = _second(app)
    db.ENFORCE_VISIBILITY = True
    unknown_group = other.get("/song/999999")
    for path in ("/song/by-track/t-zebra-1", "/song/by-track/no-such-track"):
        resp = other.get(path)
        assert resp.status_code == unknown_group.status_code == 404


# -- Credentials ---------------------------------------------------------------------


def _signed_in_fresh(app, client):
    auth = app.extensions["auth"]
    with closing(store.connect(auth.settings.db_path)) as c:
        c.execute("UPDATE auth_sign_ins SET last_fresh_at = ?", (store.now(),))


def test_setting_the_spotify_app_without_a_fresh_second_factor_is_refused(app, client):
    # source: accounts-AB2.md §6.2 -- changing a credential needs a fresh second factor
    with closing(store.connect(app.extensions["auth"].settings.db_path)) as c:
        c.execute("UPDATE auth_sign_ins SET last_fresh_at = NULL")
    resp = client.post("/settings/spotify-app", data={"client_id": "abc123", "client_secret": "s3cret"})
    assert resp.status_code == 302
    assert "/account/fresh" in resp.headers["Location"]
    with closing(db.connect(A)) as c:
        assert spotify_client.has_app(c) is False


def test_the_secret_is_sealed_never_shown_and_announced_by_email(app, client):
    # source: accounts-AB2.md §6.1/§6.2 -- sealed at rest, never shown back, and a
    # security email goes out
    _signed_in_fresh(app, client)
    resp = client.post("/settings/spotify-app", data={"client_id": "abc123", "client_secret": "s3cret-value-9"})
    assert resp.status_code == 302 and "/settings" in resp.headers["Location"]
    with closing(db.connect(A)) as c:
        assert spotify_client.app_status(c) == {
            "client_id": "abc123", "secret_set": True, "connected": False, "user_name": None}
    assert b"s3cret-value-9" not in open(db.account_path(A), "rb").read()
    page = client.get("/settings").get_data(as_text=True)
    assert "abc123" in page and "s3cret-value-9" not in page
    mails = [open(os.path.join(config_outbox(), f)).read() for f in os.listdir(config_outbox())]
    assert any("Spotify app was set" in m for m in mails)
    assert not any("s3cret-value-9" in m for m in mails)


def config_outbox():
    import config
    return config.MAIL_OUTBOX


def test_removing_the_spotify_app_needs_no_fresh_factor(client, spotify_app):
    # source: accounts-AB2.md §6.2 -- "removing them doesn't"
    resp = client.post("/settings/spotify-app/remove")
    assert resp.status_code == 302 and "/account/fresh" not in resp.headers["Location"]
    with closing(db.connect(A)) as c:
        assert spotify_client.has_app(c) is False


def test_a_ciphertext_copied_to_another_account_does_not_open(app):
    # source: accounts-AB2.md §6.1 -- the AAD names the account and the field
    with closing(db.connect(A)) as a, closing(db.connect(B)) as b:
        spotify_client.set_app(a, "id-a", "secret-of-a")
        spotify_client.set_app(b, "id-b", "secret-of-b")
        sealed = a.execute("SELECT client_secret_enc FROM spotify_app").fetchone()[0]
        b.execute("UPDATE spotify_app SET client_secret_enc = ?", (sealed,))
        b.commit()
        with pytest.raises(Exception):
            spotify_client.get_auth_manager(B)


# -- The round-trip playlist ----------------------------------------------------------


@pytest.mark.parametrize("text, expected", [
    ("3Sr9aUZKYT8DDmWdcRQh00", "3Sr9aUZKYT8DDmWdcRQh00"),
    ("https://open.spotify.com/playlist/3Sr9aUZKYT8DDmWdcRQh00?si=abcdef&pt=xyz", "3Sr9aUZKYT8DDmWdcRQh00"),
    ("spotify:playlist:3Sr9aUZKYT8DDmWdcRQh00", "3Sr9aUZKYT8DDmWdcRQh00"),
    ("https://open.spotify.com/intl-fr/playlist/3Sr9aUZKYT8DDmWdcRQh00", "3Sr9aUZKYT8DDmWdcRQh00"),
    ("https://example.com/playlist/3Sr9aUZKYT8DDmWdcRQh00", None),
    ("tooshort", None),
    ("3Sr9aUZKYT8DDmWdcRQh00; DROP TABLE meta", None),
    ("", None),
])
def test_parse_playlist_id_keeps_only_the_id(text, expected):
    # source: accounts-AB2.md §6.2 -- "the id is parsed out and only the id is kept"
    assert roundtrip.parse_playlist_id(text) == expected


def test_with_no_playlist_set_the_round_trip_refuses_to_start(client, conn):
    # source: accounts-AB2.md §6.4 -- no playlist set -> refuses
    conn.execute("DELETE FROM meta WHERE key = ?", (roundtrip.LOADER_META_KEY,))
    conn.commit()
    with pytest.raises(roundtrip.NoLoaderPlaylist):
        roundtrip.loader_id(conn)
    resp = client.post("/api/roundtrip/start")
    assert resp.status_code == 409
    assert resp.get_json()["error"] == "no_roundtrip_playlist"


# -- Per-account process state -------------------------------------------------------


def test_two_accounts_each_hold_a_job_slot_at_once():
    # source: accounts-AB2.md §4 -- "two accounts each hold a job slot at once"
    release = threading.Event()
    started = {A: threading.Event(), B: threading.Event()}

    def job(account_id):
        started[account_id].set()
        release.wait(5)

    for account_id in (A, B):
        with api_log.as_account(account_id):
            assert jobs.try_start("pull", job, account_id) is True
    assert started[A].wait(5) and started[B].wait(5)
    assert jobs.active(A) == "pull" and jobs.active(B) == "pull"
    with api_log.as_account(A):
        assert jobs.try_start("pull", job, A) is False
    release.set()
    jobs.drain()
    assert jobs.active(A) is None and jobs.active(B) is None


def test_a_request_log_row_lands_in_the_file_of_the_account_that_made_it():
    # source: accounts-AB2.md §4 -- api_request rows in the account whose
    # credentials made the request
    with api_log.as_account(B):
        api_log.record(host="api.spotify.com", method="GET", path="/v1/me", query=None, status=200,
                       duration_ms=5, response_bytes=10, retry_after=None, error=None)
    counts = {}
    for account_id in (A, B):
        with closing(db.connect(account_id)) as c:
            counts[account_id] = c.execute("SELECT COUNT(*) FROM api_request").fetchone()[0]
    assert counts == {A: 0, B: 1}


def test_a_request_with_no_account_is_logged_nowhere_and_does_not_raise(capsys):
    # source: accounts-AB2.md §4 -- "logged nowhere, with a warning to stderr"
    api_log.account_context.set(None)
    api_log.record(host="api.spotify.com", method="GET", path="/v1/me", query=None, status=200,
                   duration_ms=5, response_bytes=10, retry_after=None, error=None)
    assert "not logged" in capsys.readouterr().err
    for account_id in (A, B):
        with closing(db.connect(account_id)) as c:
            assert c.execute("SELECT COUNT(*) FROM api_request").fetchone()[0] == 0


def test_a_recompute_for_one_account_leaves_the_other_accounts_status_alone(conn):
    # source: accounts-AB2.md §4 -- "a recompute requested for A does not recompute B"
    scoring.recompute(conn)
    assert scoring.recompute_status(A)["outcome"] == "ok"
    assert scoring.recompute_status(B).get("outcome") is None


# -- Admin and the v1 API ------------------------------------------------------------


def test_v1_reads_the_admin_accounts_library_whoever_signs_in(app, client, conn):
    # source: accounts-AB2.md D9 -- v1 acts as the admin account, for any caller
    _library_of_a(conn)
    other = _second(app)
    db.ENFORCE_VISIBILITY = True
    assert other.get("/track/t-zebra-1").status_code == 404
    resp = other.get("/api/v1/tracks/t-zebra-1")
    assert resp.status_code == 200
    assert resp.get_json()["name"] == "Zebra Anthem"


def test_a_non_admin_cannot_make_an_invite(app, monkeypatch):
    # source: accounts-AB2.md D11 -- invites are the admin's alone
    import config
    monkeypatch.setattr(config, "SIGNUP_MODE", "invite")
    from auth import flows, gate
    plain = gate.Principal(kind="user", account_id=2, is_admin=False) if hasattr(gate, "Principal") else None
    admin = gate.Principal(kind="user", account_id=1, is_admin=True)
    assert flows.can_invite(plain) is False
    assert flows.can_invite(admin) is True


# -- Rechecks (another account may have done the work meanwhile) -----------------------


def test_a_uri_another_account_resolved_is_not_sent_again(conn):
    # source: accounts-AB2.md §6.5 -- a uri another account resolved between queueing
    # and a batch is not sent
    builders.make_track(conn, "t-resolved-elsewhere", name="r", artists=["ar-r"])
    uri = conn.execute("SELECT uri FROM track WHERE track_id = 't-resolved-elsewhere'").fetchone()[0]
    assert roundtrip._still_unresolved(conn, [uri, "spotify:track:never-resolved"]) == ["spotify:track:never-resolved"]


def test_an_album_another_account_fetched_is_not_fetched_again(conn):
    # source: accounts-AB2.md §6.5 -- an album another account fetched is not fetched again
    builders.make_album(conn, "al-fetched", name="Fetched", total_tracks=2)
    builders.make_track(conn, "t-f1", album_id="al-fetched")
    builders.make_track(conn, "t-f2", album_id="al-fetched")
    builders.make_album(conn, "al-missing", name="Missing", total_tracks=3)
    assert backfill._album_missing(conn, "al-fetched") == 0
    assert backfill._album_missing(conn, "al-missing") == 3
    assert backfill._album_missing(conn, "al-unknown") == 0


# -- Reading back what a job just wrote, and two writers -----------------------------


def test_a_job_reads_back_a_track_it_has_ingested_before_it_commits(app):
    """Under visibility a track nobody owns yet is invisible, so a pull that upserts
    a track and reads it in the same transaction would find nothing without
    db.note_ingested."""
    # source: accounts-AB2.md §8 -- the filtered views must not hide a job's own
    # uncommitted ingest from it
    import fakes
    db.ENFORCE_VISIBILITY = True
    track = fakes.spotify_track("t-fresh", name="Fresh", artists=[fakes.spotify_artist("a-fresh", name="Fresh Artist")])
    with closing(db.connect(B)) as conn:
        snapshot._upsert_track_full(conn, snapshot._parse_track_item(track, "2024-03-01T12:00:00Z", 0))
        assert conn.execute("SELECT name FROM track WHERE track_id = 't-fresh'").fetchone()[0] == "Fresh"
        assert conn.execute("SELECT name FROM artist WHERE artist_id = 'a-fresh'").fetchone()[0] == "Fresh Artist"
        assert conn.execute("SELECT COUNT(*) FROM album").fetchone()[0] == 1
        conn.rollback()
        assert conn.execute("SELECT COUNT(*) FROM track WHERE track_id = 't-fresh'").fetchone()[0] == 0


def test_two_accounts_and_two_connections_of_one_account_all_finish_writing(app):
    # source: accounts-AB2.md §3.3 -- writers that touch both files never wait on each
    # other in a cycle: "two accounts ... and two connections of one account"
    errors = []

    def writer(account_id, tag, n):
        try:
            for i in range(n):
                with closing(db.connect(account_id)) as conn:
                    track = f"t-{tag}-{i}"
                    conn.execute("INSERT INTO catalog.artist (artist_id, name) VALUES (?, ?) "
                                 "ON CONFLICT(artist_id) DO NOTHING", (f"ar-{tag}", tag))
                    conn.execute("INSERT INTO catalog.track (track_id, name, uri) VALUES (?, ?, ?)",
                                 (track, tag, f"spotify:track:{track}"))
                    conn.execute("INSERT INTO snapshot (playlist_id, name, owner) VALUES (?, ?, ?) "
                                 "ON CONFLICT(playlist_id) DO NOTHING", (f"p-{tag}", tag, "o"))
                    conn.execute("INSERT INTO membership (playlist_id, track_id, position) VALUES (?, ?, ?)",
                                 (f"p-{tag}", track, i))
                    conn.commit()
        except Exception as exc:  # reported below, with the thread's name
            errors.append((tag, repr(exc)))

    threads = [threading.Thread(target=writer, args=args) for args in
               ((A, "a1", 20), (A, "a2", 20), (B, "b1", 20), (B, "b2", 20))]
    for t in threads:
        t.start()
    for t in threads:
        t.join(60)
    assert errors == []
    with closing(db.connect(A)) as a, closing(db.connect(B)) as b:
        assert a.execute("SELECT COUNT(*) FROM membership").fetchone()[0] == 40
        assert b.execute("SELECT COUNT(*) FROM membership").fetchone()[0] == 40
        assert a.execute("SELECT COUNT(*) FROM catalog.track").fetchone()[0] == 80
