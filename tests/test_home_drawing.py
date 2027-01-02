"""home_view.py's drawings, each from plain data worked by hand (docs/specs/home-new-look-F.md
§9.4, §10, §15): what a card marks, where, and what its hover says."""

import re
from datetime import date, datetime, timedelta, timezone

import pytest

import home_data
import home_view

TODAY = date(2026, 6, 15)


def of(view, kind):
    return [m for m in view["svg"]["marks"] if m["t"] == kind]


def texts(view):
    return [m["s"] for m in of(view, "text")]


def by_class(view, name):
    return [m for m in view["svg"]["marks"] if m.get("c", "").split(" ")[0] == name]


def tips(marks):
    return [m["tip"] for m in marks if m.get("tip")]


# -- dates ------------------------------------------------------------------------------


@pytest.mark.parametrize("a, b, plain, with_years", [
    (date(2020, 2, 1), date(2020, 2, 11), "Feb 1 to 11", "Feb 1 to 11, 2020"),
    (date(2020, 2, 1), date(2020, 2, 1), "Feb 1", "Feb 1, 2020"),
    (date(2020, 2, 1), date(2020, 3, 2), "Feb 1 to Mar 2", "Feb 1 to Mar 2, 2020"),
    (date(2020, 12, 30), date(2021, 1, 2), "Dec 30, 2020 to Jan 2, 2021", "Dec 30, 2020 to Jan 2, 2021")])
def test_a_range_carries_its_year_when_asked_or_when_it_crosses_one(a, b, plain, with_years):
    # source: owner, F's verify -- the clock card's gap named days six years back with no year
    assert (home_view.date_range(a, b), home_view.date_range(a, b, years=True)) == (plain, with_years)


# -- 1, 2, 3 ----------------------------------------------------------------------------


def _item(name, minutes, plays):
    return {"name": name, "minutes": minutes, "plays": plays, "picture": None, "album_cover": None}


def _hero(**more):
    return {"kind": "artist", "top": _item("X", 100, 7), "lead": 2.04, "cloud": [], "playlists": [],
            "tops": {"artist": [_item("X", 100, 7), _item("Y", 50, 30)], "album": [_item("Al", 9, 1)],
                     "song": []},
            "backfilled": False, "first": date(2026, 6, 8), "last": TODAY, **more}


def test_the_hero_lists_minutes_with_bars_against_the_first(conn):
    # source: home-new-look-F.md §10 -- "three tiles" and a top-5 list by minutes
    view = home_view.view_hero(_hero(), None)
    listed = view["lists"]["artist"]
    assert [(r["name"], r["value"], r["width"]) for r in listed["rows"]] == [("X", "100", 100), ("Y", "50", 50)]
    assert listed["subtitle"] == "Past 7 days · minutes"
    assert [(t["kind"], t["value"]) for t in view["tiles"]] == [("album", "9 min")]
    assert view["lead"] == "2.0× the average of your next four artists"
    assert (view["minutes"], view["plays"], view["plays_word"]) == ("100", "7", "plays")


@pytest.mark.parametrize("backfilled, stop, label", [
    (False, None, "Your top artist, past 7 days"),
    (False, date(2026, 6, 12), "Your top artist, past 7 days · through Jun 12"),
    (True, date(2026, 6, 12), "Your top artist, Jun 8 to 15")])
def test_the_hero_says_through_only_when_its_dates_do_not_already(backfilled, stop, label):
    # source: home-new-look-F.md §9.4 -- "Through [date] appears only from the poller's state"
    assert home_view.view_hero(_hero(backfilled=backfilled), stop)["label"] == label


@pytest.mark.parametrize("stop, chip, neutral", [
    (None, "1hr 5min", False), (date(2026, 6, 12), "Through Jun 12", True)])
def test_the_week_chip_is_neutral_while_the_poller_is_stopped(stop, chip, neutral):
    # source: home-new-look-F.md §9.4 -- "Through [date]"
    data = {"minutes": 65, "backfilled": False, "first": TODAY, "last": TODAY, "gaps": []}
    view = home_view.view_minutes_week(data, stop)
    assert (view["chip"], view["neutral"], view["gap"]) == (chip, neutral, None)


# -- 4: the strips ----------------------------------------------------------------------


def test_a_strips_cell_is_stronger_for_more_minutes_and_a_missing_row_says_so():
    # source: home-new-look-F.md §9.4, §10 -- card 4
    hours = [0, 30, 60, 90] + [None] * 20
    rows = [{"day": TODAY - timedelta(days=i), "today": i == 0, "hours": hours if i == 0 else [None] * 24,
             "top_artist": "X" if i == 0 else None, "total": 180 if i == 0 else 0, "covered": i == 0}
            for i in range(7)]
    drawing = home_view.view_strips({"rows": rows}, 828)
    cells = [m for m in drawing["marks"] if m["t"] == "rect"]
    assert [(m["c"], m["o"]) for m in cells] == [
        ("f-empty", 1), ("f-accent", 0.56), ("f-accent", 1.0), ("f-accent", 1.0)]
    assert cells[1]["tip"] == "Mon, 1 am\nMinutes\t30"
    assert tips(m for m in drawing["marks"] if m["t"] == "icon")[0] == "No data\nJun 14"
    assert len([m for m in drawing["marks"] if m["t"] == "icon"]) == 6
    assert [m["tip"] for m in drawing["marks"] if m.get("s") == "180 min"] == ["Jun 15\nTop artist\tX"]


# -- 6, 7 -------------------------------------------------------------------------------


def test_the_album_grid_draws_each_state_its_own_way():
    # source: home-new-look-F.md §9.4, §10 -- card 6
    cells = [{"day": TODAY, "state": "album", "album": "A", "minutes": 12, "name": "Al", "picture": "u"},
             {"day": TODAY, "state": "quiet", "album": None, "minutes": 0},
             {"day": TODAY, "state": "gap", "album": None, "minutes": 0},
             {"day": TODAY, "state": "future", "album": None, "minutes": 0}]
    view = home_view.view_album_grid({"cells": cells, "footer": []},
                                     {"u": {"edge_light": False, "edge_dark": True}})
    assert [(m["t"], m["x"]) for m in view["svg"]["marks"]] == [
        ("image", 0), ("rect", 0.4), ("rect", 56), ("icon", 131)]
    assert view["svg"]["marks"][1]["c"] == "cvd"            # the edge blends into the dark card only


def test_the_year_wheel_scales_to_its_third_highest_day_and_marks_its_gaps():
    # source: characterization
    days = [{"day": TODAY - timedelta(days=364 - i), "minutes": 0} for i in range(365)]
    for i, minutes in ((10, 1000), (100, 500), (200, 100), (300, 50)):
        days[i]["minutes"] = minutes
    data = {"days": days, "today": TODAY, "total": 1650, "gaps": [(date(2026, 2, 1), date(2026, 2, 3))]}
    view = home_view.view_year_wheel(data)
    length = {m["tip"].split("\t")[1]: ((m["x1"] - m["x2"]) ** 2 + (m["y1"] - m["y2"]) ** 2) ** 0.5
              for m in by_class(view, "s-accent")}
    assert length["1,000"] == pytest.approx(length["100"], abs=0.3)
    assert length["50"] == pytest.approx(length["100"] / 2, abs=0.3)
    assert tips(of(view, "icon")) == ["No data\nFeb 1 to 3"]


# -- 9: weekly --------------------------------------------------------------------------


def test_the_weekly_bars_leave_a_missing_week_blank_and_marked():
    # source: home-new-look-F.md §9.4 -- "missing data is never drawn as zero"
    weeks = [{"start": TODAY - timedelta(days=7 * i + 6), "end": TODAY - timedelta(days=7 * i),
              "minutes": m} for i, m in ((3, 60), (2, None), (1, 180), (0, 240))]
    view = home_view.view_weekly({"weeks": weeks, "this": 240, "average": 120, "change": 1.0,
                                  "rank": 1, "of": 3, "gaps": []})
    bars = [m for m in of(view, "rect") if m.get("passive")]
    assert [m["h"] for m in bars] == [54, 162, 216] and [m["c"] for m in bars][-1] == "f-brand"
    assert tips(of(view, "icon")) == ["No data\nMay 26 to Jun 1"]
    assert "4h this week · busiest of 3" in texts(view) and "+100%" in texts(view)


# -- 11, 12: ranks ----------------------------------------------------------------------


def _line(name, ranks, total=10, days=20):
    return {"name": name, "ranks": ranks, "total": total, "days": days, "best": 1, "id": name, "picture": None}


def _ranks():
    first = [1] * 10 + [None] * 2 + [1] * 18
    second = [None] * 5 + [2] * 5 + [None] * 2 + [2] * 18
    return {"kind": "artist", "first": date(2026, 5, 17), "top": [_line("P", first), _line("Q", second, 5)],
            "others": [_line("Out", [3] * 30)], "gaps": [(date(2026, 5, 27), date(2026, 5, 28))]}


def test_the_wide_rank_lines_break_at_a_gap_and_mark_it():
    # source: home-new-look-F.md §9.4, §10 -- cards 11 and 12
    view = home_view.view_ranks(_ranks(), "artist", 828)
    paths = of(view, "path")
    assert [m["c"] for m in paths] == ["s-six rank", "s-p2 rank", "s-p2 rank", "s-p1 rank", "s-p1 rank"]
    assert paths[0]["dash"] and paths[-1]["dash"] is None
    assert paths[-1]["tip"] == "P\nMinutes\t10\nDays in the top 5\t20"
    icon, = of(view, "icon")
    assert icon["tip"] == "No data\nMay 27 to 28"
    assert icon["x"] + 7 == pytest.approx(624 * 10.5 / 29, abs=0.2)     # over days 10 and 11
    assert {"P", "Q", "May 17", "Today"} <= set(texts(view)) and "Out" not in texts(view)


def test_the_narrow_rank_lines_are_the_final_five_at_the_days_they_change():
    # source: home-new-look-F.md §10 -- the narrow variant
    assert home_view._columns(_ranks()) == [0, 5, 10, 12, 29]
    view = home_view.view_ranks(_ranks(), "artist", 388)
    assert not of(view, "icon") and not by_class(view, "s-six")
    assert len(by_class(view, "s-p1")) == 2


# -- 13: sessions -----------------------------------------------------------------------


def test_sessions_fill_rows_in_order_with_their_times_in_the_hover():
    # source: home-new-look-F.md §10 -- card 13
    def session(minutes, hour):
        start = datetime(2026, 6, 1, hour, tzinfo=timezone.utc)
        return {"minutes": minutes, "bucket": home_data.session_bucket(minutes), "day": date(2026, 6, 1),
                "from": start, "to": start + timedelta(minutes=minutes)}
    data = {"sessions": [session(60, 9), session(20, 13), session(100, 20)], "minutes": 180,
            "counts": [0, 1, 0, 2, 0, 0], "backfilled": False, "gaps": [], "first": TODAY, "last": TODAY}
    view = home_view.view_sessions(data)
    drawn = [m for m in of(view, "rect") if m.get("tip")]
    assert [m["tip"] for m in drawn] == [
        "1hr\nJun 1, 9:00 am to 10:00 am", "20min\nJun 1, 1:00 pm to 1:20 pm",
        "1hr 40min\nJun 1, 8:00 pm to 9:40 pm"]
    assert [m["c"] for m in drawn] == ["f-s3", "f-s1", "f-s3"]
    assert view["subtitle"] == "3 sessions, 3 hours"
    assert "1–2h · 2" in texts(view)


# -- 15, 16 -----------------------------------------------------------------------------


def test_relative_bars_rise_for_more_than_usual_and_hang_for_less():
    # source: home-new-look-F.md §10 -- card 15
    diffs = {6: 10, 7: -5, 8: 0}
    hours = [{"hour": h, "diff": diffs.get(h, 0), "week": 12, "usual": 3} for h in home_data.HOUR_ORDER]
    view = home_view.view_relative({"change": -0.25, "hours": hours, "week": 90, "usual": 120, "gaps": []})
    up, down, flat = [m for m in of(view, "rect") if m.get("passive")][:3]
    mid = 112
    assert (up["c"], up["y"] + up["h"], up["h"]) == ("f-brand", mid, 83)
    assert (down["c"], down["y"], down["h"]) == ("f-secondary", mid, 41.5)
    assert (flat["c"], flat["h"]) == ("f-track", 3)
    assert "−25%" in texts(view)
    assert tips(of(view, "rect"))[0] == "6 am to 7 am\nThis week\t12 min a day\nUsual\t3 min a day"


def test_the_share_rings_draw_a_tier_each_and_skip_an_empty_one():
    # source: home-new-look-F.md §10 -- card 16
    view = home_view.view_share({"now": [0.6, 0.2, 0.1, 0.1, 0.0], "usual": [0.4, 0.3, 0.2, 0.05, 0.05],
                                 "artists": [1, 1, 3, 5, 10], "gaps": []})
    rings = of(view, "path")
    assert [m["c"] for m in rings] == [f"s-t{i}" for i in (0, 1, 2, 3, 0, 1, 2, 3, 4)]
    # Over half the ring needs the large arc, or it is drawn the short way round.
    assert " 0 1 1 " in rings[0]["d"] and " 0 0 1 " in rings[1]["d"]
    assert rings[0]["tip"] == "top 5%\nThis week\t60%\nUsual week\t40%\nArtists\t1"
    assert "60% · 40%" in texts(view)


# -- 72, 20 -----------------------------------------------------------------------------


def test_a_rising_row_has_both_scores_and_its_plays_in_the_hover():
    # source: home-new-look-F.md §10 -- card 72
    song = {"id": "t", "name": "Song - Live", "picture": None, "all_time": 60.4, "recent": 71.6,
            "artist": "X", "plays_90": 4, "plays": 1200}
    view = home_view.view_rising({"songs": [song]}, {})
    assert ["Song", "60 all time", "72 lately"] == texts(view)[-3:]
    assert tips(of(view, "rect"))[0] == ("Song - Live\nX\nAll time\t60\nLately\t72\nPlays in 3 months\t4"
                                         "\nAll plays\t1,200")


def test_new_against_familiar_stacks_each_day_and_marks_a_gap():
    # source: home-new-look-F.md §9.4, §10 -- card 20
    first = date(2026, 5, 17)
    days = [{"day": first + timedelta(days=i), "first": 0, "found": 0, "known": 0, "covered": True}
            for i in range(30)]
    days[0].update(first=1, found=2, known=1)
    view = home_view.view_new_familiar({"days": days, "new": 1, "gaps": [(first + timedelta(days=3),
                                                                          first + timedelta(days=4))]})
    stack, = of(view, "clip")
    assert [(m["c"], m["h"]) for m in stack["items"]] == [("f-n2", 44), ("f-n1", 88), ("f-n0", 44)]
    icon, = of(view, "icon")
    assert icon["tip"] == "No data\nMay 20 to 21"
    assert icon["x"] + 7 == pytest.approx(4 * 388 / 30, abs=0.1)        # the middle of days 3 and 4
    assert view["subtitle"] == "Past 30 days · 1 song heard for the first time"


# -- 24: the clock ----------------------------------------------------------------------


def _months(n, start=(2025, 1)):
    out, month = [], date(*start, 1)
    for _ in range(n):
        out.append({"month": month, "hours": [6.0] + [0] * 23})
        month = (month + timedelta(days=32)).replace(day=1)
    return out


@pytest.mark.parametrize("tall", [False, True])
def test_the_clock_marks_each_summer_from_may_to_september(tall):
    # source: home-new-look-F.md §10 -- card 24
    view = home_view.view_clock({"months": _months(18), "gaps": []}, tall)
    # 2025 has the whole summer; 2026 is drawn to June, so May and June of it.
    bars = sorted(max(m["w"], m["h"]) for m in of(view, "rect") if m.get("o") == 0.22)
    size = 238 / 24 if not tall else (388 - 34) / 24
    assert bars == [pytest.approx(2 * size, abs=0.1), pytest.approx(4 * size, abs=0.1)]
    cells = [m for m in of(view, "rect") if m.get("tip")]
    assert len(cells) == 18 and cells[0]["tip"] == "Jan 2025 · 6 am\nAvg\t6.0 min"
    assert {"2025", "2026"} <= set(texts(view))


def test_the_tall_clock_keeps_the_last_four_years():
    # source: home-new-look-F.md §10 -- the narrow variant
    view = home_view.view_clock({"months": _months(60, (2021, 7)), "gaps": []}, True)
    assert view["svg"]["summary"].endswith("since Jul 2022.")


def test_the_clocks_gap_names_the_year():
    # source: owner, F's verify -- the clock card's gap named days six years back with no year
    view = home_view.view_clock({"months": _months(12), "gaps": [(date(2025, 2, 1), date(2025, 2, 9))]}, False)
    assert view["gap"] == "No data\nFeb 1 to 9, 2025"


def test_no_mark_is_drawn_with_a_hard_coded_colour():
    # source: home-new-look-F.md §4 -- "every colour is a CSS custom property with a value per theme"
    drawing = str(home_view.view_share({"now": [0.2] * 5, "usual": [0.2] * 5, "artists": [1] * 5, "gaps": []}))
    assert not re.search(r"#[0-9A-Fa-f]{6}", drawing)


# -- 8: the generation ------------------------------------------------------------------


def test_the_generation_draws_a_dot_a_play():
    # source: home-new-look-F.md §10 -- card 8, "Plays per song in the current generation"
    songs = [{"id": "a", "name": "A very long song name indeed", "plays": 4, "artist": "X"},
             {"id": "b", "name": "B", "plays": 1, "artist": "Y"}]
    view = home_view.view_generation({"name": "v2.0.0", "songs": songs, "since": date(2026, 6, 1), "gaps": []})
    dots = of(view, "circle")
    assert [(m["x"], m["y"]) for m in dots] == [(130, 9), (188, 9), (246, 9), (304, 9), (130, 27)]
    assert texts(view) == ["A very long song…", "4", "B", "1"]
    assert tips(of(view, "rect"))[1] == "B\nY\nPlays in v2.0.0\t1\nSince\tJun 1"


# -- G1a's spotlights and cards (home-rest-G1.md §8, §14) ---------------------------------


def _row(name, n, total, share, lift=2.0):
    return {"id": name, "name": name, "artist": f"by {name}", "picture": None, "n": n, "total": total,
            "share": share, "lift": lift, "hours": [0] * 24}


def _odd(night=1):
    """Two songs in the morning, the second the one that leans hardest, one in the afternoon."""
    return {"parts": [[_row("m1", 10, 20, 0.5), _row("m2", 24, 30, 0.8, 3.2)], [_row("a1", 9, 20, 0.45)], [],
                      [_row("n1", 9, 20, 0.45)] * night],
            "base": [0.25, 0.2, 0.3, 0.25], "best": (0, 1), "morning": 0.25, "gaps": []}


def _marks(chart, name):
    return [m for m in chart["marks"] if m.get("c", "").split(" ")[0] == name]


def _numbers(chart):
    """{number: (x, y)} of a spotlight's markers."""
    dots = _marks(chart, "f-ink")
    centres = [(m["x"], m["y"]) for m in dots if m["t"] == "circle"]
    return dict(zip([int(m["s"]) for m in _marks(chart, "f-marker")], centres))


@pytest.mark.parametrize("width, height", [(1158, 470), (808, 328), (392, 48 * 4 + 58 * 4 + 22 * 3)])
def test_the_odd_hours_spotlight_draws_every_part_at_each_width(width, height):
    # source: home-rest-G1.md §8.3 -- 1,158 by 470, the same shape at 808 for 2 across, a phone with the parts stacked
    chart = home_view.view_odd_spot(_odd(), {}, width, ["share", "best", "night"])
    assert (chart["w"], chart["h"]) == (width, height)
    words = [m["s"] for m in chart["marks"] if m["t"] == "text"]
    for part, _, _, _ in home_data.PARTS:
        assert words.count(part) == 1
    assert [w for w in words if w in ("m1", "m2", "a1", "n1")] == ["m1", "m2", "a1", "n1"]
    of_plays = "of plays" if width == 808 else "of your plays"
    assert [w for w in words if w.endswith("plays")] == [f"{n}% {of_plays}" for n in (25, 20, 30, 25)]
    # Marker 1 is clear of the hours at the left, which it covered at 808.
    hours = next(m for m in chart["marks"] if m.get("s") == home_data.PARTS[0][1])
    x, y = _numbers(chart)[1]
    assert x - 12 > hours["x"] + 85 or y + 12 < hours["y"] - 9
    bars = [(e["w"], f["w"]) for e, f in zip(_marks(chart, "f-empty"), [
        m for m in _marks(chart, "f-brand") if m["t"] == "rect" and m["h"] == 7])]
    assert [round(f / e, 2) for e, f in bars] == [0.5, 0.8, 0.45, 0.45]
    assert tips(chart["marks"])[1].split("\n")[0].startswith("m2")


@pytest.mark.parametrize("draw", [
    lambda d: home_view.view_odd_spot(d, {}, 1158, []), lambda d: home_view.view_odd_spot(d, {}, 392, []),
    lambda d: home_view.view_odd_all(d, {}, "wide")["svg"], lambda d: home_view.view_odd_all(d, {}, "narrow")["svg"],
    lambda d: home_view.view_odd_all(d, {}, "tall")["svg"]])
def test_an_odd_hours_song_carries_its_plays_by_hour_for_the_hover(draw):
    # source: home-rest-G1.md §8.3 -- the hover's 24 bars run from 5 am, its own part of the day marked
    data = _odd()
    data["parts"][0][0]["hours"] = list(range(100, 124))  # the hour plus 100
    data["parts"][3][0]["hours"] = list(range(200, 224))
    rows = {m["tip"].split("\n")[0].split(" ")[0]: m for m in draw(data)["marks"] if m.get("tip")}
    assert rows["m1"]["hours"].split(" ") == [str(100 + h) for h in (*range(5, 24), *range(5))]
    assert rows["n1"]["hours"].startswith("205 206 ") and rows["n1"]["hours"].endswith(" 203 204")
    assert {name: m["lit"] for name, m in rows.items()} == {"m1": "0 7", "m2": "0 7", "a1": "7 12", "n1": "18 24"}


@pytest.mark.parametrize("width", [1158, 808, 392])
def test_the_second_marker_sits_on_the_corner_of_the_song_that_leans_hardest(width):
    # source: home-rest-G1.md §8.1 -- numbered points name marks on the chart
    chart = home_view.view_odd_spot(_odd(), {}, width, ["share", "best", "night"])
    row = [m for m in _marks(chart, "hit") if m.get("tip")][1]
    x, y = _numbers(chart)[2]
    assert (x, y) == (row["x"] + 6, row["y"] + 6)


@pytest.mark.parametrize("width, shown", [(1158, 6), (808, 4), (392, 3)])
def test_the_song_the_text_names_is_drawn_however_few_rows_fit(width, shown):
    # source: home-rest-G1.md §8.3 -- "the song its text names is always among them"
    data = _odd()
    data["parts"][0] = [_row(f"m{i}", 10, 20, 0.5) for i in range(1, 7)]
    data["best"] = (0, 5)
    chart = home_view.view_odd_spot(data, {}, width, ["share", "best", "night"])
    songs = [t.split("\n")[0].split(" ")[0] for t in tips(chart["marks"]) if t.startswith("m")]
    assert songs == [f"m{i}" for i in range(1, shown)] + ["m6"]
    row = [m for m in _marks(chart, "hit") if m.get("tip", "").startswith("m6")][0]
    assert _numbers(chart)[2] == (row["x"] + 6, row["y"] + 6)
    assert all(m["y"] + m["h"] <= chart["h"] + 8 for m in _marks(chart, "hit"))


def test_a_point_whose_mark_is_missing_drops_out_and_the_rest_renumber():
    # source: home-rest-G1.md §8.1 -- "Numbered points whose rule fails drop out with their marker, and the rest
    # renumber"
    import visuals
    points = [{"marker": m, "head": m, "body": "b"} for m in ("night", "share", "best")]
    visual = visuals.Visual(None, "oddall", "t", "l", "f", points)
    spot = home_view.visual_spot("oddall", _odd(night=0), {}, visual)
    assert [(p["n"], p["head"]) for p in spot["points"]] == [(1, [("share", None)]), (2, [("best", None)])]
    assert all(sorted(_numbers(chart)) == [1, 2] for chart in spot["charts"].values())


def test_a_visuals_names_are_filled_from_its_card():
    # source: home-rest-G1.md §9.1 -- "{names} are filled in per person"
    values = home_view.visual_values("oddall", _odd())
    assert values == {"morning_share": "25%", "best_song": "m2", "best_plays": "24", "best_total": "30",
                      "best_part": "morning", "best_lift": "3.2"}


def test_hover_reads_tap_without_a_mouse_and_never_in_a_songs_name():
    # source: home-rest-G1.md §8.1 -- 'Text that says "hover" says "tap" where there is no hover'
    assert home_view.hover_words("Hover {song}, or hover it.", {"song": "Hover"}) == [
        ("Hover", "Tap"), (" Hover, or ", None), ("hover", "tap"), (" it.", None)]
    assert home_view.hover_words("Hovering") == [("Hovering", None)]


def _every(**more):
    def song(name, n, first, life):
        return {"name": name, "artist": f"by {name}", "n": n, "first": first, "life": life, "generation": "v2",
                "last": first + timedelta(days=life)}

    big = song("big", 100, date(2024, 3, 1), 400)
    return {"songs": [song("small", 10, date(2025, 1, 1), 5), big, song("mid", 25, date(2025, 6, 1), 30)],
            "big": big, "ge": {"name": "v2", "start": date(2025, 5, 1), "n": 12}, "dens": date(2025, 1, 1),
            "generations": [date(2024, 1, 1), date(2025, 5, 1)], "today": TODAY, "start": date(2024, 1, 20),
            "drawn": 3, **more}


@pytest.mark.parametrize("width, height, numbers", [(1158, 540, 4), (808, 377, 4), (392, 420, 0)])
def test_every_song_is_drawn_at_each_width(width, height, numbers):
    # source: home-rest-G1.md §8.3, §8.4 -- 33 at 1,158 by 540 and the same shape at 808; its phone drawing has no markers
    chart = home_view.view_every_spot(_every(), width, ["dot", "today", "generation", "burst"])
    assert (chart["w"], chart["h"]) == (width, height) and len(_numbers(chart)) == numbers
    dots = [m for m in _marks(chart, "f-brand") if m["t"] == "circle"]
    # Every dot answers a hover, and the last drawn is on top: the most played wins an overlap.
    assert [m["tip"].split("\n")[0].split(" ")[0] for m in dots] == ["small", "mid", "big"]
    assert not any(m.get("passive") for m in dots)
    assert len({m["o"] for m in dots}) == 1
    dots = [dots[2], dots[1], dots[0]]
    assert dots[0]["r"] > dots[1]["r"] > dots[2]["r"]
    assert dots[0]["x"] < dots[2]["x"] < dots[1]["x"]
    assert dots[0]["y"] < dots[1]["y"] < dots[2]["y"]
    assert all(0 <= m["x"] <= width and 0 <= m["y"] <= height for m in dots)
    # The first generation is where the chart starts, so only the later one gets a diagonal.
    assert len(_marks(chart, "s-secondary")) == 1


def test_every_song_leaves_out_the_points_it_has_no_data_for():
    # source: home-rest-G1.md §8.1 -- a point whose rule fails drops out
    assert home_view.every_points(_every()) == ["dot", "today", "generation", "burst"]
    spot = home_view.every_spot(_every(ge=None, dens=None))
    assert [p["n"] for p in spot["points"]] == [1, 2]
    assert ("Hover", "Tap") in spot["facts"] and spot["facts"][0][0].startswith("3 songs drawn.")
    assert sorted(_numbers(spot["charts"][1158])) == [1, 2]


@pytest.mark.parametrize("form, width, shown", [("wide", 828, 5), ("narrow", 388, 2), ("tall", 388, 5)])
def test_the_odd_hours_card_has_its_own_rows_for_each_form(form, width, shown):
    # source: home-rest-G1.md §3.4 -- drawn narrow beside others, tall at 1 across
    data = _odd()
    data["parts"][0] = [_row(f"m{n}", 9, 20, 0.45) for n in range(6)]
    view = home_view.view_odd_all(data, {}, form)
    assert view["svg"]["w"] == width and view["subtitle"].startswith(f"All time · top {shown}")
    assert [t for t in texts(view) if re.fullmatch(r"m\d", t)] == [f"m{n}" for n in range(shown)]


def test_a_riser_and_a_faller_are_told_apart_by_sign_as_well_as_colour():
    # source: home-rest-G1.md §2 card 27; CLAUDE.md -- never colour alone
    view = home_view.view_slope({"gaps": [], "artists": [
        {"id": "a", "name": "Up", "before": 10, "now": 70, "up": True},
        {"id": "b", "name": "Down", "before": 90, "now": 20, "up": False}]})
    assert [(m["s"], m["c"]) for m in of(view, "text") if m["s"][0] in "+-−"] == [
        ("+60", "f-brand"), (home_view.fmt_signed(-70), "f-secondary")]
    up, down = of(view, "line")
    assert up["y2"] < up["y1"] and down["y2"] > down["y1"]
    # Only an hour or more before is labelled on the left.
    assert [m["s"] for m in of(view, "text") if m["x"] == 100] == ["Down"]


def test_an_albums_dots_are_filled_faded_or_hollow_by_what_was_heard():
    # source: home-rest-G1.md §2 card 29 -- one dot a song: 3+ plays, recent, to go
    def song(name, status, plays, last=None):
        return {"name": name, "status": status, "plays": plays, "last": last, "minutes": 1}

    view = home_view.view_albums({"albums": [{
        "id": "A", "name": "Al", "artist": "Z", "picture": None, "left": 2, "total": 4, "songs": [
            song("one", "heard", 3, TODAY), song("two", "lately", 1, date(2026, 5, 1)), song("three", "never", 0),
            song("four", "long", 1, date(2023, 5, 1))]}]}, {})
    dots = of(view, "circle")
    assert [(m["c"], m.get("o")) for m in dots] == [("f-brand", 1), ("f-brand", 0.35), ("s-muted", None),
                                                    ("s-muted", None)]
    assert [t.split("\n")[1] for t in tips(dots)] == ["3 plays (heard)", "1 play, 2026 (recent)",
                                                      "never played (to go)", "1 play, 2023 (to go)"]
    assert "2 to go" in texts(view)
    assert home_view.view_albums({"albums": []}, {}) is None


def test_a_comeback_runs_from_its_last_play_to_the_day_it_came_back():
    # source: home-rest-G1.md §2 card 30 -- the break as a line between two dots
    view = home_view.view_comebacks({"gaps": [], "today": TODAY, "rows": [
        {"id": "a", "name": "Song", "artist": "X", "last": date(2024, 6, 1), "back": date(2026, 6, 5), "away": 734,
         "since": 2}]})
    grey, back = by_class(view, "f-grey")[0], by_class(view, "f-brand")[0]
    dash = of(view, "line")[0]
    assert (dash["x1"], dash["x2"]) == (grey["x"], back["x"]) and grey["x"] < back["x"]
    assert "2y 0m" in texts(view) and [t for t in texts(view) if t.startswith("'")] == ["'24", "'25", "'26"]


def test_how_long_an_artist_is_known_starts_at_their_first_play():
    # source: home-rest-G1.md §2 card 31 -- a line from the first play to today; the data's own start says so
    view = home_view.view_known({"gaps": [], "today": TODAY, "start": date(2024, 1, 5), "artists": [
        {"id": "a", "name": "A", "minutes": 20, "first": date(2024, 1, 5), "first_song": "S"},
        {"id": "b", "name": "B", "minutes": 10, "first": date(2025, 1, 5), "first_song": "S"}]})
    first, second = of(view, "line")
    assert first["x1"] < second["x1"] and first["x2"] == second["x2"]
    assert ["since your data begins" in t for t in tips(view["svg"]["marks"])] == [True, False]


def test_a_cooling_song_marks_its_best_week_and_breaks_at_a_week_with_no_data():
    # source: home-rest-G1.md §2 card 28; home-new-look-F.md §9.4 -- missing time is never drawn as none
    weeks = [2, 10, 4, None, 3, 2, 1, 1, 1, 0, 0, 1, 2]
    view = home_view.view_cooling({"gaps": [], "starts": [date(2026, 3, 16) + timedelta(weeks=n) for n in range(13)],
                                   "rows": [{"id": "a", "name": "Song", "artist": "X", "picture": None,
                                             "weeks": weeks, "peak": 10, "now": 2, "peak_week": date(2026, 3, 23)}]}, {})
    assert len(of(view, "path")) == 2
    best = of(view, "circle")[0]
    assert best["x"] == pytest.approx(210 + 96 / 12)
    assert len([m for m in by_class(view, "hit") if m["w"] == 8]) == 12
