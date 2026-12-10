"""migrate_accounts.py (docs/specs/accounts-AB2.md §5, §10): the one-time split of
the pre-AB2 `symr.db`.

The legacy file is built from the fixtures' own two-file library (builders into the
test account, then every table copied into one file), so its columns are the
schema's and the expected values are the literals the builders were given.
"""

import hashlib
import os
import sqlite3
from contextlib import closing

import pytest

import config
import db
import migrate_accounts
import roundtrip
import spotify_client
from auth import keys, store
import builders
import conftest


def _sha(path):
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def _build_legacy():
    """Library in the test account -> one pre-AB2 file at config.DB_PATH, with the
    new files removed, since the migration refuses to run beside them."""
    conn = db.connect(conftest.TEST_ACCOUNT_ID)
    builders.make_playlist(conn, "pl-1", "Finn All")
    builders.make_track(conn, "t-1", "First Song", album_id=builders.make_album(conn, "al-1", "An Album"),
                        artists=["Some Artist"])
    builders.make_track(conn, "t-2", "Second Song", album_id="al-1", artists=["Some Artist"])
    builders.make_membership(conn, "pl-1", "t-1")
    builders.make_membership(conn, "pl-1", "t-2", removed_at="2026-01-02T00:00:00+00:00")
    builders.make_play(conn, "t-1")
    conn.execute("INSERT INTO meta (key, value) VALUES ('views_hash', 'abc')")
    conn.execute("INSERT INTO meta (key, value) VALUES ('last_full_pull_at', '2026-01-01T00:00:00+00:00')")
    conn.execute("DELETE FROM meta WHERE key = ?", (roundtrip.LOADER_META_KEY,))
    conn.commit()
    conn.close()

    old = sqlite3.connect(config.DB_PATH)
    old.executescript(db.CATALOG_SCHEMA)
    old.executescript(db.ACCOUNT_SCHEMA)
    old.execute("ATTACH DATABASE ? AS acct", (db.account_path(conftest.TEST_ACCOUNT_ID),))
    old.execute("ATTACH DATABASE ? AS cat", (config.CATALOG_DB,))
    for schema, table_set in (("cat", db.table_names(db.CATALOG_SCHEMA)),
                              ("acct", db.table_names(db.ACCOUNT_SCHEMA))):
        for table in sorted(table_set):
            old.execute(f"DELETE FROM main.{table}")
            old.execute(f"INSERT INTO main.{table} SELECT * FROM {schema}.{table}")
    old.commit()
    old.close()
    for suffix in ("", "-wal", "-shm"):
        os.remove(config.CATALOG_DB + suffix) if os.path.exists(config.CATALOG_DB + suffix) else None
    import shutil
    shutil.rmtree(config.ACCOUNTS_DIR)


@pytest.fixture
def legacy(tmp_path, monkeypatch):
    """A pre-AB2 layout, one account in auth.db, an environment app, a token."""
    _build_legacy()
    keys.load_or_create_secret(config.AUTH_KEY_FILE)
    store.migrate(config.AUTH_DB)
    with closing(store.connect(config.AUTH_DB)) as auth:
        account_id = store.create_account(auth, "o@example.test", "o@example.test", "x", b"h" * 8)
    cache = tmp_path / "cache"
    cache.write_text('{"access_token": "a", "refresh_token": "r", "expires_at": 1}')
    monkeypatch.setenv("SPOTIFY_CLIENT_ID", "env-client-id")
    monkeypatch.setenv("SPOTIFY_CLIENT_SECRET", "env-client-secret-value")
    monkeypatch.setenv("SYMR_SPOTIPY_CACHE", str(cache))
    return account_id


def _nothing_new_exists():
    assert not os.path.exists(config.CATALOG_DB)
    assert not os.path.exists(config.ACCOUNTS_DIR)
    assert not os.path.exists(config.CATALOG_DB + ".migrating")


def test_the_library_lands_in_the_two_files_row_for_row(legacy):
    # source: accounts-AB2.md §5 steps 3 and 7 -- every table copied, counts equal
    lines = []
    assert migrate_accounts.migrate(out=lines.append) == legacy

    with closing(sqlite3.connect(config.CATALOG_DB)) as cat:
        assert cat.execute("SELECT track_id, name FROM track ORDER BY track_id").fetchall() == [
            ("t-1", "First Song"), ("t-2", "Second Song")]
        assert cat.execute("SELECT name FROM album WHERE album_id = 'al-1'").fetchall() == [("An Album",)]
        assert "membership" not in {r[0] for r in cat.execute("SELECT name FROM sqlite_master")}
    with closing(sqlite3.connect(db.account_path(legacy))) as acct:
        assert acct.execute("SELECT playlist_id, track_id, removed_at FROM membership "
                            "ORDER BY track_id").fetchall() == [
            ("pl-1", "t-1", None), ("pl-1", "t-2", "2026-01-02T00:00:00+00:00")]
        assert acct.execute("SELECT COUNT(*) FROM play").fetchone()[0] == 1
        assert "track" not in {r[0] for r in acct.execute("SELECT name FROM sqlite_master")}
    assert any("membership" in line and "2 ->" in line.replace(",", "") for line in lines)


def test_meta_drops_the_views_hash_and_gains_the_round_trip_playlist(legacy):
    # source: accounts-AB2.md §5 step 5 and §3.3 -- today's LOADER_ID becomes the
    # account's setting; the views-hash check is gone
    migrate_accounts.migrate(out=lambda line: None)
    with closing(sqlite3.connect(db.account_path(legacy))) as acct:
        meta = dict(acct.execute("SELECT key, value FROM meta").fetchall())
    assert meta == {"last_full_pull_at": "2026-01-01T00:00:00+00:00",
                    "roundtrip_playlist_id": "3Sr9aUZKYT8DDmWdcRQh00"}


def test_the_account_is_admin_and_owns_the_environment_app_and_token(legacy):
    # source: accounts-AB2.md §5 steps 4 and 5 -- the app and the token are sealed
    # into the account; the account is marked admin
    migrate_accounts.migrate(out=lambda line: None)
    with closing(store.connect(config.AUTH_DB)) as auth:
        assert store.admin_account_id(auth) == legacy
    with closing(db.connect(legacy)) as conn:
        status = spotify_client.app_status(conn)
        assert status["client_id"] == "env-client-id"
        assert status["secret_set"] is True
        assert status["connected"] is True
    raw = open(db.account_path(legacy), "rb").read()
    assert b"env-client-secret-value" not in raw
    assert b"refresh_token" not in raw


def test_without_a_token_file_the_app_is_stored_and_the_owner_reconnects(legacy, monkeypatch, tmp_path):
    # source: accounts-AB2.md §5 step 4 -- the token is carried "so the owner needn't
    # reconnect"; with none to carry, the app still lands
    monkeypatch.setenv("SYMR_SPOTIPY_CACHE", str(tmp_path / "no-such-file"))
    lines = []
    migrate_accounts.migrate(out=lines.append)
    with closing(db.connect(legacy)) as conn:
        assert spotify_client.app_status(conn)["connected"] is False
        assert spotify_client.has_app(conn) is True
    assert any("reconnect" in line for line in lines)


def test_symr_db_is_never_written(legacy):
    # source: accounts-AB2.md §5 step 2 -- it is opened read-only
    before = (_sha(config.DB_PATH), os.stat(config.DB_PATH).st_mtime_ns)
    migrate_accounts.migrate(out=lambda line: None)
    assert (_sha(config.DB_PATH), os.stat(config.DB_PATH).st_mtime_ns) == before


@pytest.mark.parametrize("what", ["no_old", "catalog_exists", "accounts_exists",
                                  "no_client_id", "no_client_secret", "no_key", "no_auth_db"])
def test_each_precondition_is_refused_on_its_own(legacy, monkeypatch, what):
    # source: accounts-AB2.md §5 step 1 -- refuses unless every condition holds
    sha = _sha(config.DB_PATH)
    if what == "no_old":
        os.remove(config.DB_PATH)
        message = "does not exist"
    elif what == "catalog_exists":
        open(config.CATALOG_DB, "wb").close()
        message = "already migrated"
    elif what == "accounts_exists":
        os.makedirs(config.ACCOUNTS_DIR)
        message = "already exists"
    elif what == "no_client_id":
        monkeypatch.delenv("SPOTIFY_CLIENT_ID")
        message = "SPOTIFY_CLIENT_ID"
    elif what == "no_client_secret":
        monkeypatch.delenv("SPOTIFY_CLIENT_SECRET")
        message = "SPOTIFY_CLIENT_SECRET"
    elif what == "no_key":
        os.remove(config.AUTH_KEY_FILE)
        message = "key file"
    else:
        os.remove(config.AUTH_DB)
        message = "does not exist"
    with pytest.raises(migrate_accounts.MigrationError, match=message):
        migrate_accounts.migrate(out=lambda line: None)
    if what not in ("no_old",):
        assert _sha(config.DB_PATH) == sha
    if what not in ("catalog_exists", "accounts_exists"):
        _nothing_new_exists()


@pytest.mark.parametrize("extra", [0, 1])
def test_it_needs_exactly_one_account(legacy, extra):
    # source: accounts-AB2.md §5 step 1 -- `auth.db` holds exactly one account
    with closing(store.connect(config.AUTH_DB)) as auth:
        if extra:
            store.create_account(auth, "b@example.test", "b@example.test", "x", b"g" * 8)
        else:
            auth.execute("DELETE FROM auth_accounts")
    with pytest.raises(migrate_accounts.MigrationError, match=f"holds {2 if extra else 0} accounts"):
        migrate_accounts.migrate(out=lambda line: None)
    _nothing_new_exists()


def test_a_table_it_does_not_know_is_refused(legacy):
    # source: accounts-AB2.md §5 step 7 -- nothing is dropped silently
    with closing(sqlite3.connect(config.DB_PATH)) as old:
        old.execute("CREATE TABLE surprise (x)")
    with pytest.raises(migrate_accounts.MigrationError, match="surprise"):
        migrate_accounts.migrate(out=lambda line: None)
    _nothing_new_exists()


def test_a_column_with_no_place_to_go_is_refused_and_nothing_is_left(legacy):
    # source: accounts-AB2.md §5 step 7 -- any failure deletes what it made
    with closing(sqlite3.connect(config.DB_PATH)) as old:
        old.execute("ALTER TABLE play ADD COLUMN stray TEXT")
    with pytest.raises(migrate_accounts.MigrationError, match="play has columns.*stray"):
        migrate_accounts.migrate(out=lambda line: None)
    _nothing_new_exists()
    with closing(store.connect(config.AUTH_DB)) as auth:
        assert store.admin_account_id(auth) is None


def test_a_count_mismatch_deletes_what_it_made_and_leaves_symr_db_alone(legacy, monkeypatch):
    # source: accounts-AB2.md §5 step 7 -- "any failure deletes what it made"
    real = migrate_accounts._count

    def off_by_one(conn, schema, table, where=""):
        n = real(conn, schema, table, where)
        return n + 1 if (schema, table) == ("main", "play") else n

    monkeypatch.setattr(migrate_accounts, "_count", off_by_one)
    sha = _sha(config.DB_PATH)
    with pytest.raises(migrate_accounts.MigrationError, match=r"play: 1 in symr.db, 2 now"):
        migrate_accounts.migrate(out=lambda line: None)
    _nothing_new_exists()
    assert _sha(config.DB_PATH) == sha
    with closing(store.connect(config.AUTH_DB)) as auth:
        assert store.admin_account_id(auth) is None


def test_main_reports_a_refusal_with_a_nonzero_exit_and_no_traceback(legacy, monkeypatch, capsys):
    # source: accounts-AB2.md §5 step 7 -- "exits non-zero"
    monkeypatch.delenv("SPOTIFY_CLIENT_ID")
    assert migrate_accounts.main() == 1
    err = capsys.readouterr().err
    assert err.startswith("Refused: SPOTIFY_CLIENT_ID is not set")
    assert "Traceback" not in err


def test_the_report_never_contains_the_secret_or_the_token(legacy, capsys):
    # source: accounts-AB2.md §6.1 -- a secret or token never reaches output
    assert migrate_accounts.main() == 0
    out = capsys.readouterr()
    assert "env-client-secret-value" not in out.out + out.err
    assert "refresh_token" not in out.out + out.err


def test_the_app_refuses_to_start_on_the_old_layout_until_it_is_migrated(legacy):
    # source: accounts-AB2.md §3.2 -- never a silent empty start beside an old library
    with pytest.raises(RuntimeError, match="python -m migrate_accounts"):
        db.check_layout()
    migrate_accounts.migrate(out=lambda line: None)
    db.check_layout()


def test_a_wal_mode_symr_db_is_read_without_checkpointing_it(legacy, tmp_path):
    """Production's symr.db is WAL: closing a writable connection to it would
    checkpoint the -wal into the main file, which is a write."""
    # source: accounts-AB2.md §5 step 2 -- `symr.db` is never written, in the state
    # production actually keeps it in (committed rows still in the -wal)
    writer = sqlite3.connect(config.DB_PATH)
    writer.execute("PRAGMA journal_mode=WAL")
    writer.execute("PRAGMA wal_autocheckpoint=0")
    writer.execute("INSERT INTO play (ts, spotify_track_uri, ms_played, row_hash) VALUES "
                   "('2026-01-03T00:00:00+00:00', 'spotify:track:t-1', 1000, 'wal-only-row')")
    writer.commit()
    side = tmp_path / "side"
    side.mkdir()
    for suffix in ("", "-wal"):
        (side / ("symr.db" + suffix)).write_bytes(open(config.DB_PATH + suffix, "rb").read())
    writer.close()
    for suffix in ("", "-wal", "-shm"):
        if os.path.exists(config.DB_PATH + suffix):
            os.remove(config.DB_PATH + suffix)
    for suffix in ("", "-wal"):
        os.replace(side / ("symr.db" + suffix), config.DB_PATH + suffix)
    before = _sha(config.DB_PATH)

    migrate_accounts.migrate(out=lambda line: None)

    assert _sha(config.DB_PATH) == before
    with closing(sqlite3.connect(db.account_path(legacy))) as acct:
        assert acct.execute("SELECT COUNT(*) FROM play").fetchone()[0] == 2


def test_a_row_pointing_at_nothing_is_refused_and_nothing_is_left(legacy):
    # source: accounts-AB2.md §5 step 7 -- the new files are checked before success
    with closing(sqlite3.connect(config.DB_PATH)) as old:
        old.execute("INSERT INTO membership (playlist_id, track_id, position, added_at) "
                    "VALUES ('no-such-playlist', 't-1', 0, '2026-01-01T00:00:00+00:00')")
        old.commit()
    with pytest.raises(migrate_accounts.MigrationError, match="point at nothing"):
        migrate_accounts.migrate(out=lambda line: None)
    _nothing_new_exists()
