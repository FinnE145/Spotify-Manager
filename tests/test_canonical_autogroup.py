"""The server's auto-group run (docs/specs/accounts-AB2.md §9.5, D19).

The rule (`canonical_detect._auto_group_pair`, `auto_group_closable`) is tested in
`test_canonical_detect_queues.py`; this file is about what a run *stores*: one shared
decision per closed group, a pure function of the catalog and the shared aliases,
replaced wholesale, bumping the shared version only when it changed, and retiring the
shared hand decisions it now conflicts with.

Runs go through a catalog-only connection, as the worker's do; tracks are built
through an account connection (the catalog is attached to it).
"""

import time

import pytest

import canonical_autogroup as autogroup
import conftest
import db
import decisions
from test_canonical_detect_rules import make


@pytest.fixture
def cat():
    connection = db.connect_catalog()
    yield connection
    connection.close()


def qualifying_pair(conn, base="Willow", ids=("ta", "tb"), albums=("Album One", "Album Two"), **kw):
    """Two tracks the rule matches on: same ISRC, normalized title, duration and
    explicit flag, on different albums."""
    for track_id, album in zip(ids, albums):
        make(conn, track_id, base, isrc=f"ISRC-{base}", duration_ms=200_000, album=album, **kw)
    return list(ids)


def stored(cat):
    """{frozenset of (track, release label)} for every *certain* auto decision."""
    return {
        frozenset((member[0], member[4]) for member in members)
        for certain, members in autogroup._stored(cat)
        if certain
    }


def guessed(cat):
    """{frozenset of (track, song, version, recording, release label)} for every guess."""
    return {members for certain, members in autogroup._stored(cat) if not certain}


def test_a_run_stores_one_shared_decision_per_closed_group(conn, cat):
    # source: §9.5 -- "It runs over the whole catalog"; one decision per group, one
    # song / version / recording label and a release label per album
    qualifying_pair(conn)
    qualifying_pair(conn, base="Cardigan", ids=("tc", "td"))

    run = autogroup.run(cat)

    assert stored(cat) == {
        frozenset({("ta", "auto:release:album one"), ("tb", "auto:release:album two")}),
        frozenset({("tc", "auto:release:album one"), ("td", "auto:release:album two")}),
    }
    assert (run["groups"], run["tracks"], run["changed"]) == (2, 4, 1)
    rows = cat.execute(
        "SELECT DISTINCT song_label, version_label, recording_label FROM shared_group_decision_track"
    ).fetchall()
    assert [tuple(r) for r in rows] == [("auto:song", "auto:version", "auto:recording")]


def test_a_group_the_rule_does_not_close_stores_nothing(conn, cat):
    # source: E §3.1 -- a group closes only when the rule matches on every pair
    make(conn, "ta", "Cardigan", isrc="ISRC-C", duration_ms=200_000)
    make(conn, "tb", "Cardigan", isrc="ISRC-C", duration_ms=240_000, album="Album Two")

    run = autogroup.run(cat)

    assert stored(cat) == set()
    # Nothing certain, but the pre-fill's guess about the pair is stored, which is a change.
    assert (run["groups"], run["changed"]) == (0, 1)


def test_the_result_ignores_every_accounts_reviewed_state(conn, cat):
    # source: §9.5 -- "ignoring every account's reviewed state: it is a pure function
    # of the catalog"
    qualifying_pair(conn)
    before = autogroup.compute(cat)
    conn.execute("INSERT INTO reviewed_pair (track_id_a, track_id_b) VALUES ('ta', 'tb')")
    conn.commit()

    assert autogroup.compute(cat) == before != set()


def test_an_accounts_own_aliases_do_not_change_it_but_a_shared_alias_does(conn, cat):
    # source: §9.5 -- "the shared alias list only (never any account's own aliases, so
    # its result is the same for everyone)"
    make(conn, "ta", "Willow", isrc="ISRC-W", duration_ms=200_000, artists=("ar-one",))
    make(conn, "tb", "Willow", isrc="ISRC-W", duration_ms=200_000, artists=("ar-two",), album="Album Two")
    assert autogroup.compute(cat) == set()  # two artist ids, no overlap: no candidate

    conn.execute("INSERT INTO artist_alias (artist_id, canonical_artist_id) VALUES ('ar-two', 'ar-one')")
    conn.commit()
    assert autogroup.compute(cat) == set()  # the account's own alias is nobody else's

    cat.execute(
        "INSERT INTO shared_alias_decision (account_id, kind, artist_id_a, artist_id_b, "
        "canonical_artist_id) VALUES (2, 'same', 'ar-two', 'ar-one', 'ar-one')"
    )
    cat.commit()
    assert len(autogroup.compute(cat)) == 1


def test_a_run_that_changes_nothing_does_not_bump_the_shared_version(conn, cat):
    # source: §9.5 -- "bumps shared_version only if they changed"
    qualifying_pair(conn)
    autogroup.run(cat)
    version = db.shared_version(cat)

    again = autogroup.run(cat)

    assert again["changed"] == 0
    assert db.shared_version(cat) == version
    assert version == 1


def test_a_run_replaces_the_decisions_wholesale(conn, cat):
    # source: §9.5 -- "Each run replaces the shared auto decisions wholesale"
    qualifying_pair(conn)
    autogroup.run(cat)
    conn.execute("UPDATE track SET duration_ms = 999999 WHERE track_id = 'tb'")
    conn.commit()

    run = autogroup.run(cat)

    assert stored(cat) == set()
    assert run["changed"] == 1
    assert db.shared_version(cat) == 2


def test_a_changed_run_retires_a_hand_decision_it_now_conflicts_with(conn, cat):
    # source: §9.3 / D16 -- "After every auto-group run, any shared hand decision that
    # now conflicts is removed from the shared list"; one that agrees stays
    qualifying_pair(conn)
    qualifying_pair(conn, base="Cardigan", ids=("tc", "td"))
    separate = {t: {tier: f"{tier}:{t}" for tier in ("song", "version", "recording", "release")}
                for t in ("ta", "tb")}
    together = {t: {"song": "s", "version": "v", "recording": "r", "release": f"rel:{t}"}
                for t in ("tc", "td")}
    decisions._insert_shared(cat, 2, 1, "2026-01-01T00:00:00Z", separate, [])
    decisions._insert_shared(cat, 2, 2, "2026-01-02T00:00:00Z", together, [])
    cat.commit()

    autogroup.run(cat)

    left = {r["own_decision_id"] for r in cat.execute(
        "SELECT own_decision_id FROM shared_group_decision WHERE source = 'hand'")}
    assert left == {2}


def test_last_run_is_the_newest_finished_one_and_a_failure_is_logged(conn, cat, monkeypatch):
    # source: §9.5 -- /dev/canonical "shows the last server run's time and count"
    qualifying_pair(conn)
    autogroup.run(cat)
    first = autogroup.last_run(cat)
    assert (first["groups"], first["tracks"]) == (1, 2)

    monkeypatch.setattr(autogroup, "compute", lambda c: (_ for _ in ()).throw(RuntimeError("boom")))
    with pytest.raises(RuntimeError):
        autogroup.run(cat)

    assert autogroup.last_run(cat)["error"] == "RuntimeError: boom"


def test_the_worker_runs_once_for_a_burst_of_asks(conn, cat, monkeypatch):
    # source: §9.5 -- "through one coalescing worker"
    qualifying_pair(conn)
    monkeypatch.setattr(autogroup, "request_run", conftest.REAL_REQUEST_RUN)

    for _ in range(3):
        autogroup.request_run()
    for _ in range(100):
        if not autogroup._alive:
            break
        time.sleep(0.05)

    assert not autogroup._alive
    runs = cat.execute("SELECT COUNT(*) FROM auto_group_run").fetchone()[0]
    assert 1 <= runs <= 2
    assert len(stored(cat)) == 1


def test_no_account_can_run_or_undo_it_from_the_module():
    # source: §9.5 -- "no button, no undo route remains"
    assert not hasattr(autogroup, "undo")
    assert not hasattr(autogroup, "preview")


def test_a_catalog_from_before_ae2_gains_the_certain_column_with_every_auto_row_certain(conn):
    # source: everyone-settings-AE2.md §5.2 -- "certain INTEGER NOT NULL DEFAULT 1 (added by the
    # catalog's migration, ALTER TABLE ... ADD COLUMN, so existing rows stay certain)"; production's
    # catalog is at version 2 when the new code first starts
    import sqlite3

    import config
    conn.close()
    raw = sqlite3.connect(config.CATALOG_DB)
    raw.execute("INSERT INTO shared_group_decision (source) VALUES ('auto')")
    raw.execute("ALTER TABLE shared_group_decision DROP COLUMN certain")
    raw.execute("PRAGMA user_version = 2")
    raw.commit()
    raw.close()

    cat = db.connect_catalog()
    try:
        assert cat.execute("PRAGMA user_version").fetchone()[0] == db.CATALOG_SCHEMA_VERSION
        assert [r[0] for r in cat.execute("SELECT certain FROM shared_group_decision")] == [1]
        cat.execute("INSERT INTO shared_group_decision (source, certain) VALUES ('auto', 0)")
    finally:
        cat.close()
