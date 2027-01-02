"""The builders of G1a's cards (docs/specs/home-rest-G1.md §10, §17; the design's card pages),
each worked by hand. The clock is Monday 2026-06-15 12:00 UTC."""

import json
from datetime import date, timedelta

import pytest

import home_data
from builders import make_album, make_generation, make_membership, make_track
from home_fixtures import NOW, at, cover, cover_all, library, play, track

DAY = 86400
TODAY = date(2026, 6, 15)


def ago(days, seconds=0):
    """A stop time `days` days (and `seconds`) before now."""
    return _stamp(NOW - days * DAY - seconds)


def _stamp(value):
    from datetime import datetime, timezone
    return datetime.fromtimestamp(value, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def plays(conn, ident, count, month, day, hour, year=2026, minutes=3):
    """`count` plays of a track, five minutes apart, the first stopping at hour:05."""
    for n in range(count):
        play(conn, ident, at(month, day, hour, 5 + n * 5 % 55, n // 11, year=year), minutes=minutes)


# -- 14: after midnight and its sibling ---------------------------------------------------------


def night_fixture(conn):
    cover_all(conn)
    for ident in ("a", "b", "c", "d", "e", "f"):
        track(conn, ident)
    for ident, night, day in (("a", 5, 1), ("b", 4, 2), ("c", 4, 2), ("d", 2, 4), ("e", 3, 12)):
        plays(conn, ident, night, 6, 10, 2)
        plays(conn, ident, day, 6, 10, 14)
    for n in range(10):
        plays(conn, "f", 10, 6, 1 + n, 14)


def test_after_midnight_lists_songs_played_then_twice_as_often_as_usual(conn):
    # source: home-rest-G1.md §10 -- card 14: 3+ plays then, 6+ in all, twice the usual share
    night_fixture(conn)
    data = home_data.build_part_of_day(library(conn), NOW, (0, 5))
    base = 18 / 139
    assert data["base"] == pytest.approx(base)
    # d's 2 of 6 is over twice the base but only 2 plays; e's 3 of 15 is under it. b and c tie: by name.
    assert [(r["id"], r["n"], r["total"]) for r in data["rows"]] == [("a", 5, 6), ("b", 4, 6), ("c", 4, 6)]
    assert data["rows"][0] == {"id": "a", "name": "A", "artist": "Artist ar-a",
                               "picture": "https://i.scdn.co/image/al-a", "n": 5, "total": 6,
                               "lift": pytest.approx((5 / 6) / base)}
    assert (data["backfilled"], data["gaps"], data["last"]) == (False, [], TODAY)


def test_after_midnight_needs_three_songs(conn):
    # source: home-rest-G1.md §3.1 -- a card that cannot show is absent
    cover_all(conn)
    for ident in "abf":
        track(conn, ident)
    plays(conn, "a", 6, 6, 10, 2)
    plays(conn, "b", 6, 6, 10, 2)
    plays(conn, "f", 40, 6, 9, 14)
    assert home_data.build_part_of_day(library(conn), NOW, (0, 5)) is None


def test_the_early_sibling_reads_its_own_hours(conn):
    # source: home-rest-G1.md §1 -- "14 (+ early-morning sibling, 5 to 9 am)"
    night_fixture(conn)
    assert home_data.build_part_of_day(library(conn), NOW, (5, 9)) is None


# -- 19: minutes against days -------------------------------------------------------------------


def test_the_scatter_counts_each_artists_minutes_and_days(conn):
    # source: home-rest-G1.md §10 -- card 19: minutes against days played, artists of 10 minutes and up
    cover_all(conn)
    for n in range(9):
        track(conn, f"t{n}", [f"x{n}"])
        play(conn, f"t{n}", at(6, 10, 1 + n), minutes=20 - n if n < 8 else 9)
    play(conn, "t3", at(6, 11, 1), minutes=5)
    data = home_data.build_scatter(library(conn), NOW)
    assert [a["id"] for a in data["artists"]] == ["x3", "x0", "x1", "x2", "x4", "x5", "x6", "x7"]
    assert data["artists"][0] == {"id": "x3", "name": "Artist x3", "minutes": 22.0, "days": 2}
    assert data["artists"][1]["days"] == 1


def test_the_scatter_needs_eight_artists(conn):
    # source: home-rest-G1.md §3.1 -- a card that cannot show is absent
    cover_all(conn)
    for n in range(7):
        track(conn, f"t{n}", [f"x{n}"])
        play(conn, f"t{n}", at(6, 10, 1 + n), minutes=15)
    assert home_data.build_scatter(library(conn), NOW) is None


# -- 21: lifelines ------------------------------------------------------------------------------


def lifelines(conn, songs):
    cover_all(conn)
    for n in range(songs):
        track(conn, f"s{n:02d}")
        plays(conn, f"s{n:02d}", 25 - n, 6, 10, n % 24)


def test_each_copy_takes_every_third_song_of_the_ranking(conn):
    # source: home-rest-G1.md §1 -- "21 (three copies)": copy 0 is ranks 1, 4, 7, copy 1 ranks 2, 5, 8
    lifelines(conn, 18)
    lib = library(conn)
    ids = [[s["id"] for s in home_data.build_lifelines(lib, NOW, copy)["songs"]] for copy in range(3)]
    assert ids == [[f"s{n:02d}" for n in range(c, 18, 3)] for c in range(3)]


def test_a_lifeline_is_the_songs_share_of_each_days_plays_smoothed_over_three_days(conn):
    # source: home-rest-G1.md §10 -- card 21: each day's share, smoothed over the day before and after
    lifelines(conn, 18)
    data = home_data.build_lifelines(library(conn), NOW, 0)
    total = sum(25 - n for n in range(18))
    song = data["songs"][0]
    at_ten = data["days"].index(date(2026, 6, 10))
    assert data["days"][0] == TODAY - timedelta(days=29) and data["days"][-1] == TODAY
    assert (song["plays"][at_ten], song["totals"][at_ten], song["age"]) == (25, total, 5)
    assert song["share"][at_ten] == pytest.approx(25 / total / 3)
    assert song["share"][at_ten - 1] == pytest.approx(25 / total / 3)
    assert song["share"][at_ten - 2] == 0
    assert (data["gaps"], data["backfilled"], data["last"]) == ([], False, TODAY)


@pytest.mark.parametrize("songs, copy, shows", [(16, 0, True), (15, 0, False), (16, 1, False), (17, 1, True),
                                                (17, 2, False), (18, 2, True)])
def test_a_later_copy_needs_one_more_song(conn, songs, copy, shows):
    # source: home-rest-G1.md §3.1 -- copy n needs 16 + n ranked songs of 3 or more plays
    lifelines(conn, songs)
    assert (home_data.build_lifelines(library(conn), NOW, copy) is not None) is shows


# -- 23: the top 5%'s share ----------------------------------------------------------------------


def test_the_top_five_percents_share_of_each_weeks_minutes(conn):
    # source: home-rest-G1.md §10 -- card 23: each day over the seven days before it
    cover_all(conn)
    track(conn, "x", ["X"], "AX")
    track(conn, "y", ["Y"], "AY")
    for n in range(40):
        play(conn, "x", ago(n, 3600), minutes=3)
        play(conn, "y", ago(n, 7200), minutes=1)
    data = home_data.build_share30(library(conn), NOW)
    assert data["days"][-1] == TODAY and len(data["days"]) == 30
    assert [(a["id"], a["name"], a["covers"]) for a in data["artists"]] == [
        ("X", "Artist X", ["https://i.scdn.co/image/AX"])]
    assert data["artists"][0]["shares"] == pytest.approx([0.75] * 30)
    assert data["gaps"] == []


def test_a_tie_for_the_top_goes_by_name(conn):
    # source: characterization -- the ranking's tie order
    cover_all(conn)
    track(conn, "y", ["Y"], "AY")
    track(conn, "x", ["X"], "AX")
    for n in range(40):
        play(conn, "y", ago(n, 3600))
        play(conn, "x", ago(n, 7200))
    data = home_data.build_share30(library(conn), NOW)
    assert [a["id"] for a in data["artists"]] == ["X"]


def test_the_share_card_needs_a_covered_month(conn):
    # source: home-new-look-F.md §9.4 -- a card shows at 70% coverage
    cover(conn, at(6, 1), at(6, 15, 12))
    track(conn, "x")
    play(conn, "x", at(6, 10))
    assert home_data.build_share30(library(conn), NOW) is None


# -- 25: new finds -------------------------------------------------------------------------------


def finds(conn, new=2):
    cover_all(conn)
    track(conn, "old", ["O"], "AO")
    play(conn, "old", at(1, 5, year=2025))
    play(conn, "old", at(6, 1), minutes=60)
    for n in range(new):
        track(conn, f"n{n}", [f"N{n}"], f"AN{n}")
        for day in range(n, 3):
            play(conn, f"n{n}", at(5, 10 + day, 8), minutes=10)


def test_new_finds_are_the_artists_and_songs_first_heard_in_thirteen_weeks(conn):
    # source: home-rest-G1.md §10 -- card 25: artists and songs first heard in the past 91 days
    finds(conn)
    data = home_data.build_new_finds(library(conn), conn, NOW)
    assert data["artists"] == [
        {"id": "N0", "name": "Artist N0", "picture": "https://i.scdn.co/image/AN0", "minutes": 30.0,
         "since": date(2026, 5, 10), "first_song": "N0"},
        {"id": "N1", "name": "Artist N1", "picture": "https://i.scdn.co/image/AN1", "minutes": 20.0,
         "since": date(2026, 5, 11), "first_song": "N1"}]
    assert data["songs"] == [
        {"id": "n0", "name": "N0", "artist": "Artist N0", "picture": "https://i.scdn.co/image/AN0",
         "plays": 3, "since": date(2026, 5, 10)},
        {"id": "n1", "name": "N1", "artist": "Artist N1", "picture": "https://i.scdn.co/image/AN1",
         "plays": 2, "since": date(2026, 5, 11)}]
    assert data["gaps"] == []


def test_new_finds_need_two_of_each(conn):
    # source: home-rest-G1.md §3.1 -- a card that cannot show is absent
    finds(conn, new=1)
    assert home_data.build_new_finds(library(conn), conn, NOW) is None


# -- 26: oldest still in rotation -----------------------------------------------------------------


def test_the_oldest_songs_still_played(conn):
    # source: home-rest-G1.md §10 -- card 26: known a year or more, 3 plays in the past 90 days
    cover_all(conn)
    firsts = {"a": (3, 1), "b": (2, 1), "c": (2, 1), "d": (1, 1), "young": (8, 1), "quiet": (1, 2)}
    for ident, (month, day) in firsts.items():
        track(conn, ident)
        play(conn, ident, at(month, day, 12, year=2025))
        plays(conn, ident, 2 if ident == "quiet" else 4 if ident == "c" else 3, 6, 2, 9)
    data = home_data.build_oldest(library(conn), NOW)
    # d was found first; c and b the same day, c played more lately. young is under a year old.
    assert [r["id"] for r in data["rows"]] == ["d", "c", "b", "a"]
    row = data["rows"][1]
    assert (row["lately"], row["total"], row["first"], row["last"]) == (4, 5, date(2025, 2, 1), date(2026, 6, 2))
    assert data["gaps"] == []


def test_the_oldest_card_needs_three_songs(conn):
    # source: home-rest-G1.md §3.1 -- a card that cannot show is absent
    cover_all(conn)
    for ident in "ab":
        track(conn, ident)
        play(conn, ident, at(1, 1, year=2025))
        plays(conn, ident, 3, 6, 2, 9)
    assert home_data.build_oldest(library(conn), NOW) is None


# -- 27: risers and fallers -----------------------------------------------------------------------


def slope(conn, rows):
    cover_all(conn)
    for n, (ident, before, now) in enumerate(rows):
        track(conn, ident, [ident])
        if before:
            play(conn, ident, at(4, 20, n), minutes=before)
        if now:
            play(conn, ident, at(6, 5, n), minutes=now)
    return home_data.build_slope(library(conn), NOW)


def test_risers_then_fallers_by_how_far_they_moved(conn):
    # source: home-rest-G1.md §10 -- card 27: this 30 days against the 30 before
    data = slope(conn, [("small", 10, 15), ("big", 0, 20), ("down", 30, 5), ("flat", 8, 8), ("tie", 20, 25), ("less", 50, 40)])
    assert [(a["id"], a["before"], a["now"], a["up"]) for a in data["artists"]] == [
        ("big", 0, 20, True), ("tie", 20, 25, True), ("small", 10, 15, True), ("down", 30, 5, False), ("less", 50, 40, False)]
    assert data["artists"][0]["name"] == "Artist big" and data["gaps"] == []


def test_the_slope_needs_three_movers(conn):
    # source: home-rest-G1.md §3.1 -- a card that cannot show is absent
    assert slope(conn, [("a", 0, 5), ("b", 5, 0), ("c", 4, 4)]) is None


# -- 28: cooling off ------------------------------------------------------------------------------


def weekly(conn, ident, counts):
    """counts[week] plays in each of the 13 weeks ending now, oldest first."""
    track(conn, ident)
    start = NOW - 91 * DAY
    for week, n in enumerate(counts):
        for i in range(n):
            play(conn, ident, _stamp(start + week * 7 * DAY + 3600 * (i + 1)))


def counts(**at_week):
    return [at_week.get(f"w{n}", 0) for n in range(13)]


def test_songs_well_down_from_their_best_week(conn):
    # source: home-rest-G1.md §10 -- card 28: a week of 5 or more, now at most 30% of it, the last two weeks
    # at most half, 10 plays in all
    cover_all(conn)
    weekly(conn, "a", counts(w3=10))
    weekly(conn, "b", counts(w2=4, w4=8, w12=2))
    weekly(conn, "c", counts(w1=4, w10=6, w12=1))
    weekly(conn, "lowpeak", counts(w1=4, w2=4, w3=4))
    weekly(conn, "still", counts(w3=6, w4=4, w12=2))
    weekly(conn, "late", counts(w5=5, w11=6))
    weekly(conn, "few", counts(w3=9))
    data = home_data.build_cooling(library(conn), NOW)
    assert [(r["id"], r["peak"], r["now"]) for r in data["rows"]] == [("a", 10, 0), ("b", 8, 2), ("c", 6, 1)]
    assert data["rows"][0]["weeks"] == counts(w3=10)
    assert data["starts"][0] == date(2026, 3, 16) and len(data["starts"]) == 13
    assert data["rows"][0]["peak_week"] == data["starts"][3]
    assert data["gaps"] == []


def test_cooling_needs_three_songs(conn):
    # source: home-rest-G1.md §3.1 -- a card that cannot show is absent
    cover_all(conn)
    weekly(conn, "a", counts(w3=10))
    weekly(conn, "b", counts(w3=10))
    assert home_data.build_cooling(library(conn), NOW) is None


# -- 29: albums to finish -------------------------------------------------------------------------


def album(conn, ident, names, listed=True, total=None, kind="album", name=None, short=()):
    """An album of tracks ident-0.., with its stored tracklist when `listed`."""
    make_album(conn, ident, name=name or f"Album {ident}", artists=["Z"], album_type=kind,
               total_tracks=total or len(names))
    items = [{"id": f"{ident}-{n}", "name": t, "duration_ms": 30000 if t in short else 200000}
             for n, t in enumerate(names)]
    if listed:
        conn.execute("UPDATE album SET tracklist_json = ? WHERE album_id = ?", (json.dumps(items), ident))
    for n, t in enumerate(names):
        make_track(conn, f"{ident}-{n}", name=t, album_id=ident, artists=["Z"])


def history(conn):
    cover_all(conn)
    track(conn, "start")
    play(conn, "start", at(1, 1, year=2024))


def heard(conn, ident, numbers, times=3, year=2026):
    for n in numbers:
        for i in range(times):
            play(conn, f"{ident}-{n}", at(6, 1, n, i, year=year), minutes=3)


def test_an_albums_songs_are_heard_never_long_ago_or_lately(conn):
    # source: home-rest-G1.md §10 -- card 29: one dot a song, 'left' being never or not for 18 months
    history(conn)
    names = ["One", "Two", "Three", "Four", "Five", "Six", "Skit", "One - 2011 Remaster"]
    album(conn, "A", names, short=("Skit",))
    heard(conn, "A", [0, 1, 2])
    heard(conn, "A", [3], times=1)
    play(conn, "A-4", at(3, 1, year=2024))
    album(conn, "B", ["b1", "b2", "b3", "b4", "b5", "b6"])
    heard(conn, "B", [0, 1, 2])
    data = home_data.build_albums(library(conn), conn, NOW)
    first = next(a for a in data["albums"] if a["id"] == "A")
    assert [(s["name"], s["status"], s["plays"]) for s in first["songs"]] == [
        ("One", "heard", 3), ("Two", "heard", 3), ("Three", "heard", 3), ("Four", "lately", 1),
        ("Five", "long", 1), ("Six", "never", 0)]
    assert (first["name"], first["artist"], first["left"], first["total"]) == ("Album A", "Artist Z", 2, 6)
    assert first["picture"] == "https://i.scdn.co/image/A"
    assert first["songs"][3]["last"] == date(2026, 6, 1) and first["songs"][5]["last"] is None
    assert first["songs"][0]["minutes"] == pytest.approx(9)
    # B has more left (3 of 6 against 2 of 6) for slightly fewer minutes.
    assert [a["id"] for a in data["albums"]] == ["B", "A"] and data["wanted"] == []


def test_an_unfetched_tracklist_is_asked_for_not_drawn(conn):
    # source: home-rest-G1.md §14 -- tracklists the card needs are fetched after the page is sent
    history(conn)
    album(conn, "A", list("abcdef"), listed=False)
    heard(conn, "A", [0, 1, 2])
    data = home_data.build_albums(library(conn), conn, NOW)
    assert data == {"albums": [], "wanted": ["A"]}


@pytest.mark.parametrize("kind, total, known", [("single", 6, 3), ("album", 5, 3), ("album", 6, 2),
                                                ("album", 6, 6)])
def test_an_album_to_finish_is_a_part_known_album_of_six_songs_or_more(conn, kind, total, known):
    # source: home-rest-G1.md §10 -- card 29: albums of 6+, 3+ known, something left
    history(conn)
    for ident in "AB":
        album(conn, ident, [f"{ident}{n}" for n in range(total)], kind=kind)
        heard(conn, ident, range(known))
    assert home_data.build_albums(library(conn), conn, NOW) is None


def test_albums_need_a_year_of_history(conn):
    # source: home-rest-G1.md §3.1 -- a card that cannot show is absent
    cover_all(conn)
    for ident in "AB":
        album(conn, ident, list(f"{ident}{n}" for n in range(6)))
        heard(conn, ident, [0, 1, 2])
    assert home_data.build_albums(library(conn), conn, NOW) is None


# -- 30: comebacks --------------------------------------------------------------------------------


def comeback(conn, ident, last, back, times=1):
    track(conn, ident)
    play(conn, ident, ago(last))
    for n in range(times):
        play(conn, ident, ago(back - n * 0.01))


def test_songs_back_this_month_after_the_longest_breaks(conn):
    # source: home-rest-G1.md §10 -- card 30: back in the past 30 days after 180 days or more
    cover_all(conn)
    comeback(conn, "a", 400, 10, times=2)
    comeback(conn, "b", 300, 10)
    comeback(conn, "c", 190, 10)
    comeback(conn, "short", 189, 10)
    comeback(conn, "old-return", 500, 40)
    data = home_data.build_comebacks(library(conn), NOW)
    assert data["count"] == 3 and data["today"] == TODAY and data["gaps"] == []
    assert [(r["id"], r["away"], r["since"]) for r in data["rows"]] == [("a", 390, 2), ("b", 290, 1), ("c", 180, 1)]
    assert data["rows"][0]["last"] == TODAY - timedelta(days=400)
    assert data["rows"][0]["back"] == TODAY - timedelta(days=10)


def test_a_break_that_is_mostly_missing_data_is_not_a_comeback(conn):
    # source: home-rest-G1.md §10 -- card 30: not when the break is mostly time Symr has no data for
    cover(conn, at(1, 1, year=2024), ago(380))
    cover(conn, ago(120), at(6, 15, 12))
    for ident in "abc":
        comeback(conn, ident, 400, 10)
    assert home_data.build_comebacks(library(conn), NOW) is None


# -- 31: known for ---------------------------------------------------------------------------------


def test_this_months_artists_and_how_long_they_have_been_around(conn):
    # source: home-rest-G1.md §10 -- card 31: the month's top artists, each with the day first heard
    cover_all(conn)
    for n in range(9):
        track(conn, f"t{n}", [f"x{n}"])
        play(conn, f"t{n}", at(3, 1 + n, 12, year=2024))
        play(conn, f"t{n}", at(6, 10, n), minutes=20 - n)
    data = home_data.build_known(library(conn), NOW)
    assert [a["id"] for a in data["artists"]] == [f"x{n}" for n in range(8)]
    assert data["artists"][0] == {"id": "x0", "name": "Artist x0", "minutes": 20.0,
                                  "first": date(2024, 3, 1), "first_song": "T0"}
    assert (data["start"], data["today"], data["backfilled"]) == (date(2024, 3, 1), TODAY, False)


def test_known_for_needs_two_years_of_history(conn):
    # source: home-rest-G1.md §3.1 -- a card that cannot show is absent
    cover_all(conn)
    track(conn, "a")
    play(conn, "a", at(6, 20, year=2024))
    play(conn, "a", at(6, 10))
    assert home_data.build_known(library(conn), NOW) is None


# -- 41: songs out of their usual hours ------------------------------------------------------------


def odd(conn, songs):
    """songs: {ident: (hour of its part, plays there, plays in the night)}."""
    cover_all(conn)
    for n, (ident, (hour, inside, night)) in enumerate(songs.items()):
        track(conn, ident)
        plays(conn, ident, inside, 6, 1 + n, hour)
        plays(conn, ident, night, 6, 1 + n, 2)
    return home_data.build_odd_all(library(conn), NOW)


def test_songs_that_land_in_one_part_of_the_day(conn):
    # source: home-rest-G1.md §10 -- card 41: 8+ plays in that part, 20+ overall, 1.6 times the usual share
    six = {f"{p}{n}": (hour, 12, 8) for p, hour in (("m", 8), ("a", 14), ("e", 19)) for n in (1, 2)}
    data = odd(conn, six)
    assert [[r["id"] for r in part] for part in data["parts"]] == [["m1", "m2"], ["a1", "a2"], ["e1", "e2"], []]
    assert data["base"] == pytest.approx([0.2, 0.2, 0.2, 0.4])
    row = data["parts"][0][0]
    assert (row["n"], row["total"], row["share"], row["lift"]) == (12, 20, 0.6, pytest.approx(3.0))
    assert (row["hours"][8], row["hours"][2], sum(row["hours"])) == (12, 8, 20)
    assert data["best"] == (0, 0) and data["morning"] == pytest.approx(0.2) and data["gaps"] == []


@pytest.mark.parametrize("inside, night", [(7, 13), (12, 7)])
def test_a_song_under_either_count_is_left_out(conn, inside, night):
    # source: home-rest-G1.md §10 -- "Needs 8+ plays in that part of the day and 20+ overall"
    six = {f"{p}{n}": (hour, 12, 8) for p, hour in (("m", 8), ("a", 14), ("e", 19)) for n in (1, 2)}
    six["x"] = (8, inside, night)
    assert "x" not in [r["id"] for r in odd(conn, six)["parts"][0]]


def test_the_odd_hours_card_needs_three_parts_with_two_songs(conn):
    # source: home-rest-G1.md §3.1 -- a card that cannot show is absent
    four = {f"{p}{n}": (hour, 12, 8) for p, hour in (("m", 8), ("a", 14)) for n in (1, 2)}
    assert odd(conn, four) is None


# -- 33: every song --------------------------------------------------------------------------------


def every(conn, songs):
    cover_all(conn)
    for n in range(songs):
        track(conn, f"s{n:02d}")
        plays(conn, f"s{n:02d}", 9, 3, 1, n % 24)
        plays(conn, f"s{n:02d}", 16 if n == 7 else 1, 4, 10, n % 24)
    return home_data.build_every(library(conn), conn, NOW)


def test_every_song_is_a_dot_of_when_it_was_found_and_how_long_it_lasted(conn):
    # source: home-rest-G1.md §10 -- card 33: songs of 10+ plays, the day found and the day of 90% of plays
    data = every(conn, 50)
    assert data["drawn"] == 50 and len(data["songs"]) == 50
    big = data["big"]
    assert (big["name"], big["n"], big["artist"], big["generation"]) == ("S07", 25, "Artist ar-s07", None)
    assert (big["first"], big["p90"], big["life"]) == (date(2026, 3, 1), date(2026, 4, 10), 40)
    plain = next(s for s in data["songs"] if s["name"] == "S00")
    assert (plain["n"], plain["p90"], plain["life"]) == (10, date(2026, 3, 1), 0)
    # Every dot answers a hover, so each has what its tooltip says.
    assert (plain["artist"], plain["generation"]) == ("Artist ar-s00", None)
    assert (data["ge"], data["dens"], data["generations"], data["today"]) == (None, None, [], TODAY)


def test_every_song_needs_fifty(conn):
    # source: home-rest-G1.md §3.1 -- a card that cannot show is absent
    assert every(conn, 49) is None


# -- the spotlights' ridgelines --------------------------------------------------------------------


def test_the_ridgelines_are_minutes_by_hour_for_52_whole_weeks(conn):
    # source: home-rest-G1.md §8.2 -- the 52 weeks ending at this week's Monday, oldest first
    cover_all(conn)
    track(conn, "a")
    play(conn, "a", at(6, 8, 10, 30), minutes=30)
    play(conn, "a", at(6, 15, 9), minutes=30)
    play(conn, "a", at(6, 16, 12, year=2025), minutes=60)
    weeks = home_data.build_weeks(library(conn), NOW)["weeks"]
    assert len(weeks) == 52 and all(len(w) == 24 for w in weeks)
    assert weeks[51][10] == pytest.approx(30) and weeks[0][11] == pytest.approx(60)
    assert sum(map(sum, weeks)) == pytest.approx(90)


# -- each card at its exact limits ------------------------------------------------------------------


@pytest.mark.parametrize("night, day, shown", [(3, 3, True), (3, 2, False), (2, 4, False)])
def test_after_midnight_at_its_counts(conn, night, day, shown):
    # source: home-rest-G1.md §10 -- card 14: 3+ plays then, 6+ in all
    night_fixture(conn)
    track(conn, "edge")
    plays(conn, "edge", night, 6, 11, 2)
    plays(conn, "edge", day, 6, 11, 14)
    rows = home_data.build_part_of_day(library(conn), NOW, (0, 5))["rows"]
    assert ("edge" in [r["id"] for r in rows]) is shown


@pytest.mark.parametrize("minutes, shown", [(10, True), (9.9, False)])
def test_the_scatter_takes_ten_minutes(conn, minutes, shown):
    # source: home-rest-G1.md §10 -- card 19: artists of 10 minutes and up, eight of them
    cover_all(conn)
    for n in range(8):
        track(conn, f"t{n}", [f"x{n}"])
        play(conn, f"t{n}", at(6, 10, 1 + n), minutes=minutes if n == 7 else 15)
    assert (home_data.build_scatter(library(conn), NOW) is not None) is shown


@pytest.mark.parametrize("last, shown", [(3, True), (2, False)])
def test_a_lifeline_needs_three_plays(conn, last, shown):
    # source: home-rest-G1.md §3.1 -- ranked songs of 3 or more plays
    lifelines(conn, 15)
    track(conn, "edge")
    plays(conn, "edge", last, 6, 10, 20)
    assert (home_data.build_lifelines(library(conn), NOW, 0) is not None) is shown


@pytest.mark.parametrize("seconds, shown", [(0, True), (-60, False)])
def test_the_oldest_card_takes_a_song_known_exactly_a_year(conn, seconds, shown):
    # source: home-rest-G1.md §10 -- card 26: known a year or more, three songs
    cover_all(conn)
    for ident in "abc":
        track(conn, ident)
        # `ago` is when it stopped; a play starts three minutes before.
        play(conn, ident, ago(365, seconds - 180) if ident == "c" else at(1, 1, year=2025))
        plays(conn, ident, 3, 6, 2, 9)
    assert (home_data.build_oldest(library(conn), NOW) is not None) is shown


def test_the_slope_draws_four_risers_and_three_fallers(conn):
    # source: home-rest-G1.md §10 -- card 27's design: 4 up and 3 down
    data = slope(conn, [(f"u{n}", 1, 10 + n) for n in range(5)] + [(f"d{n}", 10 + n, 1) for n in range(4)])
    assert [a["id"] for a in data["artists"]] == ["u4", "u3", "u2", "u1", "d3", "d2", "d1"]


def test_the_slope_shows_with_exactly_three_movers(conn):
    # source: home-rest-G1.md §3.1 -- three movers are enough
    assert len(slope(conn, [("a", 0, 5), ("b", 5, 0), ("c", 4, 6)])["artists"]) == 3


@pytest.mark.parametrize("weeks, shown", [
    (counts(w3=5, w1=5), True), (counts(w3=4, w1=4, w0=4), False),              # a week of 5
    (counts(w10=10, w11=2, w12=3), True), (counts(w11=10), False),              # the peak two weeks back
    (counts(w3=10, w12=3), True), (counts(w3=10, w12=4), False),                # 30% now
    (counts(w3=10, w11=2, w12=3), True), (counts(w3=10, w11=3, w12=3), False),  # half over two weeks
    (counts(w3=6, w4=4), True), (counts(w3=6, w4=3), False)])                   # ten plays
def test_cooling_at_its_limits(conn, weeks, shown):
    # source: home-rest-G1.md §10 -- card 28: a week of 5 or more, now at most 30% of it, the last two weeks at
    # most half, 10 plays in all
    cover_all(conn)
    weekly(conn, "a", counts(w3=12))
    weekly(conn, "b", counts(w3=12))
    weekly(conn, "edge", weeks)
    data = home_data.build_cooling(library(conn), NOW)
    assert (data is not None) is shown


def test_the_album_card_draws_four_and_asks_for_three(conn):
    # source: home-rest-G1.md §14 -- the design draws four albums; at most three tracklists are wanted
    history(conn)
    for n in range(5):
        album(conn, f"L{n}", [f"l{n}{i}" for i in range(6)])
        heard(conn, f"L{n}", [0, 1, 2], times=3)
    for n in range(4):
        album(conn, f"W{n}", [f"w{n}{i}" for i in range(6)], listed=False)
        heard(conn, f"W{n}", [0, 1, 2], times=6)
    data = home_data.build_albums(library(conn), conn, NOW)
    assert [a["id"] for a in data["albums"]] == ["L0", "L1", "L2", "L3"]
    assert data["wanted"] == ["W0", "W1", "W2"]


@pytest.mark.parametrize("build, days", [("albums", 365), ("known", 730)])
def test_a_card_needing_history_shows_from_its_exact_length(conn, build, days):
    # source: home-rest-G1.md §3.1 -- card 29 needs 12 months of plays and card 31 two years
    cover_all(conn)
    track(conn, "start")
    # A play starts three minutes before it stops, so this one started exactly `days` ago.
    play(conn, "start", ago(days, -180))
    play(conn, "start", at(6, 10))
    for ident in "AB":
        album(conn, ident, [f"{ident}{n}" for n in range(6)])
        heard(conn, ident, [0, 1, 2])
    lib = library(conn)
    make = {"albums": lambda now: home_data.build_albums(lib, conn, now),
            "known": lambda now: home_data.build_known(lib, now)}[build]
    assert make(NOW) is not None and make(NOW - 1) is None


def test_comebacks_draw_five_and_count_them_all(conn):
    # source: home-rest-G1.md §10 -- card 30's design: five rows, and how many came back
    cover_all(conn)
    for n in range(6):
        comeback(conn, f"c{n}", 300 + n, 10)
    data = home_data.build_comebacks(library(conn), NOW)
    assert [r["id"] for r in data["rows"]] == ["c5", "c4", "c3", "c2", "c1"] and data["count"] == 6


@pytest.mark.parametrize("inside, night, shown", [(8, 12, True), (7, 13, False), (8, 11, False)])
def test_odd_hours_at_its_exact_counts(conn, inside, night, shown):
    # source: home-rest-G1.md §10 -- card 41: "8+ plays in that part of the day and 20+ overall"
    six = {f"{p}{n}": (hour, 12, 8) for p, hour in (("m", 8), ("a", 14), ("e", 19)) for n in (1, 2)}
    six["x"] = (8, inside, night)
    assert ("x" in [r["id"] for r in odd(conn, six)["parts"][0]]) is shown


def test_odd_hours_draws_six_songs_a_part(conn):
    # source: home-rest-G1.md §8.3 -- 41 at spotlight size: six rows a part
    many = {f"{p}{n}": (hour, 12, 8) for p, hour in (("m", 8), ("a", 14), ("e", 19)) for n in range(7)}
    assert [len(part) for part in odd(conn, many)["parts"]] == [6, 6, 6, 0]


def every_with_generation(conn, ended, found):
    """50 songs, `ended` of them last played as generation 2 starts, `found` found in one month."""
    cover_all(conn)
    track(conn, "member")
    for ordinal, start in ((1, "2025-01-01T00:00:00Z"), (2, "2026-03-01T00:00:00Z")):
        make_generation(conn, ordinal, f"g{ordinal}")
        make_membership(conn, f"g{ordinal}", "member", added_at=start)
    for n in range(50):
        track(conn, f"s{n:02d}")
        # 25 plays answer a hover, and only those are counted for either point.
        month = 1 if n < found else 2 + n % 10
        plays(conn, f"s{n:02d}", 5, month, 3, n % 24, year=2025)
        last = (3, 22) if n < ended else (5, 20)
        plays(conn, f"s{n:02d}", 20, *last, n % 24)
    return home_data.build_every(library(conn), conn, NOW)


@pytest.mark.parametrize("ended, found, ge, dens", [
    (10, 15, 10, date(2025, 1, 1)), (9, 14, None, None)])
def test_every_songs_two_points_need_ten_ended_songs_and_fifteen_found(conn, ended, found, ge, dens):
    # source: home-rest-G1.md §8.4 -- a generation's point needs 10 songs that ended within 3 weeks of its start,
    # and a burst 15 found in one month
    data = every_with_generation(conn, ended, found)
    assert (data["ge"] and data["ge"]["n"]) == ge and data["dens"] == dens
    assert len(data["generations"]) == 2 and data["big"]["generation"] is not None
