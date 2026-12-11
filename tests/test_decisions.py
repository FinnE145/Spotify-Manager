"""Shared grouping decisions and the build (docs/specs/accounts-AB2.md §9).

Accounts here are connections to their own files: account 1 is `conn` (the test
account) and `b` / `c` are accounts 2 and 3. They share one catalog, so tracks built
through any of them exist for all. Visibility is off unless a test turns it on, the
way the rest of the suite runs; every titles-and-artists choice below keeps
auto-group's rule from closing a group by accident.
"""

import time

import pytest

import api_log
import builders
import canonical
import canonical_autogroup as autogroup
import conftest
import db
import decisions
import jobs
from test_canonical_detect_rules import make

TIERS = ("song", "version", "recording", "release")


@pytest.fixture
def b():
    connection = db.connect(2)
    yield connection
    connection.close()


@pytest.fixture
def c():
    connection = db.connect(3)
    yield connection
    connection.close()


@pytest.fixture
def cat():
    connection = db.connect_catalog()
    yield connection
    connection.close()


def tracks(conn, *ids):
    """Tracks with different titles and artists, so the rule never groups them."""
    for n, track_id in enumerate(ids):
        make(conn, track_id, f"Title {track_id}", artists=(f"ar-{track_id}",), album=f"Album {track_id}")


def together(*ids):
    return {t: {"song": "s", "version": "v", "recording": "r", "release": f"rel-{t}"} for t in ids}


def apart(*ids):
    return {t: {tier: f"{tier}-{t}" for tier in TIERS} for t in ids}


def decide(conn, labels, pairs=None):
    """One own decision, saved the way the apply route saves it, and committed."""
    ids = list(labels)
    result = decisions.apply(
        conn, labels, decisions.all_pairs(ids) if pairs is None else pairs
    )
    conn.commit()
    return result


def song(conn, track_id):
    return canonical.groups_for_track(conn, track_id)["song"]


def same_song(conn, x, y):
    return song(conn, x) == song(conn, y)


def put_auto(cat, members):
    """An auto decision straight into the catalog: {track: release label}."""
    decision_id = cat.execute("INSERT INTO shared_group_decision (source) VALUES ('auto')").lastrowid
    cat.executemany(
        "INSERT INTO shared_group_decision_track VALUES (?, ?, 'auto:song', 'auto:version', "
        "'auto:recording', ?)",
        [(decision_id, t, rel) for t, rel in members.items()],
    )
    db.bump_shared_version(cat)
    cat.commit()


def put_hand(cat, account_id, labels, decided_at, own_id=1, pairs=()):
    decisions._insert_shared(cat, account_id, own_id, decided_at, labels, pairs)
    db.bump_shared_version(cat)
    cat.commit()


# -- Recording an own decision ------------------------------------------------------


def test_an_own_decision_is_applied_recorded_and_marks_its_pairs_reviewed(conn):
    # source: §9.1 -- "A grouping decision records what one apply_partition call (its
    # labels) and its mark_reviewed_pairs call (its pairs) was given"
    tracks(conn, "t1", "t2", "t3")

    decide(conn, together("t1", "t2"))

    assert same_song(conn, "t1", "t2")
    assert not same_song(conn, "t1", "t3")
    assert [tuple(r) for r in conn.execute(
        "SELECT track_id, song_label, version_label, recording_label, release_label "
        "FROM grouping_decision_track ORDER BY track_id")] == [
        ("t1", "s", "v", "r", "rel-t1"), ("t2", "s", "v", "r", "rel-t2")]
    assert [tuple(r) for r in conn.execute(
        "SELECT track_id_a, track_id_b FROM grouping_decision_pair")] == [("t1", "t2")]
    assert [tuple(r) for r in conn.execute(
        "SELECT track_id_a, track_id_b FROM reviewed_pair")] == [("t1", "t2")]


def test_labels_apply_partition_refuses_record_nothing(conn):
    # source: §9.1 -- a decision exists only for a call that was accepted
    tracks(conn, "t1", "t2")
    bad = together("t1", "t2")
    del bad["t2"]["release"]

    with pytest.raises(ValueError):
        decisions.apply(conn, bad, [("t1", "t2")])

    assert conn.execute("SELECT COUNT(*) FROM grouping_decision").fetchone()[0] == 0


# -- Precedence (§9.2) ------------------------------------------------------------


def test_an_own_decision_beats_a_shared_hand_decision_and_auto_group(conn, b, c, cat):
    # source: §9.2 / D15 -- "other accounts' hand decisions, auto-group, your own
    # decisions", lowest precedence first
    tracks(conn, "t1", "t2", "t3", "t4")
    decide(b, together("t3", "t4"))  # a hand decision, shared
    put_auto(cat, {"t1": "auto:release:x", "t2": "auto:release:y"})
    decide(conn, apart("t3", "t4"))
    decide(conn, apart("t1", "t2"))

    decisions.build(conn)
    decisions.build(c)

    assert not same_song(conn, "t1", "t2") and not same_song(conn, "t3", "t4")
    assert same_song(c, "t1", "t2") and same_song(c, "t3", "t4")  # inherited by someone else


def test_auto_group_beats_a_shared_hand_decision(conn, b, cat):
    # source: §9.2 / D15 -- auto-group is applied after the other accounts' hand
    # decisions. Such a decision cannot normally enter the shared list (D16), so it is
    # put there as it would have been before the run that now contradicts it.
    tracks(conn, "t1", "t2")
    put_hand(cat, 2, apart("t1", "t2"), "2026-01-01T00:00:00Z")
    put_auto(cat, {"t1": "auto:release:x", "t2": "auto:release:y"})

    decisions.build(conn)

    assert same_song(conn, "t1", "t2")


def test_between_two_shared_hand_decisions_the_older_wins(conn, cat):
    # source: §9.2 / D15 -- "newest first, so the oldest is applied last among them
    # and wins"; checked both ways round so neither a fixed order nor an id order passes
    tracks(conn, "t1", "t2", "t3", "t4")
    put_hand(cat, 2, together("t1", "t2"), "2026-01-01T00:00:00Z", own_id=1)   # older, by the later id
    put_hand(cat, 3, apart("t1", "t2"), "2026-02-01T00:00:00Z", own_id=2)
    put_hand(cat, 3, together("t3", "t4"), "2026-01-01T00:00:00Z", own_id=3)   # older, by the later id
    put_hand(cat, 2, apart("t3", "t4"), "2026-02-01T00:00:00Z", own_id=4)

    decisions.build(conn)

    assert same_song(conn, "t1", "t2")
    assert same_song(conn, "t3", "t4")


def test_with_the_switch_off_others_hand_decisions_do_not_apply_but_auto_group_does(conn, b, cat):
    # source: §9.4 / D18 -- "It governs only other accounts' hand decisions:
    # auto-group is nobody's opinion and applies to every account"
    tracks(conn, "t1", "t2", "t3", "t4")
    decide(b, together("t1", "t2"))
    put_auto(cat, {"t3": "auto:release:x", "t4": "auto:release:y"})
    decisions.set_inherit(conn, False)
    conn.commit()

    decisions.build(conn)

    assert not same_song(conn, "t1", "t2")
    assert same_song(conn, "t3", "t4")


def test_an_account_does_not_inherit_its_own_contribution_but_still_has_it(conn, cat):
    # source: §9.2 -- step 1 is *other* accounts'; an own decision is replayed as own
    tracks(conn, "t1", "t2")
    decide(conn, together("t1", "t2"))
    decisions.set_inherit(conn, False)
    conn.commit()

    decisions.build(conn)

    assert same_song(conn, "t1", "t2")


def test_a_rebuild_keeps_the_decisions_own_time_on_its_reviewed_pairs(conn):
    # source: §9.2 -- a replay must not stamp every pair with the rebuild's time
    tracks(conn, "t1", "t2")
    own = conn.execute("INSERT INTO grouping_decision (decided_at) VALUES ('2026-02-03T04:05:06Z')").lastrowid
    conn.executemany(
        "INSERT INTO grouping_decision_track VALUES (?, ?, 's', 'v', 'r', ?)",
        [(own, "t1", "rel-1"), (own, "t2", "rel-2")],
    )
    conn.execute("INSERT INTO grouping_decision_pair VALUES (?, 't1', 't2')", (own,))
    conn.commit()

    decisions.build(conn)

    assert conn.execute("SELECT decided_at FROM reviewed_pair").fetchone()[0] == "2026-02-03T04:05:06Z"


# -- Ids (§9.2) -------------------------------------------------------------------


def test_a_rebuild_keeps_the_id_of_every_group_whose_members_did_not_change(conn, b):
    # source: §9.2 -- "after a build, a group whose membership is unchanged keeps its
    # old id, so /song/<id> links survive"
    tracks(conn, "t1", "t2", "t3", "t4", "t5")
    decide(conn, together("t1", "t2"))
    canonical.ensure_track_groups(conn)
    conn.commit()
    before = {t: canonical.groups_for_track(conn, t) for t in ("t1", "t2", "t3", "t4", "t5")}
    decide(b, together("t3", "t4"))  # new shared input: a rebuild changes t3 and t4 only

    decisions.build(conn)

    after = {t: canonical.groups_for_track(conn, t) for t in before}
    assert after["t1"] == before["t1"] and after["t2"] == before["t2"]  # the merged group, every tier
    assert after["t5"] == before["t5"]                                    # an untouched singleton
    assert after["t3"]["song"] == after["t4"]["song"]
    # a changed group may reuse one of its own members' old ids, never an unchanged group's
    assert after["t3"]["song"] not in {before["t1"]["song"], before["t5"]["song"]}


def test_a_pin_survives_a_rebuild_and_a_group_left_alone_does_not_keep_it(conn):
    # source: §9.1 -- "Representative pins are per account, stored by track and tier,
    # and reapplied after every build"
    tracks(conn, "t1", "t2")
    decide(conn, together("t1", "t2"))
    canonical.pin_representative(conn, "t2")
    conn.commit()

    decisions.build(conn)
    assert canonical.representative(conn, song(conn, "t1")) == "t2"
    assert conn.execute("SELECT representative_track_id FROM canonical_group WHERE id = ?",
                        (song(conn, "t1"),)).fetchone()[0] == "t2"

    decide(conn, apart("t1", "t2"))
    decisions.build(conn)
    assert conn.execute("SELECT COUNT(*) FROM canonical_group WHERE representative_track_id IS NOT NULL"
                        ).fetchone()[0] == 0


# -- Contributing (§9.3) ----------------------------------------------------------


def hand_rows(cat):
    return [r[0] for r in cat.execute(
        "SELECT own_decision_id FROM shared_group_decision WHERE source = 'hand' ORDER BY id")]


def test_a_decision_that_conflicts_with_auto_group_never_enters_the_shared_list(conn, cat):
    # source: §9.3 / D16 -- it enters only if, for every pair of its tracks that also
    # share an auto decision, it relates them exactly as auto-group does
    tracks(conn, "t1", "t2")
    put_auto(cat, {"t1": "auto:release:x", "t2": "auto:release:y"})

    decide(conn, apart("t1", "t2"))                       # splits what auto-group joins
    decide(conn, {"t1": {**together("t1")["t1"], "release": "same"},
                  "t2": {**together("t2")["t2"], "release": "same"}})  # joins a release auto keeps apart

    assert hand_rows(cat) == []
    assert conn.execute("SELECT COUNT(*) FROM grouping_decision").fetchone()[0] == 2  # still its own


def test_a_decision_that_agrees_with_auto_group_or_is_unrelated_is_shared(conn, cat):
    # source: §9.3 -- the same predicate, from the other side
    tracks(conn, "t1", "t2", "t3", "t4")
    put_auto(cat, {"t1": "auto:release:x", "t2": "auto:release:y"})

    decide(conn, together("t1", "t2"))   # same song, version, recording, releases apart: agrees
    decide(conn, together("t3", "t4"))   # nothing to do with auto-group

    assert hand_rows(cat) == [1, 2]


def test_a_decision_naming_a_track_on_each_side_of_nothing_is_shared_whole(conn, cat):
    # source: §9.3 -- the test is over pairs "that also share an auto decision"; a pair
    # split across two auto decisions shares none, so it cannot conflict
    tracks(conn, "t1", "t2")
    put_auto(cat, {"t1": "auto:release:x", "t9": "auto:release:y"})
    put_auto(cat, {"t2": "auto:release:x", "t8": "auto:release:y"})

    decide(conn, apart("t1", "t2"))

    assert hand_rows(cat) == [1]


def test_contributing_bumps_the_shared_version_and_only_others_go_stale(conn, b, cat):
    # source: §9.2 -- "A change to the shared lists bumps catalog_meta's
    # shared_version; an account whose built version differs rebuilds"; the
    # contributor already holds what it contributed
    tracks(conn, "t1", "t2")
    decisions.build(conn)
    decisions.build(b)
    assert not decisions.is_stale(conn) and not decisions.is_stale(b)
    before = db.shared_version(conn)

    decide(conn, together("t1", "t2"))

    assert db.shared_version(conn) == before + 1
    assert not decisions.is_stale(conn)
    assert decisions.is_stale(b)


def test_a_contributor_that_was_already_behind_stays_behind(conn):
    # source: §9.2 -- only an account that was current is advanced past its own change
    tracks(conn, "t1", "t2")
    decisions.build(conn)
    conn.execute("DELETE FROM meta WHERE key = ?", (decisions.BUILT_KEY,))
    conn.commit()

    decide(conn, together("t1", "t2"))

    assert decisions.is_stale(conn)


# -- Keeping an account built -------------------------------------------------------


def test_a_request_for_a_stale_account_asks_for_a_build(conn, build_calls, monkeypatch):
    # source: §9.2 -- "an account whose built version differs rebuilds in a
    # coalescing background worker of its own"
    tracks(conn, "t1")
    assert decisions.ensure_built(conn) is True
    assert build_calls == [True]

    decisions.build(conn)
    assert decisions.ensure_built(conn) is False
    assert build_calls == [True]


def test_a_new_visible_track_makes_the_built_state_stale(conn):
    # source: §9.2 -- a newcomer may already belong to a shared decision, so the
    # account has to rebuild once it can see it
    tracks(conn, "t1")
    decisions.build(conn)
    assert not decisions.is_stale(conn)

    tracks(conn, "t2")
    canonical.ensure_track_groups(conn)
    conn.commit()

    assert decisions.is_stale(conn)


def test_ensure_built_waits_for_a_running_job_and_does_not_retry_a_failed_state(conn, build_calls):
    # source: scoring.ensure_fresh's discipline, which §9.2 adopts ("like the
    # recompute worker"): defer while the account's job holds its slot, and never spin
    # on a state that just failed
    tracks(conn, "t1")
    with jobs._lock:
        jobs._active[1] = "pull"
    assert decisions.ensure_built(conn) is False
    with jobs._lock:
        jobs._active.pop(1)

    key = (db.get_meta(conn, decisions.BUILT_KEY), db.shared_version(conn))
    decisions._state(1).failed_key = key
    assert decisions.ensure_built(conn) is False
    assert build_calls == []


def test_the_worker_builds_in_the_background_and_clears_its_flag(conn, monkeypatch):
    # source: §9.2 -- the worker; a stuck `alive` flag would stop builds for good
    tracks(conn, "t1", "t2")
    decide(conn, together("t1", "t2"))
    conn.execute("DELETE FROM meta WHERE key = ?", (decisions.BUILT_KEY,))
    conn.commit()
    monkeypatch.setattr(decisions, "request_build", conftest.REAL_REQUEST_BUILD)

    decisions.request_build()
    for _ in range(100):
        if not decisions.worker_alive(1):
            break
        time.sleep(0.05)

    assert not decisions.worker_alive(1)
    assert db.get_meta(conn, decisions.BUILT_KEY) == str(db.shared_version(conn))


def test_a_failed_build_leaves_the_old_state_and_the_flag_down(conn, monkeypatch):
    # source: §9.2 -- "its pages show the last built state until it finishes"; and the
    # failure is remembered so a request does not rebuild the same state forever
    tracks(conn, "t1", "t2")
    decide(conn, together("t1", "t2"))
    conn.execute("DELETE FROM meta WHERE key = ?", (decisions.BUILT_KEY,))
    conn.commit()
    monkeypatch.setattr(decisions, "request_build", conftest.REAL_REQUEST_BUILD)
    monkeypatch.setattr(decisions, "build", lambda c: (_ for _ in ()).throw(RuntimeError("boom")))

    decisions.request_build()
    for _ in range(100):
        if not decisions.worker_alive(1):
            break
        time.sleep(0.05)

    assert not decisions.worker_alive(1)
    assert decisions._state(1).failed_key is not None
    assert same_song(conn, "t1", "t2")  # the built state is untouched


# -- The review toggle (§9.4) -------------------------------------------------------


def test_an_inherited_decision_is_offered_until_the_account_decides_it(conn, b):
    # source: §9.4 -- "on, it also holds every inherited hand decision you have no
    # own decision over ... Saving, edited or not, records an own decision"
    tracks(conn, "t1", "t2", "t3")
    decide(b, together("t1", "t2", "t3"))
    decisions.build(conn)
    assert decisions.inherited_items(conn) == [["t1", "t2", "t3"]]

    decide(conn, together("t1", "t2", "t3"))  # saved unchanged

    assert decisions.inherited_items(conn) == []
    assert conn.execute("SELECT COUNT(*) FROM grouping_decision").fetchone()[0] == 1


def test_the_toggle_offers_nothing_with_the_switch_off_or_for_the_authors_own(conn, b):
    # source: §9.4 / D18 -- the switch governs others' hand decisions; and an author
    # is never offered their own
    tracks(conn, "t1", "t2")
    decide(b, together("t1", "t2"))

    assert decisions.inherited_items(b) == []
    decisions.set_inherit(conn, False)
    conn.commit()
    assert decisions.inherited_items(conn) == []


def test_identical_inherited_decisions_are_one_item_and_say_nothing_of_who(conn, b, c):
    # source: §9.4 -- "Whose decision it was is never shown -- only that it is shared"
    tracks(conn, "t1", "t2")
    decide(b, together("t1", "t2"))
    decide(c, together("t1", "t2"))

    items = decisions.inherited_items(conn)

    assert items == [["t1", "t2"]]


# -- What an account can see (§8) ------------------------------------------------------


def test_a_decision_over_tracks_the_account_cannot_see_is_dropped_before_it_applies(conn, b):
    # source: §9.2 -- "Members outside the visible set are dropped from a decision
    # before it is applied, and a decision left with fewer than two members is
    # skipped"
    tracks(conn, "t1", "t2", "t3")
    for t in ("t1", "t2", "t3"):
        builders.make_membership(b, builders.make_playlist(b, f"p-{t}", name=t), t)
    builders.make_membership(conn, builders.make_playlist(conn, "p-own", name="own"), "t1")
    builders.make_membership(conn, "p-own", "t3")
    decide(b, together("t1", "t2", "t3"))
    db.ENFORCE_VISIBILITY = True
    mine = db.connect(1)
    try:
        decisions.build(mine)
        visible = {r[0] for r in mine.execute("SELECT track_id FROM track_group")}
        assert same_song(mine, "t1", "t3")          # the two it can see are grouped
        assert "t2" not in visible
        # nor does a pair naming a track it cannot see become one of its reviewed pairs
        assert {tuple(r) for r in mine.execute("SELECT track_id_a, track_id_b FROM reviewed_pair")} == {("t1", "t3")}
    finally:
        mine.close()


def test_a_build_scans_for_ungrouped_tracks_once_not_once_per_decision(conn):
    # source: canonical.apply_partition's `ensure` note -- replaying thousands of
    # decisions through the per-call scan took 18s on the dev copy and 1s without it
    from test_canonical_engine import executed_sql

    tracks(conn, "t1", "t2", "t3", "t4", "t5", "t6")
    decide(conn, together("t1", "t2"))
    decide(conn, together("t3", "t4"))
    decide(conn, together("t5", "t6"))

    statements = executed_sql(conn, lambda: decisions.build(conn))

    scans = [s for s in statements if "SELECT t.track_id FROM track t" in s]
    assert len(scans) == 1


def test_a_decision_that_differs_from_auto_group_only_at_recording_is_a_correction(conn, cat):
    # source: §9.3 -- "relates them at every tier exactly as auto-group does"; recording
    # is the tier auto-group's own rule is about, so a split there is the most likely
    # correction of all
    tracks(conn, "t1", "t2")
    put_auto(cat, {"t1": "auto:release:x", "t2": "auto:release:y"})
    split_recording = together("t1", "t2")
    split_recording["t2"]["recording"] = "other"
    split_recording["t2"]["release"] = "rel-t2"

    decide(conn, split_recording)

    assert hand_rows(cat) == []


# -- Guessed auto decisions (everyone-settings-AE2.md §5.3) ------------------------------


def put_guess(cat, members):
    """A guessed auto decision straight into the catalog: {track: (song, version,
    recording, release)} labels, certain = 0."""
    decision_id = cat.execute("INSERT INTO shared_group_decision (source, certain) VALUES ('auto', 0)").lastrowid
    cat.executemany(
        "INSERT INTO shared_group_decision_track VALUES (?, ?, ?, ?, ?, ?)",
        [(decision_id, t, *labels) for t, labels in members.items()],
    )
    db.bump_shared_version(cat)
    cat.commit()


GUESS_TOGETHER = ("g-song", "g-version", "g-recording", "g-release")


def reviewed(conn, a, b_):
    return conn.execute(
        "SELECT 1 FROM reviewed_pair WHERE track_id_a = ? AND track_id_b = ?", tuple(sorted((a, b_)))
    ).fetchone() is not None


def test_a_guessed_group_is_applied_but_not_marked_reviewed(conn, cat):
    # source: everyone-settings-AE2.md Tests -- "a guessed group is applied and not reviewed,
    # so it is in the queue"; a certain one beside it is reviewed
    tracks(conn, "t1", "t2", "t3", "t4")
    put_guess(cat, {"t1": GUESS_TOGETHER, "t2": GUESS_TOGETHER})
    put_auto(cat, {"t3": "auto:release:x", "t4": "auto:release:y"})

    decisions.build(conn)

    assert same_song(conn, "t1", "t2") and same_song(conn, "t3", "t4")
    assert not reviewed(conn, "t1", "t2")
    assert reviewed(conn, "t3", "t4")


def test_another_accounts_hand_decision_beats_a_guess(conn, b, cat):
    # source: everyone-settings-AE2.md D16 / Tests -- "another account's hand decision beats a guess"
    tracks(conn, "t1", "t2")
    put_guess(cat, {"t1": GUESS_TOGETHER, "t2": GUESS_TOGETHER})
    decide(b, apart("t1", "t2"))

    decisions.build(conn)

    assert not same_song(conn, "t1", "t2")


def test_a_hand_decision_that_contradicts_a_guess_is_still_contributed(conn, cat):
    # source: everyone-settings-AE2.md §5.3 / Tests -- "...and is contributed though it
    # contradicts one" (conflicts_with_auto reads certain decisions only)
    tracks(conn, "t1", "t2")
    put_guess(cat, {"t1": GUESS_TOGETHER, "t2": GUESS_TOGETHER})

    decide(conn, apart("t1", "t2"))

    assert cat.execute("SELECT COUNT(*) FROM shared_group_decision WHERE source = 'hand'").fetchone()[0] == 1


def test_a_run_that_stores_a_guess_does_not_retire_a_hand_decision_against_it(conn, cat):
    # source: everyone-settings-AE2.md §5.3 -- prune_shared_conflicts reads certain decisions only
    tracks(conn, "t1", "t2")
    put_hand(cat, 2, apart("t1", "t2"), "2026-01-01T00:00:00Z")
    put_guess(cat, {"t1": GUESS_TOGETHER, "t2": GUESS_TOGETHER})

    assert decisions.prune_shared_conflicts(cat) == 0
    assert cat.execute("SELECT COUNT(*) FROM shared_group_decision WHERE source = 'hand'").fetchone()[0] == 1


def test_a_certain_decision_beats_another_accounts_hand_decision_which_beats_a_guess(conn, cat):
    # source: everyone-settings-AE2.md D16 -- certain auto still beats another account's hand
    # decision, which beats a guess. Two pairs, so each precedence step is its own assertion.
    tracks(conn, "t1", "t2", "t3", "t4")
    put_hand(cat, 2, apart("t1", "t2"), "2026-01-01T00:00:00Z")
    put_auto(cat, {"t1": "auto:release:x", "t2": "auto:release:y"})
    put_hand(cat, 2, apart("t3", "t4"), "2026-01-01T00:00:00Z", own_id=2)
    put_guess(cat, {"t3": GUESS_TOGETHER, "t4": GUESS_TOGETHER})

    decisions.build(conn)

    assert same_song(conn, "t1", "t2")
    assert not same_song(conn, "t3", "t4")


def test_the_accounts_own_decision_beats_a_guess_a_certain_and_a_hand_decision(conn, b, cat):
    # source: everyone-settings-AE2.md Tests -- "the account's own beats all three"
    tracks(conn, "t1", "t2", "t3", "t4", "t5", "t6")
    put_guess(cat, {"t1": GUESS_TOGETHER, "t2": GUESS_TOGETHER})
    put_auto(cat, {"t3": "auto:release:x", "t4": "auto:release:y"})
    decide(b, together("t5", "t6"))
    for pair in (("t1", "t2"), ("t3", "t4"), ("t5", "t6")):
        decide(conn, apart(*pair))

    decisions.build(conn)

    assert not any(same_song(conn, x, y) for x, y in (("t1", "t2"), ("t3", "t4"), ("t5", "t6")))


def test_a_guess_applies_with_the_inherit_switch_off(conn, cat):
    # source: everyone-settings-AE2.md §5.3 -- "auto decisions of both kinds apply regardless"
    tracks(conn, "t1", "t2")
    put_guess(cat, {"t1": GUESS_TOGETHER, "t2": GUESS_TOGETHER})
    decisions.set_inherit(conn, False)
    conn.commit()

    decisions.build(conn)

    assert same_song(conn, "t1", "t2")


def test_only_certain_groups_are_flagged_as_auto_grouped(conn, cat):
    # source: everyone-settings-AE2.md §5.3 -- "_flag_auto flags certain groups only"
    tracks(conn, "t1", "t2", "t3", "t4")
    cat.execute("INSERT INTO auto_group_run DEFAULT VALUES")
    cat.commit()
    put_guess(cat, {"t1": GUESS_TOGETHER, "t2": GUESS_TOGETHER})
    put_auto(cat, {"t3": "auto:release:x", "t4": "auto:release:y"})

    decisions.build(conn)

    flagged = lambda t: conn.execute(  # noqa: E731
        "SELECT auto_run_id FROM canonical_group WHERE id = ?", (song(conn, t),)
    ).fetchone()[0]
    assert flagged("t3") is not None and flagged("t1") is None


def test_a_hand_decision_over_a_guessed_group_overrides_it_and_is_reviewed(conn, cat):
    # source: everyone-settings-AE2.md §5.3 -- "Saving a guessed item in the queue is an
    # ordinary own decision"; a rebuild keeps it over the guess
    tracks(conn, "t1", "t2")
    put_guess(cat, {"t1": GUESS_TOGETHER, "t2": GUESS_TOGETHER})
    decisions.build(conn)
    decide(conn, apart("t1", "t2"))

    decisions.build(conn)

    assert not same_song(conn, "t1", "t2") and reviewed(conn, "t1", "t2")
