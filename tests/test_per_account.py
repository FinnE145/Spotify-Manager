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
from werkzeug.datastructures import MultiDict

import api_log
import artists
import builders
import canonical
import conftest
import db
import decisions
import fakes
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
        db.set_meta(conn, "setup_done", "1")
        conn.commit()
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
    catalog is checked against `app.url_map` both ways. Every v1 GET is swept with
    account B's API key, which acts as B (AB3 §5)."""
    # source: accounts-AB2.md Tests -- "every route in routes_catalog.py answers for
    # account B without any of account A's ids, names or counts"
    _library_of_a(conn)
    cases = [c for c in routes_catalog.cases_for(conn) if c.method == "GET"]
    other = _second(app)
    key = conftest.bearer(conftest.make_api_key(app, B))
    db.ENFORCE_VISIBILITY = True
    seen = 0
    for case in cases:
        if case.path.startswith("/api/v1"):
            # A bearer request is decided by the key alone, never the browser's cookie.
            resp = routes_catalog.issue(conftest._browser(app), case, headers=key)
        else:
            resp = routes_catalog.issue(other, case)
        assert resp.status_code < 500, f"{case.slug} -> {resp.status_code}"
        if case.path.startswith("/api/v1"):
            assert resp.status_code != 401, case.slug  # the key was accepted, so this swept B's view
        body = resp.get_data(as_text=True)
        # An id the request itself named may come back (a 404 saying what it could
        # not find); any other of A's ids in the body came from A's data.
        for asked in re.split(r"[/?&=,]", case.path):
            if "zebra" in asked:
                body = body.replace(asked, "")
        for secret in ("Zebra", "Mango Records", "Quiet Hours", "zebra"):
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


def test_with_no_playlist_set_the_round_trip_refuses_to_start(client, conn, advanced_on):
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


def test_a_key_reads_only_its_own_accounts_library(app, client, conn):
    # source: accounts-AB3.md §5 / Tests -- replaces AB2 D9 ("v1 acts as the admin"): a key
    # acts as its own account, so B's key can't see A's track and A's (the admin's) can
    _library_of_a(conn)
    other = _second(app)
    keyless = conftest._browser(app)
    db.ENFORCE_VISIBILITY = True
    assert other.get("/track/t-zebra-1").status_code == 404
    b_key = conftest.bearer(conftest.make_api_key(app, B))
    a_key = conftest.bearer(conftest.make_api_key(app, A))
    assert keyless.get("/api/v1/tracks/t-zebra-1", headers=b_key).status_code == 404
    resp = keyless.get("/api/v1/tracks/t-zebra-1", headers=a_key)
    assert resp.status_code == 200
    assert resp.get_json()["name"] == "Zebra Anthem"


def test_v1_through_the_cookie_is_the_signed_in_accounts_library_not_the_admins(app, client, conn):
    # source: accounts-AB3.md §5 -- the v1 fallback to the admin is removed: B's cookie on v1
    # is B's library
    _library_of_a(conn)
    other = _second(app)
    db.ENFORCE_VISIBILITY = True
    assert other.get("/api/v1/tracks/t-zebra-1").status_code == 404
    assert client.get("/api/v1/tracks/t-zebra-1").status_code == 200


# -- Rechecks (another account may have done the work meanwhile) -----------------------


def _resolve_after_work_list(monkeypatch, conn, make):
    """Runs `make(conn)` and commits right after the run builds its work list, as
    another account's run finishing meanwhile would."""
    real = roundtrip._work_list

    def work_list_then_someone_else_resolves(c):
        uris = real(c)
        make(conn)
        conn.commit()
        return uris

    monkeypatch.setattr(roundtrip, "_work_list", work_list_then_someone_else_resolves)


def test_a_uri_another_account_resolved_is_not_sent_again(conn, fake_spotify, monkeypatch):
    # source: accounts-AB2.md §6.5 -- "the round-trip drops, just before each batch,
    # every uri that now resolves"; Tests -- "a uri another account resolved between
    # queueing and a batch is not sent". Driven through _run, since the recheck is
    # only worth anything if the run calls it.
    from test_roundtrip import scripted_batches
    fake_spotify.add_playlist(fakes.LOADER_ID, roundtrip.LOADER_NAME)
    builders.make_play(conn, uri="spotify:track:t-later")
    builders.make_play(conn, uri="spotify:track:t-never")
    conn.commit()
    _resolve_after_work_list(monkeypatch, conn, lambda c: builders.make_track(
        c, "t-later", name="r", artists=["ar-r"], isrc="GBAAA0000009"))
    attempted = scripted_batches(monkeypatch, [True, True])

    roundtrip._run()

    assert attempted == [["spotify:track:t-never"]]


def test_a_resolved_track_still_missing_its_isrc_is_still_sent(conn, fake_spotify, monkeypatch):
    # source: scrobbling-R.md §5.2 -- the third arm is resolved tracks with no ISRC, so
    # resolving is not what makes its uri done; the recheck (accounts-AB2.md §6.5)
    # must not drop it. It did, and the arm sent nothing.
    from test_roundtrip import scripted_batches
    fake_spotify.add_playlist(fakes.LOADER_ID, roundtrip.LOADER_NAME)
    builders.make_track(conn, "t-noisrc", isrc=None)
    builders.make_play(conn, uri="spotify:track:t-noisrc")
    builders.make_track(conn, "t-settled", isrc=None)
    builders.make_play(conn, uri="spotify:track:t-settled")
    conn.commit()
    # Settled by another account's run after this one listed it: no longer needed.
    _resolve_after_work_list(monkeypatch, conn, lambda c: c.execute(
        "INSERT INTO track_isrc_absent (track_id) VALUES ('t-settled')"))
    attempted = scripted_batches(monkeypatch, [True, True])

    roundtrip._run()

    assert attempted == [["spotify:track:t-noisrc"]]


def test_an_album_another_account_filled_in_is_not_fetched(conn, fake_spotify, monkeypatch):
    # source: accounts-AB2.md §6.5 -- "the backfill re-derives an album's missing count
    # just before fetching it" and skips it at zero requests; Tests -- "an album
    # another account fetched is not fetched again". Through _run, after the work list.
    from test_backfill import generation_with_album
    builders.make_album(conn, album_id="al-filled", total_tracks=2)
    generation_with_album(conn, 1, "al-filled", ["t-f1"])
    real = backfill.work_list

    def work_list_then_someone_else_pulls(c, n):
        wl = real(c, n)
        assert wl["albums"] == ["al-filled"]
        builders.make_track(conn, "t-f2", album_id="al-filled")
        conn.commit()
        return wl

    monkeypatch.setattr(backfill, "work_list", work_list_then_someone_else_pulls)

    backfill._run(7)

    assert [call for call in fake_spotify.calls if call[0] == "album"] == []
    assert backfill.get_status()["requests"] == 0


def test_an_albums_missing_count_subtracts_what_is_owned_and_what_is_queued(conn):
    # source: accounts-AB2.md §6.5 -- the recheck is _settled_map's number for one album
    builders.make_album(conn, "al-q", name="Queued", total_tracks=3)
    builders.make_track(conn, "t-q1", album_id="al-q")
    assert backfill._album_missing(conn, "al-q") == 2
    conn.execute("INSERT INTO wanted_uri (uri, source, album_id) VALUES ('spotify:track:t-q2', 'album', 'al-q')")
    assert backfill._album_missing(conn, "al-q") == 1
    assert backfill._album_missing(conn, "al-unknown") == 0
    assert backfill._album_missing(conn, "al-q") == backfill._settled_map(conn)["al-q"]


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


def _race(opens, n=2):
    """What `n` threads calling `opens` at the same moment raised."""
    errors, together = [], threading.Barrier(n)

    def run():
        together.wait()
        try:
            opens().close()
        except Exception as exc:
            errors.append(repr(exc))

    threads = [threading.Thread(target=run) for _ in range(n)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(60)
    return errors


def test_two_first_connections_to_a_new_account_both_open(app):
    # source: accounts-AB2.md §3.3 -- a new account's file is made by its first connection; two at
    # once failed about one time in three, so forty of them all passing is the lock, not luck
    assert [e for account_id in range(100, 140) for e in _race(lambda: db.connect(account_id))] == []
    with closing(db.connect(100)) as conn:
        assert conn.execute("SELECT COUNT(*) FROM board").fetchone()[0] == 1


def test_two_first_connections_to_a_new_catalog_both_open(app, tmp_path, monkeypatch):
    # source: accounts-AB2.md §3.3 -- the same race on the other file
    errors = []
    for i in range(40):
        monkeypatch.setattr(db.config, "CATALOG_DB", str(tmp_path / f"catalog-{i}.db"))
        errors += _race(db.connect_catalog)
    assert errors == []


# -- The settings switches, posted as a browser posts them ------------------------------


def _browser_form(page, action, check):
    """What a browser sends for the form posting to `action`: every named input in
    document order, a checkbox only when checked (`check` says which are). Posting a
    hand-written dict instead hid a hidden `0` the browser sends before the box's `1`."""
    form = re.search(r'<form[^>]*action="' + re.escape(action) + r'"[^>]*>(.*?)</form>', page, re.S).group(1)
    data = []
    for tag in re.findall(r"<input[^>]*>", form):
        name = re.search(r'name="([^"]+)"', tag)
        if name is None:
            continue
        value = re.search(r'value="([^"]*)"', tag)
        value = value.group(1) if value else "on"
        if 'type="checkbox"' in tag:
            if name.group(1) in check:
                data.append((name.group(1), value))
        else:
            data.append((name.group(1), value))
    return data


@pytest.mark.parametrize("action,field,read", [
    ("/settings/scrobbler", "enabled", lambda c: db.get_meta(c, "scrobble_enabled") != "0"),
    ("/settings/shared", "inherit", lambda c: decisions.inherits(c)),
])
def test_each_settings_switch_turns_off_and_back_on_as_a_browser_posts_it(client, conn, action, field, read):
    # source: accounts-AB2.md §6.2 (scrobbler on/off) and §9.4 (the inherit switch)
    for on in (False, True, False, True):
        page = client.get("/settings").get_data(as_text=True)
        resp = client.post(action, data=MultiDict(_browser_form(page, action, {field} if on else set())))
        assert resp.status_code == 302
        conn.rollback()  # a fresh read of what the request committed
        assert read(conn) is on


# -- Inherited artist merges and visibility ---------------------------------------------


def _a_merges_two_artists_of_its_own(conn):
    builders.make_artist(conn, "ar-xylo", name="Xylophonic Band")
    builders.make_artist(conn, "ar-xylo2", name="Xylophonic Band.")
    builders.make_track(conn, "t-xylo", name="Xa", artists=["ar-xylo"])
    builders.make_track(conn, "t-xylo2", name="Xb", artists=["ar-xylo2"])
    playlist = builders.make_playlist(conn, "p-xylo", name="A list")
    builders.make_membership(conn, playlist_id=playlist, track_id="t-xylo")
    builders.make_membership(conn, playlist_id=playlist, track_id="t-xylo2")
    conn.commit()
    artists.mark_same(conn, "ar-xylo", "ar-xylo2")


def test_an_inherited_merge_never_shows_another_accounts_artists(app, client, conn):
    # source: accounts-AB2.md §8 -- "Anything not visible answers exactly as an unknown
    # id does"; §10 -- one account's data never reaches another's page. An inherited
    # alias row named two artists B has no way to reach, and both became visible.
    _a_merges_two_artists_of_its_own(conn)
    other = _second(app)
    db.ENFORCE_VISIBILITY = True
    with closing(db.connect(B)) as cb:
        decisions.build(cb)
        assert cb.execute("SELECT COUNT(*) FROM artist_alias").fetchone()[0] == 1  # it did inherit
        assert cb.execute("SELECT COUNT(*) FROM artist").fetchone()[0] == 0
    for artist_id in ("ar-xylo", "ar-xylo2"):
        seen, unknown = other.get(f"/artist/{artist_id}"), other.get("/artist/ar-no-such")
        assert seen.status_code == unknown.status_code == 404
        assert seen.data.replace(artist_id.encode(), b"X") == unknown.data.replace(b"ar-no-such", b"X")
    for path in ("/grouping", "/grouping?others=1"):
        body = other.get(path).get_data(as_text=True)
        assert "ar-xylo" not in body and "Xylophonic" not in body


def test_a_visible_artist_brings_the_artist_it_was_merged_into(app, conn):
    # source: visibility.py -- a merged artist's canonical resolves whatever else the
    # account reaches, or its page loses the artist it now resolves to
    builders.make_artist(conn, "ar-own", name="Own Name")
    builders.make_artist(conn, "ar-canon", name="Canonical Name")  # credited on nothing
    builders.make_track(conn, "t-own", name="Own", artists=["ar-own"])
    playlist = builders.make_playlist(conn, "p-own", name="Own list")
    builders.make_membership(conn, playlist_id=playlist, track_id="t-own")
    conn.execute("INSERT INTO artist_alias (artist_id, canonical_artist_id) VALUES ('ar-own', 'ar-canon')")
    conn.commit()
    db.ENFORCE_VISIBILITY = True
    with closing(db.connect(A)) as ca:
        assert {r[0] for r in ca.execute("SELECT artist_id FROM artist")} == {"ar-own", "ar-canon"}


def test_an_artist_page_lists_only_the_merged_ids_the_account_can_see(app, client, conn):
    # source: accounts-AB2.md §8 -- nothing invisible reaches a page; the alias table
    # holds merges inherited from other accounts, over artists this one may not reach
    builders.make_artist(conn, "ar-seen", name="Seen Artist")
    builders.make_artist(conn, "ar-hidden-elsewhere", name="Hidden Artist")  # credited on nothing
    builders.make_artist(conn, "ar-seen-too", name="Seen Too")
    builders.make_track(conn, "t-seen", name="Seen", artists=["ar-seen"])
    builders.make_track(conn, "t-seen-too", name="Seen 2", artists=["ar-seen-too"])
    playlist = builders.make_playlist(conn, "p-seen", name="Seen list")
    builders.make_membership(conn, playlist_id=playlist, track_id="t-seen")
    builders.make_membership(conn, playlist_id=playlist, track_id="t-seen-too")
    conn.executemany("INSERT INTO artist_alias (artist_id, canonical_artist_id) VALUES (?, 'ar-seen')",
                     [("ar-hidden-elsewhere",), ("ar-seen-too",)])
    conn.commit()
    db.ENFORCE_VISIBILITY = True
    page = client.get("/artist/ar-seen").get_data(as_text=True)
    assert "ar-seen-too" in page
    assert "ar-hidden-elsewhere" not in page
    assert "ar-hidden-elsewhere" not in client.get("/api/v1/artists/ar-seen").get_data(as_text=True)


def test_a_playlist_saved_mid_run_is_never_written_by_that_run(conn, fake_spotify, monkeypatch):
    # source: accounts-AB2.md §10 -- "The round-trip writing to any playlist its guard
    # did not just verify for that account" must never happen. The setting can change
    # while a run is going; every write re-read it.
    fake_spotify.add_playlist(fakes.LOADER_ID, roundtrip.LOADER_NAME)
    other_id = "1" * 22
    fake_spotify.add_playlist(other_id, roundtrip.LOADER_NAME)
    builders.make_play(conn, uri="spotify:track:t-mid")
    conn.commit()
    real_guard = roundtrip._guard

    def guard_then_settings_change(c, sp):
        leftovers = real_guard(c, sp)
        db.set_meta(conn, roundtrip.LOADER_META_KEY, other_id)
        conn.commit()
        return leftovers

    monkeypatch.setattr(roundtrip, "_guard", guard_then_settings_change)

    roundtrip._run()

    assert fake_spotify.replacements, "the run wrote nothing at all"
    assert {playlist_id for playlist_id, _ in fake_spotify.replacements} == {fakes.LOADER_ID}


def test_no_write_reaches_spotify_on_a_connection_no_guard_has_passed(conn, fake_spotify):
    # source: accounts-AB2.md §6.4 -- the guard verifies before any write, zero writes
    # if it has not
    fake_spotify.add_playlist(fakes.LOADER_ID, roundtrip.LOADER_NAME)
    with pytest.raises(RuntimeError, match="no guard"):
        roundtrip._load_with_repair(conn, fake_spotify, "batch 1/1", ["spotify:track:t1"])
    assert fake_spotify.replacements == []


# -- Saving the round-trip playlist on /settings (§6.2) -----------------------------------


def test_the_settings_page_prints_nothing_a_query_string_says(client):
    # source: everyone-settings-AE2.md §4.1 -- "/settings stops reading ?msg=, ?problem=,
    # ?status= and ?mail=" (replaces the closed-table query-string rule)
    page = client.get(
        "/settings?problem=Your+account+is+suspended&msg=app_saved&problem=playlist_owner"
        "&status=404&mail=0"
    ).get_data(as_text=True)
    assert "suspended" not in page
    assert "Spotify app saved." not in page
    assert "That playlist is not yours." not in page
    assert "security email" not in page


def _save_playlist(client, conn, text):
    """The saved id and what the next /settings load says (the flash)."""
    resp = client.post("/settings/playlist", data={"playlist": text})
    assert resp.status_code == 302 and resp.headers["Location"].endswith("/settings")
    conn.rollback()
    return client.get("/settings").get_data(as_text=True), db.get_meta(conn, roundtrip.LOADER_META_KEY)


@pytest.fixture
def connected(conn, fake_spotify):
    """The account knows whose its token is, as /callback leaves it."""
    spotify_client.set_app(conn, "abc123", "secret")
    spotify_client.set_user(conn, fake_spotify.user["id"], "Me")
    db.set_meta(conn, roundtrip.LOADER_META_KEY, "")
    conn.commit()
    return fake_spotify


def test_saving_a_share_link_keeps_only_the_verified_id(client, conn, connected):
    # source: accounts-AB2.md §6.2 -- "the id is parsed out and only the id is kept";
    # saving verifies the name + owner guard live, one request
    good = "2" * 22
    connected.add_playlist(good, roundtrip.LOADER_NAME)
    location, saved = _save_playlist(
        client, conn, f"https://open.spotify.com/playlist/{good}?si=abcdef&pt=secretish")
    assert "Round-trip playlist saved." in location
    assert saved == good
    assert [c[0] for c in connected.calls].count("playlist") == 1


@pytest.mark.parametrize("problem", ["playlist_name", "playlist_owner", "playlist_unreadable", "not_a_playlist"])
def test_a_playlist_that_fails_the_guard_is_never_saved(client, conn, connected, problem):
    # source: accounts-AB2.md §6.2/§6.4 -- name equals the loader's and the owner is the
    # account's own Spotify user, both read live, or nothing is saved
    pid = "3" * 22
    if problem == "playlist_name":
        connected.add_playlist(pid, "My real favourites")
    elif problem == "playlist_owner":
        connected.add_playlist(pid, roundtrip.LOADER_NAME, owner_id="someone-else")
    text = "not a playlist at all" if problem == "not_a_playlist" else pid
    location, saved = _save_playlist(client, conn, text)
    assert {
        "playlist_name": "That playlist is not named",
        "playlist_owner": "That playlist is not yours.",
        "playlist_unreadable": "Spotify did not return that playlist.",
        "not_a_playlist": "That is not a playlist link or id.",
    }[problem] in location
    assert not saved


def test_a_playlist_cannot_be_saved_before_the_account_knows_its_spotify_user(client, conn, fake_spotify):
    # source: accounts-AB2.md "Where the implementation departed" 10 -- refused until
    # the owner reconnects once
    pid = "4" * 22
    fake_spotify.add_playlist(pid, roundtrip.LOADER_NAME)
    location, saved = _save_playlist(client, conn, pid)
    assert "Connect to Spotify first." in location
    assert saved != pid


def test_an_empty_playlist_field_clears_the_setting(client, conn, connected):
    # source: accounts-AB2.md §6.4 -- no setting means the round-trip refuses to start
    db.set_meta(conn, roundtrip.LOADER_META_KEY, "5" * 22)
    conn.commit()
    location, saved = _save_playlist(client, conn, "  ")
    assert "Round-trip playlist cleared." in location and saved is None


# -- Visibility: each remaining inclusion rule and when the sets refresh -----------------


def _visible_tracks(account_id=A):
    with closing(db.connect(account_id)) as c:
        return {r[0] for r in c.execute("SELECT track_id FROM track")}


def _own_playlist_with(conn, *track_ids, playlist_id="p-own-vis"):
    playlist = builders.make_playlist(conn, playlist_id, name="Own")
    for track_id in track_ids:
        builders.make_membership(conn, playlist_id=playlist, track_id=track_id)


def test_a_play_of_a_relinked_uri_makes_the_track_it_resolves_to_visible(conn):
    # source: accounts-AB2.md §8 -- "every track its plays resolve to through
    # played_uri_track", which unions track_uri_alias
    builders.make_track(conn, "t-relinked", name="R")
    conn.execute("INSERT INTO track_uri_alias (requested_uri, track_id) VALUES ('spotify:track:t-old', 't-relinked')")
    builders.make_play(conn, uri="spotify:track:t-old")
    conn.commit()
    db.ENFORCE_VISIBILITY = True
    assert "t-relinked" in _visible_tracks()


def test_an_artist_credited_only_on_an_own_album_is_visible(conn):
    # source: accounts-AB2.md §8 -- "Its visible albums and artists are those of its
    # visible tracks": an album's own credits included
    builders.make_artist(conn, "ar-album-only", name="Album Credit")
    builders.make_artist(conn, "ar-track", name="Track Credit")
    album = builders.make_album(conn, "al-own", name="Own Album", artists=["ar-album-only"])
    builders.make_track(conn, "t-on-album", name="T", album_id=album, artists=["ar-track"])
    _own_playlist_with(conn, "t-on-album")
    conn.commit()
    db.ENFORCE_VISIBILITY = True
    with closing(db.connect(A)) as c:
        assert {r[0] for r in c.execute("SELECT artist_id FROM artist")} == {"ar-album-only", "ar-track"}


def test_a_new_connection_sees_what_another_connection_just_committed(conn):
    # source: accounts-AB2.md §8 -- "cached per account on both files' data versions":
    # a commit anywhere moves the cache, never a stale set
    builders.make_track(conn, "t-first")
    builders.make_track(conn, "t-later-own")
    _own_playlist_with(conn, "t-first")
    conn.commit()
    db.ENFORCE_VISIBILITY = True
    assert _visible_tracks() == {"t-first"}
    with closing(db.connect(A)) as writer:
        writer.execute("INSERT INTO membership (playlist_id, track_id, added_at) VALUES ('p-own-vis', 't-later-own', '2026-01-01T00:00:00Z')")
        writer.commit()
    assert _visible_tracks() == {"t-first", "t-later-own"}


def test_a_long_lived_connection_sees_others_commits_after_its_own(conn):
    # source: db.py _Visible -- a connection's sets end with its transaction; a job's
    # connection lives through many, and must not keep the first one's view
    builders.make_track(conn, "t-first")
    builders.make_track(conn, "t-later-own")
    _own_playlist_with(conn, "t-first")
    conn.commit()
    db.ENFORCE_VISIBILITY = True
    with closing(db.connect(A)) as job, closing(db.connect(A)) as other:
        assert job.execute("SELECT COUNT(*) FROM track").fetchone()[0] == 1
        other.execute("INSERT INTO membership (playlist_id, track_id, added_at) VALUES ('p-own-vis', 't-later-own', '2026-01-01T00:00:00Z')")
        other.commit()
        db.set_meta(job, "job_mark", "1")
        job.commit()
        assert job.execute("SELECT COUNT(*) FROM track").fetchone()[0] == 2


def test_a_track_no_longer_visible_has_no_by_track_link(app, client, conn):
    # source: accounts-AB2.md §8.1 -- "A track the viewer can't see ... answers exactly as
    # an unknown id does"; its grouping row outlives its visibility
    builders.make_track(conn, "t-was-wanted")
    conn.execute("INSERT INTO wanted_uri (uri, source) VALUES ('spotify:track:t-was-wanted', 'album')")
    conn.commit()
    db.ENFORCE_VISIBILITY = True
    assert client.get("/song/by-track/t-was-wanted").status_code == 302
    conn.execute("DELETE FROM wanted_uri")
    conn.commit()
    assert client.get("/song/by-track/t-was-wanted").status_code == client.get("/song/by-track/t-nope").status_code == 404


# -- Two writers in opposite orders -------------------------------------------------------


def test_two_connections_writing_the_two_files_in_opposite_orders_both_finish(app, monkeypatch):
    # source: accounts-AB2.md §3.3 -- "Two connections must never be able to wait on
    # each other (one holding the catalog and wanting an account file, the other the
    # reverse)". With a deferred BEGIN each takes the first file it writes and waits on
    # the other's; IMMEDIATE takes both at once, so the second simply waits.
    monkeypatch.setattr(db, "_BUSY_TIMEOUT_SECONDS", 2)
    first_has_main = threading.Event()
    second_has_catalog = threading.Event()
    errors = []

    def account_then_catalog():
        try:
            with closing(db.connect(A)) as c:
                db.set_meta(c, "order", "a")
                first_has_main.set()
                second_has_catalog.wait(0.5)
                db.set_catalog_meta(c, "order_a", "1")
                c.commit()
        except Exception as e:  # noqa: BLE001 -- the assertion below names it
            errors.append(e)

    def catalog_then_account():
        try:
            first_has_main.wait(2)
            with closing(db.connect(A)) as c:
                db.set_catalog_meta(c, "order_b", "1")
                second_has_catalog.set()
                db.set_meta(c, "order", "b")
                c.commit()
        except Exception as e:  # noqa: BLE001
            errors.append(e)

    threads = [threading.Thread(target=account_then_catalog), threading.Thread(target=catalog_then_account)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(10)
    assert errors == []
    with closing(db.connect(A)) as c:
        assert db.get_catalog_meta(c, "order_a") == db.get_catalog_meta(c, "order_b") == "1"


# -- Credentials and the settings page ----------------------------------------------------


def test_replacing_the_app_drops_the_token_issued_for_the_old_one(conn):
    # source: spotify_client.set_app -- "one issued for another app does not refresh
    # under this one"
    spotify_client.put_app_for_migration(conn, "old", "old-secret", {"access_token": "t"})
    assert spotify_client.app_status(conn)["connected"] is True
    spotify_client.set_app(conn, "new", "new-secret")
    assert spotify_client.app_status(conn)["connected"] is False


def test_the_secret_shows_as_not_set_until_there_is_one(client, conn, monkeypatch):
    # source: accounts-AB2.md §6.2 -- "the secret as Set / Not set"; and /settings and
    # /account are exempt from the Spotify guard, or nobody could set an app up (§6.3)
    import app as app_module
    monkeypatch.setattr(app_module, "get_spotify_client", lambda account_id=None: None)
    resp = client.get("/settings")
    assert resp.status_code == 200
    assert "Not set" in resp.get_data(as_text=True)
    sent = client.get("/")
    assert sent.headers["Location"].endswith("/settings")
    # The owner's call at verify: the page says why every link leads here.
    assert "Add a Spotify app here first." in client.get(sent.headers["Location"]).get_data(as_text=True)
    assert client.get("/spotify/login").headers["Location"].endswith("/settings")
    spotify_client.set_app(conn, "abc123", "s")
    page = client.get("/settings").get_data(as_text=True)
    assert "Not set" not in page and "Set</span>" in page


def test_removing_the_app_sends_the_security_email(client, spotify_app):
    # source: accounts-AB2.md §6.2 -- "removing does too" (send a security email)
    client.post("/settings/spotify-app/remove")
    mails = [open(os.path.join(config_outbox(), f)).read() for f in os.listdir(config_outbox())]
    assert any("Spotify app was removed" in m for m in mails)


@pytest.mark.parametrize("query,lands", [("?return=settings", "/settings"), ("", "/")])
def test_the_callback_returns_to_where_the_connection_started(client, spotify_app, monkeypatch, query, lands):
    # source: accounts-AB2.md "Where the implementation departed" 7 -- /callback goes
    # back to /settings or to the page that started the login, a closed set
    import app as app_module
    monkeypatch.setattr(app_module, "get_spotify_client", lambda account_id=None: None)
    started = client.get("/spotify/login" + query)
    assert started.status_code == 302 and "accounts.spotify.com" in started.headers["Location"]
    with client.session_transaction() as sess:
        state = sess["oauth_state"]

    class _Manager:
        def get_access_token(self, code, as_dict=False):
            return None

    monkeypatch.setattr(app_module, "get_auth_manager", lambda account_id=None: _Manager())
    resp = client.get(f"/callback?state={state}&code=c")
    assert resp.status_code == 302
    assert resp.headers["Location"] == lands


# -- Whose requests are whose ---------------------------------------------------------------


def test_a_request_on_an_accounts_credentials_is_logged_to_it_whoever_the_thread_is(app, client):
    # source: accounts-AB2.md §4 -- "a token refresh is logged against the account whose
    # token it is"; Tests -- "including a token refresh". The thread here is A's; the
    # credentials are B's. Network is blocked, which still records the attempt.
    import config
    _second(app)
    with closing(db.connect(B)) as c:
        spotify_client.put_app_for_migration(c, "b-client-id", "b-client-secret", {
            "access_token": "t", "refresh_token": "r", "expires_at": 9999999999,
            "scope": config.SPOTIFY_SCOPES})
    with api_log.as_account(A):
        for session in (spotify_client.get_auth_manager(B)._session,
                        spotify_client.get_spotify_client(B)._session):
            with pytest.raises(Exception):
                session.get("https://accounts.spotify.com/api/token")
    counts = {}
    for account_id in (A, B):
        with closing(db.connect(account_id)) as c:
            counts[account_id] = c.execute("SELECT COUNT(*) FROM api_request").fetchone()[0]
    assert counts == {A: 0, B: 2}


def test_the_dev_sign_in_acts_as_the_admin_account(app, client, conn):
    # source: accounts-AB2.md §3.3 / D9 -- "the dev sign-in ... act[s] as the admin account"
    _library_of_a(conn)
    db.ENFORCE_VISIBILITY = True
    dev = conftest._browser(app)
    secret = open(os.environ["SYMR_DEV_LOGIN_FILE"]).read().strip()
    assert dev.post("/dev-login", data={"secret": secret}).status_code == 200
    assert dev.get("/track/t-zebra-1").status_code == 200


def test_stopping_one_accounts_job_leaves_anothers_running():
    # source: accounts-AB2.md §4 -- "stop flags per account"
    with jobs._lock:
        jobs._active.update({A: "snapshot", B: "snapshot"})
    try:
        with api_log.as_account(A):
            assert jobs.request_stop("snapshot") is True
            assert jobs.stop_requested() is True
        with api_log.as_account(B):
            assert jobs.stop_requested() is False
    finally:
        with jobs._lock:
            jobs._active.clear()
            jobs._stop_requested.clear()


def test_a_shared_queue_item_is_settled_only_when_own_decisions_cover_every_pair(conn):
    # source: accounts-AB2.md §9.4 -- "saving ... records an own decision, which is what
    # takes the item out"; one own pair of three is not the item
    decisions._record(conn, {}, [("ta", "tb")])
    assert decisions.own_covers(conn, ["ta", "tb"]) is True
    assert decisions.own_covers(conn, ["ta", "tb", "tc"]) is False


def test_a_hand_decision_holds_the_write_lock_before_it_reads_the_groups(conn, monkeypatch):
    # source: accounts-AB2.md §9.2 -- a rebuild runs in the background; a decision that
    # read the groups before locking could write against ids the rebuild replaced
    seen = []
    real = canonical.apply_partition
    monkeypatch.setattr(canonical, "apply_partition",
                        lambda c, labels, **k: seen.append(c.in_transaction) or real(c, labels, **k))
    builders.make_track(conn, "ta")
    builders.make_track(conn, "tb")
    canonical.ensure_track_groups(conn)
    conn.commit()
    labels = {t: {"song": "x", "version": "x", "recording": "x", "release": "x"} for t in ("ta", "tb")}
    decisions.apply(conn, labels, decisions.all_pairs(["ta", "tb"]))
    assert seen == [True]


def test_the_retry_after_a_rejected_batch_also_goes_to_the_verified_playlist(conn, fake_spotify, monkeypatch):
    # source: accounts-AB2.md §10 -- no write to a playlist the guard did not verify,
    # the repair path's retry included (the mid-run test above never reaches it)
    fake_spotify.add_playlist(fakes.LOADER_ID, roundtrip.LOADER_NAME)
    conn.loader_playlist_id = fakes.LOADER_ID  # what the guard verified
    db.set_meta(conn, roundtrip.LOADER_META_KEY, "1" * 22)  # the setting since
    conn.commit()
    fake_spotify.fail("playlist_replace_items", fakes.bad_request(), times=1)
    monkeypatch.setattr(roundtrip, "_probe_dead", lambda uris: {"spotify:track:bad"})

    roundtrip._load_with_repair(conn, fake_spotify, "batch 1/1", ["spotify:track:good", "spotify:track:bad"])

    assert fake_spotify.replacements == [(fakes.LOADER_ID, ["spotify:track:good"])]
