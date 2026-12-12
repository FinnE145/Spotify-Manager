"""migrate_ae2 -- the owner's account update (docs/specs/everyone-settings-AE2.md §6)."""

import os

import pytest

import canonical
import canonical_autogroup as autogroup
import canonical_detect
import conftest
import db
import decisions
import migrate_ae2
from test_canonical_detect_rules import make
from test_decisions import apart, decide, together

A = conftest.TEST_ACCOUNT_ID
HERE = os.path.dirname(os.path.dirname(__file__))


def groups(conn, track_id):
    return canonical.groups_for_track(conn, track_id)


def reviewed(conn, a, b):
    return conn.execute(
        "SELECT 1 FROM reviewed_pair WHERE track_id_a = ? AND track_id_b = ?", tuple(sorted((a, b)))
    ).fetchone() is not None


def own_count(conn):
    return conn.execute("SELECT COUNT(*) FROM grouping_decision").fetchone()[0]


def queue_keys(conn):
    return {g["key"] for g in canonical_detect.candidate_groups(conn)}


@pytest.fixture
def world(conn):
    """The account's library as the owner has it: a same-ISRC pair 3s apart they split
    (p), a pair the certain rule closes and they decided the same way (q), a pair the
    guess puts in one version and they put in one recording (r), a song and its voice
    memo (m), and a track nothing touches (u)."""
    make(conn, "p1", "Willow", isrc="ISRC-W", duration_ms=200_000, album="Album One")
    make(conn, "p2", "Willow", isrc="ISRC-W", duration_ms=203_000, album="Album Two")
    make(conn, "q1", "Cardigan", isrc="ISRC-C", duration_ms=200_000, album="Album One")
    make(conn, "q2", "Cardigan", isrc="ISRC-C", duration_ms=200_000, album="Album Two")
    make(conn, "r1", "Folklore", isrc="ISRC-F1", duration_ms=200_000, album="Album One")
    make(conn, "r2", "Folklore", isrc="ISRC-F2", duration_ms=200_000, album="Album Two")
    make(conn, "m1", "Exile", isrc="ISRC-E1", duration_ms=250_000, album="Album One")
    make(conn, "m2", "Exile (Voice Memo)", isrc="ISRC-E2", duration_ms=90_000, album="Album Two")
    make(conn, "u1", "Seven", isrc="ISRC-S", duration_ms=210_000, album="Album One")
    cat = db.connect_catalog()
    autogroup.run(cat)
    cat.close()
    decide(conn, apart("p1", "p2"))
    decide(conn, together("q1", "q2"))
    decide(conn, together("r1", "r2"))
    decisions.build(conn)
    assert not decisions.is_stale(conn)
    return conn


def run(**kw):
    lines = []
    result = migrate_ae2.run(A, out=lines.append, **kw)
    return result, "\n".join(lines)


# -- Without --apply nothing changes ---------------------------------------------------


def test_a_dry_run_reports_and_leaves_the_account_file_byte_for_byte(world):
    # source: everyone-settings-AE2.md Tests -- "without --apply the account file's bytes are unchanged"
    world.commit()
    path = db.account_path(A)
    before = open(path, "rb").read()
    own_before = own_count(world)

    result, report = run(apply=False)

    assert open(path, "rb").read() == before
    world.rollback()
    assert own_count(world) == own_before
    assert not (groups(world, "p1")["recording"] == groups(world, "p2")["recording"])
    assert result["joins"] == 1 and result["splits"] == 1
    assert "Dry run" in report and "Willow [p1]; Willow [p2]" in report


# -- With --apply --------------------------------------------------------------------


def test_apply_joins_same_isrc_pairs_within_five_seconds_into_one_recording(world):
    # source: everyone-settings-AE2.md §6 step 1 / Tests -- "the same-ISRC 3s pair one recording"
    run(apply=True)
    world.rollback()

    assert all(groups(world, "p1")[t] == groups(world, "p2")[t] for t in ("song", "version", "recording"))
    assert groups(world, "p1")["release"] != groups(world, "p2")["release"]
    assert reviewed(world, "p1", "p2")


def test_the_join_survives_a_fresh_rebuild_over_the_older_decision_that_split_it(world):
    # source: everyone-settings-AE2.md §6 step 3 -- a decision stays when deleting it would
    # hand an older one the last word again (the owner's mistake the join corrects)
    run(apply=True)

    decisions.build(world)

    assert groups(world, "p1")["recording"] == groups(world, "p2")["recording"]


def test_apply_makes_every_voice_memo_with_company_its_own_song(world):
    # source: everyone-settings-AE2.md §6 step 2 / Tests -- "a voice memo its own song"
    assert groups(world, "m1")["song"] == groups(world, "m2")["song"]  # the guess's doing

    run(apply=True)
    world.rollback()

    assert groups(world, "m1")["song"] != groups(world, "m2")["song"]
    assert reviewed(world, "m1", "m2")
    decisions.build(world)
    assert groups(world, "m1")["song"] != groups(world, "m2")["song"]


def test_a_voice_memo_with_no_company_is_left_alone(world):
    # source: everyone-settings-AE2.md §6 step 2 -- only one "that shares a song group with another track"
    make(world, "v1", "Lonely (Voice Memo)", isrc="ISRC-V", duration_ms=60_000, artists=("ar-lone",))
    world.commit()
    decisions.build(world)
    before = own_count(world)

    result, _ = run(apply=True)

    world.rollback()
    assert result["splits"] == 1  # only the Exile memo
    assert own_count(world) >= before


def test_an_own_decision_the_rules_agree_with_is_deleted_and_its_pairs_stay_reviewed(world):
    # source: everyone-settings-AE2.md §6 step 3 / Tests -- "an agreeing own decision deleted and
    # its pairs still reviewed (the queue's item set is the same before and after)"
    queue_before = queue_keys(world)
    assert reviewed(world, "q1", "q2")

    result, report = run(apply=True)
    world.rollback()

    assert result["deleted"] >= 1
    assert not world.execute(
        "SELECT 1 FROM grouping_decision_track WHERE track_id IN ('q1', 'q2')"
    ).fetchone()
    assert reviewed(world, "q1", "q2")
    assert queue_keys(world) <= queue_before
    assert not any("q1" in key or "q2" in key for key in queue_keys(world))
    assert groups(world, "q1")["recording"] == groups(world, "q2")["recording"]


def test_an_own_decision_the_rules_disagree_with_is_kept(world):
    # source: everyone-settings-AE2.md Tests -- "...a disagreeing one kept"
    run(apply=True)
    world.rollback()

    assert world.execute(
        "SELECT COUNT(DISTINCT decision_id) FROM grouping_decision_track WHERE track_id IN ('r1', 'r2')"
    ).fetchone()[0] == 1
    assert groups(world, "r1")["recording"] == groups(world, "r2")["recording"]


def test_the_confirmation_is_pairs_only_and_never_contributed(world):
    # source: everyone-settings-AE2.md §6 step 3 -- "pairs and no labels ... never contributed to the
    # shared list"
    run(apply=True)
    world.rollback()

    bare = [
        r[0]
        for r in world.execute(
            "SELECT id FROM grouping_decision WHERE id NOT IN (SELECT decision_id FROM grouping_decision_track)"
        )
    ]
    assert bare
    shared = {
        r[0] for r in world.execute("SELECT own_decision_id FROM shared_group_decision WHERE source = 'hand'")
    }
    assert not shared & set(bare)
    # And the shared copy of the decision that was deleted went with it.
    assert not world.execute(
        "SELECT 1 FROM shared_group_decision_track WHERE track_id IN ('q1', 'q2') "
        "AND decision_id IN (SELECT id FROM shared_group_decision WHERE source = 'hand')"
    ).fetchone()


def test_an_untouched_track_and_other_groups_stay_as_they_were(world):
    # source: everyone-settings-AE2.md §6 step 4 -- "the account rebuilt ... equals its state before
    # plus exactly the joins ... and the splits"
    before = {t: groups(world, t) for t in ("u1", "r1", "r2", "q1", "q2")}

    run(apply=True)
    world.rollback()

    assert groups(world, "u1") == before["u1"]
    assert {groups(world, t)["song"] for t in ("r1", "r2")} == {before["r1"]["song"]}
    assert groups(world, "q1")["song"] == before["q1"]["song"]


# -- The checks (§6 step 4) -----------------------------------------------------------


def test_a_rebuild_that_differs_from_the_live_state_fails_and_rolls_everything_back(world, monkeypatch):
    # source: everyone-settings-AE2.md Tests -- "a sabotaged rebuild (a check forced to mismatch)
    # rolls back everything": here step 3 deletes a decision the rules do not agree with, so the
    # real rebuild really differs
    monkeypatch.setattr(migrate_ae2, "_agrees", lambda labels, held: True)
    own_before = own_count(world)
    shared_before = world.execute("SELECT COUNT(*) FROM shared_group_decision WHERE source = 'hand'").fetchone()[0]
    assert shared_before == 2  # q's and r's; the owner's split of p conflicts with the certain rule

    with pytest.raises(migrate_ae2.Refused, match="rebuilt"):
        run(apply=True)

    world.rollback()
    assert own_count(world) == own_before
    assert groups(world, "p1")["recording"] != groups(world, "p2")["recording"]
    assert world.execute("SELECT COUNT(*) FROM shared_group_decision WHERE source = 'hand'").fetchone()[0] == 2


def test_a_check_forced_to_report_a_problem_commits_nothing(world, monkeypatch):
    # source: everyone-settings-AE2.md §9 -- "committing past a failed check" must never happen
    monkeypatch.setattr(migrate_ae2, "_check_rebuild", lambda *a: ["forced"])
    own_before = own_count(world)

    with pytest.raises(migrate_ae2.Refused, match="forced"):
        run(apply=True)

    world.rollback()
    assert own_count(world) == own_before
    assert not reviewed(world, "m1", "m2")


def test_it_refuses_while_the_accounts_build_is_stale(world):
    # source: everyone-settings-AE2.md Tests -- "Refuses while the account's build is stale"
    world.execute("DELETE FROM meta WHERE key = ?", (decisions.BUILT_KEY,))
    world.commit()

    with pytest.raises(migrate_ae2.Refused, match="not built"):
        run(apply=True)


def test_it_refuses_until_the_auto_group_has_run_with_the_new_rules(world):
    # source: everyone-settings-AE2.md §6 -- "an auto-group run with the new rules has finished"
    world.execute("DELETE FROM shared_group_decision WHERE source = 'auto'")
    db.bump_shared_version(world)
    world.commit()
    decisions.build(world)

    with pytest.raises(migrate_ae2.Refused, match="auto-group"):
        run(apply=True)


def test_it_names_one_account_and_touches_no_other(world):
    # source: everyone-settings-AE2.md §9 -- never "touching an account other than the one named"
    other = db.connect(2)
    other.commit()
    other.close()
    path = db.account_path(2)
    before = open(path, "rb").read()

    run(apply=True)

    assert open(path, "rb").read() == before


def test_it_refuses_an_account_with_no_file(world):
    # source: everyone-settings-AE2.md §6 -- names one existing account; db.connect would create an empty one
    with pytest.raises(migrate_ae2.Refused, match="no account file"):
        migrate_ae2.run(99, out=lambda line: None)
    assert not os.path.exists(db.account_path(99))


def test_main_exits_nonzero_on_a_refusal_and_zero_on_a_dry_run(world, capsys):
    # source: everyone-settings-AE2.md §6 -- a command the owner runs and reads the exit of
    assert migrate_ae2.main(["--account", str(A)]) == 0
    world.execute("DELETE FROM meta WHERE key = ?", (decisions.BUILT_KEY,))
    world.commit()
    assert migrate_ae2.main(["--account", str(A)]) == 1
    assert "Refused" in capsys.readouterr().err


def test_the_app_never_imports_the_command():
    # source: everyone-settings-AE2.md §6 / §9 -- "never imported by the app" and "running from the app"
    offenders = []
    for dirpath, dirnames, filenames in os.walk(HERE):
        dirnames[:] = [d for d in dirnames if d not in ("venv", ".git", "tests", "docs", "data", "node_modules")]
        for name in filenames:
            if name.endswith(".py") and name != "migrate_ae2.py":
                text = open(os.path.join(dirpath, name)).read()
                if "import migrate_ae2" in text or "from migrate_ae2" in text:
                    offenders.append(name)
    assert offenders == []


# -- Verify's additions (2026-12-12) -----------------------------------------------------


def test_a_decision_that_only_says_its_tracks_are_different_songs_is_kept(world):
    # source: Verify 2026-12-12 (owner's call) -- the rules "agree" with a split only by saying nothing
    # about its tracks; deleted, a later guess could join them with the pair still reviewed
    decide(world, apart("u1", "q1"))

    run(apply=True)
    world.rollback()

    kept = world.execute(
        "SELECT decision_id FROM grouping_decision_track WHERE track_id = 'u1'"
    ).fetchall()
    assert len(kept) == 1
    assert reviewed(world, "u1", "q1")


def test_a_confirmation_keeps_the_time_the_deleted_decision_was_made(world):
    # source: everyone-settings-AE2.md "Where the implementation departed" -- "The confirmation keeps
    # the deleted decision's own decided_at"
    world.execute("UPDATE grouping_decision SET decided_at = '2026-01-02T03:04:05Z' WHERE id IN "
                  "(SELECT decision_id FROM grouping_decision_track WHERE track_id = 'q1')")
    world.commit()

    run(apply=True)
    world.rollback()

    assert [r[0] for r in world.execute(
        "SELECT d.decided_at FROM grouping_decision d JOIN grouping_decision_pair p ON p.decision_id = d.id "
        "WHERE p.track_id_a = 'q1' AND p.track_id_b = 'q2'"
    ).fetchall()] == ["2026-01-02T03:04:05Z"]


def test_withdrawing_a_shared_copy_makes_every_other_account_rebuild(world):
    # source: everyone-settings-AE2.md "Where the implementation departed" -- step 3 "withdraws each
    # deleted decision's copy in the shared list"; another account holds it until it rebuilds, which
    # only a moved shared version tells it to (accounts-AB2.md §9)
    db.begin_write(world)
    version = db.shared_version(world)
    deleted, _ = migrate_ae2._step_confirm(world, lambda line: None)
    assert deleted >= 1
    assert db.shared_version(world) > version
    world.rollback()


def test_a_voice_memo_split_leaves_the_rest_of_its_song_in_its_own_versions(world):
    # source: everyone-settings-AE2.md §6 step 2 -- "labelling it apart from the rest of that group",
    # which stays as it was
    make(world, "m3", "Exile - Live", isrc="ISRC-E3", duration_ms=300_000, album="Album Three")
    world.commit()
    cat = db.connect_catalog()
    autogroup.run(cat)
    cat.close()
    decisions.build(world)
    assert groups(world, "m1")["song"] == groups(world, "m3")["song"]
    assert groups(world, "m1")["version"] != groups(world, "m3")["version"]

    run(apply=True)
    world.rollback()

    assert groups(world, "m1")["song"] == groups(world, "m3")["song"]
    assert groups(world, "m1")["version"] != groups(world, "m3")["version"]
    assert groups(world, "m2")["song"] != groups(world, "m1")["song"]


def _state(groups, pairs=(), aliases="aliases", pins=frozenset()):
    return {"groups": groups, "pairs": {p: "t" for p in pairs}, "aliases": aliases, "pins": set(pins)}


BEFORE = _state({"a": (1, 1, 1, 1), "b": (2, 2, 2, 2), "c": (3, 3, 3, 3)}, pairs=[("a", "b")], pins={"a"})


def test_the_rebuild_check_passes_an_identical_rebuild():
    # source: everyone-settings-AE2.md §6 step 4 -- the baseline for the four refusals below
    assert migrate_ae2._check_rebuild(BEFORE, BEFORE, BEFORE) == []


@pytest.mark.parametrize(
    "rebuilt, problem",
    [
        (_state(BEFORE["groups"], pins={"a"}), "reviewed pair(s) were lost"),
        (_state(BEFORE["groups"], pairs=[("a", "b")], aliases="other", pins={"a"}), "aliases"),
        (_state(BEFORE["groups"], pairs=[("a", "b")]), "pins differ"),
        (_state({"a": (1, 1, 1, 1), "b": (1, 2, 2, 2), "c": (3, 3, 3, 3)}, pairs=[("a", "b")], pins={"a"}),
         "rebuilt song groups"),
    ],
)
def test_the_rebuild_check_refuses_each_kind_of_difference(rebuilt, problem):
    # source: everyone-settings-AE2.md §6 step 4 -- "every pair reviewed before is reviewed after;
    # aliases and pins unchanged"
    assert any(problem in p for p in migrate_ae2._check_rebuild(BEFORE, BEFORE, rebuilt))


def test_the_rebuild_check_refuses_losing_a_pair_this_run_reviewed():
    # source: everyone-settings-AE2.md §6 step 3 -- a confirmation keeps the deleted decision's pairs reviewed
    expected = _state(BEFORE["groups"], pairs=[("a", "b"), ("b", "c")], pins={"a"})
    assert any("reviewed by this run" in p for p in migrate_ae2._check_rebuild(BEFORE, expected, BEFORE))


def test_the_change_check_refuses_a_join_that_is_not_one_recording():
    # source: everyone-settings-AE2.md §6 step 1 -- each join is one song, version and recording
    expected = _state({"a": (1, 1, 1, 1), "b": (1, 1, 2, 2), "c": (3, 3, 3, 3)})
    assert any("not one recording" in p for p in migrate_ae2._check_changes(BEFORE, expected, [["a", "b"]], []))


def test_the_change_check_refuses_a_voice_memo_still_sharing_its_song():
    # source: everyone-settings-AE2.md §6 step 2 -- "becomes its own song"
    before = _state({"m": (1, 1, 1, 1), "x": (1, 2, 2, 2)})
    assert any("voice memo" in p for p in migrate_ae2._check_changes(before, before, [], ["m"]))
    split = _state({"m": (5, 5, 5, 5), "x": (1, 2, 2, 2)})
    assert migrate_ae2._check_changes(before, split, [], ["m"]) == []


def test_the_change_check_refuses_a_group_that_moved_with_no_join_or_split_in_it():
    # source: everyone-settings-AE2.md §6 step 4 -- the live state differs from the old "by exactly
    # the joins of step 1 and the splits of step 2"
    moved = _state({"a": (1, 1, 1, 1), "b": (1, 1, 1, 1), "c": (3, 3, 3, 3)})
    assert any("for no reason" in p for p in migrate_ae2._check_changes(BEFORE, moved, [], []))
    # The same move is allowed when a join named those tracks.
    assert migrate_ae2._check_changes(BEFORE, moved, [["a", "b"]], []) == []
