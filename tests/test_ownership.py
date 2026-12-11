"""Whose playlists count (docs/specs/everyone-settings-AE1.md §4).

With the switch off, a playlist the account neither made nor collaborates on stops
saying anything about a track *because it holds it* -- and keeps every other role:
its own page, search, visibility, generations. The fixture holds a track that ONLY
someone else's playlist has (`t-theirs`); without it every assertion below passes
with the filter deleted."""

import conftest
import pytest

import builders
import canonical
import db
import entities
import generations
import history_import
import roundtrip
import scoring
from api_lib import build


def library(conn):
    """One account ('me') and a playlist of each kind. Returns the tracks."""
    conn.execute("INSERT OR REPLACE INTO spotify_app (id, client_id, spotify_user_id) VALUES (1, 'c', 'me')")
    builders.make_playlist(conn, "mine", name="Mine", owner_id="me", collaborative=0)
    builders.make_playlist(conn, "theirs", name="Theirs", owner_id="someone", collaborative=0)
    builders.make_playlist(conn, "shared", name="Shared", owner_id="someone", collaborative=1)
    builders.make_playlist(conn, "unknown", name="Unknown owner")  # owner_id NULL: not pulled since AE1
    builders.make_playlist(conn, "__liked__", name="Liked Songs", owner_id="someone-else-entirely")
    for playlist, track in (
        ("mine", "t-mine"), ("theirs", "t-theirs"), ("shared", "t-shared"),
        ("unknown", "t-unknown"), ("__liked__", "t-liked"),
    ):
        builders.make_membership(conn, playlist, track)
    conn.commit()


# -- the view ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "playlist, counts_when_off",
    [("mine", True), ("shared", True), ("unknown", True), ("__liked__", True), ("theirs", False)],
)
def test_counted_membership_keeps_what_the_account_owns(conn, playlist, counts_when_off):
    # source: everyone-settings-AE1.md §4.1 -- own = the owner is the account's
    # Spotify user, or collaborative, or Liked Songs, or unknown; someone else's
    # is none of those. (Liked is given another owner id, so it passes on its id.)
    library(conn)

    rows = conn.execute("SELECT COUNT(*) FROM counted_membership WHERE playlist_id = ?", (playlist,)).fetchone()[0]

    assert (rows == 1) is counts_when_off


def test_the_switch_on_counts_every_playlist_and_takes_effect_on_the_same_connection(conn):
    # source: everyone-settings-AE1.md §4.1 -- the setting is read in the query, so
    # flipping it needs no new connection.
    library(conn)
    assert conn.execute("SELECT COUNT(*) FROM counted_membership").fetchone()[0] == 4

    db.set_count_others(conn, True)
    conn.commit()
    assert conn.execute("SELECT COUNT(*) FROM counted_membership").fetchone()[0] == 5

    db.set_count_others(conn, False)
    conn.commit()
    assert conn.execute("SELECT COUNT(*) FROM counted_membership").fetchone()[0] == 4


def test_with_no_known_user_id_nothing_is_hidden(conn):
    # source: everyone-settings-AE1.md §4.1 -- "the switch can't hide a playlist it
    # can't place": an account whose own Spotify id is not known yet.
    library(conn)
    conn.execute("UPDATE spotify_app SET spotify_user_id = NULL")
    conn.commit()

    assert conn.execute("SELECT COUNT(*) FROM counted_membership").fetchone()[0] == 5


def test_set_count_others_reports_whether_it_changed(conn):
    # source: everyone-settings-AE1.md §4.1 -- off by default (D13); the writer
    # says when a scoring input moved, so the caller recomputes.
    assert db.count_others(conn) is False
    assert db.set_count_others(conn, False) is False
    assert db.set_count_others(conn, True) is True
    assert db.set_count_others(conn, True) is False


# -- the readers that switch ------------------------------------------------------------


def versions_with_m(conn):
    now = scoring.datetime.now(scoring.timezone.utc)
    rows = scoring._fetch_version_inputs(conn, False, now, [])
    return {vid: r["M"] for vid, r in rows.items()}


def test_scoring_m_leaves_out_someone_elses_playlist_with_the_switch_off(conn):
    # source: everyone-settings-AE1.md §4.2 -- scoring's memberships input, all-time
    # and recent, drops it. t-theirs is in no other playlist.
    library(conn)
    groups = {t: builders.make_group(conn, [t])["version"] for t in ("t-mine", "t-theirs")}

    off = versions_with_m(conn)
    assert (off[groups["t-mine"]], off[groups["t-theirs"]]) == (1, 0)
    now = scoring.datetime.now(scoring.timezone.utc)
    recent_off = scoring._fetch_version_inputs(conn, True, now, [])
    assert recent_off[groups["t-theirs"]]["M"] == 0

    db.set_count_others(conn, True)
    conn.commit()
    assert versions_with_m(conn)[groups["t-theirs"]] == 1


def test_entity_pages_list_only_counted_playlists_for_a_track(conn):
    # source: everyone-settings-AE1.md §4.2 -- the playlist lists on track, group,
    # album and artist pages (entities.playlists_for_tracks, track_detail's
    # memberships) drop it.
    library(conn)
    builders.make_membership(conn, "mine", "t-theirs")  # held by both kinds

    off = entities.playlists_for_tracks(conn, ["t-theirs", "t-mine"])
    assert {p["playlist_id"] for p in off} == {"mine"}
    assert entities.track_detail(conn, "t-theirs")["memberships"][0]["playlist_id"] == "mine"
    only_theirs = entities.track_detail(conn, "t-shared")
    assert [m["playlist_id"] for m in only_theirs["memberships"]] == ["shared"]

    db.set_count_others(conn, True)
    conn.commit()
    on = entities.playlists_for_tracks(conn, ["t-theirs"])
    assert {p["playlist_id"] for p in on} == {"mine", "theirs"}


def test_a_track_held_only_by_someone_elses_playlist_has_no_playlists_on_its_page(conn):
    # source: everyone-settings-AE1.md §4.2 / Tests -- "a track held only by
    # someone else's playlist": the case a deleted filter would still pass.
    library(conn)

    assert entities.track_detail(conn, "t-theirs")["memberships"] == []
    assert entities.playlists_for_tracks(conn, ["t-theirs"]) == []


def test_the_playlist_itself_keeps_its_tracks_search_and_visibility(conn, client, enforcing):
    # source: everyone-settings-AE1.md §4.2 -- NOT affected: the playlist's own
    # page and tracklist, search, visibility ("hiding a playlist's tracks from the
    # account would empty that playlist's own page").
    library(conn)

    page = entities.playlist_detail(conn, "theirs")
    assert [r["track_id"] for r in page["rows"]] == ["t-theirs"]
    assert conn.execute("SELECT COUNT(*) FROM track WHERE track_id = 't-theirs'").fetchone()[0] == 1
    found = client.get("/api/search?q=Theirs").get_json()
    assert "Theirs" in str(found)


def test_generations_count_a_playlist_whoever_made_it(conn):
    # source: everyone-settings-AE1.md §4.2 -- "a generation picked by hand counts
    # whoever made it, since picking it is the account's own statement".
    library(conn)
    builders.make_group(conn, ["t-theirs"])
    generations.add_generation(conn, "theirs")
    conn.commit()
    canonical.ensure_track_groups(conn)
    conn.commit()

    assert [g["group_count"] for g in generations.generations(conn)] == [1]


def test_history_import_coverage_counts_in_your_library_through_the_switch(conn):
    # source: everyone-settings-AE1.md §4.2 -- history import's "in your library"
    # counts. Two plays, one of a track only someone else's playlist holds.
    library(conn)
    for t in ("t-mine", "t-theirs"):
        builders.make_play(conn, t)
    conn.commit()

    off = history_import.coverage_counts(conn)
    assert (off["in_library_uris"], off["in_library_plays"], off["library_tracks_total"]) == (1, 1, 4)

    db.set_count_others(conn, True)
    conn.commit()
    on = history_import.coverage_counts(conn)
    assert (on["in_library_uris"], on["in_library_plays"], on["library_tracks_total"]) == (2, 2, 5)


def test_history_import_never_played_counts_only_counted_library_tracks(conn):
    # source: everyone-settings-AE1.md §4.2 -- "in your library" counts. Only
    # t-mine is played, so t-theirs is an unplayed track that is not yours with
    # the switch off: 3 unplayed (shared, unknown, liked), and 4 with it on.
    library(conn)
    builders.make_play(conn, "t-mine")
    conn.commit()

    assert history_import.coverage_counts(conn)["tracks_never_played"] == 3
    db.set_count_others(conn, True)
    conn.commit()
    assert history_import.coverage_counts(conn)["tracks_never_played"] == 4


def test_the_round_trips_resolved_count_treats_someone_elses_playlist_as_not_yours(conn):
    # source: everyone-settings-AE1.md §4.2 -- the round-trip's "in your library"
    # counts: a track only someone else's playlist holds is one the round-trip
    # brought in, not one of yours.
    library(conn)

    assert roundtrip.counts(conn)["resolved_tracks"] == 1  # t-theirs
    db.set_count_others(conn, True)
    conn.commit()
    assert roundtrip.counts(conn)["resolved_tracks"] == 0


def test_the_v1_playlists_section_and_memberships_metric_follow_the_switch(client, conn):
    # source: everyone-settings-AE1.md §4.2 -- v1's `playlists` sections and
    # `memberships` metric and sort; but the `playlist` filter (that playlist's
    # own tracklist) is untouched.
    build(conn)
    builders.make_playlist(conn, "theirs", name="Theirs", owner_id="someone", collaborative=0)
    builders.make_playlist(conn, "mine", name="Mine", owner_id="me", collaborative=0)
    conn.execute("INSERT OR REPLACE INTO spotify_app (id, client_id, spotify_user_id) VALUES (1, 'c', 'me')")
    builders.make_membership(conn, "theirs", "t-half")
    builders.make_membership(conn, "mine", "t-aard")
    conn.commit()

    half = client.get("/api/v1/tracks/t-half").get_json()
    assert half["playlists"] == []
    assert half["memberships"] == []
    listing = client.get("/api/v1/tracks?sort=-memberships&per_page=4").get_json()
    # half•alive is held only by someone else's playlist: 0 with the switch off.
    assert {i["name"]: i["metrics"]["memberships"] for i in listing["items"]}["Aardvark"] == 1
    assert {i["name"]: i["metrics"]["memberships"] for i in listing["items"]}["half•alive"] == 0
    tracklist = client.get("/api/v1/tracks?playlist=theirs").get_json()
    assert [i["name"] for i in tracklist["items"]] == ["half•alive"]

    db.set_count_others(conn, True)
    conn.commit()
    half_on = client.get("/api/v1/tracks/t-half").get_json()
    assert [p["id"] for p in half_on["playlists"]] == ["theirs"]
    assert [m["playlist"]["id"] for m in half_on["memberships"]] == ["theirs"]
    on = client.get("/api/v1/tracks?sort=-memberships&per_page=4").get_json()
    assert {i["name"]: i["metrics"]["memberships"] for i in on["items"]}["half•alive"] == 1


def test_candidate_detection_reads_live_counts_through_the_switch(conn):
    # source: everyone-settings-AE1.md §4.2 -- candidate detection and the canonical
    # pages, wherever they read membership to mean "in the library".
    library(conn)

    assert canonical.track_display(conn, "t-theirs")["live_count"] == 0
    assert canonical.track_display(conn, "t-mine")["live_count"] == 1
    db.set_count_others(conn, True)
    conn.commit()
    assert canonical.track_display(conn, "t-theirs")["live_count"] == 1


def test_the_setting_is_per_account(app, client, conn):
    # source: everyone-settings-AE1.md §11 -- "one account's settings reaching
    # another's": the switch lives in the account's own file.
    other = db.connect(conftest.TEST_ACCOUNT_ID + 1)
    try:
        db.set_count_others(conn, True)
        conn.commit()
        assert db.count_others(other) is False
    finally:
        other.close()


def test_scoring_bucket_and_exposure_ignore_a_playlist_that_does_not_count(conn):
    # source: everyone-settings-AE1.md §4.2 -- scoring's memberships input is not
    # only M: the bucket (any live membership) and the first-opportunity date that
    # sets exposure read it too. t-theirs is held ONLY by someone else's playlist,
    # added 200 days ago and played yesterday: with the switch off it has no
    # membership at all (bucket A, exposure from its first play), on it is bucket B
    # with 200 days of exposure.
    library(conn)
    builders.make_group(conn, ["t-theirs"])
    conn.execute("UPDATE membership SET added_at = ? WHERE playlist_id = 'theirs'", (builders.days_ago(200),))
    builders.make_play(conn, "t-theirs", ts=builders.days_ago(1))
    conn.commit()
    version = conn.execute("SELECT version_id FROM track_group WHERE track_id = 't-theirs'").fetchone()[0]
    now = scoring.datetime.now(scoring.timezone.utc)

    off = scoring._fetch_version_inputs(conn, False, now, [])[version]
    db.set_count_others(conn, True)
    conn.commit()
    on = scoring._fetch_version_inputs(conn, False, now, [])[version]

    assert off["bucket"] == "A" and on["bucket"] == "B"
    assert on["R"] < off["R"]  # longer exposure, the same one play


def test_detection_live_counts_follow_the_switch(conn):
    # source: everyone-settings-AE1.md §4.2 -- candidate detection reads
    # membership to mean "in the library" (canonical_detect._fetch_tracks).
    import canonical_detect

    library(conn)

    off = canonical_detect._fetch_tracks(conn)
    assert (off["t-theirs"]["live_count"], off["t-mine"]["live_count"]) == (0, 1)
    db.set_count_others(conn, True)
    conn.commit()
    assert canonical_detect._fetch_tracks(conn)["t-theirs"]["live_count"] == 1


def test_the_finer_tiers_own_inputs_ignore_a_playlist_that_does_not_count(conn):
    # source: everyone-settings-AE1.md §4.2 -- scoring's memberships input, which
    # the recording/release/track own score reads separately from the version's
    # (scoring-H.md §6). The same t-theirs as above: off, no membership and
    # exposure from its play; on, one membership and 200 days of exposure.
    library(conn)
    builders.make_group(conn, ["t-theirs"])
    conn.execute("UPDATE membership SET added_at = ? WHERE playlist_id = 'theirs'", (builders.days_ago(200),))
    builders.make_play(conn, "t-theirs", ts=builders.days_ago(1))
    conn.commit()
    now = scoring.datetime.now(scoring.timezone.utc)

    off = scoring._fetch_own_inputs(conn, "track", False, now, [])["t-theirs"]
    db.set_count_others(conn, True)
    conn.commit()
    on = scoring._fetch_own_inputs(conn, "track", False, now, [])["t-theirs"]

    assert (off["M"], on["M"]) == (0, 1)
    assert on["R"] < off["R"]


def test_an_account_file_from_before_ae1_gains_the_ownership_columns_and_keeps_its_rows():
    # source: everyone-settings-AE1.md §10 -- additive schema only: an existing
    # account file (schema version 2, no owner_id/collaborative) gains both
    # columns on its next connection, its playlists kept with the owner unknown,
    # which counts as the account's own (§4.1).
    import sqlite3
    from contextlib import closing

    account = conftest.TEST_ACCOUNT_ID + 6
    db.connect(account).close()
    with closing(sqlite3.connect(db.account_path(account))) as raw:
        # The version-2 shape: snapshot as it was, without the two columns.
        # (DROP COLUMN refuses this table: it trips on the comment after the last column.)
        kept = [r[1] for r in raw.execute("PRAGMA table_info(snapshot)") if r[1] not in ("owner_id", "collaborative")]
        raw.execute(f"CREATE TABLE snapshot_v2 AS SELECT {', '.join(kept)} FROM snapshot")
        raw.execute("DROP TABLE snapshot")
        raw.execute("ALTER TABLE snapshot_v2 RENAME TO snapshot")
        raw.execute("INSERT INTO snapshot (playlist_id, name) VALUES ('old', 'Old')")
        raw.execute("PRAGMA user_version = 2")
        raw.commit()

    with closing(db.connect(account)) as migrated:
        columns = {r[1] for r in migrated.execute("PRAGMA table_info(snapshot)")}
        assert {"owner_id", "collaborative"} <= columns
        row = migrated.execute("SELECT owner_id, collaborative FROM snapshot WHERE playlist_id = 'old'").fetchone()
        assert (row["owner_id"], row["collaborative"]) == (None, None)
        assert migrated.execute("PRAGMA user_version").fetchone()[0] == db.ACCOUNT_SCHEMA_VERSION


def test_the_representative_tie_break_reads_counted_added_dates(conn):
    # source: everyone-settings-AE1.md §4.2 -- the representative election's
    # oldest-added tie-break says "in the library since". Two unscored tracks in
    # one song: t-old has been in my playlist 30 days, t-new 20 days but someone
    # else's playlist for 300. Off, t-old is the oldest counted; on, t-new. The
    # ids sort t-new first, so the last tie-break alone would also say t-new.
    conn.execute("INSERT OR REPLACE INTO spotify_app (id, client_id, spotify_user_id) VALUES (1, 'c', 'me')")
    builders.make_playlist(conn, "mine", owner_id="me", collaborative=0)
    builders.make_playlist(conn, "theirs", owner_id="someone", collaborative=0)
    song = builders.make_group(conn, ["t-old", "t-new"])["song"]
    builders.make_membership(conn, "mine", "t-old", added_at=builders.days_ago(30))
    builders.make_membership(conn, "mine", "t-new", position=1, added_at=builders.days_ago(20))
    builders.make_membership(conn, "theirs", "t-new", added_at=builders.days_ago(300))
    conn.commit()
    import resources

    assert canonical.representative(conn, song) == "t-old"
    assert resources.group_representatives(conn, "song", [song]) == {song: "t-old"}
    db.set_count_others(conn, True)
    conn.commit()
    assert canonical.representative(conn, song) == "t-new"
    assert resources.group_representatives(conn, "song", [song]) == {song: "t-new"}
