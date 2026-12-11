"""The score for an account with no generations in use (docs/specs/everyone-settings-AE1.md §5.5):
which formula an account gets (`scoring._profile`), and what that formula computes.

Every expected number below was calculated by hand from the spec's constants (weights .40/.35/.25,
half-values R .5, M derived, W 20, shrink K 3 / 1, display 100*sqrt) and is written as a literal. The
derivations sit in each docstring, so a reader can redo them without running anything."""

import pytest

import builders
import generations
import scoring


# ---------------------------------------------------------------- which formula (_profile)


def _rows(buckets, ms):
    return {
        i: {"bucket": b, "M": m}
        for i, (b, m) in enumerate(zip(buckets, ms))
    }


def test_generations_in_use_keep_todays_formula(conn):
    # source: everyone-settings-AE1.md §5.5 -- "Generations on and in use ... today's formula, untouched"
    rows = _rows(["C"] + ["A"] * 9, [3] * 10)
    assert scoring._profile(conn, rows) is scoring._TODAY


def test_the_in_use_share_is_a_five_percent_floor_that_counts_at_exactly_five(conn):
    # source: everyone-settings-AE1.md §5.5 -- "at least 5% of the account's versions"
    one_in_twenty = _rows(["C"] + ["A"] * 19, [3] * 20)
    one_in_twenty_one = _rows(["C"] + ["A"] * 20, [3] * 21)
    assert scoring._profile(conn, one_in_twenty) is scoring._TODAY
    assert scoring._profile(conn, one_in_twenty_one)["plays"] is True


def test_a_new_account_with_generations_on_and_none_made_scores_without_them(conn):
    # source: everyone-settings-AE1.md §5.5 -- "(generations off, or on with fewer than 5% of versions in
    # one, which is every new account)"
    assert generations.enabled(conn)
    rows = _rows(["A"] * 10, [3] * 10)
    assert scoring._profile(conn, rows)["plays"] is True


def test_generations_off_wins_over_generations_in_the_data(conn):
    # source: everyone-settings-AE1.md §5.5 -- generations off is the generation-free formula whatever
    # the generation table holds
    generations.set_settings(conn, on=False)
    rows = _rows(["C"] * 10, [3] * 10)
    assert scoring._profile(conn, rows)["plays"] is True


def test_an_account_with_no_versions_gets_todays_formula(conn):
    # source: characterization -- nothing to derive anything from
    assert scoring._profile(conn, {}) is scoring._TODAY


def test_the_memberships_half_value_is_the_median_over_held_versions_over_three_quarters(conn):
    """Held counts [1,1,1,1,1,1,2,2,2,2,3,3,3,3] (six versions are held nowhere and do not count): the
    median is (2+2)/2 = 2.0, so K_MEM = 2.0 / 0.75 = 2.666667."""
    # source: everyone-settings-AE1.md §5.5 -- "median live counted-membership count over versions that
    # have one, divided by 0.75"
    ms = [1] * 6 + [2] * 4 + [3] * 4 + [0] * 6
    profile = scoring._profile(conn, _rows(["A"] * 20, ms))
    assert profile["k_mem"] == pytest.approx(2.666667, abs=1e-6)
    assert profile["w_mem"] == pytest.approx(0.35)


def test_memberships_drop_out_when_under_five_percent_are_held_more_than_once(conn):
    """No version held twice: M says nothing, so its weight .35 is shared out over the other two
    (.40/.65 = .615385, .25/.65 = .384615), which still sum to 1."""
    # source: everyone-settings-AE1.md §5.5 -- "fewer than 5% of versions have M of 2 or more, M drops out
    # and the other two weights rescale to sum to 1"
    profile = scoring._profile(conn, _rows(["A"] * 20, [1] * 20))
    assert profile["w_mem"] == 0.0
    assert profile["w_rate"] == pytest.approx(0.615385, abs=1e-6)
    assert profile["w_third"] == pytest.approx(0.384615, abs=1e-6)


def test_the_held_more_than_once_share_is_a_floor_that_counts_at_exactly_five_percent(conn):
    # source: everyone-settings-AE1.md §5.5 -- the same 5% rule, at its boundary
    kept = scoring._profile(conn, _rows(["A"] * 20, [2] + [1] * 19))
    dropped = scoring._profile(conn, _rows(["A"] * 21, [2] + [1] * 20))
    assert kept["w_mem"] == pytest.approx(0.35)
    assert dropped["w_mem"] == 0.0


# ---------------------------------------------------------------- what it computes


def library(conn, generation=False):
    """Four versions, two playlists, today = the frozen clock.

      v1: in p1 and p2, added 100 days ago, never played        (held twice: M = 2)
      v2: in p1, added 30 days ago, two full plays 30 days ago  (R = 2.0, W = 2)
      v3: in p2, added 60 days ago, one full play 60 days ago   (R = 0.5, W = 1)
      v4: nowhere, never played

    With `generation`, p1 is generation 1, so v1 and v2 have been in a generation (2 of 4 versions)."""
    if generation:
        builders.make_generation(conn, ordinal=1, playlist_id="p1")
    else:
        builders.make_playlist(conn, "p1")
    builders.make_playlist(conn, "p2")
    groups = {name: builders.make_group(conn, [name]) for name in ("t1", "t2", "t3", "t4")}
    builders.make_membership(conn, "p1", "t1", added_at=builders.days_ago(100))
    builders.make_membership(conn, "p2", "t1", added_at=builders.days_ago(100))
    builders.make_membership(conn, "p1", "t2", added_at=builders.days_ago(30))
    builders.make_play(conn, track_id="t2", ts=builders.days_ago(30))
    builders.make_play(conn, track_id="t2", ts=builders.days_ago(30))
    builders.make_membership(conn, "p2", "t3", added_at=builders.days_ago(60))
    builders.make_play(conn, track_id="t3", ts=builders.days_ago(60))
    return groups


def stored(conn, tier, group_id):
    row = conn.execute(
        "SELECT all_time, recent FROM score WHERE tier = ? AND group_id = ?", (tier, str(group_id))
    ).fetchone()
    return row["all_time"], row["recent"]


def test_the_generation_free_score_replaces_tenure_with_plays_and_buckets_by_playlists(conn):
    """No generation exists, so the plays formula applies. Held counts are v1 2, v2 1, v3 1: median 1, so
    K_MEM = 1/0.75 = 1.3333; one of four versions is held twice, so M stays.

      v1: M=2 -> .35*sat(2,1.3333) = .21                                        raw .21
      v2: R=2 -> .4*.8 = .32; M=1 -> .35*.428571 = .15; W=2 -> .25*sat(2,20) = .022727   raw .492727
      v3: R=.5 -> .2; M .15; W=1 -> .25*sat(1,20) = .011905                      raw .361905
    Buckets by playlists held: v1 C (two), v2 and v3 B (one), v4 A. Baseline B is the raw of the median
    inputs (R 1.25, M 1, W 1.5) = .453156. Shrink pull is .5 for all three (K 3 over W+3 is .5 at W<=3):
      v1 .21 (alone in C, its own baseline); v2 .492727 + .5*(.453156-.492727) = .472942;
      v3 .361905 + .5*(.453156-.361905) = .407531; v4 0.
    Displayed (100*sqrt): 45.8258, 68.7708, 63.8381, 0. Were v1 and v2 in one bucket, or T read, or
    K_MEM left at 4.0, none of these would come out."""
    # source: everyone-settings-AE1.md §5.5 -- the generation-free formula
    groups = library(conn)
    scoring.recompute(conn)

    assert stored(conn, "version", groups["t1"]["version"])[0] == pytest.approx(45.8258, abs=1e-3)
    assert stored(conn, "version", groups["t2"]["version"])[0] == pytest.approx(68.7708, abs=1e-3)
    assert stored(conn, "version", groups["t3"]["version"])[0] == pytest.approx(63.8381, abs=1e-3)
    assert stored(conn, "version", groups["t4"]["version"])[0] == pytest.approx(0.0, abs=1e-3)


def test_the_generation_free_recent_horizon_reads_windowed_plays_and_the_recent_half_value(conn):
    """Recent, inside the 90-day window: v2 has M=1 (added 30 days ago), W=2, R=2; v3 M=1, W=1, R=.5; v1's
    membership is 100 days old (M=0) and it has no plays.
      v2 raw .4*.8 + .35*sat(1,1) + .25*sat(2,20) = .517727; v3 raw .2 + .175 + .011905 = .386905.
    Baseline B (medians R 1.25, M 1, W 1.5) = .478156; recent shrink K is 1, pull 1/(W+1): v2 1/3, v3 .5.
      v2 windowed .504537; v3 .432531; v1 0 (nothing in the window, its baseline is 0).
    Blended .85*windowed + .15*all-time (v2 .472942, v3 .407531, v1 .21):
      v2 .499798 -> 70.6964; v3 .429152 -> 65.4813; v1 .0315 -> 17.7482."""
    # source: everyone-settings-AE1.md §5.5 -- W "on that horizon", half-value shared by both horizons;
    # recent-horizon-scale.md -- K_MEM_RECENT = 1.0 and the 0.85/0.15 blend
    groups = library(conn)
    scoring.recompute(conn)

    assert stored(conn, "version", groups["t2"]["version"])[1] == pytest.approx(70.6964, abs=1e-3)
    assert stored(conn, "version", groups["t3"]["version"])[1] == pytest.approx(65.4813, abs=1e-3)
    assert stored(conn, "version", groups["t1"]["version"])[1] == pytest.approx(17.7482, abs=1e-3)


def test_the_finer_tiers_use_the_same_formula_for_their_own_score(conn):
    """t2 is alone in its version, so its own inputs equal the version's: own raw .492727 unshrunk. The
    track's score is .95*.472942 + .05*.492727 = .474031 -> 68.8426. With tenure read in the own score
    instead of plays (T=0), the own raw would be .47 and the track 68.76."""
    # source: scoring-H.md §6 -- the subtier blend; everyone-settings-AE1.md §5.5 -- the same formula for
    # every tier
    library(conn)
    scoring.recompute(conn)

    assert stored(conn, "track", "t2")[0] == pytest.approx(68.8426, abs=1e-3)


def test_generations_in_use_score_as_they_always_did(conn):
    """p1 is generation 1: v1 and v2 have been in a generation (2 of 4 versions, well over 5%), so H's
    formula runs with K_MEM 4, K_TEN 2 and the generation bucket. v1: M=2 -> .35*sat(2,4) = .116667; T=1 ->
    .25*sat(1,2) = .083333; raw .2. v2: R=2 -> .32; M=1 -> .07; T=1 -> .083333; raw .473333. Bucket C
    holds both; its baseline is the raw of medians (R 1, M 1.5, T 1) = .445455. Pull .5 for both:
    v1 .2 + .5*(.445455-.2) = .322727 -> 56.8091; v2 .473333 + .5*(.445455-.473333) = .459394 -> 67.7786."""
    # source: everyone-settings-AE1.md §5.5 -- "today's formula, untouched"; scoring-H.md §4.4, §4.5
    groups = library(conn, generation=True)
    scoring.recompute(conn)

    assert stored(conn, "version", groups["t1"]["version"])[0] == pytest.approx(56.8091, abs=1e-3)
    assert stored(conn, "version", groups["t2"]["version"])[0] == pytest.approx(67.7786, abs=1e-3)


def test_switching_generations_off_and_on_moves_the_account_between_the_two_formulas(conn):
    # source: everyone-settings-AE1.md §5.5 -- "flipping generations off and on moves an account between
    # the two formulas and nothing else"; the numbers are the two tests above's
    groups = library(conn, generation=True)
    v1, v2 = groups["t1"]["version"], groups["t2"]["version"]

    generations.set_settings(conn, on=False)
    conn.commit()
    scoring.recompute(conn)
    assert stored(conn, "version", v1)[0] == pytest.approx(45.8258, abs=1e-3)
    assert stored(conn, "version", v2)[0] == pytest.approx(68.7708, abs=1e-3)

    generations.set_settings(conn, on=True)
    conn.commit()
    scoring.recompute(conn)
    assert stored(conn, "version", v1)[0] == pytest.approx(56.8091, abs=1e-3)
    assert stored(conn, "version", v2)[0] == pytest.approx(67.7786, abs=1e-3)


def test_a_library_held_once_scores_with_memberships_dropped_not_zeroed(conn):
    """Every held version is in one playlist (a Liked-Songs-only account), so M is dropped and the weights
    become .615385 (R) and .384615 (W).
      v1: two full plays and added 30 days ago (R 2, W 2): .615385*.8 + .384615*sat(2,20) = .527273
      v2: one full play and added 60 days ago (R .5, W 1): .615385*.5 + .384615*sat(1,20) = .326007
      v3: added 14 days ago, no plays: 0.
    Bucket B holds all three (one playlist each); its baseline is the raw of the medians (R .5, W 1) =
    .326007. Pull .5 for each: v1 .527273 + .5*(.326007-.527273) = .426640 -> 65.3177;
    v2 .326007 -> 57.0971; v3 .5*.326007 = .163004 -> 40.3737.
    Merely zeroing M (weights .40/0/.25) would give v1 52.6608: every score lower."""
    # source: everyone-settings-AE1.md §5.3 -- "M drops out and the weights rescale exactly as (a) does for
    # T"; §10 -- the test must fail if M is merely zeroed rather than dropped
    builders.make_playlist(conn, "liked")
    groups = {name: builders.make_group(conn, [name]) for name in ("t1", "t2", "t3")}
    builders.make_membership(conn, "liked", "t1", added_at=builders.days_ago(30))
    builders.make_play(conn, track_id="t1", ts=builders.days_ago(30))
    builders.make_play(conn, track_id="t1", ts=builders.days_ago(30))
    builders.make_membership(conn, "liked", "t2", added_at=builders.days_ago(60))
    builders.make_play(conn, track_id="t2", ts=builders.days_ago(60))
    builders.make_membership(conn, "liked", "t3", added_at=builders.days_ago(14))
    scoring.recompute(conn)

    assert stored(conn, "version", groups["t1"]["version"])[0] == pytest.approx(65.3177, abs=1e-3)
    assert stored(conn, "version", groups["t2"]["version"])[0] == pytest.approx(57.0971, abs=1e-3)
    assert stored(conn, "version", groups["t3"]["version"])[0] == pytest.approx(40.3737, abs=1e-3)


def test_the_playlist_bucket_counts_distinct_playlists_ever_removals_included(conn):
    """C = held in two or more distinct playlists ever, B = held at all ever (a removed row counts), A =
    never. t2 sits in one playlist twice (removed, then added again): two rows, one playlist, so B."""
    # source: everyone-settings-AE1.md §5.5 -- "C = held in at least two distinct counted playlists ever,
    # B = held in one, A = never held (removed memberships included ...)"
    from datetime import datetime, timezone

    for name in ("p1", "p2"):
        builders.make_playlist(conn, name)
    for name in ("t1", "t2", "t3", "t4"):
        builders.make_group(conn, [name])
    builders.make_membership(conn, "p1", "t1", added_at=builders.days_ago(50))
    builders.make_membership(conn, "p2", "t1", added_at=builders.days_ago(40), removed_at=builders.days_ago(10))
    builders.make_membership(conn, "p1", "t2", added_at=builders.days_ago(50), removed_at=builders.days_ago(30))
    builders.make_membership(conn, "p1", "t2", position=1, added_at=builders.days_ago(20))
    builders.make_membership(conn, "p2", "t3", added_at=builders.days_ago(50), removed_at=builders.days_ago(10))

    rows = scoring._fetch_version_inputs(conn, False, datetime.now(timezone.utc), [])
    by_track = {
        name: rows[conn.execute("SELECT version_id FROM track_group WHERE track_id = ?", (name,)).fetchone()[0]]
        for name in ("t1", "t2", "t3", "t4")
    }
    assert [by_track[t]["bucket_pl"] for t in ("t1", "t2", "t3", "t4")] == ["C", "B", "B", "A"]
