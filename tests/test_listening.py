"""listening.py: plays loaded for home, splitting, time zones, coverage and backfill
(docs/specs/home-new-look-F.md §7, §9, §15)."""

from datetime import date

import pytest

import db
import listening
from home_fixtures import NOW, at, cover, library, play, track

DAY = listening.DAY


def test_a_play_across_midnight_and_an_hour_puts_minutes_on_both_sides(conn):
    # source: home-new-look-F.md §15 -- "A play across midnight and one across an hour puts its
    # minutes on both sides ... a fixture using ts as the start must fail"
    track(conn, "a")
    play(conn, "a", at(6, 2, 0, 4), minutes=10)    # 23:54 to 00:04
    play(conn, "a", at(6, 3, 10, 1), minutes=3)    # 09:58 to 10:01
    hourly = library(conn).hourly()
    assert dict(hourly) == {
        (date(2026, 6, 1), 23): 6 * 60000, (date(2026, 6, 2), 0): 4 * 60000,
        (date(2026, 6, 3), 9): 2 * 60000, (date(2026, 6, 3), 10): 1 * 60000,
    }


def test_a_play_counts_on_the_day_it_started(conn):
    # source: home-new-look-F.md §9.2 -- "counts, sessions and windows use the start"
    track(conn, "a")
    play(conn, "a", at(6, 2, 0, 4), minutes=10)
    lib = library(conn)
    midnight = lib.clock.midnight(date(2026, 6, 2))
    assert lib.starting(midnight, midnight + DAY) == []
    assert len(lib.starting(midnight - DAY, midnight)) == 1
    assert lib.ms_between(midnight, midnight + DAY) == 4 * 60000


@pytest.mark.parametrize("day, hours", [(date(2026, 3, 8), 23), (date(2026, 11, 1), 25)])
def test_the_daylight_saving_days_are_23_and_25_hours(conn, day, hours):
    # source: home-new-look-F.md §15 -- "Both daylight-saving days"
    clock = listening.Clock("America/Toronto")
    assert clock.midnight(date.fromordinal(day.toordinal() + 1)) - clock.midnight(day) == hours * 3600


def test_a_play_across_the_spring_forward_hour_skips_the_hour_that_does_not_exist(conn):
    # source: home-new-look-F.md §15 -- "Both daylight-saving days"
    track(conn, "a")
    play(conn, "a", at(3, 8, 7, 10), minutes=20)   # 01:50 EST to 03:10 EDT
    assert dict(library(conn, "America/Toronto").hourly()) == {
        (date(2026, 3, 8), 1): 10 * 60000, (date(2026, 3, 8), 3): 10 * 60000}


def test_the_same_plays_land_on_different_days_in_different_zones(conn):
    # source: home-new-look-F.md §15 -- "The same plays land on different days for two accounts
    # in different zones"
    track(conn, "a")
    play(conn, "a", at(6, 2, 2, 0), minutes=3)
    assert list(library(conn, "UTC").daily()) == [date(2026, 6, 2)]
    assert list(library(conn, "America/Toronto").daily()) == [date(2026, 6, 1)]


@pytest.mark.parametrize("stored", [None, "Mars/Olympus"])
def test_an_absent_or_unknown_stored_zone_is_the_default(conn, stored):
    # source: home-new-look-F.md §7 -- "Absent or unknown is America/Toronto"
    if stored:
        db.set_meta(conn, "time_zone", stored)
    assert db.time_zone(conn) == "America/Toronto"


def test_the_zone_is_written_only_when_known(conn):
    # source: home-new-look-F.md §7 -- "An unknown zone is refused"
    db.set_time_zone(conn, "Europe/Paris")
    with pytest.raises(ValueError):
        db.set_time_zone(conn, "Europe/Nowhere")
    assert db.time_zone(conn) == "Europe/Paris"


def test_songs_group_and_unresolved_plays_keep_their_minutes(conn):
    # source: home-new-look-F.md §9.2 -- "A song is the song group, else the track"
    from builders import make_group, make_play
    track(conn, "a")
    track(conn, "b")
    track(conn, "c")
    make_group(conn, ["a", "b"])
    play(conn, "a", at(6, 1, 1))
    play(conn, "b", at(6, 1, 2))
    play(conn, "c", at(6, 1, 3))
    make_play(conn, uri="spotify:track:unknown", ts=at(6, 1, 4), ms_played=60000)
    lib = library(conn)
    a, b, c, unknown = lib.plays
    assert a.song == b.song and a.song[0] == "g"
    assert c.song == ("t", "c")
    assert (unknown.song, unknown.artists, lib.ms_between(0, NOW)) == (None, (), 3 * 180000 + 60000)


def test_coverage_is_imports_and_the_scrobbled_stretch_less_each_flagged_gap(conn):
    # source: home-new-look-F.md §9.4 -- "Covered time is the union of successful imports' ranges
    # and the stretch the scrobbler read, less each gap_warning"
    cover(conn, at(5, 1), at(5, 10))
    conn.execute("INSERT INTO play_import (kind, folder, range_start, range_end, error) "
                 "VALUES ('upload', 'f', ?, ?, 'bad')", (at(4, 1), at(4, 9)))
    for started, oldest, newest, gap in ((at(5, 20), at(5, 19), at(5, 20), 0),
                                         (at(5, 25), at(5, 23), at(5, 25), 1),
                                         (at(5, 26), at(5, 25), at(5, 26), 0)):
        conn.execute("INSERT INTO scrobble_poll (started_at, oldest_played, newest_played, gap_warning) "
                     "VALUES (?, ?, ?, ?)", (started, oldest, newest, gap))
    p = listening.parse
    assert listening.coverage(conn) == [(p(at(5, 1)), p(at(5, 10))), (p(at(5, 19)), p(at(5, 20))),
                                        (p(at(5, 23)), p(at(5, 26)))]


def test_a_hole_under_a_day_is_not_a_gap(conn):
    # source: home-new-look-F.md §9.4 -- "A gap is 24 hours or more"
    cover(conn, at(6, 1), at(6, 3))
    cover(conn, at(6, 3, 23), at(6, 5))
    cover(conn, at(6, 6), at(6, 7))
    lib = library(conn)
    p = listening.parse
    assert lib.gaps(p(at(6, 1)), p(at(6, 7))) == [(p(at(6, 5)), p(at(6, 6)))]


def test_a_recent_window_is_read_as_it_is(conn):
    # source: home-new-look-F.md §9.4 -- "reaching back past a gap when it has under 4 current days"
    cover(conn, at(6, 1), at(6, 8))
    cover(conn, at(6, 9), at(6, 15, 12))   # 6.5 current days
    intervals, back = library(conn).backfilled(NOW, 30, 4)
    assert (back, intervals) == (False, [(listening.parse(at(6, 9)), NOW)])


def test_under_four_current_days_reaches_back_past_the_gap(conn):
    # source: home-new-look-F.md §9.4 -- "The hero always shows, reaching back past a gap"
    cover(conn, at(5, 1), at(6, 1))
    cover(conn, at(6, 13), at(6, 15, 12))  # 2.5 days
    intervals, back = library(conn).backfilled(NOW, 7, 4)
    p = listening.parse
    assert back is True
    assert intervals == [(p(at(5, 27, 12)), p(at(6, 1))), (p(at(6, 13)), NOW)]
    assert sum(b - a for a, b in intervals) == 7 * DAY


def test_no_coverage_at_all_leaves_the_window_as_it_is(conn):
    # source: characterization
    assert library(conn).backfilled(NOW, 7, 4) == ([(NOW - 7 * DAY, NOW)], False)


def test_the_poller_is_stopped_when_paused_or_three_polls_failed(conn):
    # source: home-new-look-F.md §5.3 -- "while the poller is paused or its last three polls failed,
    # with the last good poll"
    def poll(started, error=None):
        conn.execute("INSERT INTO scrobble_poll (started_at, error) VALUES (?, ?)", (started, error))
    poll(at(5, 1), "x")
    poll(at(5, 2), "x")
    assert listening.poller_stop(conn) == ([], None)     # two failures are not three
    poll(at(6, 1))
    poll(at(6, 2), "x")
    poll(at(6, 3), "x")
    assert listening.poller_stop(conn) == ([], None)
    poll(at(6, 4), "x")
    states, good = listening.poller_stop(conn)
    assert (states, good["started_at"]) == (["failing"], at(6, 1))
    db.set_meta(conn, "scrobble_enabled", "0")
    assert listening.poller_stop(conn)[0] == ["paused", "failing"]


def test_a_song_is_named_by_its_most_played_track_counting_thirty_second_plays(conn):
    # source: home-new-look-F.md §8 -- "A play counts from 30 seconds"
    from builders import make_group
    track(conn, "a")
    track(conn, "b")
    make_group(conn, ["a", "b"])
    for hour in (1, 2, 3):
        play(conn, "a", at(6, 1, hour), minutes=0.25)
    play(conn, "b", at(6, 1, 4))
    lib = library(conn)
    assert lib.song_track(lib.plays[0].song) == "b"


def test_an_artist_credited_under_two_ids_is_credited_once(conn):
    # source: home-new-look-F.md §9.2 -- "Every credited artist gets a play's full minutes", once
    track(conn, "a", ["x", "x2"])
    conn.execute("INSERT INTO artist_alias (artist_id, canonical_artist_id) VALUES ('x2', 'x')")
    play(conn, "a", at(6, 1))
    assert library(conn).plays[0].artists == ("x",)


def test_a_rate_limited_poll_covers_nothing(conn):
    # source: home-new-look-F.md §9.4 -- covered time is what "the scrobbler read"
    conn.execute("INSERT INTO scrobble_poll (started_at, oldest_played) VALUES (?, ?)", (at(6, 2), at(6, 1)))
    conn.execute("INSERT INTO scrobble_poll (started_at, retry_after) VALUES (?, 60)", (at(6, 9),))
    p = listening.parse
    assert listening.coverage(conn) == [(p(at(6, 1)), p(at(6, 2)))]
