"""home_data.py: one builder per card, each worked by hand
(docs/specs/home-new-look-F.md §9, §10, §15). The clock is Monday 2026-06-15 12:00 UTC."""

from datetime import date, datetime, timedelta, timezone

import pytest

import db
import home_data
import listening
import scoring
from builders import make_generation, make_group, make_membership, make_play, make_playlist
from home_fixtures import NOW, at, cover, cover_all, library, play, track

TODAY = date(2026, 6, 15)


def dates(month_day_pairs):
    return [date(2026, m, d) for m, d in month_day_pairs]


# -- 1: the hero ------------------------------------------------------------------------


def _plays(conn, rows):
    """rows of (track, artists, album, minutes), each played once on June 10."""
    for i, (ident, artists, album, minutes) in enumerate(rows):
        track(conn, ident, artists, album)
        play(conn, ident, at(6, 10, 1 + i), minutes=minutes)


def hero(conn):
    return home_data.build_hero(library(conn), conn, NOW)


@pytest.mark.parametrize("winner, rows", [
    ("artist", [("a1", ["X"], "A1", 10), ("a2", ["X"], "A2", 10),
                ("y", ["Y"], "AY", 2), ("z", ["Z"], "AZ", 2)]),
    ("album", [("p", ["P"], "AL", 10), ("q", ["Q"], "AL", 10),
               ("r", ["R"], "AR", 2), ("s", ["S"], "AS", 2)]),
    ("song", [("m", ["M"], "AM", 20), ("n1", ["N"], "AN", 2), ("n2", ["N"], "AN", 2)]),
])
def test_the_hero_is_whichever_first_place_leads_by_most(conn, winner, rows):
    # source: home-new-look-F.md §10 -- "artist, album or song by #1 over the mean of #2 to #5"
    cover_all(conn)
    _plays(conn, rows)
    assert hero(conn)["kind"] == winner


def test_a_tie_goes_to_the_artist_then_the_album(conn):
    # source: home-new-look-F.md §10 (ties) -- characterization of the order artist, album, song
    cover_all(conn)
    _plays(conn, [("a", ["X"], "AX", 6), ("b", ["Y"], "AY", 3)])
    data = hero(conn)
    assert (data["kind"], data["lead"]) == ("artist", 2)


def test_the_hero_carries_the_top_five_of_each_kind_and_every_key(conn):
    # source: home-new-look-F.md §9.1, §10 -- plain data, three tiles and a top-5 list
    cover_all(conn)
    make_playlist(conn, "pl1", name="Mix")
    _plays(conn, [("a1", ["X"], "A1", 12), ("a2", ["X"], "A2", 8), ("y", ["Y"], "AY", 2),
                  ("z", ["Z"], "AZ", 2)])
    play(conn, "a1", at(6, 11, 1), minutes=1, context_uri="spotify:playlist:pl1")
    play(conn, "y", at(6, 11, 2), minutes=0.25, context_uri="spotify:playlist:pl1")
    data = hero(conn)
    assert data["kind"] == "artist"
    top = data["top"]
    assert top == {"kind": "artist", "key": "X", "minutes": 21.0, "plays": 3, "name": "Artist X",
                   "image": None, "picture": "https://i.scdn.co/image/A1", "id": "X", "album": "A1",
                   "album_cover": "https://i.scdn.co/image/A1"}
    assert data["lead"] == pytest.approx(21 / ((2.25 + 2) / 2))
    assert [t["key"] for t in data["tops"]["artist"]] == ["X", "Y", "Z"]
    assert [t["name"] for t in data["tops"]["album"]] == ["Album A1", "Album A2", "Album AY", "Album AZ"]
    assert [t["id"] for t in data["tops"]["song"]] == ["a1", "a2", "y", "z"]
    assert data["tops"]["song"][0]["album"] == "A1"
    assert data["playlists"] == [{
        "kind": "playlist", "name": "Mix", "picture": None, "minutes": 1.25, "plays": 1, "id": "pl1",
        "url": "https://open.spotify.com/playlist/pl1"}]
    assert [c["name"] for c in data["cloud"]] == ["Album A1", "Album A2"]
    assert (data["backfilled"], data["first"], data["last"]) == (False, date(2026, 6, 8), TODAY)
    assert data["palette_cover"] == "https://i.scdn.co/image/A1"


def test_the_hero_credits_only_the_first_artist(conn):
    # source: home-new-look-F.md §9.2 -- "except the hero's artist, which is the first credited"
    cover_all(conn)
    _plays(conn, [("d", ["first", "second"], "AD", 9), ("e", ["second"], "AE", 6)])
    tops = hero(conn)["tops"]["artist"]
    assert [(t["key"], t["minutes"]) for t in tops] == [("first", 9.0), ("second", 6.0)]


def test_the_hero_counts_a_song_group_as_one_song(conn):
    # source: home-new-look-F.md §15 -- "song groups counted together across two track ids"
    cover_all(conn)
    _plays(conn, [("a", ["X"], "A1", 5), ("b", ["X"], "A2", 6), ("c", ["Y"], "AY", 8)])
    make_group(conn, ["a", "b"])
    assert [(t["minutes"], t["plays"]) for t in hero(conn)["tops"]["song"]] == [(11.0, 2), (8.0, 1)]


def test_an_artist_with_a_photo_has_no_cover_cloud(conn):
    # source: home-new-look-F.md §10 -- "a cover cloud for an artist with no photo"
    cover_all(conn)
    _plays(conn, [("a", ["X"], "AX", 9)])
    conn.execute("UPDATE artist SET image_url = 'https://i.scdn.co/image/face' WHERE artist_id = 'X'")
    data = hero(conn)
    assert (data["cloud"], data["top"]["picture"]) == ([], "https://i.scdn.co/image/face")


def test_no_contexts_means_no_playlist_list(conn):
    # source: home-new-look-F.md §15 -- "no contexts at all"
    cover_all(conn)
    _plays(conn, [("a", ["X"], "AX", 9)])
    assert hero(conn)["playlists"] == []


def test_the_hero_reaches_back_when_under_four_current_days(conn):
    # source: home-new-look-F.md §15 -- "the hero's switch at 4 days"
    cover(conn, at(5, 1), at(6, 1))
    cover(conn, at(6, 13), at(6, 15, 12))
    track(conn, "old")
    play(conn, "old", at(5, 30, 5), minutes=30)
    data = hero(conn)
    assert (data["backfilled"], data["first"], data["top"]["minutes"]) == (True, date(2026, 5, 27), 30.0)


def test_a_silent_week_shows_the_last_week_with_plays(conn):
    # source: home-new-look-F.md §9.4 -- "The hero always shows"
    cover_all(conn)
    track(conn, "old")
    play(conn, "old", at(5, 1, 5), minutes=4)
    data = hero(conn)
    assert (data["backfilled"], data["last"], data["top"]["minutes"]) == (True, date(2026, 5, 1), 4.0)


def test_no_plays_at_all_is_no_hero(conn):
    # source: characterization
    assert hero(conn) is None


# -- 2, 3: minutes ------------------------------------------------------------------------


def test_minutes_this_year_splits_a_play_over_new_year(conn):
    # source: home-new-look-F.md §9.2 -- "Minutes are split across hour and day boundaries"
    cover(conn, at(12, 1, year=2025), at(3, 1))
    cover(conn, at(3, 3), at(6, 15, 12))
    track(conn, "a")
    play(conn, "a", at(1, 1, 0, 5), minutes=10)
    play(conn, "a", at(2, 1, 8), minutes=30)
    assert home_data.build_minutes_year(library(conn), NOW) == {
        "year": 2026, "minutes": 35.0, "days": 35 / 1440, "gaps": [(date(2026, 3, 1), date(2026, 3, 2))]}


def test_minutes_this_week_counts_the_last_seven_days(conn):
    # source: home-new-look-F.md §10 -- card 3
    cover_all(conn)
    track(conn, "a")
    play(conn, "a", at(6, 8, 12, 4), minutes=10)   # 4 minutes inside the window
    play(conn, "a", at(6, 1, 8), minutes=30)
    play(conn, "a", at(6, 12, 8), minutes=5)
    assert home_data.build_minutes_week(library(conn), NOW) == {
        "minutes": 9.0, "backfilled": False, "first": date(2026, 6, 8), "last": TODAY, "gaps": []}


# -- 4: the strips ------------------------------------------------------------------------


def test_the_strips_tell_quiet_from_missing_and_stop_at_now(conn):
    # source: home-new-look-F.md §9.4 -- "missing data is never drawn as zero, and a quiet stretch is
    # real zeros"
    cover(conn, at(6, 1), at(6, 12))
    cover(conn, at(6, 14), at(6, 15, 12))
    track(conn, "a", ["x", "y"])
    play(conn, "a", at(6, 15, 9, 3), minutes=3)
    rows = home_data.build_strips(library(conn), NOW)["rows"]
    assert [r["day"].day for r in rows] == [15, 14, 13, 12, 11, 10, 9]
    today, missing = rows[0], rows[2]
    assert (today["today"], today["top_artist"], today["total"], today["covered"]) == (
        True, "Artist x", 3.0, True)
    assert today["hours"][9] == 3.0 and today["hours"][8] == 0 and today["hours"][13] is None
    assert (missing["covered"], set(missing["hours"]), missing["total"], missing["top_artist"]) == (
        False, {None}, 0, None)
    assert rows[1]["hours"] == [0] * 24 and not rows[1]["today"]


# -- 5: the cloud -------------------------------------------------------------------------


def test_the_cloud_is_the_top_fifteen_by_minutes_then_plays_then_name(conn):
    # source: home-new-look-F.md §10, §15 -- "the ranking ones with a tie"
    cover_all(conn)
    for i in range(17):
        ident = f"t{i:02d}"
        track(conn, ident, [f"n{i:02d}"])
        play(conn, ident, at(6, 1, 1, i), minutes=10 if i < 14 else 1 if i < 16 else 0.5)
    play(conn, "t16", at(6, 2, 1), minutes=0.5)  # as long as t14 and t15, in two plays
    data = home_data.build_cloud(library(conn), NOW)
    ids = [a["id"] for a in data["artists"]]
    assert ids == [f"n{i:02d}" for i in range(14)] + ["n16"]
    assert data["artists"][0] == {"id": "n00", "name": "Artist n00", "minutes": 10.0, "plays": 1,
                                  "picture": "https://i.scdn.co/image/al-t00"}
    assert (data["backfilled"], data["first"], data["last"], data["gaps"]) == (
        False, date(2026, 5, 16), TODAY, [])


def test_no_plays_is_no_cloud(conn):
    # source: characterization
    cover_all(conn)
    assert home_data.build_cloud(library(conn), NOW) is None


# -- 6: the album grid ----------------------------------------------------------------------


def test_the_album_grid_has_four_weeks_of_cells_and_the_two_albums_most_on_top(conn):
    # source: home-new-look-F.md §10 -- card 6, "Top album each day, 4 weeks"
    cover(conn, at(5, 1), at(6, 1))
    cover(conn, at(6, 3), at(6, 15, 12))
    track(conn, "a", album="A")
    track(conn, "b", album="B")
    track(conn, "c", album="C")
    for day in (8, 9):
        play(conn, "a", at(6, day, 10), minutes=12)
    play(conn, "a", at(6, 9, 11), minutes=1)
    play(conn, "b", at(6, 10, 10), minutes=15)
    play(conn, "c", at(6, 11, 10), minutes=5)       # under ten minutes: quiet
    data = home_data.build_album_grid(library(conn), NOW)
    cells = {c["day"]: c for c in data["cells"]}
    assert len(data["cells"]) == 28 and data["cells"][0]["day"] == date(2026, 5, 25)
    assert cells[date(2026, 6, 8)] == {
        "day": date(2026, 6, 8), "state": "album", "album": "A", "minutes": 12.0, "name": "Album A",
        "picture": "https://i.scdn.co/image/A", "plays": 1}
    assert cells[date(2026, 6, 11)]["state"] == "quiet" and cells[date(2026, 6, 11)]["minutes"] == 5.0
    assert cells[date(2026, 6, 2)]["state"] == "gap"
    assert cells[date(2026, 6, 16)] == {"day": date(2026, 6, 16), "state": "future", "album": None,
                                        "minutes": 0}
    assert data["footer"] == [
        {"id": "A", "name": "Album A", "picture": "https://i.scdn.co/image/A", "days": 2, "plays": 3},
        {"id": "B", "name": "Album B", "picture": "https://i.scdn.co/image/B", "days": 1, "plays": 1}]
    assert data["gaps"] == [(date(2026, 6, 1), date(2026, 6, 2))]


@pytest.mark.parametrize("share, shows", [(0.69, False), (0.70, True)])
def test_a_card_shows_at_seventy_percent_of_its_window(conn, share, shows):
    # source: home-new-look-F.md §15 -- "69% hides a card and 70% shows it"
    lo = listening.parse(at(5, 25))
    start = datetime.fromtimestamp(NOW - share * (NOW - lo), timezone.utc)
    cover(conn, start.strftime("%Y-%m-%dT%H:%M:%SZ"), at(6, 15, 12))
    assert (home_data.build_album_grid(library(conn), NOW) is not None) is shows


# -- 7: the year wheel ------------------------------------------------------------------------


def test_the_year_wheel_is_365_days_with_missing_ones_empty(conn):
    # source: home-new-look-F.md §10 -- card 7, "Year wheel, 365 days"
    cover(conn, at(1, 1, year=2024), at(2, 1))
    cover(conn, at(2, 3), at(6, 15, 12))
    track(conn, "a")
    play(conn, "a", at(3, 1, 10), minutes=42)
    data = home_data.build_year_wheel(library(conn), NOW)
    days = {d["day"]: d["minutes"] for d in data["days"]}
    assert len(data["days"]) == 365 and data["days"][0]["day"] == date(2025, 6, 16)
    assert (days[date(2026, 3, 1)], days[date(2026, 3, 2)], days[date(2026, 2, 2)]) == (42.0, 0, None)
    assert (data["today"], data["total"]) == (TODAY, 42.0)
    assert data["gaps"] == [(date(2026, 2, 1), date(2026, 2, 2))]


# -- 8: the current generation --------------------------------------------------------------


def _generation(conn):
    cover_all(conn)
    make_generation(conn, 1, "old")
    make_generation(conn, 2, "new")
    for ident in ("a", "b", "c", "d"):
        track(conn, ident, [f"ar-{ident}"])
    make_membership(conn, "old", "d", added_at=at(1, 1))
    make_membership(conn, "new", "a", added_at=at(6, 1))
    make_group(conn, ["a", "b"])
    play(conn, "a", at(5, 1, 1))            # before the generation
    play(conn, "c", at(6, 2, 1))
    play(conn, "a", at(6, 3, 1))
    play(conn, "b", at(6, 4, 1))            # the same song as a
    play(conn, "b", at(6, 4, 2), minutes=0.25)
    play(conn, "d", at(6, 5, 1))


def test_the_generation_counts_song_groups_and_breaks_ties_by_first_play(conn):
    # source: home-new-look-F.md §15 -- "song groups counted together across two track ids"
    _generation(conn)
    data = home_data.build_generation(library(conn), conn, NOW)
    assert (data["name"], data["ordinal"], data["playlist_id"], data["since"]) == (
        "v2.0.0", 2, "new", date(2026, 6, 1))
    assert [(s["id"], s["plays"], s["artist"]) for s in data["songs"]] == [
        ("a", 2, "Artist ar-a"), ("c", 1, "Artist ar-c"), ("d", 1, "Artist ar-d")]
    assert data["songs"][0]["name"] == "A"
    assert data["gaps"] == []


def test_there_is_no_generation_card_with_generations_off(conn):
    # source: home-new-look-F.md §15 -- "the generation card with generations off"
    _generation(conn)
    db.set_meta(conn, "generations_enabled", "0")
    assert home_data.build_generation(library(conn), conn, NOW) is None


# -- 9: weekly ------------------------------------------------------------------------------


def test_weekly_minutes_rank_this_week_against_the_drawn_weeks(conn):
    # source: home-new-look-F.md §10 -- card 9, "Weekly minutes, 17 weeks"
    cover(conn, at(2, 1), at(3, 16, 12))
    cover(conn, at(3, 30, 12), at(6, 15, 12))       # one week wholly uncovered
    track(conn, "a")
    play(conn, "a", at(6, 10), minutes=20)
    play(conn, "a", at(6, 1), minutes=30)
    play(conn, "a", at(5, 25), minutes=10)
    data = home_data.build_weekly(library(conn), NOW)
    weeks = data["weeks"]
    assert len(weeks) == 17 and weeks[-1] == {"start": date(2026, 6, 8), "end": TODAY, "minutes": 20.0}
    drawn = [w for w in weeks if w["minutes"] is not None]
    assert (len(drawn), data["of"], data["rank"], data["this"]) == (15, 15, 2, 20.0)
    assert data["average"] == pytest.approx(40 / 14)
    assert data["change"] == pytest.approx(20 / (40 / 14) - 1)
    assert data["gaps"] == [(date(2026, 3, 16), date(2026, 3, 30))]


# -- 10, 17 and the biggest day ----------------------------------------------------------


def test_songs_played_exactly_once_count_songs_not_tracks(conn):
    # source: home-new-look-F.md §10 -- card 10
    for ident in "abcd":
        track(conn, ident)
    make_group(conn, ["a", "b"])
    for ident in "abc":
        play(conn, ident, at(6, 1))
    play(conn, "d", at(6, 1), minutes=0.25)
    assert home_data.build_once(library(conn)) == {"songs": 1}


@pytest.mark.parametrize("first, second, shows", [(25, 22, True), (25, 23, False), (24, 1, False)])
def test_the_top_song_needs_25_plays_and_a_lead_of_three(conn, first, second, shows):
    # source: characterization
    track(conn, "a")
    track(conn, "b")
    for ident, n in (("a", first), ("b", second)):
        for i in range(n):
            play(conn, ident, at(6, 1, i % 23, i % 59))
    expected = {"id": "a", "name": "A", "plays": first} if shows else None
    assert home_data.build_top_song(library(conn)) == expected


@pytest.mark.parametrize("minutes, shows", [(179, False), (180, True)])
def test_the_biggest_day_needs_three_hours(conn, minutes, shows):
    # source: characterization
    track(conn, "a")
    play(conn, "a", at(6, 1, 12), minutes=minutes)
    expected = {"day": date(2026, 6, 1), "minutes": minutes} if shows else None
    assert home_data.build_biggest_day(library(conn)) == expected


# -- 11, 12: the rank lines --------------------------------------------------------------


def test_rank_lines_follow_the_running_totals_and_the_first_to_reach_one_ranks_higher(conn):
    # source: home-new-look-F.md §10, §15 -- card 11, "the ranking ones with a tie"
    cover_all(conn)
    for ident in ("p", "q"):
        track(conn, ident, [ident])
    play(conn, "p", at(5, 20, 1), minutes=5)
    play(conn, "q", at(5, 21, 1), minutes=8)
    play(conn, "p", at(5, 22, 1), minutes=3)        # 8 each: q reached 8 first
    data = home_data.build_ranks(library(conn), NOW, "artist")
    assert (data["kind"], data["first"], data["others"], data["gaps"]) == (
        "artist", date(2026, 5, 17), [], [])
    q, p = data["top"]
    assert (q["id"], p["id"]) == ("q", "p")
    assert (q["name"], q["total"], q["best"], q["days"]) == ("Artist q", 8.0, 1, 26)
    assert q["ranks"][:6] == [None, None, None, None, 1, 1]
    assert p["ranks"][3:6] == [1, 2, 2]
    assert q["picture"] == "https://i.scdn.co/image/al-q"


def test_the_song_ranks_name_songs_and_their_covers(conn):
    # source: home-new-look-F.md §10 -- card 12
    cover_all(conn)
    track(conn, "p")
    play(conn, "p", at(6, 1), minutes=5)
    data = home_data.build_ranks(library(conn), NOW, "song")
    assert [(e["id"], e["name"], e["picture"]) for e in data["top"]] == [
        ("p", "P", "https://i.scdn.co/image/al-p")]


# -- 13: sessions -----------------------------------------------------------------------------


def test_sessions_break_after_twenty_minutes_and_bucket_by_length(conn):
    # source: home-new-look-F.md §10 -- card 13
    cover_all(conn)
    track(conn, "a")
    play(conn, "a", at(6, 1, 10, 10), minutes=10)     # 10:00-10:10
    play(conn, "a", at(6, 1, 10, 40), minutes=10)     # starts 10:30: twenty minutes on, same
    play(conn, "a", at(6, 1, 11, 11), minutes=10)     # starts 11:01: 21 minutes on, new
    data = home_data.build_sessions(library(conn), NOW)
    utc = lambda *a: datetime(2026, *a, tzinfo=timezone.utc)
    assert data["sessions"] == [
        {"minutes": 20.0, "bucket": 1, "day": date(2026, 6, 1), "from": utc(6, 1, 10, 0),
         "to": utc(6, 1, 10, 40)},
        {"minutes": 10.0, "bucket": 0, "day": date(2026, 6, 1), "from": utc(6, 1, 11, 1),
         "to": utc(6, 1, 11, 11)}]
    assert (data["counts"], data["minutes"], data["backfilled"]) == ([1, 1, 0, 0, 0, 0], 30.0, False)
    assert (data["first"], data["last"], data["gaps"]) == (date(2026, 5, 16), TODAY, [])


@pytest.mark.parametrize("minutes, bucket", [(14.9, 0), (15, 1), (30, 2), (60, 3), (120, 4), (180, 5)])
def test_a_session_bucket_starts_at_its_limit(minutes, bucket):
    # source: characterization
    assert home_data.session_bucket(minutes) == bucket


# -- 15: relative -----------------------------------------------------------------------------


@pytest.mark.parametrize("end, expected", [
    ((2026, 6, 8), (2026, 5, 1)), ((2026, 4, 30), (2025, 9, 1)), ((2026, 9, 1), (2026, 9, 1))])
def test_the_usual_starts_no_earlier_than_the_last_may_or_september(end, expected):
    # source: characterization
    clock = listening.Clock("UTC")
    assert home_data.base_cutoff(clock, clock.midnight(date(*end))) == clock.midnight(date(*expected))


def test_relative_listening_compares_each_hour_with_the_usual_day(conn):
    # source: home-new-look-F.md §10 -- card 15
    cover_all(conn)
    track(conn, "a")
    play(conn, "a", at(6, 10, 9, 14), minutes=14)       # this week, 9 am
    base_days = (listening.parse(at(6, 8, 12)) - listening.parse(at(5, 1))) / 86400
    play(conn, "a", at(5, 10, 9, 30), minutes=30)       # usual, 9 am
    play(conn, "a", at(5, 10, 20, 30), minutes=30)      # usual, 8 pm
    data = home_data.build_relative(library(conn), NOW)
    assert data["week"] == pytest.approx(2.0)
    assert data["usual"] == pytest.approx(60 / base_days)
    assert data["change"] == pytest.approx(2.0 / (60 / base_days) - 1)
    assert [h["hour"] for h in data["hours"]][:3] == [6, 7, 8] and data["hours"][-1]["hour"] == 5
    nine = next(h for h in data["hours"] if h["hour"] == 9)
    ratio = 2.0 / (60 / base_days)
    assert (nine["week"], nine["usual"]) == (pytest.approx(2.0), pytest.approx(30 / base_days))
    assert nine["diff"] == pytest.approx(2.0 - 30 / base_days * ratio)
    assert data["gaps"] == []


# -- 16: share --------------------------------------------------------------------------------


def test_the_share_tiers_this_week_against_twelve_earlier_weeks(conn):
    # source: home-new-look-F.md §10 -- card 16
    cover_all(conn)
    for i in range(20):
        track(conn, f"t{i:02d}", [f"n{i:02d}"])
        play(conn, f"t{i:02d}", at(6, 10, 1, i), minutes=21 if i == 0 else 1)
    play(conn, "t00", at(6, 1), minutes=5)
    data = home_data.build_share(library(conn), NOW)
    assert data["now"] == pytest.approx([21 / 40, 1 / 40, 3 / 40, 5 / 40, 10 / 40])
    assert data["artists"] == [1, 1, 3, 5, 10]
    assert data["usual"] == pytest.approx([1, 0, 0, 0, 0])
    assert data["gaps"] == []


# -- 72: rising lately ------------------------------------------------------------------------


def test_rising_lists_songs_scoring_higher_lately_than_all_time(conn, monkeypatch):
    # source: home-new-look-F.md §10 -- card 72
    cover_all(conn)
    songs = {}
    for ident in "abcde":
        track(conn, ident)
        songs[ident] = make_group(conn, [ident])["song"]
    values = {"a": (60, 70), "b": (60, 90), "c": (55, 56), "d": (49, 99), "e": (80, 80)}
    monkeypatch.setattr(scoring, "song_scores", lambda c, ids: {
        songs[k]: {"all_time": a, "recent": r} for k, (a, r) in values.items()})
    play(conn, "a", at(6, 1))
    play(conn, "a", at(1, 1))                        # older than 91 days
    data = home_data.build_rising(library(conn), conn, NOW)
    assert [s["id"] for s in data["songs"]] == ["b", "a", "c"]
    assert data["songs"][1] == {"id": "a", "name": "A", "picture": "https://i.scdn.co/image/al-a",
                                "all_time": 60, "recent": 70, "artist": "Artist ar-a",
                                "plays_90": 1, "plays": 2}
    assert data["songs"][0]["plays"] == 0 and data["songs"][0]["name"] == "B"


def test_fewer_than_three_rising_songs_is_no_card(conn, monkeypatch):
    # source: characterization
    for ident in "ab":
        track(conn, ident)
        make_group(conn, [ident])
    monkeypatch.setattr(scoring, "song_scores", lambda c, ids: {
        i: {"all_time": 60, "recent": 70} for i in ids})
    assert home_data.build_rising(library(conn), conn, NOW) is None


# -- 20: new against familiar -----------------------------------------------------------------


def test_new_against_familiar_splits_each_days_songs_by_first_play(conn):
    # source: home-new-look-F.md §10 -- card 20
    cover_all(conn)
    for ident in "abc":
        track(conn, ident)
    play(conn, "a", at(1, 1))                        # known before the window
    play(conn, "b", at(6, 1, 5))
    for ident in "abc":
        play(conn, ident, at(6, 3, 5))
    data = home_data.build_new_familiar(library(conn), conn, NOW)
    days = {d["day"]: d for d in data["days"]}
    assert len(data["days"]) == 30
    assert days[date(2026, 6, 3)] == {"day": date(2026, 6, 3), "first": 1, "found": 1, "known": 1,
                                      "covered": True}
    assert (days[date(2026, 6, 1)]["first"], data["new"], data["gaps"]) == (1, 2, [])


def test_new_against_familiar_needs_an_export_or_a_year(conn):
    # source: characterization
    conn.execute("INSERT INTO scrobble_poll (started_at, oldest_played) VALUES (?, ?)",
                 (at(6, 15, 12), at(4, 1)))
    assert home_data.build_new_familiar(library(conn), conn, NOW) is None
    conn.execute("UPDATE scrobble_poll SET oldest_played = ?", (at(4, 1, year=2025),))
    assert home_data.build_new_familiar(library(conn), conn, NOW) is not None


# -- 24: the clock ----------------------------------------------------------------------------


def test_the_clock_is_minutes_a_covered_day_by_month_and_hour(conn):
    # source: home-new-look-F.md §9.2, §10 -- "axes start at the account's own first month with data"
    cover(conn, at(7, 1, year=2025), at(8, 1, year=2025))
    cover(conn, at(9, 1, year=2025), at(6, 15, 12))
    track(conn, "a")
    play(conn, "a", at(7, 10, 6, 31, year=2025), minutes=31)
    data = home_data.build_clock(library(conn), NOW)
    months = data["months"]
    assert [m["month"] for m in (months[0], months[-1])] == [date(2025, 7, 1), date(2026, 6, 1)]
    assert len(months) == 12 and months[0]["hours"][0] == pytest.approx(1.0)
    assert months[0]["hours"][1] == 0 and months[1]["hours"] is None
    assert data["gaps"] == [(date(2025, 8, 1), date(2025, 8, 31))]


def test_under_twelve_months_there_is_no_clock(conn):
    # source: characterization
    cover_all(conn)
    track(conn, "a")
    play(conn, "a", at(8, 1, 5, year=2025))
    assert home_data.build_clock(library(conn), NOW) is None


# -- today before its first poll, and part-covered days (owner, F's verify) ------------------


def _early(conn, last_poll, now):
    """Covered from 2024 to `last_poll`, one play yesterday, read at `now`."""
    cover(conn, at(1, 1, year=2024), last_poll)
    track(conn, "a")
    play(conn, "a", at(6, 14, 10), minutes=30)
    return library(conn), listening.parse(now)


def test_today_is_not_missing_before_its_first_poll(conn):
    # source: owner, F's verify -- after midnight every day card said today had no data until the
    # poller's first read of the day
    lib, now = _early(conn, at(6, 14, 23, 30), at(6, 15, 0, 50))
    assert [r["covered"] for r in home_data.build_strips(lib, now)["rows"]] == [True] * 7
    cells = {c["day"]: c["state"] for c in home_data.build_album_grid(lib, now)["cells"]}
    assert (cells[TODAY], cells[date(2026, 6, 14)]) == ("quiet", "album")
    assert home_data.build_ranks(lib, now, "artist")["top"][0]["ranks"][-2:] == [1, 1]
    assert home_data.build_year_wheel(lib, now)["days"][-1]["minutes"] == 0


def test_today_is_missing_once_the_poller_has_been_silent_for_a_day(conn):
    # source: home-new-look-F.md §9.4 -- "A gap is 24 hours or more"
    lib, now = _early(conn, at(6, 14, 11), at(6, 15, 11, 30))
    rows = home_data.build_strips(lib, now)["rows"]
    assert [r["covered"] for r in rows[:2]] == [False, True]
    assert home_data.build_ranks(lib, now, "artist")["top"][0]["ranks"][-2:] == [1, None]
    assert home_data.build_ranks(lib, now, "artist")["gaps"] == [(TODAY, TODAY)]


def test_a_past_day_with_no_data_is_missing_however_recent(conn):
    # source: home-new-look-F.md §9.4 -- "missing data is never drawn as zero"
    lib, now = _early(conn, at(6, 13, 23), at(6, 15, 0, 30))
    assert [r["covered"] for r in home_data.build_strips(lib, now)["rows"]][:3] == [False, False, True]


@pytest.mark.parametrize("start, end, marked", [
    (at(6, 5, 11), at(6, 6, 13), []),                                                  # 26 h, no whole day
    (at(6, 5, 11), at(6, 7, 13), [(date(2026, 6, 6), date(2026, 6, 6))]),
    (at(6, 5), at(6, 7), [(date(2026, 6, 5), date(2026, 6, 6))])])
def test_a_day_axis_marks_only_the_days_a_gap_covers_whole(conn, start, end, marked):
    # source: owner, F's verify -- the mark sat over the bars of part-covered days
    cover(conn, at(1, 1, year=2024), start)
    cover(conn, end, at(6, 15, 12))
    track(conn, "a")
    play(conn, "a", at(6, 1), minutes=5)
    lib = library(conn)
    for data in (home_data.build_ranks(lib, NOW, "artist"), home_data.build_year_wheel(lib, NOW),
                 home_data.build_new_familiar(lib, conn, NOW)):
        assert data["gaps"] == marked
    # A card with no axis still says its total is short.
    assert len(home_data.build_minutes_year(lib, NOW)["gaps"]) == 1


@pytest.mark.parametrize("hours, shows", [(4.8 * 24, False), (5 * 24, True)])
def test_the_weekly_card_needs_this_week(conn, hours, shows):
    # source: owner, F's verify -- an uncovered week read "0m this week"
    end = datetime.fromtimestamp(NOW - 7 * 86400 + hours * 3600, timezone.utc)
    cover(conn, at(1, 1, year=2024), end.strftime("%Y-%m-%dT%H:%M:%SZ"))
    assert (home_data.build_weekly(library(conn), NOW) is not None) is shows


def test_the_clock_has_no_gap_before_the_first_data(conn):
    # source: owner, F's verify -- "No data, Feb 1 to 11" named the days before the account's history
    cover(conn, at(2, 12, year=2025), at(6, 15, 12))
    track(conn, "a")
    play(conn, "a", at(2, 12, 5, year=2025))
    data = home_data.build_clock(library(conn), NOW)
    assert data["months"][0]["month"] == date(2025, 2, 1) and data["gaps"] == []


# -- limits and tie-breaks ---------------------------------------------------------------------


def test_the_hero_uses_the_window_as_it_is_at_exactly_four_current_days(conn):
    # source: home-new-look-F.md §9.4 -- "when it has under 4 current days"
    cover(conn, at(5, 1), at(6, 8))
    cover(conn, at(6, 11, 12), at(6, 15, 12))
    play(conn, track(conn, "a"), at(6, 12))
    assert hero(conn)["backfilled"] is False


def test_the_cover_cloud_is_five_different_albums(conn):
    # source: home-new-look-F.md §10 -- "a cover cloud for an artist with no photo"
    cover_all(conn)
    _plays(conn, [(f"t{i}", ["X"], f"L{i}", 20 - i) for i in range(7)] + [("y", ["Y"], "LY", 1)])
    conn.execute("UPDATE album SET name = 'album l0' WHERE album_id = 'L1'")     # a second edition
    assert [c["name"] for c in hero(conn)["cloud"]] == [f"Album L{i}" for i in (0, 2, 3, 4, 5)]


def test_the_pages_colours_come_from_the_album_even_with_a_photo(conn):
    # source: home-new-look-F.md §6.4 -- "home's colours" are the top item's album's
    cover_all(conn)
    _plays(conn, [("a", ["X"], "AX", 9)])
    conn.execute("UPDATE artist SET image_url = 'https://i.scdn.co/image/face' WHERE artist_id = 'X'")
    assert hero(conn)["palette_cover"] == "https://i.scdn.co/image/AX"


def test_the_grid_needs_ten_minutes_and_its_footer_goes_by_plays(conn):
    # source: characterization
    cover_all(conn)
    track(conn, "a", album="A")
    track(conn, "b", album="B")
    play(conn, "a", at(6, 8, 10), minutes=10)
    play(conn, "a", at(6, 9, 10), minutes=9.9)
    play(conn, "a", at(6, 10, 10), minutes=10)
    for i in range(4):
        play(conn, "b", at(6, 11, 10 + i), minutes=5)
    data = home_data.build_album_grid(library(conn), NOW)
    states = {c["day"].day: c["state"] for c in data["cells"] if c["day"].month == 6}
    assert (states[8], states[9]) == ("album", "quiet")
    assert [(f["id"], f["days"], f["plays"]) for f in data["footer"]] == [("B", 1, 4), ("A", 2, 3)]


def test_the_generation_lists_fourteen_songs(conn):
    # source: characterization
    _generation(conn)
    for i in range(15):
        play(conn, track(conn, f"s{i:02d}"), at(6, 6, 1, i))
    assert len(home_data.build_generation(library(conn), conn, NOW)["songs"]) == 14


@pytest.mark.parametrize("last_day, listed", [(30, ["old"]), (29, [])])
def test_an_outsider_needs_fourteen_days_in_the_top_five(conn, last_day, listed):
    # source: characterization
    cover_all(conn)
    play(conn, track(conn, "old", ["old"]), at(5, 17, 5), minutes=5)     # in the top 5 from May 17
    for i in range(5):
        # The fifth of these pushes it out the day after `last_day`.
        when = at(5, 18, 5) if i < 4 else listening.parse(at(5, last_day, 5)) + 86400
        if i == 4:
            when = datetime.fromtimestamp(when, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        play(conn, track(conn, f"n{i}", [f"n{i}"]), when, minutes=50)
    data = home_data.build_ranks(library(conn), NOW, "artist")
    assert [e["id"] for e in data["others"]] == listed


def test_a_missing_day_has_no_rank(conn):
    # source: home-new-look-F.md §9.4 -- "missing data is never drawn as zero"
    cover(conn, at(5, 1), at(6, 1))
    cover(conn, at(6, 3), at(6, 15, 12))
    play(conn, track(conn, "a"), at(5, 30), minutes=5)
    ranks = home_data.build_ranks(library(conn), NOW, "artist")["top"][0]["ranks"]
    assert ranks[14:18] == [1, None, None, 1]           # May 31 to June 3


def test_a_session_ends_with_its_latest_play_not_its_last(conn):
    # source: characterization -- two devices can overlap
    cover_all(conn)
    track(conn, "a")
    play(conn, "a", at(6, 1, 11), minutes=60)           # 10:00 to 11:00
    play(conn, "a", at(6, 1, 10, 20), minutes=10)       # inside it
    play(conn, "a", at(6, 1, 11, 20), minutes=5)        # 15 minutes after the long one
    assert len(home_data.build_sessions(library(conn), NOW)["sessions"]) == 1


@pytest.mark.parametrize("day, shows", [(14, False), (15, True)])
def test_relative_listening_needs_a_week_of_usual(conn, day, shows):
    # source: characterization -- the usual starts at May 1 at the earliest here
    cover_all(conn)
    play(conn, track(conn, "a"), at(5, 2, 10))
    now = listening.parse(at(5, day, 12))
    assert (home_data.build_relative(library(conn), now) is not None) is shows


def test_a_tier_rounds_its_artists_up_and_the_usual_reaches_twelve_weeks_back(conn):
    # source: home-new-look-F.md §10 -- card 16
    cover_all(conn)
    for i in range(21):
        play(conn, track(conn, f"t{i:02d}", [f"n{i:02d}"]), at(6, 10, 1, i), minutes=1)
    week = 7 * 86400
    for n, back in ((2, 13), (1, 14)):      # inside the oldest usual week, and just before it
        stamp = datetime.fromtimestamp(NOW - back * week + 86400, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        for i in range(n):
            play(conn, f"t{i:02d}", stamp, minutes=1)
    data = home_data.build_share(library(conn), NOW)
    assert data["artists"] == [2, 1, 3, 5, 10]
    assert data["usual"] == pytest.approx([0.5, 0, 0, 0, 0.5])     # of two artists, one is every tier's


def test_rising_lists_eight_from_a_score_of_fifty_and_counts_thirty_second_plays(conn, monkeypatch):
    # source: characterization; home-new-look-F.md §8 for the plays
    songs = [make_group(conn, [track(conn, f"t{i}")])["song"] for i in range(9)]
    monkeypatch.setattr(scoring, "song_scores", lambda c, ids: {
        s: {"all_time": 50, "recent": 60 + i} for i, s in enumerate(songs)})
    play(conn, "t8", at(6, 1))
    play(conn, "t8", at(6, 2), minutes=0.25)
    found = home_data.build_rising(library(conn), conn, NOW)["songs"]
    assert [s["id"] for s in found] == [f"t{i}" for i in range(8, 0, -1)]
    assert (found[0]["plays_90"], found[0]["plays"]) == (1, 1)


def test_new_against_familiar_wants_a_full_year_of_scrobbles(conn):
    # source: home-new-look-F.md, implementation departures -- "an import or 365 covered days"
    conn.execute("INSERT INTO scrobble_poll (started_at, oldest_played) VALUES (?, ?)",
                 (at(6, 15, 12), at(6, 20, year=2025)))
    assert home_data.build_new_familiar(library(conn), conn, NOW) is None


def test_a_songs_first_play_is_its_first_of_thirty_seconds(conn):
    # source: home-new-look-F.md §8 -- "A play counts from 30 seconds"
    cover_all(conn)
    track(conn, "a")
    play(conn, "a", at(1, 1), minutes=0.25)
    play(conn, "a", at(6, 3))
    assert home_data.build_new_familiar(library(conn), conn, NOW)["new"] == 1
