"""The guessed auto-group and the certain rule's two changes
(docs/specs/everyone-settings-AE2.md §5)."""

import pytest

import artists
import builders
import canonical_autogroup as autogroup
import canonical_detect as detect
import db
from test_canonical_detect_rules import make, prefill, shares


@pytest.fixture
def cat():
    connection = db.connect_catalog()
    yield connection
    connection.close()


def partitions(labels, tier):
    """{frozenset of tracks sharing a label} at one tier: the relation, not the label text."""
    held = {}
    for tid, tiers in labels.items():
        held.setdefault(tiers[tier], set()).add(tid)
    return {frozenset(members) for members in held.values()}


def guesses(cat):
    return {members for certain, members in autogroup.compute(cat) if not certain}


def certain(cat):
    return {members for certain, members in autogroup.compute(cat) if certain}


def ids_of(members):
    return {m[0] for m in members}


# -- The certain rule (§5.1) ---------------------------------------------------------


def test_isrcs_that_differ_only_in_case_are_the_same_isrc(conn, cat):
    # source: everyone-settings-AE2.md Tests -- "a pair whose ISRCs differ only in case closes"
    make(conn, "ta", "Willow", isrc="USABC2600001", duration_ms=200_000)
    make(conn, "tb", "Willow", isrc="usabc2600001", duration_ms=200_000, album="Album Two")

    assert [g["track_ids"] for g in detect.auto_group_closable(detect._fetch_tracks(conn))] == [["ta", "tb"]]
    assert [ids_of(m) for m in certain(cat)] == [{"ta", "tb"}]


def test_a_pair_just_inside_five_seconds_closes_in_a_run_and_just_outside_does_not(conn, cat):
    # source: everyone-settings-AE2.md Tests -- "4.9s apart closes, 5.1s does not", through the
    # run's own track reader as well as detection's
    make(conn, "ta", "Willow", isrc="ISRC-1", duration_ms=200_000)
    make(conn, "tb", "Willow", isrc="ISRC-1", duration_ms=204_900, album="Album Two")
    make(conn, "tc", "Cardigan", isrc="ISRC-2", duration_ms=200_000)
    make(conn, "td", "Cardigan", isrc="ISRC-2", duration_ms=205_100, album="Album Two")

    assert [ids_of(m) for m in certain(cat)] == [{"ta", "tb"}]


# -- The guess's three fixes (§5.2) --------------------------------------------------


def credit_swapped(conn):
    """One recording credited to X alone on one release and to Y (with X featured) on
    another: same-artist candidates (X overlaps), different primary artists."""
    builders.make_album(conn, album_id="al-x", name="Album X", artists=["ar-x"])
    builders.make_album(conn, album_id="al-y", name="Album Y", artists=["ar-y"])
    builders.make_track(conn, "ta", name="Theme", album_id="al-x", artists=["ar-x"], isrc="ISRC-T", duration_ms=100_000)
    builders.make_track(conn, "tb", name="Theme (Film Version)", album_id="al-y", artists=["ar-x", "ar-y"],
                        isrc="ISRC-T", duration_ms=190_000)


def test_the_same_isrc_is_one_song_even_with_no_shared_primary_artist(conn):
    # source: everyone-settings-AE2.md §5.2 fix 1 / Tests -- "credits swapped with one ISRC"
    credit_swapped(conn)
    tracks = detect._fetch_tracks(conn)
    assert not (tracks["ta"]["primary_ids"] & tracks["tb"]["primary_ids"])

    assert shares(prefill(conn, "ta", "tb"), "ta", "tb", "song")


def test_the_same_isrc_does_not_join_songs_in_a_cross_artist_bucket(conn):
    # source: everyone-settings-AE2.md D15 -- cross-artist candidates stay manual
    credit_swapped(conn)
    tracks = detect._fetch_tracks(conn)

    labels = detect._prefill_labels(["ta", "tb"], tracks, same_artist=False)

    assert not shares(labels, "ta", "tb", "song")


def test_a_cross_artist_candidate_is_not_pre_filled_by_isrc_across_its_artists(conn):
    # source: everyone-settings-AE2.md D15 -- cross-artist candidates stay manual: the real
    # bucket path passes same_artist=False, so one recording under two unrelated artists is
    # not pre-filled as one song
    make(conn, "ta", "Anthem", artists=("ar-x",), isrc="ISRC-1", duration_ms=200_000)
    make(conn, "tb", "Anthem", artists=("ar-z",), isrc="ISRC-1", duration_ms=200_000, album="Album Two")

    main, cross = detect._build_all_groups(conn)

    assert main == [] and len(cross) == 1
    assert not shares(cross[0]["labels"], "ta", "tb", "song")


def test_the_identical_suffix_within_ten_seconds_is_one_version(conn):
    # source: everyone-settings-AE2.md §5.2 fix 2 / Tests -- "- 1947 Version" twice
    make(conn, "ta", "Anthem - 1947 Version", isrc="ISRC-A", duration_ms=200_000)
    make(conn, "tb", "Anthem - 1947 Version", isrc="ISRC-B", duration_ms=209_900, album="Album Two")
    make(conn, "tc", "Anthem - 1947 Version", isrc="ISRC-C", duration_ms=220_100, album="Album Three")

    labels = prefill(conn, "ta", "tb", "tc")

    # 9.9s apart joins; the third is over 10s from both, so it stands alone.
    assert shares(labels, "ta", "tb", "version")
    assert not shares(labels, "tb", "tc", "version")
    assert not shares(labels, "ta", "tc", "version")
    assert not shares(labels, "ta", "tb", "recording")


def test_a_different_suffix_of_the_same_length_is_not_one_version(conn):
    # source: everyone-settings-AE2.md §5.2 fix 2 -- only the *same* non-empty suffix
    make(conn, "ta", "Anthem (Live)", isrc="ISRC-A", duration_ms=200_000)
    make(conn, "tb", "Anthem (Acoustic)", isrc="ISRC-B", duration_ms=200_000, album="Album Two")

    assert not shares(prefill(conn, "ta", "tb"), "ta", "tb", "version")


def test_generic_titles_group_only_by_recording_identity(conn):
    # source: everyone-settings-AE2.md §5.2 fix 3 / Tests -- "three different 'Intro's by one
    # artist, plus two of one recording which must still group"
    make(conn, "ta", "Intro", isrc="ISRC-1", duration_ms=40_000)
    make(conn, "tb", "Intro", isrc="ISRC-2", duration_ms=55_000, album="Album Two")
    make(conn, "tc", "Intro", isrc="ISRC-3", duration_ms=70_000, album="Album Three")
    make(conn, "td", "Intro", isrc="ISRC-4", duration_ms=90_000, album="Album Four")
    make(conn, "te", "Intro", isrc="ISRC-4", duration_ms=90_500, album="Album Five")

    labels = prefill(conn, "ta", "tb", "tc", "td", "te")

    assert partitions(labels, "song") == {
        frozenset({"ta"}), frozenset({"tb"}), frozenset({"tc"}), frozenset({"td", "te"}),
    }


@pytest.mark.parametrize("title", ["Intro", "Outro", "Interlude", "Skit", "Prelude", "Untitled"])
def test_every_generic_title_needs_recording_identity_to_be_one_song(conn, title):
    # source: everyone-settings-AE2.md §5.2 fix 3 -- "intro, outro, interlude, skit, prelude, untitled"
    make(conn, "ta", title, isrc="ISRC-1", duration_ms=40_000)
    make(conn, "tb", title, isrc="ISRC-2", duration_ms=95_000, album="Album Two")

    assert not shares(prefill(conn, "ta", "tb"), "ta", "tb", "song")


def test_a_title_that_only_contains_a_generic_word_is_not_generic(conn):
    # source: everyone-settings-AE2.md §5.2 fix 3 -- the base title is the list's, whole
    make(conn, "ta", "Intro to Everything", isrc="ISRC-1", duration_ms=40_000)
    make(conn, "tb", "Intro to Everything", isrc="ISRC-2", duration_ms=95_000, album="Album Two")

    assert shares(prefill(conn, "ta", "tb"), "ta", "tb", "song")


def test_the_guess_is_the_queues_pre_fill_with_no_saved_state(conn, cat):
    # source: everyone-settings-AE2.md Tests -- "with no saved state the guess equals the
    # queue's pre-fill on the same tracks"
    make(conn, "ta", "Anthem - 1947 Version", isrc="ISRC-A", duration_ms=200_000)
    make(conn, "tb", "Anthem - 1947 Version", isrc="ISRC-B", duration_ms=205_000, album="Album Two")
    make(conn, "tc", "Anthem", isrc="ISRC-C", duration_ms=150_000, album="Album Three")
    make(conn, "td", "Song", artists=("ar-q",), isrc="ISRC-1", duration_ms=40_000)
    make(conn, "te", "Song", artists=("ar-q",), isrc="ISRC-2", duration_ms=55_000, album="Album Two")
    queue = detect._fetch_tracks(conn)
    for rec in queue.values():
        rec["real_groups"] = None

    stored = guesses(cat)

    expected_groups = {frozenset({"ta", "tb", "tc"}), frozenset({"td", "te"})}
    assert {frozenset(ids_of(m)) for m in stored} == expected_groups
    for members in stored:
        got = {m[0]: dict(zip(("song", "version", "recording", "release"), m[1:])) for m in members}
        want = detect._prefill_labels(sorted(got), queue)
        for tier in ("song", "version", "recording", "release"):
            assert partitions(got, tier) == partitions(want, tier), tier


# -- What a run stores (§5.2) --------------------------------------------------------


def test_a_run_stores_a_guess_as_not_certain_and_a_closed_group_only_as_certain(conn, cat):
    # source: everyone-settings-AE2.md §5.2 -- "the certain groups, then the guess over every
    # remaining same-artist candidate group"; both written with source = 'auto' and `certain`
    make(conn, "ta", "Willow", isrc="ISRC-W", duration_ms=200_000)
    make(conn, "tb", "Willow", isrc="ISRC-W", duration_ms=200_000, album="Album Two")
    make(conn, "tc", "Cardigan", isrc="ISRC-C", duration_ms=200_000)
    make(conn, "td", "Cardigan", isrc="ISRC-C", duration_ms=260_000, album="Album Two")

    run = autogroup.run(cat)

    rows = cat.execute(
        "SELECT d.certain, GROUP_CONCAT(t.track_id) AS tracks FROM shared_group_decision d "
        "JOIN shared_group_decision_track t ON t.decision_id = d.id WHERE d.source = 'auto' "
        "GROUP BY d.id ORDER BY d.certain DESC"
    ).fetchall()
    assert [(r["certain"], set(r["tracks"].split(","))) for r in rows] == [
        (1, {"ta", "tb"}), (0, {"tc", "td"}),
    ]
    assert (run["groups"], run["tracks"]) == (1, 2)


def test_a_rerun_with_nothing_changed_changes_nothing(conn, cat):
    # source: everyone-settings-AE2.md §5.2 -- "bumps shared_version if either changed"
    make(conn, "tc", "Cardigan", isrc="ISRC-C", duration_ms=200_000)
    make(conn, "td", "Cardigan", isrc="ISRC-C", duration_ms=260_000, album="Album Two")
    autogroup.run(cat)
    version = db.shared_version(cat)

    second = autogroup.run(cat)

    assert second["changed"] == 0 and db.shared_version(cat) == version


def test_a_changed_guess_alone_bumps_the_shared_version(conn, cat):
    # source: everyone-settings-AE2.md §5.2 -- a run replaces both wholesale and bumps if either changed
    make(conn, "tc", "Cardigan", isrc="ISRC-C", duration_ms=200_000)
    make(conn, "td", "Cardigan", isrc="ISRC-D", duration_ms=260_000, album="Album Two")
    autogroup.run(cat)
    version = db.shared_version(cat)
    conn.execute("UPDATE track SET name = 'Cardigan (Live)' WHERE track_id = 'td'")
    conn.commit()

    autogroup.run(cat)

    assert db.shared_version(cat) == version + 1


def test_a_guess_that_relates_no_tracks_is_not_stored(conn, cat):
    # source: everyone-settings-AE2.md §5.2 -- a decision that groups nothing decides nothing
    make(conn, "ta", "Intro", isrc="ISRC-1", duration_ms=40_000)
    make(conn, "tb", "Intro", isrc="ISRC-2", duration_ms=80_000, album="Album Two")
    # Different primary artists sharing only a featured credit never reach the guess either.
    autogroup.run(cat)

    assert guesses(cat) == set()
    assert cat.execute("SELECT COUNT(*) FROM shared_group_decision").fetchone()[0] == 0


def test_cross_artist_candidates_are_never_guessed(conn, cat):
    # source: everyone-settings-AE2.md D15 -- cross-artist candidates stay manual
    make(conn, "ta", "Song", artists=("ar-a",), isrc="ISRC-1")
    make(conn, "tb", "Song", artists=("ar-b",), isrc="ISRC-1", album="Album Two")

    assert guesses(cat) == set() and certain(cat) == set()


def test_the_catalog_reader_assigns_credits_the_way_the_role_view_does(conn, cat):
    # source: everyone-settings-AE2.md §5.2 -- the guess is "the same function as the pre-fill",
    # so its inputs must equal the account's: primary/featured as `track_artist_role` says
    builders.make_album(conn, album_id="al-1", name="One", artists=["ar-x"])
    builders.make_album(conn, album_id="al-2", name="Various", artists=["ar-v"])
    builders.make_track(conn, "t1", name="A", album_id="al-1", artists=["ar-x", "ar-f"])
    builders.make_track(conn, "t2", name="B", album_id="al-2", artists=["ar-x", "ar-f"])
    builders.make_track(conn, "t3", name="C", album_id="al-1", artists=["ar-x"])

    mine = artists.artist_sets(conn)
    catalog = autogroup._catalog_tracks(cat, artists.shared_alias_state(cat))

    for tid in ("t1", "t2", "t3"):
        for key in ("artist_ids", "primary_ids", "featured_ids"):
            assert catalog[tid][key] == mine[tid][key], (tid, key)
    assert catalog["t1"]["featured_ids"] == {"ar-f"} and catalog["t2"]["primary_ids"] == {"ar-x", "ar-f"}
