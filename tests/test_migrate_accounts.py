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


def _build_legacy(extra=None):
    """Library in the test account -> one pre-AB2 file at config.DB_PATH, with the
    new files removed, since the migration refuses to run beside them. `extra(conn)`
    adds more of the library first."""
    conn = db.connect(conftest.TEST_ACCOUNT_ID)
    builders.make_playlist(conn, "pl-1", "Finn All")
    builders.make_track(conn, "t-1", "First Song", album_id=builders.make_album(conn, "al-1", "An Album"),
                        artists=["Some Artist"])
    builders.make_track(conn, "t-2", "Second Song", album_id="al-1", artists=["Some Artist"])
    builders.make_membership(conn, "pl-1", "t-1")
    builders.make_membership(conn, "pl-1", "t-2", removed_at="2026-01-02T00:00:00+00:00")
    builders.make_play(conn, "t-1")
    if extra:
        extra(conn)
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


def _legacy(tmp_path, monkeypatch, extra=None):
    """A pre-AB2 layout, one account in auth.db, an environment app, a token."""
    _build_legacy(extra)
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


@pytest.fixture
def legacy(tmp_path, monkeypatch):
    return _legacy(tmp_path, monkeypatch)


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
    built = meta.pop("shared_built_version")  # AB2b: the account leaves built (§9.6)
    assert built.isdigit()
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


# -- Grouping (AB2b, §9.7) ----------------------------------------------------------

TIERS = ("song", "version", "recording", "release")


def _grouped_library(conn):
    """What the owner had decided by hand before the migration, written the way the
    pre-AB2 code wrote it (apply_partition, mark_reviewed, a pin on the group row):
    - g1,g2   auto-groupable, and grouped by hand exactly as auto-group would
    - h1,h2   grouped by hand, nothing auto-groupable about them
    - c1,c2   auto-groupable, but the owner reviewed them apart
    - n1,n2   auto-groupable and never touched by the owner
    - ar-y    merged into ar-x
    """
    import canonical
    from test_canonical_detect_rules import make

    for a, b, title, isrc in (("g1", "g2", "Willow", "I-G"), ("c1", "c2", "Cardigan", "I-C"),
                              ("n1", "n2", "Betty", "I-N")):
        make(conn, a, title, isrc=isrc, duration_ms=200_000, artists=("ar-x",), album="Album One")
        make(conn, b, title, isrc=isrc, duration_ms=200_000, artists=("ar-x",), album="Album Two")
    make(conn, "h1", "Home", isrc="I-H1", artists=("ar-x",), album="Album Three")
    make(conn, "h2", "Home", isrc="I-H2", artists=("ar-x",), album="Album Four")
    builders.make_artist(conn, "ar-y", name="Other Id")
    canonical.ensure_track_groups(conn)
    for ids, release in ((("g1", "g2"), ("r1", "r2")), (("h1", "h2"), ("r3", "r4"))):
        canonical.apply_partition(conn, {
            t: {"song": "s", "version": "v", "recording": "r", "release": rel}
            for t, rel in zip(ids, release)})
        canonical.mark_reviewed(conn, ids)
    canonical.mark_reviewed_pairs(conn, [("c1", "c2")])  # reviewed, kept apart
    conn.execute("UPDATE canonical_group SET representative_track_id = 'h2' WHERE id = ?",
                 (canonical.groups_for_track(conn, "h1")["song"],))
    conn.execute("INSERT INTO artist_alias (artist_id, canonical_artist_id, decided_at) "
                 "VALUES ('ar-y', 'ar-x', '2026-03-01T00:00:00Z')")
    conn.execute("INSERT INTO reviewed_artist_pair (artist_id_a, artist_id_b, decided_at) "
                 "VALUES ('ar-x', 'ar-y', '2026-03-01T00:00:00Z')")
    conn.commit()


@pytest.fixture
def grouped(tmp_path, monkeypatch):
    return _legacy(tmp_path, monkeypatch, _grouped_library)


def _song(conn, t):
    import canonical
    return canonical.groups_for_track(conn, t)["song"]


def test_the_owners_groups_survive_and_auto_group_adds_what_they_never_decided(grouped):
    # source: §9.7.5 -- "the owner's built state after the migration equals today's,
    # except where auto-group merged in tracks the owner never decided"
    lines = []
    migrate_accounts.migrate(out=lines.append)

    with closing(db.connect(grouped)) as conn:
        assert _song(conn, "g1") == _song(conn, "g2")          # held by auto-group now
        assert _song(conn, "h1") == _song(conn, "h2")          # held by the owner's own decision
        assert _song(conn, "c1") != _song(conn, "c2")          # the owner's separation beats auto-group
        assert _song(conn, "n1") == _song(conn, "n2")          # newly grouped by auto-group
        assert conn.execute("SELECT representative_track_id FROM canonical_group WHERE id = ?",
                            (_song(conn, "h1"),)).fetchone()[0] == "h2"
        assert dict(conn.execute("SELECT artist_id, canonical_artist_id FROM artist_alias").fetchall()) == {
            "ar-y": "ar-x"}
    assert any("tracks auto-group newly grouped: 2 (in 1 groups)" in line for line in lines)


def test_a_decision_auto_group_agrees_with_is_deleted_and_still_holds_by_inheritance(grouped):
    # source: §9.7.4 -- "fully covered by auto-group and agreeing -> deleted
    # (inherited instead)"; otherwise kept, and shared unless it conflicts
    migrate_accounts.migrate(out=lambda line: None)

    with closing(db.connect(grouped)) as conn:
        owned = {r[0] for r in conn.execute("SELECT track_id FROM grouping_decision_track")}
        shared = {r[0] for r in conn.execute(
            "SELECT t.track_id FROM shared_group_decision_track t "
            "JOIN shared_group_decision d ON d.id = t.decision_id WHERE d.source = 'hand'")}
        assert "g1" not in owned and "g2" not in owned
        assert {"h1", "h2"} <= owned and {"h1", "h2"} <= shared
        assert {"c1", "c2"} <= owned and not ({"c1", "c2"} & shared)   # conflicts: own-only
        assert conn.execute("SELECT COUNT(*) FROM reviewed_pair WHERE track_id_a = 'g1'").fetchone()[0] == 1


def test_a_disagreement_is_printed_with_both_groupings(grouped):
    # source: §9.7.6 -- "The report: every disagreement, with track names, the owner's
    # grouping and auto-group's"
    lines = []
    migrate_accounts.migrate(out=lines.append)

    text = "\n".join(lines)
    assert "kept as your own because auto-group disagrees: 1" in text
    assert "yours:      Title c1 [c1]; Title c2 [c2]" not in text  # names are the tracks' own
    assert "yours:      Cardigan [c1]; Cardigan [c2]" in text
    assert "auto-group: Cardigan [c1]; Cardigan [c2]" in text
    assert "kept and shared: 1" in text and "deleted as inherited from auto-group: 1" in text


def test_the_converted_decisions_replay_to_the_old_state_exactly(grouped):
    # source: §9.7.2 -- "replaying only those own decisions reproduces today's
    # partition at all four tiers and today's reviewed pairs and aliases exactly"
    import decisions
    migrate_accounts.migrate(out=lambda line: None)
    with closing(db.connect(grouped)) as conn:
        # Own decisions alone, with auto-group out of the picture: what the owner had.
        for table in ("shared_group_decision",):
            conn.execute(f"DELETE FROM {table}")
        decisions.set_inherit(conn, False)
        conn.commit()
        decisions.build(conn)
        assert _song(conn, "h1") == _song(conn, "h2")
        assert _song(conn, "c1") != _song(conn, "c2")


def test_a_conversion_that_loses_a_decision_fails_and_leaves_nothing(grouped, monkeypatch):
    # source: §9.7.2 -- "The migration fails otherwise"; §5 step 7 -- "Any failure
    # deletes what it made and exits non-zero"
    real = migrate_accounts._convert_to_decisions

    def lossy(conn, state):
        n = real(conn, state)
        conn.execute("DELETE FROM grouping_decision WHERE id = (SELECT MIN(id) FROM grouping_decision "
                     "WHERE id IN (SELECT decision_id FROM grouping_decision_track))")
        return n

    monkeypatch.setattr(migrate_accounts, "_convert_to_decisions", lossy)

    with pytest.raises(migrate_accounts.MigrationError, match="do not replay to today's state"):
        migrate_accounts.migrate(out=lambda line: None)

    _nothing_new_exists()


@pytest.mark.parametrize("track, expected", [
    # The owner's own grouping is lost. Which tier reports it depends on what the
    # auto-group's guess puts back (since AE2 it re-merges the song), so the check is
    # on the failure, not on the tier.
    ("h1", "groups were split"),
    ("c1", "pairs you had separated are merged at song"),   # auto-group overrides a separation
])
def test_a_result_that_splits_or_merges_what_the_owner_decided_fails(grouped, monkeypatch, track, expected):
    # source: §9.7.5 -- nothing the owner decided may change: no group split, no pair
    # the owner separated merged. Each case drops only the one decision that causes it.
    real = migrate_accounts._sort_out_decisions

    def drops_one(conn):
        result = real(conn)
        conn.execute("DELETE FROM grouping_decision WHERE id IN "
                     "(SELECT decision_id FROM grouping_decision_track WHERE track_id = ?)", (track,))
        return result

    monkeypatch.setattr(migrate_accounts, "_sort_out_decisions", drops_one)

    with pytest.raises(migrate_accounts.MigrationError, match="not today's") as err:
        migrate_accounts.migrate(out=lambda line: None)

    assert expected in str(err.value)
    _nothing_new_exists()


def test_the_old_run_log_and_snapshot_tables_are_not_carried_over(tmp_path, monkeypatch):
    # source: §3.2 / D19 -- "auto_group_run and the three auto_group_snapshot_* tables
    # are dropped"; symr.db may still hold them, and the migration must not refuse them
    legacy_id = _legacy(tmp_path, monkeypatch)
    old = sqlite3.connect(config.DB_PATH)
    old.execute("DROP TABLE auto_group_run")  # the fixture's file has the new, catalog-shaped one
    old.execute("CREATE TABLE auto_group_run (id INTEGER PRIMARY KEY, started_at TEXT, finished_at TEXT, "
                "groups_closed INTEGER, tracks_affected INTEGER, undone_at TEXT)")
    old.execute("INSERT INTO auto_group_run (id, groups_closed) VALUES (1, 5)")
    old.execute("CREATE TABLE auto_group_snapshot_reviewed_pair (run_id INTEGER, track_id_a TEXT, "
                "track_id_b TEXT, decided_at TEXT)")
    old.commit()
    old.close()

    migrate_accounts.migrate(out=lambda line: None)

    with closing(sqlite3.connect(config.CATALOG_DB)) as cat:
        # one row: the migration's own run, not the old log's
        assert cat.execute("SELECT COUNT(*) FROM auto_group_run").fetchone()[0] == 1
    with closing(sqlite3.connect(db.account_path(legacy_id))) as acct:
        assert "auto_group_snapshot_reviewed_pair" not in {
            r[0] for r in acct.execute("SELECT name FROM sqlite_master")}
