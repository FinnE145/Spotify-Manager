"""`play_context.py` and everything built on it (docs/specs/play-context-AC.md).

The rules this feature changes from the world before it, named because a
fixture built against the old one would agree with a broken implementation:

- scrobbling-R.md §9 put `context` out of scope and §6 says a superseded
  scrobble is "deleted, not merged" -- now its context survives onto the
  export row that replaces it;
- `play.row_hash` was and stays blind to context, or every pre-AC scrobble
  would re-insert;
- the entity `plays` metric counts plays *of an entity's tracks*; `context_plays`
  counts plays *from* it, and the two must disagree in every fixture here.
"""

import pytest
from flask import render_template_string
from spotipy.exceptions import SpotifyException

import builders
import db
import entities
import fakes
import history_import
import play_context
import scrobble
from api_lib import build
from builders import days_ago, make_album, make_artist, make_play, make_playlist, make_track

PLAYLIST = "spotify:playlist:pl-x"
LIKED = "spotify:user:finn:collection"


def get(client, path, status=200):
    resp = client.get(path)
    assert resp.status_code == status, resp.get_data(as_text=True)
    return resp.get_json()


def ctx_play(conn, track_id, context_uri, ts, source="scrobble", **kw):
    return make_play(conn, track_id, ts=ts, source=source, context_uri=context_uri, **kw)


def seed_context(conn, uri, seen="2026-06-01T00:00:00Z", **cols):
    columns = ["uri", "first_seen_at", *cols]
    conn.execute(
        f"INSERT INTO play_context ({', '.join(columns)}) VALUES ({', '.join('?' * len(columns))})",
        [uri, seen, *cols.values()],
    )
    conn.commit()


def context_of(conn, play_id):
    return conn.execute("SELECT context_uri FROM play WHERE id = ?", (play_id,)).fetchone()[0]


# -- Parsing (§2.2) -----------------------------------------------------------


@pytest.mark.parametrize("raw,expected", [
    ("spotify:playlist:abc123", ("playlist", "abc123")),
    ("spotify:album:abc123", ("album", "abc123")),
    ("spotify:artist:abc123", ("artist", "abc123")),
    (LIKED, ("liked", "__liked__")),
    ("spotify:show:xyz", ("other", None)),
    ("spotify:playlist:", ("other", None)),
    ("garbage", ("other", None)),
    ("", ("other", None)),
    (None, ("other", None)),
])
def test_a_context_uri_parses_to_its_kind_and_id(raw, expected):
    # source: play-context-AC.md §2.2 -- the table, and "anything else is
    # `other`" without raising.
    assert play_context.parse_uri(raw) == expected


# -- Storing (§4.1) -----------------------------------------------------------


def two_tracks(fake):
    newer = fakes.spotify_track("t-new", duration_ms=180_000)
    older = fakes.spotify_track("t-old", duration_ms=180_000)
    return newer, older


def test_a_polled_item_stores_its_context_and_a_null_context_stores_null(fake_spotify, conn):
    # source: play-context-AC.md §4.1 / Tests "Storing". The two rows differ, so
    # an implementation that stored one constant for every play fails.
    newer, older = two_tracks(fake_spotify)
    fake_spotify.add_recently_played(newer, "2026-06-15T10:05:00.000Z", context=PLAYLIST)
    fake_spotify.add_recently_played(older, "2026-06-15T10:03:00.000Z")

    scrobble.poll(conn)

    rows = dict(conn.execute("SELECT spotify_track_uri, context_uri FROM play").fetchall())
    assert rows[newer["uri"]] == PLAYLIST
    assert rows[older["uri"]] is None


def test_one_play_context_row_per_distinct_uri_however_often_it_recurs(fake_spotify, conn):
    # source: play-context-AC.md §4.1 / Tests "Storing" -- "one row per distinct
    # uri however often it recurs in the batch"; a null context adds none.
    a, b, c = (fakes.spotify_track(t, duration_ms=100_000) for t in ("t-a", "t-b", "t-c"))
    fake_spotify.add_recently_played(a, "2026-06-15T10:05:00.000Z", context=PLAYLIST)
    fake_spotify.add_recently_played(b, "2026-06-15T10:03:00.000Z", context=PLAYLIST)
    fake_spotify.add_recently_played(c, "2026-06-15T10:01:00.000Z")

    scrobble.poll(conn)

    assert [r[0] for r in conn.execute("SELECT uri FROM play_context")] == [PLAYLIST]
    assert conn.execute("SELECT first_seen_at FROM play_context").fetchone()[0] == "2026-06-15T12:00:00Z"


def test_the_context_is_not_part_of_the_row_hash(fake_spotify, conn):
    # source: play-context-AC.md §4.1 -- "the context is not part of the hash, so
    # a play already stored before AC is never re-inserted to pick one up".
    # A hash that grew the context would make the second poll insert a second
    # row for the very same play.
    track = fakes.spotify_track("t-a", duration_ms=100_000)
    fake_spotify.add_recently_played(track, "2026-06-15T10:05:00.000Z")
    scrobble.poll(conn)

    fake_spotify.recently_played[0]["context"] = {"type": "playlist", "uri": PLAYLIST}
    scrobble.poll(conn)

    rows = conn.execute("SELECT context_uri FROM play").fetchall()
    assert len(rows) == 1
    assert rows[0][0] is None  # not retro-fitted either


# -- Carrying a context onto the export (§3) -----------------------------------


T = "2026-06-10T10:00:00Z"


def export_row(conn, track_id, ts, **kw):
    return make_play(conn, track_id, ts=ts, source="export", **kw)


def test_the_nearest_export_row_wins_among_two_candidates(conn):
    # source: play-context-AC.md §3 -- "when several qualify, the nearest in
    # time wins". The nearer one is the *later* of the two and the farther one
    # sorts first by id, so "first match" and "any match" both fail.
    far = export_row(conn, "t1", "2026-06-10T09:59:53Z")   # -7s
    near = export_row(conn, "t1", "2026-06-10T10:00:03Z")   # +3s
    uri = conn.execute("SELECT uri FROM track WHERE track_id = 't1'").fetchone()[0]

    result = play_context.carry_over(conn, [(uri, T, PLAYLIST)])

    assert result == (1, 0)
    assert context_of(conn, near) == PLAYLIST
    assert context_of(conn, far) is None


@pytest.mark.parametrize("offset,carried", [
    ("2026-06-10T10:00:10Z", 1), ("2026-06-10T09:59:50Z", 1),
    ("2026-06-10T10:00:11Z", 0), ("2026-06-10T09:59:49Z", 0),
])
def test_the_match_window_is_ten_seconds_each_way_inclusive(conn, offset, carried):
    # source: play-context-AC.md §3 -- "export ts within +-10 seconds". Both
    # edges and one second past each, so a window of 9, 11, or one-sided fails.
    row = export_row(conn, "t1", offset)
    uri = conn.execute("SELECT uri FROM track WHERE track_id = 't1'").fetchone()[0]

    result = play_context.carry_over(conn, [(uri, T, PLAYLIST)])

    assert result == (carried, 1 - carried)
    assert (context_of(conn, row) == PLAYLIST) is bool(carried)


def test_an_export_row_that_already_has_a_context_is_not_overwritten(conn):
    # source: play-context-AC.md §3 -- "the export row's context_uri still NULL".
    row = export_row(conn, "t1", T, context_uri="spotify:album:keep")
    uri = conn.execute("SELECT uri FROM track WHERE track_id = 't1'").fetchone()[0]

    result = play_context.carry_over(conn, [(uri, T, PLAYLIST)])

    assert result == (0, 1)
    assert context_of(conn, row) == "spotify:album:keep"


def test_a_different_track_at_the_same_instant_is_not_a_match(conn):
    # source: play-context-AC.md §3 -- "same spotify_track_uri". Time alone must
    # not match.
    row = export_row(conn, "other", T)
    make_track(conn, "t1")
    uri = conn.execute("SELECT uri FROM track WHERE track_id = 't1'").fetchone()[0]

    assert play_context.carry_over(conn, [(uri, T, PLAYLIST)]) == (0, 1)
    assert context_of(conn, row) is None


def test_one_export_row_never_takes_two_contexts(conn):
    # source: play-context-AC.md §3 -- "each export row receives at most one
    # context". Two scrobbles equidistant from a single export row: the earlier
    # one gets it, the other is counted unmatched rather than overwriting.
    row = export_row(conn, "t1", "2026-06-10T10:00:01Z")
    uri = conn.execute("SELECT uri FROM track WHERE track_id = 't1'").fetchone()[0]

    result = play_context.carry_over(
        conn, [(uri, "2026-06-10T10:00:00Z", "spotify:playlist:first"),
               (uri, "2026-06-10T10:00:02Z", "spotify:playlist:second")],
    )

    assert result == (1, 1)
    assert context_of(conn, row) == "spotify:playlist:first"


def import_covering(conn, range_end, error=None):
    import_id = conn.execute(
        "INSERT INTO play_import (kind, folder) VALUES ('upload', 'x')"
    ).lastrowid
    conn.commit()
    counts = {"files_parsed": 1, "rows_read": 0, "rows_inserted": 0,
              "range_start": None, "range_end": range_end}
    history_import._finish(conn, import_id, counts, error)
    return conn.execute(
        "SELECT contexts_carried, contexts_unmatched FROM play_import WHERE id = ?", (import_id,)
    ).fetchone()


def test_an_import_deletes_the_scrobble_but_its_context_survives_on_the_export_row(conn):
    # source: play-context-AC.md §3 / Tests "Carry-over" -- replaces R §6's
    # "deleted, not merged" *for this one field*. Both halves in one fixture:
    # the scrobble is gone AND the export row now carries what it carried.
    export = export_row(conn, "t1", "2026-06-10T10:00:04Z")
    scrobbled = make_play(conn, "t1", ts=T, source="scrobble", context_uri=PLAYLIST)
    unplaced = make_play(conn, "t2", ts=T, source="scrobble", context_uri="spotify:album:lost")
    conn.commit()

    counts = import_covering(conn, range_end="2026-06-11T00:00:00Z")

    assert conn.execute("SELECT COUNT(*) FROM play WHERE source = 'scrobble'").fetchone()[0] == 0
    assert context_of(conn, export) == PLAYLIST
    assert tuple(counts) == (1, 1)  # the second had no export row to land on
    assert scrobbled and unplaced


def test_the_carry_counts_stay_null_when_nothing_was_superseded(conn):
    # source: play-context-AC.md §3 -- "0 unmatched" must only ever be a real
    # zero. A failed import and one with no range supersede nothing.
    make_play(conn, "t1", ts=T, source="scrobble", context_uri=PLAYLIST)
    conn.commit()

    failed = import_covering(conn, range_end="2026-06-11T00:00:00Z", error="boom")
    no_range = import_covering(conn, range_end=None)

    assert tuple(failed) == (None, None)
    assert tuple(no_range) == (None, None)
    # and a failed import deleted nothing, so the scrobble is still there
    assert conn.execute("SELECT COUNT(*) FROM play WHERE source = 'scrobble'").fetchone()[0] == 1


def test_only_superseded_scrobbles_that_carry_a_context_are_carried_or_counted(conn):
    # source: play-context-AC.md §3 -- "each scrobble row *being deleted* that
    # carries a context_uri". A scrobble after range_end is not superseded: it
    # must neither hand its context to the export row three seconds before it
    # nor count as unmatched. A superseded scrobble with no context has nothing
    # to carry and must not count either.
    export = export_row(conn, "t1", "2026-06-10T10:00:00Z")
    later = make_play(conn, "t1", ts="2026-06-10T10:00:03Z", source="scrobble", context_uri=PLAYLIST)
    make_play(conn, "t2", ts="2026-06-09T00:00:00Z", source="scrobble")  # superseded, no context

    counts = import_covering(conn, range_end="2026-06-10T10:00:00Z")

    assert tuple(counts) == (0, 0)
    assert context_of(conn, export) is None
    assert context_of(conn, later) == PLAYLIST  # untouched, and still there


def test_the_scrobbler_hands_a_context_to_an_export_row_that_already_covers_the_play(
    fake_spotify, conn
):
    # source: play-context-AC.md §3 -- the scrobbler-side path: an item R §6.1's
    # guard skips (at or before the newest export play) still offers its
    # context. Without it a play first seen after an import covers it loses its
    # context outright.
    export = export_row(conn, "t1", "2026-06-15T10:00:05Z")
    track = fakes.spotify_track("t1", duration_ms=100_000)
    fake_spotify.add_recently_played(track, "2026-06-15T10:00:03.000Z", context=PLAYLIST)

    scrobble.poll(conn)

    assert context_of(conn, export) == PLAYLIST
    assert conn.execute("SELECT COUNT(*) FROM play WHERE source = 'scrobble'").fetchone()[0] == 0


# -- Fetching names (§4.2) ------------------------------------------------------


def uris_called(fake):
    return [args[0] for method, args, _ in fake.calls if method in ("playlist", "album", "artist")]


def test_a_context_symr_already_knows_is_never_fetched(fake_spotify, conn):
    # source: play-context-AC.md §4.2 -- "Symr has no row of its own"; a known
    # entity is summarised from Symr's data. One of each kind, plus a merged
    # (alias) artist id, which has a row of its own.
    make_playlist(conn, "pl-k")
    make_album(conn, "al-k")
    make_artist(conn, "ar-k")
    make_artist(conn, "ar-old")
    conn.execute("INSERT INTO artist_alias (artist_id, canonical_artist_id) VALUES ('ar-old', 'ar-k')")
    for uri in ("spotify:playlist:pl-k", "spotify:album:al-k", "spotify:artist:ar-k",
                "spotify:artist:ar-old"):
        seed_context(conn, uri)

    assert play_context.fetch_pending(conn, fake_spotify) is None

    assert fake_spotify.calls == []
    assert conn.execute("SELECT COUNT(*) FROM play_context WHERE fetched_at IS NOT NULL").fetchone()[0] == 0


def test_liked_songs_and_unrecognised_contexts_are_never_fetched(fake_spotify, conn):
    # source: play-context-AC.md §4.2 -- "liked and other are never fetched".
    seed_context(conn, LIKED)
    seed_context(conn, "spotify:show:xyz")

    play_context.fetch_pending(conn, fake_spotify)

    assert fake_spotify.calls == []


def test_at_most_five_are_fetched_per_poll_oldest_first(fake_spotify, conn):
    # source: play-context-AC.md §4.2 -- "at most 5 per poll, oldest first_seen_at
    # first". The ids sort alphabetically *opposite* to their age, so ordering
    # by uri (or by insertion) would fetch the wrong five.
    for index, letter in enumerate("abcdefg"):
        fake_spotify.add_playlist(f"pl-{letter}", name=f"Name {letter}", owner_id="other")
        seed_context(conn, f"spotify:playlist:pl-{letter}", seen=f"2026-06-0{7 - index}T00:00:00Z")

    play_context.fetch_pending(conn, fake_spotify)

    assert uris_called(fake_spotify) == ["pl-g", "pl-f", "pl-e", "pl-d", "pl-c"]
    stamped = {r[0] for r in conn.execute(
        "SELECT uri FROM play_context WHERE fetched_at IS NOT NULL")}
    assert stamped == {f"spotify:playlist:pl-{x}" for x in "gfedc"}


def test_a_fetch_stores_the_name_cover_and_owner(fake_spotify, conn):
    # source: play-context-AC.md §2.3 / §4.2 -- name, image_url, owner_name,
    # fetched_at stamped, fetch_error NULL.
    fake_spotify.add_playlist("pl-x", name="Road Trip", owner_id="other", owner_name="Someone")
    seed_context(conn, PLAYLIST)

    play_context.fetch_pending(conn, fake_spotify)

    row = conn.execute("SELECT * FROM play_context WHERE uri = ?", (PLAYLIST,)).fetchone()
    assert row["name"] == "Road Trip"
    assert row["owner_name"] == "Someone"
    assert row["image_url"] == "https://i.scdn.co/image/pl-x"
    assert row["fetched_at"] == "2026-06-15T12:00:00Z"
    assert row["fetch_error"] is None


def test_an_album_and_an_artist_are_fetched_from_their_own_endpoints(fake_spotify, conn):
    # source: play-context-AC.md §4.2 -- sp.album / sp.artist for those kinds,
    # and owner_name is playlists-only.
    fake_spotify.add_album(fakes.spotify_album("al-u", name="Some Album"))
    fake_spotify.add_artist(fakes.spotify_artist("ar-u", name="Some Artist"))
    seed_context(conn, "spotify:album:al-u")
    seed_context(conn, "spotify:artist:ar-u", seen="2026-06-02T00:00:00Z")

    play_context.fetch_pending(conn, fake_spotify)

    names = dict(conn.execute("SELECT uri, name FROM play_context").fetchall())
    assert names == {"spotify:album:al-u": "Some Album", "spotify:artist:ar-u": "Some Artist"}
    assert conn.execute("SELECT owner_name FROM play_context WHERE name = 'Some Album'").fetchone()[0] is None


def test_a_failed_fetch_is_stamped_and_never_retried(fake_spotify, conn):
    # source: play-context-AC.md §4.2 -- "any failure ... stamps fetched_at too,
    # so an algorithmic playlist costs exactly one request ever".
    seed_context(conn, PLAYLIST)
    fake_spotify.fail("playlist", fakes.not_found("no such playlist"))

    play_context.fetch_pending(conn, fake_spotify)
    play_context.fetch_pending(conn, fake_spotify)

    assert len(uris_called(fake_spotify)) == 1
    row = conn.execute("SELECT * FROM play_context WHERE uri = ?", (PLAYLIST,)).fetchone()
    assert row["fetched_at"] is not None
    assert "no such playlist" in row["fetch_error"]
    assert row["name"] is None


def test_a_failure_that_is_not_a_spotify_error_is_stamped_too(fake_spotify, conn):
    # source: play-context-AC.md §4.2 -- "*any* failure writes fetch_error and
    # stamps fetched_at" -- a network error included, not only a SpotifyException.
    seed_context(conn, PLAYLIST)
    fake_spotify.fail("playlist", ConnectionError("network down"))

    assert play_context.fetch_pending(conn, fake_spotify) is None

    row = conn.execute("SELECT fetched_at, fetch_error FROM play_context").fetchone()
    assert row["fetched_at"] is not None
    assert row["fetch_error"] == "network down"


def test_a_429_stamps_nothing_and_stops_the_remaining_fetches(fake_spotify, conn):
    # source: play-context-AC.md §4.2 -- the one exception to "attempted once":
    # a 429 stamps nothing and stops this poll's fetches.
    for letter in "ab":
        fake_spotify.add_playlist(f"pl-{letter}", owner_id="other")
        seed_context(conn, f"spotify:playlist:pl-{letter}", seen=f"2026-06-0{ord(letter) - 96}T00:00:00Z")
    fake_spotify.fail("playlist", SpotifyException(429, -1, "slow down", headers={"Retry-After": "120"}))

    retry_after = play_context.fetch_pending(conn, fake_spotify)

    assert retry_after == 120
    assert len(uris_called(fake_spotify)) == 1  # the second was never attempted
    assert conn.execute("SELECT COUNT(*) FROM play_context WHERE fetched_at IS NOT NULL").fetchone()[0] == 0


def test_a_poll_fetches_a_new_contexts_name_straight_away(fake_spotify, conn):
    # source: play-context-AC.md §4.2 -- "the dashboard gets names immediately".
    # The whole path: a playlist Symr has never seen arrives in a poll and its
    # name is stored by the end of that same poll.
    fake_spotify.add_playlist("pl-x", name="Brand New", owner_id="other")
    track = fakes.spotify_track("t-a", duration_ms=100_000)
    fake_spotify.add_recently_played(track, "2026-06-15T10:05:00.000Z", context=PLAYLIST)

    scrobble.poll(conn)

    assert conn.execute("SELECT name FROM play_context WHERE uri = ?", (PLAYLIST,)).fetchone()[0] == "Brand New"


def test_a_429_while_fetching_names_backs_the_poller_off_and_keeps_the_play(fake_spotify, conn):
    # source: play-context-AC.md §4.2 -- a 429 "sets scrobble_backoff_until
    # exactly as the poll's own 429 does". The play itself is already committed.
    fake_spotify.add_playlist("pl-x", owner_id="other")
    track = fakes.spotify_track("t-a", duration_ms=100_000)
    fake_spotify.add_recently_played(track, "2026-06-15T10:05:00.000Z", context=PLAYLIST)
    fake_spotify.fail("playlist", SpotifyException(429, -1, "slow down", headers={"Retry-After": "120"}))

    scrobble.poll(conn)

    assert db.get_meta(conn, "scrobble_backoff_until") == "2026-06-15T12:02:00Z"
    assert conn.execute("SELECT COUNT(*) FROM play").fetchone()[0] == 1
    assert conn.execute("SELECT fetched_at FROM play_context").fetchone()[0] is None


# -- Reading (§5) ----------------------------------------------------------------

NOW_MONTH = "2026-05-16T12:00:00Z"
NOW_WEEK = "2026-06-08T12:00:00Z"


def stats(conn, type_, ident):
    return play_context.stats_by_entity(conn, NOW_MONTH, NOW_WEEK).get(
        (type_, ident), play_context.ZERO_STATS)


def test_an_artist_context_under_a_merged_alias_counts_toward_the_canonical_artist(conn):
    # source: play-context-AC.md §5 / Tests "Reading" -- alias-resolved, the
    # artist-identity rule. The plays are split across the two ids so counting
    # only the canonical id (1) or only the alias (2) both fail.
    make_artist(conn, "ar-new")
    make_artist(conn, "ar-old")
    conn.execute("INSERT INTO artist_alias (artist_id, canonical_artist_id) VALUES ('ar-old', 'ar-new')")
    ctx_play(conn, "t1", "spotify:artist:ar-new", days_ago(1))
    ctx_play(conn, "t1", "spotify:artist:ar-old", days_ago(2))
    ctx_play(conn, "t1", "spotify:artist:ar-old", days_ago(3))

    rolled = entities.context_stats(conn, "artist", "ar-new")
    assert rolled["total"] == 3
    # The newest play is on the canonical id; the alias uri sorts later and holds
    # older plays, so "the last uri rolled up" and "the newest play" differ.
    assert rolled["last"] == days_ago(1)
    assert stats(conn, "artist", "ar-old") == play_context.ZERO_STATS  # folded away


def test_a_context_under_an_alias_artist_id_is_described_as_the_canonical_artist(client, conn):
    # source: play-context-AC.md §5 -- alias-resolved; the artist-identity rule
    # says every artist-level surface resolves through artist_alias. The item's
    # `entity` and link must point at the canonical page, not the merged id's.
    make_artist(conn, "ar-new", "Canonical Name")
    make_artist(conn, "ar-old", "Old Spelling")
    conn.execute("INSERT INTO artist_alias (artist_id, canonical_artist_id) VALUES ('ar-old', 'ar-new')")
    uri = "spotify:artist:ar-old"
    ctx_play(conn, "t1", uri, days_ago(1))
    seed_context(conn, uri)

    (item,) = listing(client)["items"]

    assert item["id"] == "ar-old"  # the raw id, as Spotify gave it
    assert item["entity"]["id"] == "ar-new"
    assert item["name"] == "Canonical Name"
    assert item["url"].endswith("/artist/ar-new")


def test_collection_plays_count_toward_liked_songs(conn):
    # source: play-context-AC.md §5 -- "for __liked__, every :collection uri".
    # Two different user-id forms, to pin "ends in :collection" not one literal.
    ctx_play(conn, "t1", LIKED, days_ago(1))
    ctx_play(conn, "t1", "spotify:user:other:collection", days_ago(2))

    assert stats(conn, "playlist", "__liked__")["total"] == 2


def test_last_played_is_the_newest_play_from_the_context(conn):
    # source: play-context-AC.md §5 -- `last_played_at`. Inserted oldest-last so
    # "the last row" and "the newest ts" differ.
    ctx_play(conn, "t1", PLAYLIST, days_ago(1))
    ctx_play(conn, "t1", PLAYLIST, days_ago(9))

    assert stats(conn, "playlist", "pl-x")["last"] == days_ago(1)


def test_a_window_is_none_only_when_the_play_data_ends_before_it_starts(conn):
    # source: play-context-AC.md §5 / Tests "Reading" -- "the windows follow the
    # existing `plays` rule (assert a window that *is* None and one that is a
    # real 0)". Same rule as entities.play_stats.
    ctx_play(conn, "t1", PLAYLIST, days_ago(20))
    make_play(conn, "t2", ts=days_ago(1))  # an unrelated recent play: data is current

    current = entities.context_stats(conn, "playlist", "pl-x")
    assert (current["total"], current["month"], current["week"]) == (1, 1, 0)  # a real zero

    conn.execute("DELETE FROM play WHERE context_uri IS NULL")
    conn.commit()
    stale = entities.context_stats(conn, "playlist", "pl-x")
    assert (stale["month"], stale["week"]) == (1, None)  # data ends 20 days ago
    assert stale["total"] == 1

    conn.execute("UPDATE play SET ts = ?", (days_ago(40),))
    conn.commit()
    staler = entities.context_stats(conn, "playlist", "pl-x")
    assert (staler["month"], staler["week"]) == (None, None)  # data ends 40 days ago


def test_plays_from_an_unrecognised_context_count_toward_no_entity(conn):
    # source: play-context-AC.md §2.2 / §5 -- `other` has no id, so its plays
    # belong to nothing; they must not land under a None key or a guessed one.
    ctx_play(conn, "t1", "spotify:show:xyz", days_ago(1))

    assert play_context.stats_by_entity(conn, NOW_MONTH, NOW_WEEK) == {}


def test_min_played_ms_excludes_short_plays_from_every_context_count(client, conn):
    # source: play-context-AC.md §5.1 -- "the standard window params", of which
    # min_played_ms is "exclude plays shorter than this from everything this
    # response counts". One short and one long play, on /contexts and on a list.
    make_playlist(conn, "pl-x", "X")
    ctx_play(conn, "t1", PLAYLIST, days_ago(1), ms_played=5_000)
    ctx_play(conn, "t1", PLAYLIST, days_ago(2), ms_played=200_000)
    seed_context(conn, PLAYLIST)

    # home-new-look-F.md §8: from 30,000 ms unless the request says otherwise.
    assert listing(client)["items"][0]["plays"]["total"] == 1
    assert listing(client, "?min_played_ms=0")["items"][0]["plays"]["total"] == 2
    assert listing(client, "?min_played_ms=30000")["items"][0]["plays"]["total"] == 1
    lists = get(client, "/api/v1/playlists?min_played_ms=30000")["items"]
    assert lists[0]["metrics"]["context_plays"]["total"] == 1


# -- GET /api/v1/contexts (§5.1) --------------------------------------------------


def listing(client, query=""):
    return get(client, "/api/v1/contexts" + query)


def test_contexts_default_to_newest_last_played_and_each_sort_orders_differently(client, conn):
    # source: play-context-AC.md §5.1 -- default `-last_played`; `plays` sorts by
    # the total. The context played most is the one played longest ago, so
    # last_played and plays disagree in both directions.
    ctx_play(conn, "t1", "spotify:playlist:newest", days_ago(1))
    for d in (5, 6, 7):
        ctx_play(conn, "t1", "spotify:playlist:busiest", days_ago(d))
    ctx_play(conn, "t1", "spotify:playlist:oldest", days_ago(30))
    for uri in ("newest", "busiest", "oldest"):
        seed_context(conn, f"spotify:playlist:{uri}")

    def order(query):
        return [i["id"] for i in listing(client, query)["items"]]

    assert order("") == ["newest", "busiest", "oldest"]
    assert order("?sort=last_played") == ["oldest", "busiest", "newest"]
    assert order("?sort=-plays") == ["busiest", "newest", "oldest"]
    assert order("?sort=plays") == ["newest", "oldest", "busiest"]  # tie: uri ascending


def test_plays_sort_uses_the_window_count_when_from_and_to_are_given(client, conn):
    # source: play-context-AC.md §5.1 -- "`plays` sorts by the window count when
    # from/to are given, else the total, exactly as the entity lists do".
    for d in (40, 41, 42):
        ctx_play(conn, "t1", "spotify:playlist:old-favourite", days_ago(d))
    ctx_play(conn, "t1", "spotify:playlist:lately", "2026-06-10T10:00:00Z")
    seed_context(conn, "spotify:playlist:old-favourite")
    seed_context(conn, "spotify:playlist:lately")

    by_total = [i["id"] for i in listing(client, "?sort=-plays")["items"]]
    in_window = [i["id"] for i in listing(client, "?sort=-plays&from=2026-06-09&to=2026-06-12&tz=UTC")["items"]]

    assert by_total == ["old-favourite", "lately"]
    assert in_window == ["lately", "old-favourite"]


def test_kind_filters_the_contexts(client, conn):
    # source: play-context-AC.md §5.1 -- `kind` filter.
    for uri in ("spotify:playlist:p", "spotify:album:a", LIKED):
        ctx_play(conn, "t1", uri, days_ago(1))
        seed_context(conn, uri)

    assert [i["kind"] for i in listing(client, "?kind=album")["items"]] == ["album"]
    assert {i["kind"] for i in listing(client)["items"]} == {"playlist", "album", "liked"}
    assert listing(client, "?kind=album")["total"] == 1
    get(client, "/api/v1/contexts?kind=bogus", status=400)


def test_a_known_entity_is_named_from_symr_not_from_the_stored_fetch(client, conn):
    # source: play-context-AC.md §5.1 -- name/image/owner "come from the entity
    # summary when there is one". The stored fetch deliberately disagrees, so an
    # implementation reading play_context first would return the stale name.
    make_playlist(conn, "pl-k", "Current Name", image_url="https://img/current", owner="Finn")
    uri = "spotify:playlist:pl-k"
    ctx_play(conn, "t1", uri, days_ago(1))
    seed_context(conn, uri, name="Stale Name", image_url="https://img/stale", owner_name="Old Owner")

    (item,) = listing(client)["items"]

    assert item["name"] == "Current Name"
    assert item["image_url"] == "https://img/current"
    assert item["owner_name"] == "Finn"
    assert item["entity"]["id"] == "pl-k"
    assert item["url"].endswith("/playlist/pl-k")
    assert item["spotify_url"] == "https://open.spotify.com/playlist/pl-k"


def test_an_unknown_context_has_no_entity_and_an_unfetched_one_has_no_name(client, conn):
    # source: play-context-AC.md §5.1 / Tests "Reading" -- "an unknown, unfetched
    # context has name null, url null and a spotify_url"; a fetched one is named
    # from play_context.
    ctx_play(conn, "t1", "spotify:playlist:raw", days_ago(1))
    ctx_play(conn, "t1", "spotify:playlist:fetched", days_ago(2))
    seed_context(conn, "spotify:playlist:raw")
    seed_context(conn, "spotify:playlist:fetched", name="From Spotify", owner_name="Them")

    by_id = {i["id"]: i for i in listing(client)["items"]}

    raw = by_id["raw"]
    assert (raw["name"], raw["url"], raw["entity"]) == (None, None, None)
    assert raw["spotify_url"] == "https://open.spotify.com/playlist/raw"
    assert by_id["fetched"]["name"] == "From Spotify"
    assert by_id["fetched"]["owner_name"] == "Them"
    assert by_id["fetched"]["url"] is None


def test_liked_songs_is_named_and_has_no_spotify_link(client, conn):
    # source: play-context-AC.md §5.1 -- "Liked Songs is named `Liked Songs`";
    # spotify_url is null for liked. No snapshot row exists here, so the name
    # cannot come from an entity.
    ctx_play(conn, "t1", LIKED, days_ago(1))
    seed_context(conn, LIKED)

    (item,) = listing(client)["items"]

    assert (item["kind"], item["id"], item["name"]) == ("liked", "__liked__", "Liked Songs")
    assert item["spotify_url"] is None
    assert item["entity"] is None


def test_an_item_carries_its_plays_shape_and_the_newest_track_played_from_it(client, conn):
    # source: play-context-AC.md §5.1 -- `plays` (the plays shape) and
    # `last_track` (the track summary of the newest play). The newest play is
    # inserted first so "last row" and "newest ts" differ.
    uri = "spotify:playlist:p"
    ctx_play(conn, "t-new", uri, days_ago(1))
    ctx_play(conn, "t-old", uri, days_ago(8))
    # Under thirty seconds (F §8): neither the last played nor the last track.
    ctx_play(conn, "t-short", uri, days_ago(0), ms_played=29_999)
    seed_context(conn, uri)

    (item,) = listing(client)["items"]
    (every,) = listing(client, "?min_played_ms=0")["items"]

    assert every["last_track"]["id"] == "t-short"
    assert item["last_track"]["id"] == "t-new"
    assert item["last_played_at"] == days_ago(1)
    assert item["plays"]["total"] == 2
    assert (item["plays"]["past_7d"], item["plays"]["past_30d"]) == (1, 2)


# -- Entity lists, details and /plays (§5.1) --------------------------------------


def test_context_plays_sorts_and_metrics_on_the_three_context_types(client, conn):
    # source: play-context-AC.md §5.1 -- `metrics.context_plays` and the sort keys
    # `context_plays` / `last_played`. The playlist with context plays has the
    # *later* id and no score, so the default order (ties by id) puts it last and
    # only a real context sort puts it first; a never-played one sorts lowest.
    make_playlist(conn, "pl-a", "A")
    make_playlist(conn, "pl-b", "B")
    make_playlist(conn, "pl-c", "C")
    ctx_play(conn, "t1", "spotify:playlist:pl-b", days_ago(3))
    ctx_play(conn, "t1", "spotify:playlist:pl-b", days_ago(2))
    ctx_play(conn, "t1", "spotify:playlist:pl-c", days_ago(1))

    def order(query):
        return [i["id"] for i in get(client, "/api/v1/playlists" + query)["items"]]

    assert order("") == ["pl-a", "pl-b", "pl-c"]
    assert order("?sort=-context_plays") == ["pl-b", "pl-c", "pl-a"]
    assert order("?sort=-last_played") == ["pl-c", "pl-b", "pl-a"]
    assert order("?sort=last_played")[0] == "pl-a"  # never played from sorts lowest

    by_id = {i["id"]: i["metrics"] for i in get(client, "/api/v1/playlists")["items"]}
    assert by_id["pl-b"]["context_plays"]["total"] == 2
    assert by_id["pl-b"]["context_plays"]["last_played_at"] == days_ago(2)
    assert by_id["pl-a"]["context_plays"]["total"] == 0
    assert by_id["pl-a"]["context_plays"]["last_played_at"] is None
    # `plays` is the other measure and must not have been disturbed: nothing is
    # a member of these playlists, so their tracks' play count is not the same.
    assert by_id["pl-b"]["plays"]["total"] == 0

    make_album(conn, "al-1")
    make_artist(conn, "ar-1")
    ctx_play(conn, "t1", "spotify:album:al-1", days_ago(1))
    ctx_play(conn, "t1", "spotify:artist:ar-1", days_ago(1))
    albums = get(client, "/api/v1/albums?sort=-context_plays")["items"]
    artists = get(client, "/api/v1/artists?sort=-context_plays")["items"]
    assert albums[0]["id"] == "al-1" and albums[0]["metrics"]["context_plays"]["total"] == 1
    assert artists[0]["id"] == "ar-1" and artists[0]["metrics"]["context_plays"]["total"] == 1


def test_the_context_plays_sort_uses_the_window_count_when_from_and_to_are_given(client, conn):
    # source: play-context-AC.md §5.1 -- "`context_plays` ... sorts by the window
    # count when from/to are given, else the total, exactly as the entity lists
    # do". The playlist with the most plays overall has none inside the window.
    make_playlist(conn, "pl-old", "Old")
    make_playlist(conn, "pl-new", "New")
    for d in (40, 41, 42):
        ctx_play(conn, "t1", "spotify:playlist:pl-old", days_ago(d))
    ctx_play(conn, "t1", "spotify:playlist:pl-new", "2026-06-10T10:00:00Z")

    def order(query):
        return [i["id"] for i in get(client, "/api/v1/playlists" + query)["items"]]

    assert order("?sort=-context_plays") == ["pl-old", "pl-new"]
    assert order("?sort=-context_plays&from=2026-06-09&to=2026-06-12&tz=UTC") == ["pl-new", "pl-old"]


def test_a_type_a_play_cannot_be_played_from_rejects_the_context_sorts(client, conn):
    # source: play-context-AC.md §5.1 -- only playlist/album/artist have them;
    # api-Z1.md §7.4's rule that a real key on the wrong type is unsupported_sort.
    build(conn)
    for plural in ("songs", "versions", "tracks"):
        for key in ("context_plays", "last_played"):
            body = get(client, f"/api/v1/{plural}?sort=-{key}", status=400)
            assert body["error"] == "unsupported_sort"
    song = get(client, "/api/v1/songs")["items"][0]["metrics"]
    assert "context_plays" not in song


def test_details_carry_context_plays_and_the_track_detail_carries_its_contexts(client, conn):
    # source: play-context-AC.md §5.1 -- details gain `context_plays`; track
    # detail gains `contexts`, each {context, plays, last_played_at}, newest first.
    build(conn)
    make_playlist(conn, "pl-k", "Known")
    ctx_play(conn, "t-aard", "spotify:playlist:pl-k", days_ago(2))
    ctx_play(conn, "t-aard", "spotify:playlist:pl-k", days_ago(5))
    ctx_play(conn, "t-aard", "spotify:album:al-a", days_ago(1))

    pl = get(client, "/api/v1/playlists/pl-k")["context_plays"]
    al = get(client, "/api/v1/albums/al-a")["context_plays"]
    ar = get(client, "/api/v1/artists/ar-beta")["context_plays"]
    contexts = get(client, "/api/v1/tracks/t-aard")["contexts"]

    assert (pl["total"], pl["last_played_at"]) == (2, days_ago(2))
    assert al["total"] == 1
    assert ar["total"] == 0
    assert [(c["context"]["uri"], c["plays"], c["last_played_at"]) for c in contexts] == [
        ("spotify:album:al-a", 1, days_ago(1)),
        ("spotify:playlist:pl-k", 2, days_ago(2)),
    ]
    assert contexts[1]["context"]["entity"]["id"] == "pl-k"


def test_plays_carry_their_context_and_filter_by_it_alongside_an_entity_filter(client, conn):
    # source: play-context-AC.md §5.1 -- `context=<uri>` "combines with the
    # existing entity filter rather than counting as one" (which a second entity
    # filter would 400 on).
    build(conn)
    ctx_play(conn, "t-aard", PLAYLIST, days_ago(1))
    ctx_play(conn, "t-aard", "spotify:album:al-a", days_ago(2))
    ctx_play(conn, "t-zeb", PLAYLIST, days_ago(3))

    from_ctx = get(client, "/api/v1/plays?context=" + PLAYLIST)
    both = get(client, "/api/v1/plays?context=" + PLAYLIST + "&track=t-aard")

    assert from_ctx["total"] == 2
    assert [p["track"]["id"] for p in both["items"]] == ["t-aard"]
    assert both["items"][0]["context"]["uri"] == PLAYLIST
    assert get(client, "/api/v1/plays?track=t-aard&sort=ts")["items"][0]["context"]["kind"] == "album"
    make_play(conn, "t-half", ts=days_ago(4))
    assert get(client, "/api/v1/plays?track=t-half")["items"][0]["context"] is None


def test_the_play_timeline_takes_the_context_filter_too(client, conn):
    # source: api-Z1.md §9.2 ("Same filters as /plays") with play-context-AC.md
    # §5.1's `context=` -- an accepted param that silently did nothing would
    # break Z1's "never silently ignored" rule.
    build(conn)
    ctx_play(conn, "t-aard", PLAYLIST, "2026-06-10T10:00:00Z")
    ctx_play(conn, "t-aard", "spotify:album:al-a", "2026-06-11T10:00:00Z")

    body = get(client, "/api/v1/plays/timeline?bucket=day&tz=UTC&from=2026-06-10&to=2026-06-11"
               "&context=" + PLAYLIST)

    assert [b["plays"] for b in body["buckets"]] == [1, 0]


# -- Pages (§5.2) ------------------------------------------------------------------


def test_the_track_page_draws_a_known_and_an_unknown_context_differently(client, conn):
    # source: play-context-AC.md §5.2 / Tests "Pages" -- "linked in Symr vs. to
    # Spotify". The two rows must differ in where they point.
    make_playlist(conn, "pl-k", "Known List")
    make_track(conn, "t1", "Song")
    ctx_play(conn, "t1", "spotify:playlist:pl-k", days_ago(1))
    ctx_play(conn, "t1", "spotify:playlist:pl-u", days_ago(2))
    seed_context(conn, "spotify:playlist:pl-u", name="Foreign List")

    body = client.get("/track/t1").get_data(as_text=True)

    assert "Played from (2)" in body
    # Neither has a cover, so each draws its kind's glyph: a playlist's here.
    assert body.count("bi-music-note-beamed") >= 2
    assert 'href="/playlist/pl-k"' in body and "Known List" in body
    assert 'href="https://open.spotify.com/playlist/pl-u"' in body and "Foreign List" in body
    assert 'href="/playlist/pl-u"' not in body  # an unknown one must not link into Symr


def test_the_track_page_has_no_played_from_section_without_contexts(client, conn):
    # source: play-context-AC.md §5.2 -- "Absent when the track has no
    # context-bearing plays".
    make_track(conn, "t1", "Song")
    make_play(conn, "t1", ts=days_ago(1))

    assert "Played from" not in client.get("/track/t1").get_data(as_text=True)


def test_playlist_album_and_artist_pages_show_played_from_here(client, conn):
    # source: play-context-AC.md §5.2 -- the line under `Plays`, and "Never
    # played from here" at zero. The count (2) differs from the plays-of-its-
    # tracks line so the two cannot be confused.
    make_playlist(conn, "pl-k", "K")
    make_playlist(conn, "pl-z", "Z")
    make_album(conn, "al-k", "AK")
    make_artist(conn, "ar-k", "ARK")
    for uri in ("spotify:playlist:pl-k", "spotify:album:al-k", "spotify:artist:ar-k"):
        ctx_play(conn, "t1", uri, days_ago(1))
        ctx_play(conn, "t1", uri, days_ago(2))

    for path in ("/playlist/pl-k", "/album/al-k", "/artist/ar-k"):
        body = client.get(path).get_data(as_text=True)
        assert "Played from here: 2 plays" in body, path
        assert "in 30d" in body
    assert "Never played from here" in client.get("/playlist/pl-z").get_data(as_text=True)


def test_dev_scrobble_has_a_context_column_that_links_or_dashes(client, conn, advanced_on):
    # source: play-context-AC.md §5.2 -- the Context column, `—` when none.
    make_playlist(conn, "pl-k", "Known List")
    make_track(conn, "t1", "Song One")
    make_track(conn, "t2", "Song Two")
    ctx_play(conn, "t1", "spotify:playlist:pl-k", days_ago(1))
    make_play(conn, "t2", ts=days_ago(2), source="scrobble")

    body = client.get("/advanced/import").get_data(as_text=True)

    assert "<th>Context</th>" in body
    assert 'href="/playlist/pl-k"' in body
    assert '<span class="muted">—</span>' in body


def test_the_import_history_shows_how_many_contexts_were_carried(client, conn, advanced_on):
    # source: play-context-AC.md §3 / §5.2 -- `/dev/import`'s run history.
    conn.execute(
        "INSERT INTO play_import (kind, folder, files_parsed, rows_read, rows_inserted, "
        "contexts_carried, contexts_unmatched) VALUES ('upload', 'x', 1, 5, 5, 7, 3)"
    )
    conn.commit()

    body = client.get("/advanced/import").get_data(as_text=True)

    assert "Contexts carried" in body and "Contexts unmatched" in body
    assert "<td>7</td>" in body and "<td>3</td>" in body


# -- The generation-confirm buttons (§7) --------------------------------------------


def test_the_generation_confirm_buttons_are_bootstrap_buttons(app):
    # source: play-context-AC.md §7 -- Yes `btn btn-primary btn-sm`, No `btn
    # btn-outline-secondary btn-sm`; the form id and the decision values are
    # what generation_confirm.js binds to and must not move.
    class Pending:
        name, ordinal, playlist_id = "v9.0.0", 9, "pl-9"

    with app.test_request_context():
        out = render_template_string(
            '{% from "_macros.html" import generation_confirm_banner %}'
            "{{ generation_confirm_banner(pending, '/dev/snapshot') }}",
            pending=Pending(),
        )

    assert 'id="generation-confirm-form"' in out
    assert 'name="decision" value="yes" class="btn btn-primary btn-sm"' in out
    assert 'name="decision" value="no" class="btn btn-outline-secondary btn-sm"' in out
