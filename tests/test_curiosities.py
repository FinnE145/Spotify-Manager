"""Home's curiosities (docs/specs/home-rest-G1.md §10, §17): each generator with a fixture over
its bar and one just under, which gives nothing, and the slots. The clock is Monday 2026-06-15
12:00 UTC."""

import json
import random
from datetime import date, datetime, timedelta, timezone

import pytest

import curiosities as c
import db
import listening
from builders import make_generation, make_group, make_membership, make_play, make_playlist, make_score, make_track
from home_fixtures import NOW, cover_all, library, track

WHEN = "2026-06-10T12:00"
OLD = "2024-03-01T12:00"


def play(conn, ident, n=1, when=WHEN, every=4, minutes=3, **more):
    """`n` plays of a track, `every` minutes apart, the first stopping at `when`."""
    start = datetime.fromisoformat(when).replace(tzinfo=timezone.utc)
    for i in range(n):
        stop = (start + timedelta(minutes=every * i)).strftime("%Y-%m-%dT%H:%M:%SZ")
        make_play(conn, ident, ts=stop, ms_played=int(minutes * 60000), **more)


def songs(conn, count, prefix="s", **more):
    return [track(conn, f"{prefix}{n:03d}", **more) for n in range(count)]


def facts(conn, generator):
    cover_all(conn)
    return generator(c.Facts(conn, library(conn), NOW))


def lines(found):
    return [(f.top, f.big, f.unit, f.below) for f in found]


def check(conn, generator, expected):
    assert lines(facts(conn, generator)) == expected


def duration(conn, ident, ms):
    conn.execute("UPDATE track SET duration_ms = ? WHERE track_id = ?", (ms, ident))
    conn.commit()


# -- songs ------------------------------------------------------------------------------------


@pytest.mark.parametrize("count, shown", [(10, True), (9, False)])
def test_once_counts_the_songs_played_exactly_once(conn, count, shown):
    # source: home-rest-G1.md §10.3 -- once: 10 songs
    for s in songs(conn, count):
        play(conn, s)
    check(conn, c.once, [("You've played", "10", "songs", "exactly once")] if shown else [])


@pytest.mark.parametrize("count, shown", [(10, True), (9, False)])
def test_once_counts_the_songs_played_25_times(conn, count, shown):
    # source: home-rest-G1.md §10.3 -- once: cutoffs 25+, 50+, 100+
    for s in songs(conn, count):
        play(conn, s, 25)
    check(conn, c.once, [("You've played", "10", "songs", "25 times or more")] if shown else [])


@pytest.mark.parametrize("first, second, shown", [(25, 22, True), (25, 23, False), (24, 1, False)])
def test_the_top_song_needs_25_plays_and_three_over_the_next(conn, first, second, shown):
    # source: home-rest-G1.md §10.3 -- top song: 25 plays, 3 ahead of #2
    track(conn, "a")
    track(conn, "b")
    play(conn, "a", first)
    play(conn, "b", second)
    check(conn, c.top_song, [("A has", "25", "plays", "making it your #1 song")] if shown else [])


@pytest.mark.parametrize("first, second, shown", [(20, 19, True), (19, 1, False), (20, 20, False)])
def test_the_top_song_of_a_year_needs_20_plays_and_no_tie(conn, first, second, shown):
    # source: home-rest-G1.md §10.3, §10.1 -- 20 plays that year; "Most" needs a clear winner
    track(conn, "a")
    track(conn, "b")
    play(conn, "a", first)
    play(conn, "b", second)
    check(conn, c.top_song_year,
          [("You played A", "20", "times", "in 2026, more than any other song")] if shown else [])


@pytest.mark.parametrize("count, shown", [(10, True), (9, False)])
def test_the_shortest_and_longest_songs_played_through(conn, count, shown):
    # source: home-rest-G1.md §10.3 -- length: played through once
    for n, s in enumerate(songs(conn, count)):
        ms = {0: 45000, 1: 600000}.get(n, 200000)
        duration(conn, s, ms)
        play(conn, s, minutes=ms / 60000)
    check(conn, c.length, [
        ("The shortest song you've played is S000", "45", "seconds", "by Artist ar-s000"),
        ("The longest song you've played is S001", "10", "minutes", "by Artist ar-s001")] if shown else [])


@pytest.mark.parametrize("times, skipped, shown", [(5, 0, True), (4, 0, False), (5, 1, False)])
def test_the_longest_song_you_always_finish(conn, times, skipped, shown):
    # source: home-rest-G1.md §10.3 -- finishing: 5+ plays, every one finished
    track(conn, "a")
    duration(conn, "a", 200000)
    play(conn, "a", times - skipped, minutes=200000 / 60000)
    play(conn, "a", skipped, "2026-06-11T12:00", minutes=200000 / 60000, skipped=1)
    check(conn, c.finishing, [
        ("The longest song you always finish is", "3", "minutes", "A by Artist ar-a")] if shown else [])


@pytest.mark.parametrize("times, shown", [(10, True), (9, False)])
def test_a_song_played_many_times_in_one_day(conn, times, shown):
    # source: home-rest-G1.md §10.3 -- one day: 10 in a day, once per song
    track(conn, "a")
    play(conn, "a", times)
    check(conn, c.song_day,
          [("You played A", "10", "times", "on Jun 10, 2026, your most in one day")] if shown else [])


@pytest.mark.parametrize("run, shown", [(8, True), (7, False)])
def test_the_longest_back_to_back_run(conn, run, shown):
    # source: home-rest-G1.md §10.3 -- in a row: 8
    track(conn, "a")
    track(conn, "b")
    play(conn, "a", run)
    play(conn, "b", 1, "2026-06-10T18:00")
    play(conn, "a", 1, "2026-06-10T19:00")
    check(conn, c.in_a_row, [("Your longest back-to-back run is", "8", "plays", "of A")] if shown else [])


def test_the_first_song_ever_and_of_each_later_year(conn):
    # source: home-rest-G1.md §10.3 -- firsts: 1 + 1 a year
    track(conn, "a")
    track(conn, "b")
    play(conn, "a", when="2024-02-11T12:00")
    play(conn, "b", when="2025-01-02T12:00")
    check(conn, c.firsts, [
        ("The first song Symr has for you is", "2024", "", "A by Artist ar-a, on Feb 11, 2024"),
        ("Your first song of 2025 was", "Jan 2", "", "B by Artist ar-b")])


@pytest.mark.parametrize("times, when, shown", [(50, OLD, True), (49, OLD, False),
                                                (50, "2025-07-01T12:00", False)])
def test_a_song_gone_quiet(conn, times, when, shown):
    # source: home-rest-G1.md §10.3 -- gone quiet: 50+ plays, none in a year
    track(conn, "a")
    play(conn, "a", times, when)
    check(conn, c.gone_quiet,
          [("You once played A", "50", "times", "and haven't played it in 2 years")] if shown else [])


@pytest.mark.parametrize("before, after, back, shown", [
    (7, 3, "2025-03-01T12:00", True), (7, 3, "2025-02-27T12:00", False),
    (6, 3, "2025-03-01T12:00", False), (8, 2, "2025-03-01T12:00", False)])
def test_a_song_come_back_to_after_a_year(conn, before, after, back, shown):
    # source: home-rest-G1.md §10.3 -- came back: a year away, 10+ plays, 3+ since
    track(conn, "a")
    play(conn, "a", before, OLD)
    play(conn, "a", after, back)
    check(conn, c.came_back, [("Your longest wait before going back to a song is", "365", "days", "for A")]
          if shown else [])


@pytest.mark.parametrize("lately, first, shown", [(3, "2024-05-01T12:00", True), (2, "2024-05-01T12:00", False),
                                                  (3, "2024-07-01T12:00", False)])
def test_the_oldest_song_still_in_rotation(conn, lately, first, shown):
    # source: home-rest-G1.md §10.3 -- staying power: 3+ plays in 90 days, first 2+ years ago
    track(conn, "a")
    play(conn, "a", when=first)
    play(conn, "a", lately)
    check(conn, c.staying_power, [("The oldest song still in your rotation is A", "2024", "",
                                   "first played, 3 times in the past 90 days")] if shown else [])


@pytest.mark.parametrize("apart, shown", [(60, True), (8 * 60, False)])
def test_a_song_that_reached_25_plays_within_a_week(conn, apart, shown):
    # source: home-rest-G1.md §10.3 -- speed: within 7 days
    track(conn, "a")
    play(conn, "a", 25, "2026-06-01T12:00", every=apart)
    check(conn, c.speed, [("A reached 25 plays in", "24", "hours", "faster than any other song")]
          if shown else [])


@pytest.mark.parametrize("length, shown", [(40, True), (39, False)])
def test_the_longest_song_title(conn, length, shown):
    # source: home-rest-G1.md §10.3 -- names: 40
    track(conn, "a", name="x" * length)
    play(conn, "a")
    found = lines(facts(conn, c.names))
    assert [(t, b, u) for t, b, u, _ in found] == (
        [("Your longest song title has", "40", "characters")] if shown else [])


@pytest.mark.parametrize("count, shown", [(5, True), (4, False)])
def test_the_most_credited_song(conn, count, shown):
    # source: home-rest-G1.md §10.3 -- most credited: 5
    track(conn, "a", [f"x{n}" for n in range(count)])
    play(conn, "a")
    check(conn, c.credited, [("A credits", "5", "artists", "the most of any song you've played")] if shown else [])


# -- skips ------------------------------------------------------------------------------------


@pytest.mark.parametrize("skips, shown", [(15, True), (14, False)])
def test_the_most_skipped_song(conn, skips, shown):
    # source: home-rest-G1.md §10.3 -- skipped: 15 skips
    track(conn, "a")
    play(conn, "a", skips, skipped=1, minutes=0.5)
    play(conn, "a", 2, "2026-06-11T12:00")
    check(conn, c.skipped, [("Your most skipped song is A", "15", "skips", "out of 17 plays")] if shown else [])


@pytest.mark.parametrize("plays, skips, shown", [(25, 0, True), (24, 0, False), (25, 1, False)])
def test_a_song_never_skipped(conn, plays, skips, shown):
    # source: home-rest-G1.md §10.3 -- never skipped: 25+ plays
    track(conn, "a")
    play(conn, "a", plays)
    play(conn, "a", skips, "2026-06-11T12:00", skipped=1)
    check(conn, c.never_skipped, [("You've played A", "25", "times", "without skipping it once")] if shown else [])


@pytest.mark.parametrize("count, shown", [(50, True), (49, False)])
def test_songs_started_but_never_played_for_30_seconds(conn, count, shown):
    # source: home-rest-G1.md §10.3 -- under 30 seconds: 50
    for s in songs(conn, count):
        play(conn, s, minutes=0.25)
    check(conn, c.under_thirty,
          [("You've started", "50", "songs", "and never got 30 seconds into them")] if shown else [])


# -- artists -----------------------------------------------------------------------------------


@pytest.mark.parametrize("once, shown", [(10, True), (9, False)])
def test_artists_with_exactly_one_play(conn, once, shown):
    # source: home-rest-G1.md §10.3 -- one play: 50 artists
    for n, s in enumerate(songs(conn, 50)):
        play(conn, s, 1 if n < once else 2)
    check(conn, c.one_play, [("Of the 50 artists you've played", "10", "artists", "got exactly one play")]
          if shown else [])


@pytest.mark.parametrize("count, shown", [(50, True), (49, False)])
def test_an_artist_played_broadly(conn, count, shown):
    # source: home-rest-G1.md §10.3 -- breadth: 50 songs
    for s in songs(conn, count, artists=["X"]):
        play(conn, s)
    check(conn, c.breadth, [("You've played", "50", "songs", "by Artist X")] if shown else [])


@pytest.mark.parametrize("top, rest, shown", [(25, 4, True), (25, 5, False), (24, 0, False)])
def test_an_artist_who_is_one_song(conn, top, rest, shown):
    # source: home-rest-G1.md §10.3 -- one song: 25+, all others under 5 together
    track(conn, "a", ["X"])
    track(conn, "b", ["X"])
    play(conn, "a", top)
    play(conn, "b", rest)
    check(conn, c.one_song, [("A has", "25", "plays", "but you've barely played anything else by Artist X")]
          if shown else [])


@pytest.mark.parametrize("top, others, shown", [(35, 15, True), (34, 16, False)])
def test_an_artist_mostly_one_song(conn, top, others, shown):
    # source: home-rest-G1.md §10.3 -- concentration: 70%, 50+ plays, 3+ songs
    for ident in "abc":
        track(conn, ident, ["X"])
    play(conn, "a", top)
    play(conn, "b", others - 5)
    play(conn, "c", 5)
    check(conn, c.concentration, [("A is", "70", "%", "of everything you've played by Artist X")] if shown else [])


@pytest.mark.parametrize("plays, shown", [(100, True), (99, False)])
def test_an_artist_gone_quiet(conn, plays, shown):
    # source: home-rest-G1.md §10.3 -- artist gone quiet: 100+ plays, none in a year
    track(conn, "a", ["X"])
    play(conn, "a", plays, OLD)
    check(conn, c.artist_quiet, [("You once played Artist X", "100", "times", "and haven't in 2 years")]
          if shown else [])


@pytest.mark.parametrize("before, shown", [(29, True), (28, False)])
def test_an_artist_come_back_to(conn, before, shown):
    # source: home-rest-G1.md §10.3 -- artist came back: a year, 30+ plays
    track(conn, "a", ["X"])
    play(conn, "a", before, OLD)
    play(conn, "a", 1, "2025-03-01T12:00")
    check(conn, c.artist_back, [("You went", "365", "days", "without playing Artist X, then came back")]
          if shown else [])


@pytest.mark.parametrize("plays, shown", [(25, True), (24, False)])
def test_an_artists_biggest_day(conn, plays, shown):
    # source: home-rest-G1.md §10.3 -- artist one day: 25 in a day
    track(conn, "a", ["X"])
    play(conn, "a", plays)
    check(conn, c.artist_day, [("You played Artist X", "25", "times", "on Jun 10, 2026")] if shown else [])


@pytest.mark.parametrize("plays, shown", [(200, True), (199, False)])
def test_the_top_artist_of_a_year(conn, plays, shown):
    # source: home-rest-G1.md §10.3 -- top artist of a year: 10 hours
    track(conn, "a", ["X"])
    play(conn, "a", plays, "2026-06-01T00:00")
    check(conn, c.top_artist_year,
          [("You played Artist X for", "10", "hours", "in 2026, more than any other artist")] if shown else [])


@pytest.mark.parametrize("second_year, shown", [("2024-07-01T12:00", True), ("2025-07-02T12:00", False)])
def test_a_summer_artist_needs_two_summers(conn, second_year, shown):
    # source: home-rest-G1.md §10.3 -- seasons: 60%, 1.5 times your own share, 50+ plays, in 2+ years
    track(conn, "a", ["X"])
    track(conn, "b", ["Y"])
    play(conn, "a", 30, "2025-07-01T12:00")
    play(conn, "a", 20, second_year)
    play(conn, "b", 100, "2026-03-01T12:00")
    check(conn, c.seasons, [("Artist X is your summer artist", "100", "%", "of their plays land in May to August")]
          if shown else [])


@pytest.mark.parametrize("late, shown", [(20, True), (19, False)])
def test_a_late_night_artist(conn, late, shown):
    # source: home-rest-G1.md §10.3 -- late night: 40%, 50+ plays
    track(conn, "a", ["X"])
    play(conn, "a", late, "2026-06-10T01:00")
    play(conn, "a", 50 - late, "2026-06-11T12:00")
    check(conn, c.late_night, [("", "40", "%", "of your plays of Artist X are between midnight and 5 am")]
          if shown else [])


def test_a_list_of_facts_stops_at_ten(conn):
    # source: home-rest-G1.md §10.3 -- never skipped: the ten most played
    for n, s in enumerate(songs(conn, 11)):
        play(conn, s, 40 - n)
    assert [f.big for f in facts(conn, c.never_skipped)] == [str(40 - n) for n in range(10)]


def test_a_winter_spans_the_new_year(conn):
    # source: home-rest-G1.md §10.3 -- seasons: November to February, in 2+ years: one winter over New Year is one
    track(conn, "a", ["X"])
    track(conn, "b", ["Y"])
    play(conn, "b", 100, "2026-05-01T12:00")
    play(conn, "a", 25, "2024-12-01T12:00")
    play(conn, "a", 25, "2025-02-01T12:00")
    assert facts(conn, c.seasons) == []
    play(conn, "a", 25, "2026-01-05T12:00")
    assert [f.top for f in facts(conn, c.seasons)] == ["Artist X is your winter artist"]


# -- albums ------------------------------------------------------------------------------------


@pytest.mark.parametrize("plays, shown", [(100, True), (99, False)])
def test_the_top_album_of_a_year(conn, plays, shown):
    # source: home-rest-G1.md §10.3 -- top album of a year: 5 hours
    track(conn, "a", ["X"], "AL")
    play(conn, "a", plays, "2026-06-01T00:00")
    check(conn, c.top_album_year, [("You played Album AL by Artist X for", "5", "hours",
                                    "in 2026, more than any other album")] if shown else [])


@pytest.mark.parametrize("plays, shown", [(40, True), (39, False)])
def test_an_albums_biggest_day(conn, plays, shown):
    # source: home-rest-G1.md §10.3 -- album one day: 120 minutes
    track(conn, "a", ["X"], "AL")
    play(conn, "a", plays)
    check(conn, c.album_day, [("You played Album AL by Artist X for", "120", "minutes", "on Jun 10, 2026")]
          if shown else [])


@pytest.mark.parametrize("before, shown", [(29, True), (28, False)])
def test_an_album_come_back_to(conn, before, shown):
    # source: home-rest-G1.md §10.3 -- album came back: a year, 30+ plays
    track(conn, "a", ["X"], "AL")
    play(conn, "a", before, OLD)
    play(conn, "a", 1, "2025-03-01T12:00")
    check(conn, c.album_back, [("You went", "365", "days", "without playing Album AL, then came back")]
          if shown else [])


def tracklist(conn, album, idents):
    conn.execute("UPDATE album SET tracklist_json = ? WHERE album_id = ?",
                 (json.dumps([{"id": i, "duration_ms": 300000} for i in idents]), album))
    conn.commit()


@pytest.mark.parametrize("order, shown", [("abcd", True), ("abdc", False), ("abc", False)])
def test_the_longest_album_played_start_to_finish(conn, order, shown):
    # source: home-rest-G1.md §10.3 -- start to finish: every track in order in one session
    for ident in "abcd":
        track(conn, ident, ["X"], "AL")
    tracklist(conn, "AL", "abcd" if len(order) == 4 else order)
    for n, ident in enumerate(order):
        play(conn, ident, when=f"2026-06-10T12:{n * 5:02d}", minutes=5)
    check(conn, c.start_to_finish, [("The longest album you've played start to finish runs", "20", "minutes",
                                     "Album AL by Artist X")] if shown else [])


@pytest.mark.parametrize("heard, shown", [(4, True), (3, False)])
def test_an_album_with_a_few_songs_left(conn, heard, shown):
    # source: home-rest-G1.md §10.3 -- to finish: card 29's rules, 1 to 3 left
    idents = [f"t{n}" for n in range(7)]
    for ident in idents:
        track(conn, ident, ["X"], "AL")
    conn.execute("UPDATE album SET album_type = 'album', total_tracks = 7, tracklist_json = ? WHERE album_id = 'AL'",
                 (json.dumps([{"id": i, "name": i, "duration_ms": 200000} for i in idents]),))
    conn.commit()
    play(conn, "t0", when="2025-01-01T12:00")
    for ident in idents[:heard]:
        play(conn, ident, 3)
    check(conn, c.to_finish, [("Album AL by Artist X has", "3", "songs", "left to hear")] if shown else [])


@pytest.mark.parametrize("count, shown", [(5, True), (4, False)])
def test_songs_played_in_their_release_week(conn, count, shown):
    # source: home-rest-G1.md §10.3 -- release week: 5, day-precise dates
    for s in songs(conn, count, album="AL"):
        play(conn, s)
    conn.execute("UPDATE album SET release_date = '2026-06-05', release_date_precision = 'day'")
    conn.commit()
    check(conn, c.release_week, [("You played", "5", "songs", "in their release week this year")] if shown else [])


# -- time -------------------------------------------------------------------------------------


@pytest.mark.parametrize("times, shown", [(5, True), (4, False)])
def test_on_this_day_names_a_song_played_five_times(conn, times, shown):
    # source: home-rest-G1.md §10.3 -- on this day: a song played 5+ times that day; "An ordinary day gives none"
    track(conn, "a")
    play(conn, "a", times, "2025-06-15T12:00")
    found = facts(conn, c.on_this_day)
    assert lines(found) == ([("On this day 1 year ago you played A", "5", "times", "")] if shown else [])
    assert all(f.today_only for f in found)


@pytest.mark.parametrize("minutes, shown", [(10, True), (8, False)])
def test_a_day_three_times_the_median(conn, minutes, shown):
    # source: home-rest-G1.md §10.3 -- big days: top 10 and 3 times your median day
    track(conn, "a")
    for day in range(1, 6):
        play(conn, "a", when=f"2026-06-0{day}T12:00")
    play(conn, "a", when="2026-06-09T12:00", minutes=minutes)
    check(conn, c.big_days, [("Your biggest day ever", "10", "minutes", "on Jun 9, 2026, over 0 hours")]
          if shown else [])


@pytest.mark.parametrize("months, shown", [(("03", "04", "05"), True), (("04", "05"), False)])
def test_the_biggest_month_needs_three_full_months(conn, months, shown):
    # source: home-rest-G1.md §10.3 -- months: 3 full months
    track(conn, "a")
    for n, month in enumerate(months):
        play(conn, "a", 2 + n, f"2026-{month}-10T12:00", minutes=60)
    check(conn, c.months, [("Your biggest month was", "4", "hours", "May 2026"),
                           ("Your biggest month of 2026 was", "4", "hours", "May")] if shown else [])


@pytest.mark.parametrize("days, shown", [(14, True), (13, False)])
def test_a_streak_of_fourteen_days(conn, days, shown):
    # source: home-rest-G1.md §10.3 -- streaks: 14 days
    track(conn, "a")
    for n in range(days):
        play(conn, "a", when=(datetime(2026, 3, 1, 12) + timedelta(days=n)).isoformat())
    check(conn, c.streaks, [("You listened every day for", "14", "days",
                             "in a row, from Mar 1, 2026 to Mar 14, 2026")] if shown else [])


def test_a_streak_under_way_says_so(conn):
    # source: home-rest-G1.md §10.3 -- "one under way is written 'You've listened..., and counting'"
    track(conn, "a")
    for n in range(14):
        play(conn, "a", when=(datetime(2026, 6, 1, 12) + timedelta(days=n)).isoformat())
    check(conn, c.streaks, [("You've listened every day for", "14", "days",
                             "in a row, since Jun 1, 2026, and counting")])


@pytest.mark.parametrize("last, under_way", [(14, True), (13, False)])
def test_a_streak_that_reached_yesterday_is_still_under_way(conn, last, under_way):
    # source: home-rest-G1.md §10.3 -- streaks: today isn't over, so a day with no play yet doesn't end one
    track(conn, "a")
    for n in range(14):
        play(conn, "a", when=(datetime(2026, 6, last, 12) - timedelta(days=n)).isoformat())
    assert [("and counting" in f.below) for f in facts(conn, c.streaks)] == [under_way]


@pytest.mark.parametrize("night, shown", [(1, True), (0, False)])
def test_minutes_by_part_of_the_day(conn, night, shown):
    # source: home-rest-G1.md §10.3 -- parts of the day: 5% of all
    track(conn, "a")
    play(conn, "a", 19, "2026-06-10T12:00")
    play(conn, "a", night, "2026-06-11T02:00")
    check(conn, c.parts_of_day, [("You've listened for", "3", "minutes", "between midnight and 5 am")]
          if shown else [])


@pytest.mark.parametrize("tuesday, shown", [(10, True), (3, False)])
def test_the_busiest_weekday(conn, tuesday, shown):
    # source: home-rest-G1.md §10.3 -- weekdays: 10% over the mean
    track(conn, "a")
    for n in range(14):
        day = date(2026, 6, 1) + timedelta(days=n)
        play(conn, "a", when=f"{day}T12:00", minutes=tuesday if day.weekday() == 1 else 3)
    found = lines(facts(conn, c.weekdays))
    assert [t for t, *_ in found] == (["Tuesday is your busiest day, with"] if shown else [])


@pytest.mark.parametrize("plays, shown", [(120, True), (119, False)])
def test_a_session_of_six_hours(conn, plays, shown):
    # source: home-rest-G1.md §10.3 -- sessions: 6 hours
    track(conn, "a")
    play(conn, "a", plays, "2026-06-10T06:00", every=3)
    check(conn, c.sessions, [("Your longest session ran", "6", "hours", "on Jun 10, 2026")] if shown else [])


@pytest.mark.parametrize("hours, shown", [(240, True), (239, False)])
def test_ten_days_of_music(conn, hours, shown):
    # source: home-rest-G1.md §10.3 -- totals: 10 days
    track(conn, "a")
    play(conn, "a", hours, "2026-01-01T12:00", every=60, minutes=60)
    check(conn, c.totals, [("You've listened for", "10", "days", "of nonstop music")] if shown else [])


@pytest.mark.parametrize("plays, shown", [(165, True), (16, False)])
def test_the_pace_to_the_next_round_number(conn, plays, shown):
    # source: home-rest-G1.md §10.3 -- pace: within a year, at the past year's pace
    track(conn, "a")
    play(conn, "a", plays, "2026-01-01T12:00", every=60, minutes=60)
    found = lines(facts(conn, c.pace))
    assert [(t, b) for t, b, *_ in found] == ([("At this pace you'll pass", "10,000")] if shown else [])


@pytest.mark.parametrize("count, shown", [(10, True), (9, False)])
def test_new_artists_in_the_past_30_days(conn, count, shown):
    # source: home-rest-G1.md §10.3 -- new: 10
    track(conn, "old")
    play(conn, "old", when="2025-01-01T12:00")
    for s in songs(conn, count):
        play(conn, s)
    check(conn, c.new_artists, [("You found", "10", "new artists", "in the past 30 days")] if shown else [])


# -- habits -----------------------------------------------------------------------------------


def test_shuffle_overall_and_an_artist_always_shuffled(conn):
    # source: home-rest-G1.md §10.3 -- shuffle: overall any; artist 50+ plays and 30 points from your own rate
    track(conn, "a", ["X"])
    track(conn, "b", ["Y"])
    play(conn, "a", 50, shuffle=1)
    play(conn, "b", 100, "2026-06-11T12:00", shuffle=0)
    check(conn, c.shuffle, [("You listen on shuffle", "33", "%", "of the time"),
                            ("You almost always shuffle Artist X", "100", "%", "of their plays are on shuffle"),
                            ("You almost always don't shuffle Artist Y", "0", "%", "of their plays are on shuffle")])


@pytest.mark.parametrize("phone, shown", [(2, True), (1, False)])
def test_a_device_with_a_tenth_of_plays(conn, phone, shown):
    # source: home-rest-G1.md §10.3 -- devices: 10%
    track(conn, "a")
    play(conn, "a", phone, platform="Android OS 14")
    play(conn, "a", 20 - phone, "2026-06-11T12:00", platform="web_player")
    check(conn, c.devices, [("You've listened", "10", "%", "on your phone")] if shown else [])


@pytest.mark.parametrize("second, shown", [("CA", True), ("GB", False), ("ZZ", False)])
def test_two_countries(conn, second, shown):
    # source: home-rest-G1.md §10.3 -- countries: 2
    track(conn, "a")
    play(conn, "a")
    play(conn, "a", when="2026-06-11T12:00", conn_country=second)
    check(conn, c.countries, [("You've listened in", "2", "countries", "")] if shown else [])


@pytest.mark.parametrize("plays, shown", [(20, True), (19, False)])
def test_an_hour_offline(conn, plays, shown):
    # source: home-rest-G1.md §10.3 -- offline: 60
    track(conn, "a")
    play(conn, "a", plays, offline=1)
    check(conn, c.offline, [("You've listened offline for", "60", "minutes", "")] if shown else [])


# -- playlists and library ---------------------------------------------------------------------


def holds(conn, playlist, idents, added="2026-06-01T12:00:00Z", name=None):
    make_playlist(conn, playlist, name=name or playlist)
    for ident in idents:
        make_membership(conn, playlist, ident, added_at=added)


@pytest.mark.parametrize("own, shown", [(5, True), (4, False)])
def test_a_song_in_many_of_your_playlists(conn, own, shown):
    # source: home-rest-G1.md §10.3 -- in many: 5; the catch-all and generations left out
    track(conn, "a")
    play(conn, "a")
    for n in range(own):
        holds(conn, f"p{n}", ["a"])
    holds(conn, "all", ["a"], name="Everything")
    db.set_meta(conn, c.CATCH_ALL_KEY, "all")
    make_generation(conn, 1, "gen")
    make_membership(conn, "gen", "a")
    conn.commit()
    check(conn, c.in_many, [("A is in", "5", "playlists", "of yours, not counting generations or Everything")]
          if shown else [])


@pytest.mark.parametrize("count, shown", [(50, True), (49, False)])
def test_your_biggest_playlist(conn, count, shown):
    # source: home-rest-G1.md §10.3 -- size: 50
    holds(conn, "p", songs(conn, count), name="Big")
    check(conn, c.biggest, [("Your biggest playlist, Big, holds", "50", "songs", "")] if shown else [])


@pytest.mark.parametrize("count, shown", [(20, True), (19, False)])
def test_songs_in_playlists_never_played(conn, count, shown):
    # source: home-rest-G1.md §10.3 -- never played: 20 songs, and 50% of a playlist of 20+
    holds(conn, "p", songs(conn, count), name="Quiet")
    check(conn, c.never_played, [("Your own playlists hold", "20", "songs", "you have never played"),
                                 ("In Quiet", "100", "%", "of the songs have never been played")] if shown else [])


@pytest.mark.parametrize("count, shown", [(100, True), (99, False)])
def test_the_share_of_the_library_played_this_year(conn, count, shown):
    # source: home-rest-G1.md §10.3 -- this year: 100 songs in it
    idents = songs(conn, count)
    holds(conn, "p", idents)
    play(conn, idents[0])
    check(conn, c.this_year, [("You've played", "1", "%", "of your library this year")] if shown else [])


@pytest.mark.parametrize("plays, saved, shown", [(25, False, True), (24, False, False), (25, True, False)])
def test_a_song_played_often_and_never_saved(conn, plays, saved, shown):
    # source: home-rest-G1.md §10.3 -- never saved: 25+ plays, in none of your playlists
    track(conn, "a")
    track(conn, "b")
    play(conn, "a", plays)
    holds(conn, "p", ["a", "b"] if saved else ["b"])
    check(conn, c.never_saved, [("You've played A", "25", "times", "and it's in none of your playlists")]
          if shown else [])


@pytest.mark.parametrize("last, shown", [("2025-03-05T12:00:00Z", True), ("2025-03-01T12:00:00Z", False)])
def test_a_playlist_changed_over_a_year(conn, last, shown):
    # source: home-rest-G1.md §10.3 -- editing: 1 year
    track(conn, "a")
    track(conn, "b")
    make_playlist(conn, "p", name="Long")
    make_membership(conn, "p", "a", added_at="2024-03-03T12:00:00Z")
    make_membership(conn, "p", "b", added_at=last)
    check(conn, c.editing, [("You kept changing Long for", "1", "year", "from Mar 2024 to Mar 2025")]
          if shown else [])


def test_the_longest_changed_playlist_names_the_catch_all_it_leaves_out(conn):
    # source: home-rest-G1.md §10.1 -- "the lines read as a sentence around it"
    track(conn, "a")
    track(conn, "b")
    for ident, name in (("p", "Long"), ("all", "Everything")):
        make_playlist(conn, ident, name=name)
        make_membership(conn, ident, "a", added_at="2024-03-03T12:00:00Z")
        make_membership(conn, ident, "b", added_at="2025-03-05T12:00:00Z")
    db.set_meta(conn, c.CATCH_ALL_KEY, "all")
    conn.commit()
    assert [f.top for f in facts(conn, c.editing)] == ["Besides Everything, you kept changing Long for"]


@pytest.mark.parametrize("count, shown", [(5, True), (4, False)])
def test_five_playlists_made_in_three_months(conn, count, shown):
    # source: home-rest-G1.md §10.3 -- made: 5
    track(conn, "a")
    for n in range(count):
        holds(conn, f"p{n}", ["a"], added=f"2025-0{4 + n % 3}-10T12:00:00Z")
    check(conn, c.made, [("You made", "5", "playlists",
                          "from April to June 2025, more than any other three months")] if shown else [])


@pytest.mark.parametrize("count, shown", [(40, True), (39, False)])
def test_songs_added_in_one_day(conn, count, shown):
    # source: home-rest-G1.md §10.3 -- added in a day: 40, not counting copies of whole playlists
    idents = songs(conn, count)
    holds(conn, "p", idents[:-5], added="2026-05-02T12:00:00Z")
    holds(conn, "q", idents[-5:], added="2026-05-02T12:00:00Z")
    check(conn, c.added_in_a_day, [("You added", "40", "songs",
                                    "to your playlists on May 2, 2026, not counting copies of whole playlists")]
          if shown else [])


def test_a_song_added_to_two_playlists_in_a_day_is_one_song(conn):
    # source: home-rest-G1.md §10.3 -- added in a day: "You added n songs", and a song twice is one
    idents = songs(conn, 42)
    holds(conn, "p", idents[:40], added="2026-05-02T12:00:00Z")
    holds(conn, "q", idents[35:], added="2026-05-02T12:00:00Z")
    assert [f.big for f in facts(conn, c.added_in_a_day)] == ["42"]


def test_a_day_that_only_repeats_songs_stays_under_its_bar(conn):
    # source: home-rest-G1.md §10.3 -- added in a day: 40 songs, not 40 rows
    idents = songs(conn, 25)
    holds(conn, "p", idents[:22], added="2026-05-02T12:00:00Z")
    holds(conn, "q", idents[3:], added="2026-05-02T12:00:00Z")
    assert facts(conn, c.added_in_a_day) == []


@pytest.mark.parametrize("plays, shown", [(20, True), (19, False)])
def test_the_playlist_played_from_this_month(conn, plays, shown):
    # source: home-rest-G1.md §10.3 -- played from: 60 minutes, context known for 70% of the window
    track(conn, "a")
    make_playlist(conn, "p", name="Mix")
    play(conn, "a", plays, context_uri="spotify:playlist:p")
    check(conn, c.played_from, [("You played from Mix for", "60", "minutes",
                                 "this month, more than any other playlist")] if shown else [])


# -- generations and scores ---------------------------------------------------------------------


def generations(conn, members):
    """members: one list of track ids per generation, a month apart from January 2025."""
    for ordinal, idents in enumerate(members, 1):
        make_generation(conn, ordinal, f"g{ordinal}")
        for ident in idents:
            make_membership(conn, f"g{ordinal}", ident, added_at=f"2025-{ordinal:02d}-01T00:00:00Z")


def grouped(conn, *idents):
    for ident in idents:
        track(conn, ident)
        make_group(conn, [ident])


@pytest.mark.parametrize("run, shown", [(5, True), (4, False)])
def test_a_song_in_five_generations_running(conn, run, shown):
    # source: home-rest-G1.md §10.3 -- runs: 5
    grouped(conn, "a", "b", "never")
    generations(conn, [["a", "b", "never"] if n < run else ["b"] for n in range(5)] + [["b"]])
    play(conn, "a")
    play(conn, "b")
    found = [f for f in facts(conn, c.runs) if not f.top.startswith("B ")]
    # "never" ran as long as A and has no play, so it has no fact.
    assert [(f.top, f.big, f.below) for f in found] == (
        [("A stayed in your generations for", "5", "in a row, about 5 months")] if shown else [])


@pytest.mark.parametrize("count, shown", [(5, True), (4, False)])
def test_the_generation_that_brought_the_most_and_the_most_turnover(conn, count, shown):
    # source: home-rest-G1.md §10.3 -- turnover: 5 generations
    grouped(conn, "a", "b", "c", "d")
    generations(conn, [["a", "b"], ["c", "d"], ["c"], ["c"], ["c"]][:count])
    check(conn, c.turnover, [("Generation 2 brought in", "2", "new songs", "the most of any generation"),
                             ("When v1.0.0 ended, you dropped", "100", "%", "of its 2 songs, the most turnover")]
          if shown else [])


@pytest.mark.parametrize("before, shown", [(50, True), (49, False)])
def test_plays_after_a_song_leaves(conn, before, shown):
    # source: home-rest-G1.md §10.3 -- after leaving: 5 generations; the last few weeks against the month after
    grouped(conn, "a", "b")
    generations(conn, [["a", "b"], ["b"], ["b"], ["b"], ["b"]])
    play(conn, "a", before, "2025-01-20T12:00")
    play(conn, "a", 10, "2025-02-10T12:00")
    check(conn, c.after_leaving, [("A month after a song leaves your generation you play it", "80", "% less",
                                   "than in its last few weeks in")] if shown else [])


@pytest.mark.parametrize("count, shown", [(50, True), (49, False)])
def test_songs_still_in_three_months_after_joining(conn, count, shown):
    # source: home-rest-G1.md §10.3 -- still in: 5 generations
    grouped(conn, "z")
    idents = [f"n{n:02d}" for n in range(count)]
    grouped(conn, *idents)
    generations(conn, [["z"], ["z"] + idents, ["z"] + idents, ["z"] + idents, ["z"] + idents])
    check(conn, c.after_leaving, [("Three months after joining a generation", "100", "%", "of songs are still in")]
          if shown else [])


@pytest.mark.parametrize("count, shown", [(3, True), (2, False)])
def test_how_many_generations_so_far(conn, count, shown):
    # source: home-rest-G1.md §10.3 -- count: 3
    grouped(conn, "a")
    generations(conn, [["a"]] * count)
    check(conn, c.generation_count, [("Your generations so far", "3", "generations", "since Jan 2025")]
          if shown else [])


def scored(conn, ident, all_time, recent=None):
    groups = make_group(conn, [track(conn, ident)])
    make_score(conn, "version", groups["version"], all_time, all_time if recent is None else recent)


@pytest.mark.parametrize("second, shown", [(70, True), (90, False)])
def test_the_highest_scored_song_needs_a_clear_winner(conn, second, shown):
    # source: home-rest-G1.md §10.3, §10.1 -- scores: clear winner
    scored(conn, "a", 90)
    scored(conn, "b", second)
    play(conn, "a")
    found = lines(facts(conn, c.scores))
    assert found == ([("Your highest-scored song, A, scores", "90", "", "the highest of any song"),
                      ("Right now A scores", "90", "", "the highest of any song lately")] if shown else [])


@pytest.mark.parametrize("recent, shown", [(65, True), (64, False)])
def test_a_song_that_has_risen_ten_points(conn, recent, shown):
    # source: home-rest-G1.md §10.3 -- scores: 10 points
    scored(conn, "a", 55, recent)
    scored(conn, "b", 60, 60)
    play(conn, "a")
    risen = [f for f in facts(conn, c.scores) if "risen" in f.top]
    assert [(f.top, f.big) for f in risen] == ([("A has risen", "10")] if shown else [])


@pytest.mark.parametrize("count, shown", [(3, True), (2, False)])
def test_the_highest_scored_playlist_of_three(conn, count, shown):
    # source: home-rest-G1.md §10.3 -- collections: 3 playlists of 20+
    for p in range(count):
        for n in range(20):
            scored(conn, f"p{p}t{n}", 50 + p * 10)
            make_membership(conn, f"p{p}", f"p{p}t{n}")
    found = lines(facts(conn, c.collections))
    assert [(t, u) for t, _, u, _ in found] == (
        [("Of your playlists with 20+ songs, Playlist p2 scores", "")] if shown else [])


# -- the pool and the slots (§10.2) ----------------------------------------------------------


def test_no_plays_gives_no_curiosities(conn):
    # source: home-rest-G1.md §10.1 -- "No fact is shown because a slot was empty"
    assert c.generate(conn, library(conn), NOW) == {}


@pytest.mark.parametrize("now, slot, due", [
    ("2026-06-15T12:00:00Z", 0, "2026-06-15T05:00:00Z"), ("2026-06-15T12:00:00Z", 1, "2026-06-14T13:00:00Z"),
    ("2026-06-15T13:00:00Z", 1, "2026-06-15T13:00:00Z"), ("2026-06-15T12:00:00Z", 2, "2026-06-14T21:00:00Z"),
    ("2026-06-15T12:00:00Z", 4, "2026-06-15T05:00:00Z"), ("2026-06-15T04:59:00Z", 0, "2026-06-14T05:00:00Z")])
def test_the_slots_change_at_five_one_and_nine(now, slot, due):
    # source: home-rest-G1.md §10.2 -- "The first slot changes at 5 am, the second at 1 pm, the third at 9 pm";
    # "A fourth and fifth ... change at 5 am"
    assert c.slot_start(slot, listening.parse(now), "UTC") == due


def fact(category, key, about=None, today=False):
    return c.Fact(category, key, "t", 1, "u", "b", about or (None, None), today)


def chosen(pool, shown=(), on_page=(), morning=True, seed=1):
    rows = [{"category": f.category, "fact_key": f.key, "entity_kind": f.entity_kind, "entity_id": f.entity_id}
            for f in on_page]
    found = c.pick(pool, list(shown), rows, NOW, random.Random(seed), morning)
    return found and found.key


def stamp(days_ago):
    return datetime.fromtimestamp(NOW - days_ago * 86400, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def test_a_category_on_the_page_is_not_picked_again():
    # source: home-rest-G1.md §10.2 -- "Drop categories already on the page"
    pool = {"a": [fact("a", "1"), fact("a", "2")], "b": [fact("b", "1")]}
    for seed in range(20):
        assert chosen(pool, on_page=[pool["a"][0]], seed=seed) == "b:1"


def test_a_fact_shown_in_the_last_60_days_waits():
    # source: home-rest-G1.md §10.2 -- "facts shown in the last 60 days"
    pool = {"a": [fact("a", "1"), fact("a", "2")]}
    for seed in range(20):
        assert chosen(pool, [("a:1", "a", stamp(59))], seed=seed) == "a:2"
    assert {chosen(pool, [("a:1", "a", stamp(61))], seed=s) for s in range(40)} == {"a:1", "a:2"}


def test_two_curiosities_are_never_about_one_song():
    # source: home-rest-G1.md §10.2 -- "Skip a fact about a song ... another curiosity on the page is about"
    pool = {"b": [fact("b", "1", ("song", "7")), fact("b", "2", ("song", "8"))]}
    on_page = [fact("a", "1", ("song", "7"))]
    for seed in range(20):
        assert chosen(pool, on_page=on_page, seed=seed) == "b:2"


def test_with_nothing_fresh_the_fact_shown_longest_ago_comes():
    # source: home-rest-G1.md §10.2 -- "Nothing left: the fact shown longest ago"
    pool = {"a": [fact("a", "1"), fact("a", "2")]}
    assert chosen(pool, [("a:1", "a", stamp(10)), ("a:2", "a", stamp(20))]) == "a:2"


def test_on_this_day_enters_only_in_the_morning():
    # source: home-rest-G1.md §10.2 -- "On this day facts are only true today, so they enter only at 5 am"
    pool = {"o": [fact("o", "1", today=True)]}
    assert chosen(pool, morning=False) is None
    assert chosen(pool, morning=True) == "o:1"


def test_a_category_is_weighted_by_the_root_of_its_facts_halved_if_recent_and_tripled_on_this_day():
    # source: home-rest-G1.md §10.2 -- "weighted by the square root of how many facts it has left and halved if it
    # was shown in the last 3 days"; "with three times the weight"
    asked = {}

    class Spy(random.Random):
        def choices(self, population, weights=None, **k):
            asked.update(zip(population, weights))
            return [population[0]]

    pool = {"a": [fact("a", str(n)) for n in range(4)], "b": [fact("b", str(n)) for n in range(9)],
            "o": [fact("o", "1", today=True)]}
    c.pick(pool, [("b:x", "b", stamp(2))], [], NOW, Spy(), True)
    assert asked == {"a": 2.0, "b": 1.5, "o": 3.0}


def pool_fixture(conn):
    cover_all(conn)
    for s in songs(conn, 12):
        play(conn, s)
    for n in range(14):
        play(conn, "s000", 11, when=(datetime(2026, 3, 1, 12) + timedelta(days=n)).isoformat())
    c.reset_cache()


def shown_at(conn, when, count=3, seed=1):
    now = listening.parse(when)
    return c.slots(conn, conn.account_id, library(conn), now, "UTC", count, random.Random(seed))


def test_a_fact_stays_until_its_slot_is_due_and_keeps_its_text(conn):
    # source: home-rest-G1.md §10.2 -- "each fact stays 24 hours"; "A fact keeps the text it was given"
    pool_fixture(conn)
    first = shown_at(conn, "2026-06-15T06:00:00Z")
    assert first
    for s in songs(conn, 3, prefix="more"):
        play(conn, s)
    c.reset_cache()
    later = shown_at(conn, "2026-06-15T12:00:00Z", seed=2)
    assert [(r["fact_key"], r["big"]) for r in later][:1] == [(first[0]["fact_key"], first[0]["big"])]
    assert conn.execute("SELECT COUNT(*) FROM curiosity_shown").fetchone()[0] == len(later)


def test_each_slot_changes_at_its_own_hour(conn):
    # source: home-rest-G1.md §10.2 -- slot 2 changes at 1 pm, the others do not
    pool_fixture(conn)
    before = [r["shown_from"] for r in shown_at(conn, "2026-06-15T06:00:00Z")]
    after = [r["shown_from"] for r in shown_at(conn, "2026-06-15T13:00:00Z", seed=2)]
    assert len(before) == 3 and [a != b for a, b in zip(after, before)] == [False, True, False]


def test_a_slot_another_tab_filled_meanwhile_is_left_as_it_is(conn, monkeypatch):
    # source: home-rest-G1.md §4 -- two visits at once agree on what is shown
    pool_fixture(conn)
    real = c._facts_for

    def meanwhile(*args):
        found = real(*args)
        monkeypatch.setattr(c, "_facts_for", real)
        other = db.connect(conn.account_id)
        try:
            shown_at(other, "2026-06-15T06:00:00Z", seed=5)
        finally:
            other.close()
        return found

    monkeypatch.setattr(c, "_facts_for", meanwhile)
    mine = shown_at(conn, "2026-06-15T06:00:00Z")
    assert conn.execute("SELECT COUNT(*) FROM curiosity_shown").fetchone()[0] == len(mine) == 3


def test_a_pool_run_dry_drops_the_count(conn):
    # source: home-rest-G1.md §10.1 -- "with none left, the count drops"
    cover_all(conn)
    track(conn, "a")
    play(conn, "a")
    c.reset_cache()
    found = shown_at(conn, "2026-06-15T06:00:00Z", count=5)
    assert sorted(r["category"] for r in found) == ["firsts", "shuffle", "weekdays"]
