"""Alias decisions: the pure engine, the live writers that record them, and the
rebuild that replays them (docs/specs/accounts-AB2.md §9.1-§9.3, §9.5).

Accounts are connections to their own files, as in test_decisions.py: account 1 is
`conn`, account 2 is `b`. Artist ids are plain strings; nothing here needs a track.
"""

import pytest

import artists
import db
import decisions


@pytest.fixture
def b():
    connection = db.connect(2)
    yield connection
    connection.close()


@pytest.fixture
def cat():
    connection = db.connect_catalog()
    yield connection
    connection.close()


def dec(kind, a, b=None, canonical=None, at="2026-01-01T00:00:00Z", mark=1):
    return {"kind": kind, "artist_id_a": a, "artist_id_b": b, "canonical_artist_id": canonical,
            "decided_at": at, "mark_reviewed": mark}


def aliases(state):
    return {a: c for a, (c, _at) in state["aliases"].items()}


# -- The engine --------------------------------------------------------------------


def test_same_merges_both_groups_onto_the_recorded_canonical():
    # source: artists.apply_decision's docstring -- merging an already-merged artist
    # folds its whole group in, so a third id joining two doesn't strand the first pair
    state = artists.replay([
        dec("same", "x", "c", canonical="c"),
        dec("same", "y", "x", canonical="c"),
    ])

    assert aliases(state) == {"x": "c", "y": "c"}
    assert set(state["reviewed"]) == {("c", "x"), ("x", "y")}


def test_a_canonical_no_longer_in_the_group_falls_back_to_the_lowest_id():
    # source: apply_decision's docstring -- "if that id is no longer in the merged
    # group the lowest id stands in, so a replay never depends on today's scores"
    state = artists.replay([dec("same", "x", "y", canonical="gone")])

    assert aliases(state) == {"y": "x"}


def test_same_marks_the_pair_reviewed_unless_the_decision_says_not_to():
    # source: §9.7.1 -- an alias the migration found with no reviewed pair must
    # replay without inventing one
    state = artists.replay([dec("same", "x", "c", canonical="c", mark=0)])

    assert aliases(state) == {"x": "c"} and state["reviewed"] == {}


def test_not_same_only_marks_reviewed_and_keeps_the_first_time():
    # source: artists.mark_not_same's behaviour before AB2b -- INSERT OR IGNORE
    state = artists.replay([
        dec("not_same", "b", "a", at="2026-01-01T00:00:00Z"),
        dec("not_same", "a", "b", at="2026-02-01T00:00:00Z"),
    ])

    assert state["aliases"] == {}
    assert state["reviewed"] == {("a", "b"): "2026-01-01T00:00:00Z"}


def test_unmerge_forgets_every_review_tying_the_artist_to_its_old_group():
    # source: artists.unmerge's docstring -- in a 3+-id group the review that merged
    # an artist may have been recorded against a sibling, not the canonical
    state = artists.replay([
        dec("same", "x", "c", canonical="c"),
        dec("same", "y", "x", canonical="c"),   # reviewed against x, not c
        dec("unmerge", "y"),
    ])

    assert aliases(state) == {"x": "c"}
    assert set(state["reviewed"]) == {("c", "x")}


def test_unmerging_an_artist_that_is_not_an_alias_does_nothing():
    # source: artists.unmerge before AB2b -- "if row is None: return"
    state = artists.replay([dec("same", "x", "c", canonical="c"), dec("unmerge", "c")])

    assert aliases(state) == {"x": "c"}


def test_the_alias_rows_keep_the_decisions_time():
    # source: §9.2 -- a rebuild must not restamp every merge with the rebuild's time
    state = artists.replay([dec("same", "x", "c", canonical="c", at="2026-03-04T05:06:07Z")])

    assert state["aliases"]["x"] == ("c", "2026-03-04T05:06:07Z")


# -- The live writers ---------------------------------------------------------------


def make_artists(conn, *ids):
    import builders
    for artist_id in ids:
        builders.make_artist(conn, artist_id, name=artist_id)


def test_mark_same_applies_records_and_shares_one_decision(conn, cat):
    # source: §9.1/§9.3 -- "An alias decision records one mark_same ... Alias
    # decisions always enter"
    make_artists(conn, "a1", "a2")
    version = db.shared_version(conn)

    artists.mark_same(conn, "a1", "a2")

    assert dict(conn.execute("SELECT artist_id, canonical_artist_id FROM artist_alias").fetchall()) == {"a2": "a1"}
    own = conn.execute("SELECT kind, artist_id_a, artist_id_b, canonical_artist_id FROM alias_decision").fetchall()
    assert [tuple(r) for r in own] == [("same", "a1", "a2", "a1")]
    shared = cat.execute("SELECT account_id, kind, canonical_artist_id FROM shared_alias_decision").fetchall()
    assert [tuple(r) for r in shared] == [(1, "same", "a1")]
    assert db.shared_version(conn) == version + 1


def test_mark_not_same_is_a_shared_review(conn, cat):
    # source: §9.1 -- mark_not_same is an alias decision too
    make_artists(conn, "a1", "a2")

    artists.mark_not_same(conn, "a1", "a2")

    assert [tuple(r) for r in cat.execute("SELECT kind, artist_id_a, artist_id_b FROM shared_alias_decision")] == [
        ("not_same", "a1", "a2")]
    assert conn.execute("SELECT COUNT(*) FROM reviewed_artist_pair").fetchone()[0] == 1


def test_unmerge_withdraws_its_authors_shared_merge_instead_of_sharing_itself(conn, b, cat):
    # source: artists.unmerge's docstring -- with oldest-wins an unmerge would lose
    # to the decision it undoes, so it takes the author's opinion back; another
    # account's merge of the same pair stays
    make_artists(conn, "a1", "a2")
    artists.mark_same(conn, "a1", "a2")
    artists.mark_same(b, "a1", "a2")

    artists.unmerge(conn, "a2")

    assert [r[0] for r in cat.execute("SELECT account_id FROM shared_alias_decision")] == [2]
    assert [r[0] for r in conn.execute("SELECT kind FROM alias_decision ORDER BY id")] == ["same", "unmerge"]
    assert conn.execute("SELECT COUNT(*) FROM artist_alias").fetchone()[0] == 0


# -- Rebuilding (§9.2) ----------------------------------------------------------------


def test_another_accounts_merge_applies_and_an_own_unmerge_beats_it(conn, b):
    # source: §9.2 -- shared hand decisions first, the account's own last, so
    # "your own decisions" win
    make_artists(conn, "a1", "a2")
    artists.mark_same(b, "a1", "a2")

    decisions.build(conn)
    assert dict(conn.execute("SELECT artist_id, canonical_artist_id FROM artist_alias").fetchall()) == {"a2": "a1"}

    artists.unmerge(conn, "a2")
    decisions.build(conn)
    assert conn.execute("SELECT COUNT(*) FROM artist_alias").fetchone()[0] == 0


def test_with_the_switch_off_another_accounts_merge_does_not_apply(conn, b):
    # source: §9.4 / D18 -- the one switch covers aliases as well as groups
    make_artists(conn, "a1", "a2")
    artists.mark_same(b, "a1", "a2")
    decisions.set_inherit(conn, False)
    conn.commit()

    decisions.build(conn)

    assert conn.execute("SELECT COUNT(*) FROM artist_alias").fetchone()[0] == 0


def test_the_older_of_two_shared_merges_decides_the_canonical(conn, cat):
    # source: §9.2 -- "newest first, so the oldest is applied last among them and
    # wins". The older one is the one with the later id, so id order cannot pass.
    for decided_at, own, account, a, b_, canonical in (
        ("2026-02-01T00:00:00Z", 1, 2, "y", "z", "z"),
        ("2026-01-01T00:00:00Z", 2, 3, "x", "y", "x"),
    ):
        cat.execute(
            "INSERT INTO shared_alias_decision (account_id, own_decision_id, kind, artist_id_a, "
            "artist_id_b, canonical_artist_id, decided_at) VALUES (?, ?, 'same', ?, ?, ?, ?)",
            (account, own, a, b_, canonical, decided_at),
        )
    cat.commit()

    assert aliases(artists.shared_alias_state(cat)) == {"y": "x", "z": "x"}


def test_a_rebuild_reproduces_what_the_live_writers_left(conn):
    # source: §9.2 -- "applying it on top equals a full rebuild"
    make_artists(conn, "a1", "a2", "a3", "a4")
    artists.mark_same(conn, "a1", "a2")
    artists.mark_same(conn, "a3", "a2")
    artists.mark_not_same(conn, "a1", "a4")
    artists.unmerge(conn, "a3")
    live = artists.load_state(conn)

    artists.rebuild(conn, inherit=True)
    conn.commit()

    assert artists.load_state(conn) == live
    assert aliases(live) == {"a2": "a1"}


def test_the_servers_alias_state_is_every_accounts_hand_decisions_and_nothing_else(conn, b, cat):
    # source: §9.5 -- "the shared alias list only (never any account's own aliases)"
    make_artists(conn, "a1", "a2", "a3")
    artists.mark_same(conn, "a1", "a2")
    conn.execute("INSERT INTO artist_alias (artist_id, canonical_artist_id) VALUES ('a3', 'a1')")  # not a decision
    conn.commit()

    assert aliases(artists.shared_alias_state(cat)) == {"a2": "a1"}
    assert aliases(artists.shared_alias_state(cat)) == aliases(artists.shared_alias_state(cat))


def test_every_shared_alias_change_asks_auto_group_to_look_again(conn, autogroup_calls):
    # source: accounts-AB2.md §9.5 -- auto-group is a function of the catalog *and the
    # shared aliases*; a change to the second must reach it as a change to the first does
    import builders
    for artist_id in ("a1", "a2"):
        builders.make_artist(conn, artist_id, name=f"Same {artist_id}")
    conn.commit()
    artists.mark_same(conn, "a1", "a2")
    assert len(autogroup_calls) == 1
    artists.unmerge(conn, "a2" if artists.is_alias(conn, "a2") else "a1")
    assert len(autogroup_calls) == 2
    artists.mark_not_same(conn, "a1", "a2")
    assert len(autogroup_calls) == 3
