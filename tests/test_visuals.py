"""The visual of the week and *Request a visual* (docs/specs/home-rest-G1.md §9, §11, §17):
the text files, the queue, the weeks, the stand-in and the requests."""

import pytest

import db
import home_layout
import home_view
import listening
import visuals

GOOD = """
card = "oddall"
title = "Title"
lede = "Lede with {morning_share}."
facts = "Facts"

[[points]]
marker = "share"
head = "Head {best_song}"
body = "Body"
"""


@pytest.fixture
def cat():
    conn = db.connect_catalog()
    yield conn
    conn.close()


def file(tmp_path, text, name="01-oddall.toml"):
    path = tmp_path / name
    path.write_text(text, encoding="utf-8")
    return path


def files(*keys, drafted=True):
    return {k: visuals.Visual(None, k, "t", "l", problem=None if drafted else "no") for k in keys}


# -- the files (§9.1) ------------------------------------------------------------------------


def test_every_file_in_the_folder_loads():
    # source: home-rest-G1.md §17 -- "Every file in visuals/ loads"
    found = {k: v.problem for k, v in visuals.load().items()}
    assert found and set(found.values()) == {None}


def test_a_good_file_reads_its_text(tmp_path):
    # source: home-rest-G1.md §9.1 -- title, lede, facts and points with a marker
    v = visuals.read(file(tmp_path, GOOD))
    assert (v.drafted, v.card, v.title, v.lede, v.facts) == (True, "oddall", "Title", "Lede with {morning_share}.",
                                                              "Facts")
    assert v.points == [{"marker": "share", "head": "Head {best_song}", "body": "Body"}]


@pytest.mark.parametrize("old, new, problem", [
    ('{morning_share}', '{nope}', "unknown name {nope}"),
    ('marker = "share"', 'marker = "nope"', "unknown marker 'nope'"),
    ('lede = "Lede with {morning_share}."', 'lede = " "', "no lede"),
    ('title = "Title"', 'title = ""', "no title"),
    ('head = "Head {best_song}"', 'head = ""', "no point"),
    ('card = "oddall"', 'card = "nope"', "unknown card 'nope'"),
    ('card = "oddall"', 'card = "oddall', "can't be read: TOMLDecodeError")])
def test_a_bad_file_is_undrafted_with_the_reason(tmp_path, old, new, problem):
    # source: home-rest-G1.md §17 -- "An unknown {name}, an unknown marker, an empty lede and broken TOML each
    # leave it undrafted with a reason and the app running"
    v = visuals.read(file(tmp_path, GOOD.replace(old, new)))
    assert (v.drafted, v.problem) == (False, problem)


def test_names_are_filled_and_an_unknown_one_left():
    # source: home-rest-G1.md §9.1 -- {names} are filled in per person
    assert visuals.fill("{a} and {b}", {"a": 3}) == "3 and {b}"


# -- the queue (§9.2) --------------------------------------------------------------------------


def test_the_queue_takes_new_files_at_its_end_and_moves_by_one(cat):
    # source: home-rest-G1.md §9.2 -- the admin orders the queue
    assert [r["key"] for r in visuals.queue(cat, files("a", "b"))] == ["a", "b"]
    assert [r["key"] for r in visuals.queue(cat, files("c", "a", "b"))] == ["a", "b", "c"]
    assert visuals.move(cat, "c", True, files("a", "b", "c")) is True
    assert [r["key"] for r in visuals.queue(cat, files("a", "b", "c"))] == ["a", "c", "b"]
    assert visuals.move(cat, "a", True, files("a", "b", "c")) is False
    assert visuals.move(cat, "b", False, files("a", "b", "c")) is False
    assert visuals.move(cat, "nope", True, files("a", "b", "c")) is False


def test_an_undrafted_visual_cannot_be_marked_finished(cat):
    # source: home-rest-G1.md §17 -- "An undrafted visual can't be marked finished by a direct post"
    some = files("a", drafted=False)
    assert visuals.set_finished(cat, "a", True, some) is False
    assert visuals.queue(cat, some)[0]["finished"] is False
    assert visuals.set_finished(cat, "nope", True, some) is False
    assert visuals.set_finished(cat, "a", False, some) is True


def test_a_drafted_visual_can_be_held_back(cat):
    # source: home-rest-G1.md §9.2 -- only a finished one is scheduled
    visuals.set_finished(cat, "a", False, files("a"))
    assert visuals.queue(cat, files("a"))[0]["finished"] is False


# -- weeks (§9.3) ------------------------------------------------------------------------------


def week(cat, day, some):
    found = visuals.week(cat, day, some)
    return found.monday, found.key, found.scheduled, sorted(found.ended)


@pytest.mark.parametrize("day, monday", [("2026-06-15", "2026-06-15"), ("2026-06-21", "2026-06-15"),
                                         ("2026-06-22", "2026-06-22")])
def test_a_week_starts_on_monday(day, monday):
    # source: home-rest-G1.md §9.3 -- weeks run Monday to Monday
    assert visuals.week_start(day).isoformat() == monday


def test_never_on_the_first_visual_is_an_ordinary_spotlight(cat):
    # source: home-rest-G1.md §17 -- "Never on: 41 as Spotlight"
    assert week(cat, "2026-06-15", files("oddall", "b")) == ("2026-06-15", "oddall", False, [])


def test_turned_on_the_first_week_starts_next_monday(cat):
    # source: home-rest-G1.md §17 -- "On: next Monday, not now"
    some = files("oddall", "b")
    visuals.set_weekly(cat, True, "2026-06-17")
    assert visuals.weekly_on(cat)
    assert week(cat, "2026-06-17", some) == ("2026-06-15", "oddall", False, [])
    assert week(cat, "2026-06-22", some) == ("2026-06-22", "oddall", True, [])


def test_each_later_week_takes_the_next_finished_visual_that_has_not_run(cat):
    # source: home-rest-G1.md §17 -- "No visual runs twice"
    some = files("oddall", "b")
    visuals.set_weekly(cat, True, "2026-06-10")
    assert week(cat, "2026-06-22", some) == ("2026-06-22", "b", True, ["oddall"])
    assert week(cat, "2026-06-29", some) == ("2026-06-29", None, False, ["b", "oddall"])
    assert week(cat, "2026-06-24", some) == ("2026-06-22", "b", True, ["oddall"])


def test_a_visual_finished_midweek_after_none_was(cat):
    # source: home-rest-G1.md §17 -- "None finished, then one on Tuesday"
    visuals.set_weekly(cat, True, "2026-06-10")
    visuals.queue(cat, files("oddall", "b"))
    visuals.set_finished(cat, "b", False, files("oddall", "b"))
    assert week(cat, "2026-06-22", files("oddall", "b"))[1] is None
    visuals.set_finished(cat, "b", True, files("oddall", "b"))
    assert week(cat, "2026-06-23", files("oddall", "b"))[1:3] == ("b", True)


def test_turned_off_before_the_first_monday_goes_back_to_the_first(cat):
    # source: home-rest-G1.md §17 -- "Off before the first Monday goes back to 41"
    visuals.set_weekly(cat, True, "2026-06-10")
    visuals.set_weekly(cat, False, "2026-06-11")
    assert not visuals.weekly_on(cat)
    assert week(cat, "2026-06-22", files("oddall", "b")) == ("2026-06-22", "oddall", False, [])
    assert cat.execute("SELECT COUNT(*) FROM visual_week").fetchone()[0] == 0


def test_turning_it_off_keeps_the_week_under_way(cat):
    # source: home-rest-G1.md §9.3 -- "turning it off removes any week that has not started"
    visuals.set_weekly(cat, True, "2026-06-10")
    visuals.set_weekly(cat, False, "2026-06-16")
    assert week(cat, "2026-06-16", files("oddall"))[1:3] == ("oddall", True)


def test_two_zones_share_an_assignment_and_change_at_their_own_five_am(cat):
    # source: home-rest-G1.md §17 -- "Two zones share an assignment and change at their own 5 am"
    some = files("oddall", "b")
    visuals.set_weekly(cat, True, "2026-06-10")
    now = listening.parse("2026-06-22T07:00:00Z")
    in_utc = week(cat, home_layout.home_day(now, "UTC"), some)
    in_toronto = week(cat, home_layout.home_day(now, "America/Toronto"), some)
    assert (in_utc[0], in_utc[1]) == ("2026-06-22", "b")
    assert (in_toronto[0], in_toronto[1]) == ("2026-06-15", "oddall")


def test_a_weeks_label():
    # source: home-rest-G1.md §9.3 -- "Dec 14 to 20", and across months "Dec 28 to Jan 3"
    assert visuals.label("2026-12-14") == "Dec 14 to 20"
    assert visuals.label("2026-12-28") == "Dec 28 to Jan 3"


# -- the stand-in (§9.4) -----------------------------------------------------------------------


class Page:
    def __init__(self, *keys):
        self.keys = keys

    def shows(self, key):
        return key in self.keys


class Chosen:
    def __init__(self, *hidden):
        self.hidden_keys = hidden

    def state(self, key):
        return "hidden" if key in self.hidden_keys else None


def spots(shows, key, scheduled, ended, hidden=()):
    return home_view.pick_spotlights(Page(*shows), 1, visuals.Week("2026-06-22", key, scheduled, ended),
                                     Chosen(*hidden))


def test_the_weeks_visual_is_the_upper_spotlight_and_every_song_the_lower():
    # source: home-rest-G1.md §8 -- the upper spotlight is the week's visual, the lower is card 33
    upper, lower = spots(("oddall", "every"), "oddall", True, [])
    assert upper == {"key": "oddall", "scheduled": True, "replaced": False}
    assert lower == {"key": "every", "replaced": False}


def test_a_week_that_cannot_show_is_replaced_by_one_that_has_ended():
    # source: home-rest-G1.md §17 -- "The stand-in is one whose week ended ... with the note only when replacing"
    upper, _ = spots(("oddall", "every"), "b", True, ["oddall"])
    assert upper == {"key": "oddall", "scheduled": False, "replaced": True}
    upper, _ = spots(("oddall", "every"), None, False, ["oddall"])
    assert upper == {"key": "oddall", "scheduled": False, "replaced": False}
    assert spots(("oddall", "every"), "b", True, [])[0] is None
    assert spots(("oddall", "every"), "b", True, ["oddall"], hidden=("oddall",))[0] is None


def test_the_stand_in_is_never_the_lower_spotlights():
    # source: home-rest-G1.md §17 -- "never the lower spotlight's"
    upper, lower = spots(("oddall",), "b", True, ["every"])
    assert upper is None and lower is None
    upper, lower = spots(("oddall",), None, False, ["oddall"])
    assert upper["key"] == "oddall" and lower is None


def test_the_stand_in_holds_for_its_week():
    # source: home-rest-G1.md §9.4 -- "new each Monday and the same all week"
    pool = [f"v{n}" for n in range(20)]
    picks = {visuals.stand_in(1, "2026-06-15", pool) for _ in range(10)}
    assert len(picks) == 1
    assert len({visuals.stand_in(1, f"2026-06-{n:02d}", pool) for n in range(1, 29, 7)}) > 1
    assert visuals.stand_in(1, "2026-06-15", []) is None


# -- requests (§11) ----------------------------------------------------------------------------

NOW = listening.parse("2026-06-15T12:00:00Z")


def add(cat, account=1, text="please", when=NOW):
    return visuals.add_request(cat, account, text, None, when)


def stored(cat):
    return [(r["account_id"], r["text"]) for r in visuals.requests(cat)]


def test_the_fourth_request_in_a_day_is_refused(cat):
    # source: home-rest-G1.md §17 -- "The fourth in a day is refused"
    assert [add(cat)[0] for _ in range(4)] == ["stored", "stored", "stored", "limit"]
    assert len(stored(cat)) == 3
    assert add(cat, account=2)[0] == "stored"
    assert add(cat, when=NOW + 86401)[0] == "stored"


def test_an_empty_request_is_not_stored_and_a_long_one_is_cut(cat):
    # source: home-rest-G1.md §11 -- up to 1,000 characters
    assert add(cat, text="   ") == ("empty", False)
    add(cat, text="x" * 1200)
    assert [len(t) for _, t in stored(cat)] == [1000]


def test_only_ten_requests_an_hour_are_mailed(cat):
    # source: home-rest-G1.md §11 -- "at most 10 mails an hour"
    mails = [add(cat, account=n)[1] for n in range(11)]
    assert mails == [True] * 10 + [False]
    assert add(cat, account=99, when=NOW + 3601)[1] is True


def test_a_request_is_marked_done_and_open_again(cat):
    # source: home-rest-G1.md §11 -- the admin marks a request done
    add(cat)
    ident = visuals.requests(cat)[0]["id"]
    assert visuals.set_done(cat, ident, True, NOW) is True
    assert visuals.requests(cat)[0]["done_at"] == "2026-06-15T12:00:00Z"
    visuals.set_done(cat, ident, False, NOW)
    assert visuals.requests(cat)[0]["done_at"] is None
    assert visuals.set_done(cat, ident + 1, True, NOW) is False


# -- the queue, the week and the limits at their edges ------------------------------------------------


def test_a_week_with_none_finished_has_none_and_off_gives_it_none(cat):
    # source: home-rest-G1.md §9.3 -- "Turning it off stops new weeks"; "If none is finished the week has none"
    some = files("oddall", "b")
    visuals.set_weekly(cat, True, "2026-06-10")
    assert week(cat, "2026-06-15", some)[1] == "oddall"
    visuals.set_weekly(cat, False, "2026-06-16")
    assert week(cat, "2026-06-22", some) == ("2026-06-22", None, False, ["oddall"])
    assert cat.execute("SELECT COUNT(*) FROM visual_week").fetchone()[0] == 1


def test_the_queue_numbers_its_rows_from_one_and_says_when_each_ran(cat):
    # source: home-rest-G1.md §9.2 -- "in order: position with up and down, ... the week it ran"
    some = files("a", "b", "c")
    visuals.queue(cat, some)
    visuals.move(cat, "c", True, some)
    cat.execute("INSERT INTO visual_week (week_start, card_key) VALUES ('2026-06-15', 'c')")
    assert [(r["key"], r["position"], r["week"]) for r in visuals.queue(cat, some)] == [
        ("a", 1, None), ("c", 2, "2026-06-15"), ("b", 3, None)]


def test_a_request_leaves_the_day_after_24_hours(cat):
    # source: home-rest-G1.md §11 -- three a day an account
    for n in range(3):
        assert add(cat, when=NOW + n) == ("stored", True)
    assert add(cat, when=NOW + 86399) == ("limit", False)
    assert add(cat, account=2, when=NOW + 86399) == ("stored", True)
    assert add(cat, when=NOW + 86400) == ("stored", True)


def test_a_mail_leaves_the_hour_after_an_hour(cat):
    # source: home-rest-G1.md §11 -- ten mails an hour
    for n in range(visuals.MAILS_PER_HOUR):
        assert add(cat, account=n + 1, when=NOW) == ("stored", True)
    assert add(cat, account=50, when=NOW + 3599) == ("stored", False)
    assert add(cat, account=51, when=NOW + 3600)[1] is True


def test_requests_are_listed_newest_first(cat):
    # source: home-rest-G1.md §11 -- the admin's list, newest first
    add(cat, text="one")
    add(cat, account=2, text="two")
    assert [r["text"] for r in visuals.requests(cat)] == ["two", "one"]
