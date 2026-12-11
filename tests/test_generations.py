"""`generations.py` -- generations and tenure (docs/specs/generations-B.md,
Audited 2026-08-17).

Every function here reads through `generation_presence`, which joins
`track_group` -- so every test calls `canonical.ensure_track_groups(conn)`
(or builds groups directly via `builders.make_group`) before asserting,
exactly as the real read paths must.
"""

import conftest
import pytest

import builders
import canonical
import entities
import generations


def _present(conn, playlist_id, track_id, **kwargs):
    """A live membership -- the thing generation_presence keys on."""
    builders.make_membership(conn, playlist_id=playlist_id, track_id=track_id, **kwargs)


def _gen(conn, ordinal, playlist_id=None):
    """Creates a generation and returns its **playlist id**.

    `builders.make_generation` itself returns the *ordinal* (the caller-
    supplied identity `generations-B.md` keys generations on), not the
    playlist id -- every test here wants the playlist id, to attach
    memberships to it.
    """
    playlist_id = playlist_id or f"gen-playlist-{ordinal}"
    builders.make_generation(conn, ordinal=ordinal, playlist_id=playlist_id)
    return playlist_id


# -- generation_spans -----------------------------------------------------


def test_generation_spans_started_at_is_the_earliest_membership_removed_ones_included(conn):
    # source: everyone-settings-AE1.md §3.3 + owner's answer 2026-12-11 -- a
    # generation counts every membership its playlist ever held, so an
    # unfollowed playlist (all memberships ended) still has a start date. The
    # earliest row is a REMOVED one and a later live one exists, so a
    # live-only MIN (the old rule) gives March and MAX gives May.
    p1 = _gen(conn, 1)
    t1 = builders.make_track(conn, "t1")
    t2 = builders.make_track(conn, "t2")
    t3 = builders.make_track(conn, "t3")
    _present(conn, p1, t1, added_at="2026-01-01T00:00:00Z", removed_at="2026-01-02T00:00:00Z")
    _present(conn, p1, t2, added_at="2026-03-01T00:00:00Z")
    _present(conn, p1, t3, added_at="2026-05-01T00:00:00Z")

    spans = generations.generation_spans(conn)

    assert spans[0]["started_at"] == "2026-01-01T00:00:00Z"


def test_generation_spans_ends_when_next_generation_starts(conn):
    # source: generations-B.md §Spans -- "ends when the next generation
    # starts. ... The active generation's span is open -- it ends today."
    p1 = _gen(conn, 1)
    p2 = _gen(conn, 2)
    _present(conn, p1, builders.make_track(conn, "t1"), added_at="2026-01-01T00:00:00Z")
    _present(conn, p2, builders.make_track(conn, "t2"), added_at="2026-06-01T00:00:00Z")

    spans = generations.generation_spans(conn)

    assert spans[0]["ended_at"] == "2026-06-01T00:00:00Z"
    assert spans[1]["ended_at"] is None


def test_generation_spans_skips_a_mid_sequence_empty_generation(conn):
    # source: P1-015's fix, generations.py's own comment -- "a mid-sequence
    # empty generation would desync this span's ended_at ... even though a
    # later, real generation already superseded it." gen 2 has zero live
    # memberships; gen 1's ended_at must reach past it to gen 3's
    # started_at, not fall back to None/"still open".
    p1 = _gen(conn, 1)
    p2 = _gen(conn, 2)
    p3 = _gen(conn, 3)
    _present(conn, p1, builders.make_track(conn, "t1"), added_at="2026-01-01T00:00:00Z")
    _present(conn, p3, builders.make_track(conn, "t3"), added_at="2026-06-01T00:00:00Z")

    spans = generations.generation_spans(conn)
    by_ordinal = {s["ordinal"]: s for s in spans}

    assert by_ordinal[2]["started_at"] is None
    assert by_ordinal[1]["ended_at"] == "2026-06-01T00:00:00Z"
    assert by_ordinal[2]["ended_at"] == "2026-06-01T00:00:00Z"


def test_generation_spans_ordered_by_ordinal_not_by_name_or_playlist_id(conn):
    # source: generations.py's generation_spans docstring -- "Ordered
    # per-generation rows", ordered by ordinal.
    #
    # Not "not insertion order", which this cannot test and no fixture can
    # (P2-008): `generation.ordinal` is INTEGER PRIMARY KEY, so it *is* the
    # rowid, and a bare table scan comes back in ordinal order however the
    # rows went in -- dropping the ORDER BY entirely passes. What can go
    # wrong is ordering by one of the other two columns in the query, so the
    # names and playlist ids here sort in the exact reverse of the ordinals
    # and the assertion names both.
    for ordinal, playlist_id in ((1, "zzz-playlist"), (2, "mmm-playlist"), (3, "aaa-playlist")):
        _gen(conn, ordinal, playlist_id=playlist_id)
        conn.execute(
            "UPDATE snapshot SET name = ? WHERE playlist_id = ?",
            (f"v{4 - ordinal}.0.0", playlist_id),
        )
        _present(
            conn,
            playlist_id,
            builders.make_track(conn, f"t{ordinal}"),
            added_at=f"2026-0{ordinal}-01T00:00:00Z",
        )
    conn.commit()

    spans = generations.generation_spans(conn)

    assert [s["ordinal"] for s in spans] == [1, 2, 3]
    assert [s["playlist_id"] for s in spans] == ["zzz-playlist", "mmm-playlist", "aaa-playlist"]
    assert [s["name"] for s in spans] == ["v3.0.0", "v2.0.0", "v1.0.0"]


def test_generation_spans_name_comes_from_snapshot(conn):
    # source: generations-B.md 'Display resolution' -- a generation's name is
    # the playlist's, resolved from `snapshot`, not stored on `generation`.
    p1 = builders.make_generation(conn, ordinal=1, playlist_id="p-named")
    conn.execute("UPDATE snapshot SET name = 'v1.0.0' WHERE playlist_id = ?", (p1,))
    conn.commit()
    _present(conn, p1, builders.make_track(conn, "t1"))

    spans = generations.generation_spans(conn)

    assert spans[0]["name"] == "v1.0.0"


# -- generations() ----------------------------------------------------------


def test_generations_carried_in_counts_a_different_track_id_of_same_version(conn):
    # source: generations-B.md §What counts as present -- "a group is
    # 'carried' if it was present in generation N-1, even if a *different
    # track id* of the same version was the one carried forward." This is
    # the spec's own worked example -- a track-id-based carried_in
    # implementation fails it.
    ta = builders.make_track(conn, "ta")
    tb = builders.make_track(conn, "tb")
    builders.make_group(conn, [ta, tb])  # one version group, two track ids
    p1 = _gen(conn, 1)
    p2 = _gen(conn, 2)
    _present(conn, p1, ta, added_at="2026-01-01T00:00:00Z")
    _present(conn, p2, tb, added_at="2026-02-01T00:00:00Z")
    canonical.ensure_track_groups(conn)
    conn.commit()

    rows = generations.generations(conn, tier="version")

    assert rows[1]["carried_in"] == 1
    assert rows[1]["new_in"] == 0


def test_generations_new_in_is_group_count_minus_carried_in(conn):
    # source: generations-B.md 'Runs, and the three numbers' / the
    # /generations list -- carried/new is a split of the same total, so
    # new_in is whatever carried_in is not.
    ta = builders.make_track(conn, "ta")
    tb = builders.make_track(conn, "tb")
    builders.make_group(conn, [ta])
    builders.make_group(conn, [tb])
    p1 = _gen(conn, 1)
    p2 = _gen(conn, 2)
    _present(conn, p1, ta, added_at="2026-01-01T00:00:00Z")
    _present(conn, p2, ta, added_at="2026-01-01T00:00:00Z")
    _present(conn, p2, tb, added_at="2026-02-01T00:00:00Z")
    canonical.ensure_track_groups(conn)
    conn.commit()

    rows = generations.generations(conn, tier="version")

    assert rows[1]["group_count"] == 2
    assert rows[1]["carried_in"] == 1
    assert rows[1]["new_in"] == 1


def test_generations_first_generation_carries_nothing_in_even_from_the_newest(conn):
    """The first generation has no generation before it, so everything in it
    is new -- and *nothing* is carried in, however much it shares with any
    later one.

    The fixture puts one version group in generation 1 and again in
    generation 3 (the newest), so any implementation that reaches for a
    "previous" generation by index without guarding i == 0 wraps round to the
    end of the list and reports that shared group as carried.
    """
    # source: generations-B.md §Runs, and the three numbers -- carried_in is
    # presence in generation N-1; S_sweep.md §3 -- cmp> at generations.py:88.
    # The mutant makes the `i > 0` guard `i >= 0`, so at i == 0 `spans[i - 1]`
    # is Python's negative index onto the LAST span: generation 1 would be
    # compared against generation 3 and report carried_in 1 / new_in 0.
    ta = builders.make_track(conn, "ta")
    tb = builders.make_track(conn, "tb")
    shared = builders.make_group(conn, [ta])
    builders.make_group(conn, [tb])  # a third, unrelated group, only in gen 2
    p1 = _gen(conn, 1)
    p2 = _gen(conn, 2)
    p3 = _gen(conn, 3)
    _present(conn, p1, ta, added_at="2026-01-01T00:00:00Z")
    _present(conn, p2, tb, added_at="2026-02-01T00:00:00Z")
    _present(conn, p3, ta, added_at="2026-03-01T00:00:00Z")
    canonical.ensure_track_groups(conn)
    conn.commit()

    rows = generations.generations(conn, tier="version")

    # The shared group really is in both the first and the last generation --
    # otherwise the wrap-around would have nothing to find.
    assert rows[0]["group_count"] == 1
    assert rows[-1]["group_count"] == 1
    assert shared["version"] in generations._presence_by_ordinal(conn, "version_id")[3]

    assert rows[0]["carried_in"] == 0
    assert rows[0]["new_in"] == 1


def test_generations_survived_out_is_none_for_the_last_generation(conn):
    # source: generations.py's generations() docstring -- "survived_out (how
    # many of its groups appear in the next generation)". The last row has
    # no next generation, so this must be None, not 0 -- a consumer that
    # can't distinguish "zero survived" from "no next generation to check"
    # would render both identically.
    ta = builders.make_track(conn, "ta")
    builders.make_group(conn, [ta])
    p1 = _gen(conn, 1)
    _present(conn, p1, ta, added_at="2026-01-01T00:00:00Z")
    canonical.ensure_track_groups(conn)
    conn.commit()

    rows = generations.generations(conn, tier="version")

    assert rows[-1]["survived_out"] is None


def test_generations_survived_out_is_counted_for_every_generation_but_the_last(conn):
    """`survived_out` is a real count on *every* generation that has a next
    one -- including the second-to-last, which is the one an off-by-one in
    the "is there a next span?" test silently turns into None.

    Three generations, so the middle row has a next span that is not the end
    of the list, and its count is 2 rather than 1 -- a bare truthiness or
    "any survived" check would pass on 1 either way.
    """
    # source: generations.py's generations() docstring -- survived_out is
    # "how many of its groups appear in the next generation", None only when
    # there is no next; S_sweep.md §3 -- num at generations.py:89. The mutant
    # makes the bound `i + 2 < len(spans)`, so the second-to-last generation
    # finds no next span and reports None instead of its count.
    ta = builders.make_track(conn, "ta")
    tb = builders.make_track(conn, "tb")
    tc = builders.make_track(conn, "tc")
    for track_id in (ta, tb, tc):
        builders.make_group(conn, [track_id])
    p1 = _gen(conn, 1)
    p2 = _gen(conn, 2)
    p3 = _gen(conn, 3)
    _present(conn, p1, ta, added_at="2026-01-01T00:00:00Z")
    _present(conn, p2, ta, added_at="2026-02-01T00:00:00Z")
    _present(conn, p2, tb, added_at="2026-02-01T00:00:00Z")
    _present(conn, p2, tc, added_at="2026-02-01T00:00:00Z")
    _present(conn, p3, ta, added_at="2026-03-01T00:00:00Z")
    _present(conn, p3, tc, added_at="2026-03-01T00:00:00Z")
    canonical.ensure_track_groups(conn)
    conn.commit()

    rows = generations.generations(conn, tier="version")

    assert [row["group_count"] for row in rows] == [1, 3, 2]
    assert rows[0]["survived_out"] == 1
    assert rows[1]["survived_out"] == 2
    assert rows[2]["survived_out"] is None


def test_generations_tier_song_aggregates_versions(conn):
    # source: generations-B.md §Rollup tier -- "Acoustic and studio cuts are
    # separate tenures; ... The tier is a parameter to the backend function."
    ta = builders.make_track(conn, "ta")
    tb = builders.make_track(conn, "tb")
    song_groups = builders.make_group(conn, [ta])
    builders.make_group(conn, [tb], song=song_groups["song"])  # 2nd version, same song
    p1 = _gen(conn, 1)
    _present(conn, p1, ta, added_at="2026-01-01T00:00:00Z")
    _present(conn, p1, tb, added_at="2026-01-01T00:00:00Z")
    canonical.ensure_track_groups(conn)
    conn.commit()

    version_rows = generations.generations(conn, tier="version")
    song_rows = generations.generations(conn, tier="song")

    assert version_rows[0]["group_count"] == 2
    assert song_rows[0]["group_count"] == 1


def test_generations_rejects_an_invalid_tier(conn):
    # source: generations-B.md §generations.py -- "Reject anything else
    # rather than interpolating it into SQL." A SQL-injection-shaped value
    # must raise, not be interpolated.
    with pytest.raises(ValueError):
        generations.generations(conn, tier="version_id; DROP TABLE track--")


def test_generations_a_removed_membership_still_counts_as_present(conn):
    # source: everyone-settings-AE1.md §3.3 + owner's answer 2026-12-11 -- a
    # generation's playlist counts every track it ever held, removed or not
    # (replaces generations-B.md's "removed_at set = never in the generation").
    ta = builders.make_track(conn, "ta")
    builders.make_group(conn, [ta])
    p1 = _gen(conn, 1)
    _present(conn, p1, ta, added_at="2026-01-01T00:00:00Z", removed_at="2026-01-05T00:00:00Z")
    canonical.ensure_track_groups(conn)
    conn.commit()

    rows = generations.generations(conn, tier="version")

    assert rows[0]["group_count"] == 1


# -- runs() -----------------------------------------------------------------


def test_runs_matches_the_specs_own_example(conn):
    # source: generations-B.md §Runs -- "A group present in 5, 6, 7, 10 has
    # two runs: 5-7 and 10." The spec's own worked example, verbatim.
    assert generations.runs({5, 6, 7, 10}) == [(5, 7), (10, 10)]


def test_runs_single_ordinal():
    # source: generations-B.md 'Runs, and the three numbers' -- a single
    # ordinal is a run of length 1, which is what "two length-1 runs" needs.
    assert generations.runs({5}) == [(5, 5)]


def test_runs_unsorted_input_still_collapses_correctly():
    # source: generations-B.md 'Runs, and the three numbers' -- runs are over a
    # *set* of ordinals, so input order cannot matter.
    assert generations.runs({10, 5, 7, 6}) == [(5, 7), (10, 10)]


def test_runs_all_consecutive_is_one_run():
    # source: generations-B.md 'Runs, and the three numbers' -- "a group present
    # in 5, 6, 7, 10 has two runs"; fully consecutive is the one-run case.
    assert generations.runs({1, 2, 3, 4}) == [(1, 4)]


# -- tenures() ----------------------------------------------------------


def _gen_chain(conn, count):
    """count generations, ordinals 1..count, each a day apart."""
    playlists = []
    for i in range(1, count + 1):
        p = _gen(conn, i)
        # Give every generation a real span even with no presence of its own,
        # so ended_at/started_at are never None for a generation this test
        # doesn't otherwise touch.
        filler = builders.make_track(conn, f"filler-{i}")
        _present(conn, p, filler, added_at=f"2026-{i:02d}-01T00:00:00Z")
        playlists.append(p)
    return playlists


def test_tenures_reports_three_distinct_numbers(conn):
    # source: generations-B.md §Runs, and the three numbers table -- tenure
    # (longest run), total_generations (sum of run lengths), run_count
    # (number of runs). Built so all three differ, so confusing any pair of
    # them is caught.
    ta = builders.make_track(conn, "ta")
    builders.make_group(conn, [ta])
    playlists = _gen_chain(conn, 6)
    # present in 1,2,3 (run of 3) and 5,6 (run of 2) -- skips 4
    for o in (1, 2, 3, 5, 6):
        _present(conn, playlists[o - 1], ta, added_at=f"2026-{o:02d}-15T00:00:00Z")
    canonical.ensure_track_groups(conn)
    conn.commit()

    tenures = {t["group_id"]: t for t in generations.tenures(conn, tier="version")}
    version_id = canonical.groups_for_track(conn, ta)["version"]

    t = tenures[version_id]
    assert t["tenure"] == 3
    assert t["total_generations"] == 5
    assert t["run_count"] == 2


def test_tenures_first_and_last_ordinal_span_every_presence_not_just_winning_run(conn):
    # source: generations-B.md §Ties for longest run -- "(first_ordinal/
    # last_ordinal are unaffected -- those are the min/max over *every*
    # ordinal the group was ever present in, not just the winning run.)"
    ta = builders.make_track(conn, "ta")
    builders.make_group(conn, [ta])
    playlists = _gen_chain(conn, 6)
    # present in 1 (isolated) and 4,5,6 (the winning 3-run)
    for o in (1, 4, 5, 6):
        _present(conn, playlists[o - 1], ta, added_at=f"2026-{o:02d}-15T00:00:00Z")
    canonical.ensure_track_groups(conn)
    conn.commit()

    version_id = canonical.groups_for_track(conn, ta)["version"]
    t = {t["group_id"]: t for t in generations.tenures(conn, tier="version")}[version_id]

    assert t["tenure"] == 3
    assert t["first_ordinal"] == 1
    assert t["last_ordinal"] == 6


def test_tenures_ties_favour_the_earliest_run(conn):
    # source: generations-B.md §Ties for longest run -- "Ties for longest run
    # favour the earliest one ... The reported days comes from whichever
    # tied run appears first in run order -- i.e. the oldest." Two length-1
    # runs at ordinals 1 and 5, whose generations have DIFFERENT span
    # lengths -- so picking the later run gives a different (wrong) `days`.
    ta = builders.make_track(conn, "ta")
    builders.make_group(conn, [ta])
    p1 = _gen(conn, 1)
    p2 = _gen(conn, 2)  # gen 1 spans 1 day
    p5 = _gen(conn, 5)
    p6 = _gen(conn, 6)  # gen 5 spans 30 days
    filler = builders.make_track(conn, "filler")
    _present(conn, p1, filler, added_at="2026-01-01T00:00:00Z")
    _present(conn, p2, filler, added_at="2026-01-02T00:00:00Z")
    _present(conn, p5, filler, added_at="2026-02-01T00:00:00Z")
    _present(conn, p6, filler, added_at="2026-03-03T00:00:00Z")
    _present(conn, p1, ta, added_at="2026-01-01T00:00:00Z")
    _present(conn, p5, ta, added_at="2026-02-01T00:00:00Z")
    canonical.ensure_track_groups(conn)
    conn.commit()

    version_id = canonical.groups_for_track(conn, ta)["version"]
    t = {t["group_id"]: t for t in generations.tenures(conn, tier="version")}[version_id]

    # gen 1's span is 2026-01-01 -> 2026-01-02 = 1 day.
    assert t["days"] == 1


def test_tenures_days_computed_from_the_actual_span_dates(conn):
    # source: generations-B.md §Tenure in days -- "from the start of the
    # run's first generation to the end of the run's last generation."
    # Computed here by hand from the fixture's own dates, not read off a run.
    ta = builders.make_track(conn, "ta")
    builders.make_group(conn, [ta])
    p1 = _gen(conn, 1)
    p2 = _gen(conn, 2)
    _present(conn, p1, ta, added_at="2026-01-01T00:00:00Z")
    _present(conn, p2, builders.make_track(conn, "filler"), added_at="2026-01-11T00:00:00Z")
    canonical.ensure_track_groups(conn)
    conn.commit()

    version_id = canonical.groups_for_track(conn, ta)["version"]
    t = {t["group_id"]: t for t in generations.tenures(conn, tier="version")}[version_id]

    assert t["days"] == 10


def test_tenures_active_generation_ended_at_falls_back_to_now(conn):
    # source: generations-B.md §Spans -- "If the run's last generation is the
    # active one, the span ends today, and tenure is still accruing."
    # FROZEN_NOW is 2026-06-15 (conftest.py); started_at must predate it.
    ta = builders.make_track(conn, "ta")
    builders.make_group(conn, [ta])
    p1 = _gen(conn, 1)
    _present(conn, p1, ta, added_at="2026-06-01T00:00:00Z")
    canonical.ensure_track_groups(conn)
    conn.commit()

    version_id = canonical.groups_for_track(conn, ta)["version"]
    t = {t["group_id"]: t for t in generations.tenures(conn, tier="version")}[version_id]

    # 2026-06-01 -> 2026-06-15 (FROZEN_NOW) = 14 days.
    assert t["days"] == 14


def test_tenures_tier_parameter_selects_song_or_version(conn):
    # source: generations-B.md 'Rollup tier' -- tenure is reported at version or
    # song tier, and two versions of one song collapse to a single song row.
    ta = builders.make_track(conn, "ta")
    tb = builders.make_track(conn, "tb")
    groups = builders.make_group(conn, [ta])
    builders.make_group(conn, [tb], song=groups["song"])
    p1 = _gen(conn, 1)
    _present(conn, p1, ta, added_at="2026-01-01T00:00:00Z")
    _present(conn, p1, tb, added_at="2026-01-01T00:00:00Z")
    canonical.ensure_track_groups(conn)
    conn.commit()

    version_tenures = generations.tenures(conn, tier="version")
    song_tenures = generations.tenures(conn, tier="song")

    assert len(version_tenures) == 2
    assert len(song_tenures) == 1


# -- presence_for_tracks ------------------------------------------------


def test_presence_for_tracks_empty_input(conn):
    # characterization -- the empty-list early return that keeps the IN ()
    # placeholder list from being built at all.
    assert generations.presence_for_tracks(conn, []) == []


def test_presence_for_tracks_returns_sorted_distinct_ordinals(conn):
    # source: generations-B.md 'What counts as present' -- presence is a set of
    # ordinals; the entity pages render it as a strip, so it must be ordered.
    ta = builders.make_track(conn, "ta")
    p3 = _gen(conn, 3)
    p1 = _gen(conn, 1)
    _present(conn, p3, ta, added_at="2026-03-01T00:00:00Z")
    _present(conn, p1, ta, added_at="2026-01-01T00:00:00Z")
    canonical.ensure_track_groups(conn)
    conn.commit()

    assert generations.presence_for_tracks(conn, [ta]) == [1, 3]


def test_presence_for_tracks_reports_a_shared_ordinal_once_not_once_per_track(conn):
    """The return value is a **list**, not a set, so the query's own DISTINCT
    is the only thing collapsing the duplicate rows: two of the requested
    track ids live in the same generation, which is one row each in
    `generation_presence`.

    This is the case the neighbouring "sorted distinct" test does not reach
    -- it asks about a single track, and one track cannot duplicate an
    ordinal. Every real caller passes a whole group's track ids, so the
    duplicate is the normal case, and the entity pages' generation strip
    would render generation 1 twice.
    """
    # source: generations-B.md §What counts as present -- presence is a set
    # of ordinals; S_sweep.md §3 -- sqlDISTINCT at generations.py:133. The
    # mutant drops DISTINCT, and the raw query then returns (1,), (1,), (2,),
    # which `sorted(...)` preserves as [1, 1, 2].
    ta = builders.make_track(conn, "ta")
    tb = builders.make_track(conn, "tb")
    p1 = _gen(conn, 1)
    p2 = _gen(conn, 2)
    _present(conn, p1, ta, added_at="2026-01-01T00:00:00Z")
    _present(conn, p1, tb, added_at="2026-01-01T00:00:00Z")
    _present(conn, p2, ta, added_at="2026-02-01T00:00:00Z")
    canonical.ensure_track_groups(conn)
    conn.commit()

    assert generations.presence_for_tracks(conn, [ta, tb]) == [1, 2]


def test_presence_for_tracks_a_track_with_no_membership_is_absent(conn):
    # source: generations-B.md 'What counts as present' -- presence comes from
    # `membership`, so a track in no generation playlist is present nowhere.
    ta = builders.make_track(conn, "ta")
    canonical.ensure_track_groups(conn)
    conn.commit()

    assert generations.presence_for_tracks(conn, [ta]) == []


# -- pending_new_generation -----------------------------------------------


def test_pending_new_generation_surfaces_the_oldest_start_date_first(conn):
    # source: everyone-settings-AE1.md §3.4 -- candidates are offered oldest
    # start date first, not lowest major (replaces generations-B.md's
    # lowest-major rule). The LOWER major starts LATER, and is inserted first,
    # so lowest-major and first-found both pick the wrong one.
    builders.make_playlist(conn, "p-low-major", name="v38.0.0")
    builders.make_membership(conn, "p-low-major", "t1", added_at="2026-06-01T00:00:00Z")
    builders.make_playlist(conn, "p-high-major", name="v40.0.0")
    builders.make_membership(conn, "p-high-major", "t2", added_at="2026-02-01T00:00:00Z")

    pending = generations.pending_new_generation(conn)

    assert pending["playlist_id"] == "p-high-major"


def test_pending_new_generation_excludes_a_playlist_that_is_already_a_generation(conn):
    # source: everyone-settings-AE1.md §3.4 -- a candidate is a non-generation
    # playlist; being one is decided by playlist, no longer by the major.
    builders.make_generation(conn, ordinal=5, playlist_id="p-existing")
    conn.execute("UPDATE snapshot SET name = 'v37.0.0' WHERE playlist_id = 'p-existing'")
    conn.commit()

    assert generations.pending_new_generation(conn) is None


def test_pending_new_generation_does_not_treat_a_shared_major_as_taken(conn):
    # source: everyone-settings-AE1.md §3.3 -- the major number decides nothing
    # any more: v37.0.0 is a candidate even though generation 37 exists.
    builders.make_generation(conn, ordinal=37, playlist_id="p-37")
    builders.make_playlist(conn, "p-new", name="v37.1.0")

    assert generations.pending_new_generation(conn)["playlist_id"] == "p-new"


def test_pending_new_generation_excludes_declined(conn):
    # source: generations-B.md 'Detecting a new generation' -- "whose
    # `generation_declined` is 0"; No means "stop asking".
    builders.make_playlist(conn, "p-declined", name="v37.0.0")
    generations.decline_generation(conn, "p-declined")
    conn.commit()

    assert generations.pending_new_generation(conn) is None


@pytest.mark.parametrize(
    "name", ["v37.0", "Finn All", "v37.0.0 extra", "xv37.0.0", "v37.0.0.0"]
)
def test_pending_new_generation_default_pattern_is_anchored(conn, name):
    # source: everyone-settings-AE1.md §3.2 -- the default pattern v#.#.# matches
    # the whole name, exactly as the old ^v(\d+)\.\d+\.\d+$ did. Near-misses
    # must not match.
    builders.make_playlist(conn, "p-1", name=name)

    assert generations.pending_new_generation(conn) is None


def test_pending_new_generation_none_when_no_candidates(conn):
    # source: generations-B.md 'Detecting a new generation' -- detection is a
    # query over `snapshot`, so with no matching name there is no candidate.
    assert generations.pending_new_generation(conn) is None


# -- confirm_generation / decline_generation -------------------------------


def test_confirm_generation_places_by_start_date_not_by_the_name(conn):
    # source: everyone-settings-AE1.md §3.3/§3.4 -- confirm inserts by start
    # date and shifts later ordinals up. The new playlist's NAME says v99 and
    # starts between two existing generations, so the name's major (99) and
    # "append last" are both wrong answers.
    builders.make_generation(conn, ordinal=1, playlist_id="p-a")
    builders.make_membership(conn, "p-a", "t1", added_at="2026-01-01T00:00:00Z")
    builders.make_generation(conn, ordinal=2, playlist_id="p-c")
    builders.make_membership(conn, "p-c", "t2", added_at="2026-09-01T00:00:00Z")
    builders.make_playlist(conn, "p-b", name="v99.0.0")
    builders.make_membership(conn, "p-b", "t3", added_at="2026-05-01T00:00:00Z")

    generations.confirm_generation(conn, "p-b")
    conn.commit()

    order = [r["playlist_id"] for r in conn.execute("SELECT playlist_id FROM generation ORDER BY ordinal")]
    assert order == ["p-a", "p-b", "p-c"]
    ordinals = [r["ordinal"] for r in conn.execute("SELECT ordinal FROM generation ORDER BY ordinal")]
    assert ordinals == [1, 2, 3]


def test_confirm_generation_raises_for_missing_snapshot_row(conn):
    # source: generations-B.md 'Detecting a new generation' -- the ordinal comes
    # from the playlist's name, so a playlist with no snapshot row has none.
    with pytest.raises(ValueError):
        generations.confirm_generation(conn, "no-such-playlist")


def test_confirm_generation_does_not_commit(conn):
    # source: generations-B.md §generations.py -- "Both functions read only;
    # neither commits." (confirm/decline: "Caller commits.") A second
    # connection must not see the row until the caller commits.
    import db

    builders.make_playlist(conn, "p-37", name="v37.0.0")
    generations.confirm_generation(conn, "p-37")

    other = db.connect(conftest.TEST_ACCOUNT_ID)
    try:
        row = other.execute(
            "SELECT 1 FROM generation WHERE playlist_id = ?", ("p-37",)
        ).fetchone()
        assert row is None
    finally:
        other.close()


def test_decline_generation_stops_it_being_surfaced_again(conn):
    # source: generations-B.md 'Detecting a new generation' -- "**No** -> set
    # `snapshot.generation_declined = 1`, and stop asking".
    builders.make_playlist(conn, "p-37", name="v37.0.0")
    assert generations.pending_new_generation(conn) is not None

    generations.decline_generation(conn, "p-37")
    conn.commit()

    assert generations.pending_new_generation(conn) is None


def test_decline_generation_does_not_commit(conn):
    # source: generations.py's module contract (CLAUDE.md codebase map) --
    # "callers commit those"; a second connection must not see the write.
    import db

    builders.make_playlist(conn, "p-37", name="v37.0.0")
    generations.decline_generation(conn, "p-37")

    other = db.connect(conftest.TEST_ACCOUNT_ID)
    try:
        row = other.execute(
            "SELECT generation_declined FROM snapshot WHERE playlist_id = ?", ("p-37",)
        ).fetchone()
        assert row["generation_declined"] == 0
    finally:
        other.close()


# -- generation_view ------------------------------------------------------
#
# Extracted out of app.py's playlist_page in P3 session 2
# (P3_refactor.md §4.1). The route still owns ?generation=1 and ?tier=;
# this owns the split itself.


def test_generation_view_splits_carried_from_new_against_the_previous_generation(conn):
    # source: generations-B.md -- a generation's groups divide into those
    # carried over from the one before it and those new to it. The fixture
    # gives generation 2 one of each *and* leaves a group behind in
    # generation 1, so "carried" cannot be satisfied by returning either
    # whole set: this generation holds {carried, new}, the previous holds
    # {carried, dropped}.
    for track_id in ("t-carried", "t-new", "t-dropped"):
        builders.make_track(conn, track_id)
    canonical.ensure_track_groups(conn)
    conn.commit()

    first = _gen(conn, 1)
    second = _gen(conn, 2)
    _present(conn, first, "t-carried", position=0)
    _present(conn, first, "t-dropped", position=1)
    _present(conn, second, "t-carried", position=0)
    _present(conn, second, "t-new", position=1)

    view = generations.generation_view(
        conn, 2, "version", ["t-carried", "t-new", "t-dropped"]
    )

    assert view["label_by_track"]["t-carried"] == "carried"
    assert view["label_by_track"]["t-new"] == "new"
    # Present in generation 1 but not this one -- it gets no label at all,
    # rather than being mislabelled as dropped-but-carried.
    assert "t-dropped" not in view["label_by_track"]


def test_generation_view_treats_the_first_generation_as_entirely_new(conn):
    # source: generations-B.md -- generation 1 has no predecessor, so
    # everything in it is new rather than carried. The guard is `if idx > 0
    # else set()`; without it, spans[-1] silently compares generation 1
    # against the *newest* generation, which here shares its only group and
    # would report it carried.
    builders.make_track(conn, "t-first")
    canonical.ensure_track_groups(conn)
    conn.commit()

    first = _gen(conn, 1)
    last = _gen(conn, 2)
    _present(conn, first, "t-first", position=0)
    _present(conn, last, "t-first", position=0)

    view = generations.generation_view(conn, 1, "version", ["t-first"])

    assert view["label_by_track"] == {"t-first": "new"}
    assert view["carried_count"] == 0


def test_generation_view_reports_survived_out_as_none_only_for_the_newest(conn):
    # source: generations.generation_view's docstring -- survived_out is
    # None for the newest generation, "which has no next to survive into,
    # and which the template renders differently from a genuine zero". The
    # fixture makes both cases available at once: generation 1 survives
    # into 2 with zero overlap, and 2 is the newest. A count-only
    # implementation reports 0 for both, which reads as "everything was
    # dropped" on a page that simply has nothing to look forward to.
    for track_id in ("t-early", "t-late"):
        builders.make_track(conn, track_id)
    canonical.ensure_track_groups(conn)
    conn.commit()

    first = _gen(conn, 1)
    second = _gen(conn, 2)
    _present(conn, first, "t-early", position=0)
    _present(conn, second, "t-late", position=0)

    assert generations.generation_view(conn, 1, "version", [])["survived_out"] == 0
    assert generations.generation_view(conn, 2, "version", [])["survived_out"] is None


def test_a_new_version_of_a_carried_song_is_new_at_version_tier_and_carried_at_song(conn):
    # source: generations-B.md's rollup tier, reshaped by ui-framework-W.md
    # §9.19 -- the tier is not a label, it changes what the column *says* about
    # a given track. Generation 1 holds one version of a song; generation 2
    # holds a different version of the same song. At version tier that second
    # version is new; at song tier the song was already there, so it is
    # carried. Same fixture, same track, opposite answers -- a tier that was
    # ignored, or hard-coded to version_id, fails one of them.
    first_group = builders.make_group(conn, ["t-v1"])
    builders.make_group(conn, ["t-v2"], song=first_group["song"])
    conn.commit()

    first = _gen(conn, 1)
    second = _gen(conn, 2)
    _present(conn, first, "t-v1", position=0)
    _present(conn, second, "t-v2", position=0)

    at_version = generations.generation_view(conn, 2, "version", ["t-v2"])
    at_song = generations.generation_view(conn, 2, "song", ["t-v2"])

    assert at_version["label_by_track"]["t-v2"] == "new"
    assert at_song["label_by_track"]["t-v2"] == "carried"
    assert (at_version["new_count"], at_version["carried_count"]) == (1, 0)
    assert (at_song["new_count"], at_song["carried_count"]) == (0, 1)


def test_generation_view_rejects_a_tier_that_is_not_a_column(conn):
    # source: CLAUDE.md -- tier is "a whitelisted column lookup, never
    # interpolated", and the column goes into an f-string here. The route
    # normalizes ?tier= before calling, so this pins the module's own
    # guard rather than the route's.
    _gen(conn, 1)

    with pytest.raises(ValueError):
        generations.generation_view(conn, 1, "release_id; DROP TABLE generation", [])


def test_generation_view_reports_the_ordinal_it_was_asked_for(conn):
    # source: P3_refactor.md §4.1 -- the route parses ?generation=1 and
    # hands the ordinal in; entity_playlist.html renders it back as the
    # section heading ("Generation N"). Asserted at two ordinals, so a
    # constant -- or the newest generation, the plausible wrong default --
    # fails on one of them. This is the only key nothing else in the payload
    # would expose: carried/new/survived_out are all *derived* from the
    # ordinal inside the function, so they stay right when it is dropped.
    _gen_chain(conn, 3)

    assert generations.generation_view(conn, 1, "version", [])["ordinal"] == 1
    assert generations.generation_view(conn, 3, "version", [])["ordinal"] == 3


def test_generation_view_returns_the_span_of_that_generation_not_another(conn):
    # source: generations-B.md §Spans -- `span` is the dated range the page
    # prints under the heading, picked as spans[idx] where idx is *this*
    # generation's position. The middle of three is requested deliberately:
    # spans[0], spans[-1] and both off-by-ones name a different generation
    # than the correct answer, which no other assertion in this file would
    # notice, since the carried/new split is computed from the ordinal
    # rather than from the span.
    _gen_chain(conn, 3)

    span = generations.generation_view(conn, 2, "version", [])["span"]

    assert span["ordinal"] == 2
    assert span["started_at"] == "2026-02-01T00:00:00Z"
    assert span["ended_at"] == "2026-03-01T00:00:00Z"


# -- entities.tenure_page -- /generations/tenure's read path ------------
#
# The function lives in `entities.py` rather than here, and that is a
# deliberate exception recorded as P3-006: it ranks every row by score before
# paginating, `scoring.py` imports this module, and `generations -> scoring`
# would close a cycle. Its tests live here, with the tenure fixtures they are
# built from and where anyone looking for tenure will look.
#
# Session 3's mutation sweep found `sort` observable only by the golden
# baseline, which is deleted at the end of P3.


def test_tenure_page_ranks_by_score_before_it_paginates(conn, monkeypatch):
    # source: docs/specs/scoring-H.md §11.1 -- score is "add score as a sort
    # column" for this page, and the sort runs before pagination. The
    # highest-scoring group is built LAST, so it is last by group_id, which
    # is both the insertion order and the documented tiebreak: an
    # implementation that slices before sorting leaves it off page 1
    # entirely, and one that ignores score puts it third.
    #
    # The page size is monkeypatched rather than built around: the rule under
    # test is "sort, then slice", and proving it at a boundary of 2 needs
    # three groups where proving it at 100 needs 101.
    monkeypatch.setattr(entities, "_TENURE_PAGE_SIZE", 2)
    playlists = _gen_chain(conn, 1)
    groups = []
    for i, track in enumerate(("ta", "tb", "tc")):
        builders.make_track(conn, track)
        groups.append(builders.make_group(conn, [track, f"{track}-2"]))
        _present(conn, playlists[0], track, added_at="2026-01-15T00:00:00Z")
    canonical.ensure_track_groups(conn)
    conn.commit()
    for group, score in zip(groups, (10.0, 20.0, 90.0)):
        builders.make_score(conn, "version", group["version"], all_time=score)

    data = entities.tenure_page(conn, "version", "score", 1)

    assert data["total_pages"] == 2
    assert data["rows"][0]["group_id"] == groups[2]["version"]


def test_an_unrecognised_sort_falls_back_to_tenure_and_reports_the_fallback(conn):
    # source: the route variant in tests/routes_catalog.py -- "an
    # unrecognised sort falls back to 'tenure' rather than reaching SQL".
    # The returned `sort` is what the template writes into its own sort
    # links, so a fallback that ordered correctly but echoed the junk back
    # would build every link on the page around `?sort=;drop`.
    playlists = _gen_chain(conn, 1)
    builders.make_group(conn, ["ta", "tb"])
    _present(conn, playlists[0], "ta", added_at="2026-01-15T00:00:00Z")
    canonical.ensure_track_groups(conn)
    conn.commit()

    assert entities.tenure_page(conn, "version", ";drop", 1)["sort"] == "tenure"
    assert entities.tenure_page(conn, "version", "score", 1)["sort"] == "score"


def test_the_page_number_is_clamped_into_range_and_returned_normalized(conn):
    # source: characterization of the pager -- `page` comes back in the
    # kwargs because generations_tenure.html renders it, so a page past the
    # end has to become a real page rather than an empty slice labelled 9.
    playlists = _gen_chain(conn, 1)
    builders.make_group(conn, ["ta", "tb"])
    _present(conn, playlists[0], "ta", added_at="2026-01-15T00:00:00Z")
    canonical.ensure_track_groups(conn)
    conn.commit()

    assert entities.tenure_page(conn, "version", "tenure", 9)["page"] == 1
    assert entities.tenure_page(conn, "version", "tenure", 0)["page"] == 1


def test_rows_carry_a_representative_and_every_ordinal_present_in(conn):
    # source: generations-B.md's tenure table -- each row renders a
    # representative track and a strip of one cell per generation. The group
    # is present in 1 and 3 but not 2, so present_ordinals is the expanded
    # run set rather than the endpoints: {1, 3}, not {1, 2, 3}.
    playlists = _gen_chain(conn, 3)
    # Both members carry the same name, so the assertion holds whichever one
    # the representative election picks -- this is testing that a
    # representative is attached and rendered, not which track wins it.
    builders.make_track(conn, "ta", name="Cornelia Street")
    builders.make_track(conn, "tb", name="Cornelia Street")
    builders.make_group(conn, ["ta", "tb"])
    for ordinal in (1, 3):
        _present(conn, playlists[ordinal - 1], "ta", added_at=f"2026-0{ordinal}-15T00:00:00Z")
    canonical.ensure_track_groups(conn)
    conn.commit()

    version_id = canonical.groups_for_track(conn, "ta")["version"]
    rows = entities.tenure_page(conn, "version", "tenure", 1)["rows"]
    row = {r["group_id"]: r for r in rows}[version_id]

    assert row["present_ordinals"] == {1, 3}
    assert row["representative"]["name"] == "Cornelia Street"


def test_the_generation_count_is_every_generation_not_every_row(conn):
    # source: generations_tenure.html renders one strip cell per generation,
    # so this counts the spans rather than the tenure rows. The fixture makes
    # the two numbers differ (3 generations, 1 group with tenure).
    playlists = _gen_chain(conn, 3)
    builders.make_group(conn, ["ta", "tb"])
    _present(conn, playlists[0], "ta", added_at="2026-01-15T00:00:00Z")
    canonical.ensure_track_groups(conn)
    conn.commit()

    data = entities.tenure_page(conn, "version", "tenure", 1)

    assert data["generation_count"] == 3
    assert len(data["spans"]) == 3


def test_tenure_page_reports_the_tier_it_was_asked_for_alongside_that_tier_s_ids(conn):
    # source: generations_tenure.html:52 -- `entity_link(tier, r.group_id,
    # ...)`. The echoed tier and the rows' group ids are one pair, not two
    # independent values: group ids are per-tier, so a tier that disagrees
    # with the ids it is rendered beside links every row to a *different*
    # group at the wrong tier, and takes the tier toggle (:21/:23) and every
    # sort and pager link with it.
    #
    # Found by P3's Verify pass (P3-008): hardcoding `"tier": "version"`
    # survived the whole suite, because every other tenure_page test asks
    # for "version" and so cannot tell an echo from a constant. This one
    # asks for "song" and asserts the pair, which is why it needs both
    # halves rather than just `data["tier"] == "song"`.
    playlists = _gen_chain(conn, 1)
    builders.make_group(conn, ["ta", "tb"])
    _present(conn, playlists[0], "ta", added_at="2026-01-15T00:00:00Z")
    canonical.ensure_track_groups(conn)
    conn.commit()
    groups = canonical.groups_for_track(conn, "ta")

    data = entities.tenure_page(conn, "song", "tenure", 1)
    listed = [r["group_id"] for r in data["rows"]]

    assert data["tier"] == "song"
    assert groups["song"] in listed
    assert groups["version"] not in listed


# -- AE1: the pattern, the settings, ordering by hand -----------------------


@pytest.mark.parametrize(
    "pattern, name, expected",
    [
        ("v#.#.#", "v37.0.0", True),
        ("v#.#.#", "V37.0.0", True),
        ("v#.#.#", "v1234.56.789", True),
        ("v#.#.#", "v37.0", False),
        ("v#.#.#", "xv37.0.0", False),
        ("v#.#.#", "v37.0.0 extra", False),
        ("v#.#.#", "v37.0.0.0", False),
        ("v#.#.#", "v.0.0", False),
        ("v#.#.#", "v37x0x0", False),
        ("a?c", "abc", True),
        ("a?c", "ac", False),
        ("a?c", "abbc", False),
        ("a*c", "ac", True),
        ("a*c", "abbbc", True),
        ("a*c", "abbbd", False),
        ("*", "", True),
        ("a(b)[c]+", "a(b)[c]+", True),
        ("a(b)[c]+", "abccc", False),
        ("a.c", "abc", False),
        ("a.c", "a.c", True),
    ],
)
def test_matches_follows_the_pattern_syntax(pattern, name, expected):
    # source: everyone-settings-AE1.md §3.2 -- `*` any run (none included),
    # `#` one or more digits, `?` exactly one character, everything else
    # literally (. ( [ + included), whole name, case ignored.
    assert generations.matches(pattern, name) is expected


def test_matches_survives_a_pattern_built_to_backtrack(conn):
    # source: everyone-settings-AE1.md §11 -- "a user's pattern text reaching
    # re unescaped"; the matcher has no re to blow up. Fifty stars against a
    # name that nearly fits would take a backtracking engine far longer than
    # the suite's patience.
    assert generations.matches("*a" * 50 + "b", "a" * 99) is False


def test_the_accounts_pattern_decides_not_v_hash_dot_hash_dot_hash(conn):
    # source: everyone-settings-AE1.md Tests -- "a test must fail if the
    # account's pattern is ignored in favour of v#.#.#". One playlist fits only
    # the default, one fits only the custom pattern.
    builders.make_playlist(conn, "p-default", name="v1.2.3")
    builders.make_playlist(conn, "p-custom", name="Favs 12")
    generations.set_settings(conn, pattern="Favs #")
    conn.commit()

    assert generations.pending_new_generation(conn)["playlist_id"] == "p-custom"


@pytest.mark.parametrize("text", ["", "   ", "x" * 101])
def test_set_settings_refuses_an_empty_or_overlong_pattern_and_writes_nothing(conn, text):
    # source: everyone-settings-AE1.md §3.2 -- empty or longer than 100
    # characters is refused on save. The switch is passed too, to show the
    # refusal comes before any write.
    with pytest.raises(ValueError):
        generations.set_settings(conn, on=False, pattern=text)

    assert generations.enabled(conn) is True
    assert generations.current_pattern(conn) == "v#.#.#"


def test_set_settings_keeps_a_pattern_of_exactly_one_hundred_characters(conn):
    # source: everyone-settings-AE1.md §3.2 -- refused only when *longer* than
    # 100 characters.
    generations.set_settings(conn, pattern="x" * 100)

    assert generations.current_pattern(conn) == "x" * 100


def test_set_settings_defaults_and_roundtrip(conn):
    # source: everyone-settings-AE1.md §3.1 -- generations on, suggestions on,
    # pattern v#.#.# until changed; absent keys are the defaults.
    assert (generations.enabled(conn), generations.suggesting(conn), generations.current_pattern(conn)) == (
        True,
        True,
        "v#.#.#",
    )

    generations.set_settings(conn, on=False, suggest=False, pattern=" gen * ")

    assert (generations.enabled(conn), generations.suggesting(conn), generations.current_pattern(conn)) == (
        False,
        False,
        "gen *",
    )


def test_set_settings_reports_whether_the_switch_changed(conn):
    # source: everyone-settings-AE1.md §3.1 -- the switch is a scoring input, so
    # the caller must know when it moved. Writing the same value is no change.
    assert generations.set_settings(conn, on=True) is False
    assert generations.set_settings(conn, on=False) is True
    assert generations.set_settings(conn, on=False) is False
    assert generations.set_settings(conn, suggest=False) is False


def test_no_suggestion_while_generations_or_suggestions_are_off(conn):
    # source: everyone-settings-AE1.md §3.4 -- with suggestion off, or
    # generations off, pending_new_generation returns None.
    builders.make_playlist(conn, "p-1", name="v5.0.0")
    assert generations.pending_new_generation(conn) is not None

    generations.set_settings(conn, suggest=False)
    assert generations.pending_new_generation(conn) is None

    generations.set_settings(conn, suggest=True, on=False)
    assert generations.pending_new_generation(conn) is None


def test_an_unfollowed_playlist_is_offered_and_can_be_picked(conn):
    # source: everyone-settings-AE1.md §3.4/§3.5 -- unfollowed playlists are
    # offered and pickable; owner's answer 2026-12-11 makes its removed rows count.
    builders.make_playlist(conn, "p-gone", name="v7.0.0", unfollowed_at="2026-03-01T00:00:00Z")
    builders.make_membership(
        conn, "p-gone", "t1", added_at="2026-01-01T00:00:00Z", removed_at="2026-03-01T00:00:00Z"
    )
    assert generations.pending_new_generation(conn)["playlist_id"] == "p-gone"
    assert [r["playlist_id"] for r in generations.addable_playlists(conn)] == ["p-gone"]

    generations.add_generation(conn, "p-gone")
    conn.commit()

    assert generations.generation_spans(conn)[0]["started_at"] == "2026-01-01T00:00:00Z"


def _chain(conn):
    """Three generations starting Jan, Jun, Sep, ordinals 1..3."""
    for ordinal, (pid, started) in enumerate(
        (("p-jan", "2026-01-01T00:00:00Z"), ("p-jun", "2026-06-01T00:00:00Z"), ("p-sep", "2026-09-01T00:00:00Z")), 1
    ):
        builders.make_generation(conn, ordinal=ordinal, playlist_id=pid)
        builders.make_membership(conn, pid, f"t-{pid}", added_at=started)


def _order(conn):
    return [r["playlist_id"] for r in conn.execute("SELECT playlist_id FROM generation ORDER BY ordinal")]


def test_add_generation_with_no_start_date_goes_last(conn):
    # source: everyone-settings-AE1.md §3.3 -- a playlist with no start date
    # goes last, whatever its name or id sorts like.
    _chain(conn)
    builders.make_playlist(conn, "a-empty", name="v0.0.0")

    ordinal = generations.add_generation(conn, "a-empty")

    assert ordinal == 4
    assert _order(conn) == ["p-jan", "p-jun", "p-sep", "a-empty"]


def test_add_generation_later_than_all_is_appended(conn):
    # source: everyone-settings-AE1.md §3.3 -- by start date; later than every
    # existing one means last, with nothing shifted.
    _chain(conn)
    builders.make_playlist(conn, "p-dec", name="v4.0.0")
    builders.make_membership(conn, "p-dec", "t-dec", added_at="2026-12-01T00:00:00Z")

    assert generations.add_generation(conn, "p-dec") == 4
    assert _order(conn) == ["p-jan", "p-jun", "p-sep", "p-dec"]


def test_add_generation_lands_before_the_first_of_several_later_ones(conn):
    # source: everyone-settings-AE1.md §3.3 -- placed by start date, every later
    # ordinal shifting up one. March is earlier than two existing generations
    # (June and September), so it takes June's place, not September's.
    _chain(conn)
    builders.make_playlist(conn, "p-mar", name="Spring")
    builders.make_membership(conn, "p-mar", "t-mar", added_at="2026-03-01T00:00:00Z")

    assert generations.add_generation(conn, "p-mar") == 2
    assert _order(conn) == ["p-jan", "p-mar", "p-jun", "p-sep"]


def test_move_generation_refuses_a_step_other_than_one(conn):
    # source: everyone-settings-AE1.md §3.3 -- reorder moves one place up or
    # down; a two-place step is not a reorder this offers.
    _chain(conn)

    with pytest.raises(ValueError):
        generations.move_generation(conn, "p-jan", 2)
    assert _order(conn) == ["p-jan", "p-jun", "p-sep"]


def test_add_generation_that_is_already_one_changes_nothing(conn):
    # source: everyone-settings-AE1.md §3.3 -- one row per playlist; adding it
    # again is not a second generation and shifts nothing.
    _chain(conn)

    assert generations.add_generation(conn, "p-jun") == 2
    assert _order(conn) == ["p-jan", "p-jun", "p-sep"]


def test_add_generation_for_an_unknown_playlist_raises(conn):
    # source: everyone-settings-AE1.md §3.4 -- confirm needs a snapshot row.
    with pytest.raises(ValueError):
        generations.add_generation(conn, "nope")


def test_hand_adding_clears_a_decline(conn):
    # source: everyone-settings-AE1.md §3.3 -- "Adding it back by hand clears
    # the flag."
    builders.make_playlist(conn, "p-1", name="v1.0.0", generation_declined=1)

    generations.add_generation(conn, "p-1")

    assert conn.execute("SELECT generation_declined FROM snapshot WHERE playlist_id = 'p-1'").fetchone()[0] == 0


def test_remove_generation_closes_the_gap_and_declines_the_playlist(conn):
    # source: everyone-settings-AE1.md §3.3 -- remove deletes the row, closes
    # the gap and marks the playlist declined so it is never suggested again.
    _chain(conn)
    conn.execute("UPDATE snapshot SET name = 'v2.0.0' WHERE playlist_id = 'p-jun'")

    generations.remove_generation(conn, "p-jun")

    rows = [(r["ordinal"], r["playlist_id"]) for r in conn.execute("SELECT ordinal, playlist_id FROM generation ORDER BY ordinal")]
    assert rows == [(1, "p-jan"), (2, "p-sep")]
    assert conn.execute("SELECT generation_declined FROM snapshot WHERE playlist_id = 'p-jun'").fetchone()[0] == 1
    assert generations.pending_new_generation(conn) is None


def test_remove_generation_of_a_non_generation_does_nothing(conn):
    # source: everyone-settings-AE1.md §3.3 -- only a generation can be
    # removed; the playlist is not marked declined by a stray call.
    _chain(conn)
    builders.make_playlist(conn, "p-x", name="x")

    generations.remove_generation(conn, "p-x")

    assert conn.execute("SELECT generation_declined FROM snapshot WHERE playlist_id = 'p-x'").fetchone()[0] == 0
    assert _order(conn) == ["p-jan", "p-jun", "p-sep"]


@pytest.mark.parametrize(
    "target, direction, expected",
    [
        ("p-jun", -1, ["p-jun", "p-jan", "p-sep"]),
        ("p-jun", 1, ["p-jan", "p-sep", "p-jun"]),
        ("p-jan", -1, ["p-jan", "p-jun", "p-sep"]),
        ("p-sep", 1, ["p-jan", "p-jun", "p-sep"]),
    ],
)
def test_move_generation_swaps_exactly_two_and_stops_at_the_ends(conn, target, direction, expected):
    # source: everyone-settings-AE1.md §3.3 -- reorder moves one generation one
    # place, swapping two ordinals; nothing happens past either end.
    _chain(conn)

    generations.move_generation(conn, target, direction)

    assert _order(conn) == expected
    assert [r["ordinal"] for r in conn.execute("SELECT ordinal FROM generation ORDER BY ordinal")] == [1, 2, 3]


def test_the_suggestion_after_a_removal_does_not_offer_the_removed_one_back(conn):
    # source: everyone-settings-AE1.md §3.3 -- a removed generation is not
    # offered again by the suggestion, but is still in the Add list (§3.5).
    builders.make_playlist(conn, "p-1", name="v1.0.0")
    generations.add_generation(conn, "p-1")
    generations.remove_generation(conn, "p-1")

    assert generations.pending_new_generation(conn) is None
    assert [r["playlist_id"] for r in generations.addable_playlists(conn)] == ["p-1"]


def test_addable_playlists_are_newest_start_first_with_undated_last(conn):
    # source: everyone-settings-AE1.md §3.5 -- the select is sorted by start
    # date, newest first. Generations are left out of it.
    _chain(conn)
    builders.make_playlist(conn, "p-old", name="Old")
    builders.make_membership(conn, "p-old", "t-old", added_at="2025-01-01T00:00:00Z")
    builders.make_playlist(conn, "p-new", name="New")
    builders.make_membership(conn, "p-new", "t-new", added_at="2026-11-01T00:00:00Z")
    builders.make_playlist(conn, "p-none", name="Aaa undated")

    assert [r["playlist_id"] for r in generations.addable_playlists(conn)] == ["p-new", "p-old", "p-none"]


def test_the_suggestion_prefers_a_dated_playlist_to_an_undated_one(conn):
    # source: everyone-settings-AE1.md §3.3/§3.4 -- a playlist with no start date
    # goes last, so a dated candidate is offered before an undated one whatever
    # their names sort like (the undated one's name sorts first here).
    builders.make_playlist(conn, "p-undated", name="v0.0.0")
    builders.make_playlist(conn, "p-dated", name="v9.0.0")
    builders.make_membership(conn, "p-dated", "t1", added_at="2026-06-01T00:00:00Z")

    assert generations.pending_new_generation(conn)["playlist_id"] == "p-dated"
