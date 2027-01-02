"""Home's rotating cards (docs/specs/home-rest-G1.md §3 to §7, §17): places and packing,
the day, who leaves and who comes, the card menu, drag and reset. A card "can show" by the
`can_show` the test passes, so no plays are needed."""

import json
import random

import freezegun
import pytest

import home_layout as hl
import listening

NOW = listening.parse("2026-06-15T12:00:00Z")
DAY = 86400
FIXED = set(hl.FIXED)
TEN = ["night", "early", "scatter", "life1", "share30", "newfinds", "oldest", "slope", "cool", "albums"]
ALL = FIXED | set(hl.ROTATING) - {"oddall"}


def shows(keys):
    return lambda key: key in keys


class Chosen:
    """The account's choices as `fill_segments` reads them."""

    def __init__(self, kept=(), places=None):
        self._kept, self._places = list(kept), places or {}

    def kept(self):
        return self._kept

    def place(self, key):
        return self._places.get(key)

    def set_at(self, key):
        return ""


def cells(items):
    return sum(i.width for i in items)


def keys(segment):
    return [i.key for i in segment]


def day(conn, now=NOW, can=ALL, seed=1, zone="UTC", **more):
    return hl.Day(conn, now, zone, shows(can), random.Random(seed), **more)


def rows(conn):
    return {r["card_key"]: dict(r) for r in conn.execute("SELECT * FROM home_card")}


# -- places and packing --------------------------------------------------------------------


def test_the_fixed_cards_take_their_default_places():
    # source: home-rest-G1.md §3.2 table -- 13 A0, 15 A2, 16 A3, 20 B0, 24 B3, 72 B6; §3.3 curiosities A4, B2
    segments, _ = hl.fill_segments(TEN, Chosen(), shows(ALL))
    a, b = keys(segments["A"]), keys(segments["B"])
    cards = {n: [i.key for i in segments[n] if not i.curio] for n in "AB"}
    assert [cards["A"].index(k) for k in ("sessions", "relative", "share")] == [0, 2, 3]
    assert [cards["B"].index(k) for k in ("new", "clock", "rising")] == [0, 3, 6]
    assert a.index("curio-A0") == 4 and b.index("curio-B0") == 2


def test_segment_a_takes_two_rows_and_b_three():
    # source: home-rest-G1.md §3.3 -- "A aims at 2 rows (8 cells) ... B aims at 3 rows (12)"
    segments, rest = hl.fill_segments(TEN, Chosen(), shows(ALL))
    assert (cells(segments["A"]), cells(segments["B"])) == (8, 12)
    # A holds 7 of cards and one curiosity, B 10 and two; what is left over waits.
    assert cells(i for i in segments["A"] if not i.curio) == 7
    assert cells(i for i in segments["B"] if not i.curio) == 10
    assert rest == TEN[-(len(TEN) - (7 - 3) - (10 - 4)):] if len(TEN) > 10 else rest == []


def test_every_width_is_full_and_only_curiosities_are_left_out():
    # source: home-rest-G1.md §17 "Rows are full" -- "packing as the browser does leaves no hole at 4, 3
    # and 2 across, every card but a curiosity is present at every width, and A and B hold whole rows"
    rng = random.Random(3)
    for trial in range(1500):
        avail = set(rng.sample(sorted(hl.CARDS), rng.randint(0, len(hl.CARDS))))
        order = rng.sample(sorted(hl.ROTATING), len(hl.ROTATING))
        kept = order[:rng.randint(0, 3)]
        flow = [k for k in order if k not in kept]
        places = {k: (rng.choice("AB"), rng.randint(0, 9)) for k in rng.sample(sorted(hl.CARDS), rng.randint(0, 3))}
        segments, _ = hl.fill_segments(flow, Chosen(kept, places), shows(avail))
        for name in "AB":
            assert cells(segments[name]) % 4 == 0, (trial, name)
        items = {i.key: i for s in segments.values() for i in s}
        lead = [hl.Item("wheel"), hl.Item("once", curio=True)]
        for across, width in ((4, 4), (3, 3), (2, 2), (1, 1)):
            placed = hl.plan(segments, across, lead if across == 3 else ())
            here = dict(items, **({i.key: i for i in lead} if across == 3 else {}))
            assert all(not placed[k].hidden for k, i in here.items() if not i.curio), (trial, across)
            if across == 1:
                continue
            groups = [list(here)] if across == 3 else [keys(segments["A"]), keys(segments["B"])]
            for group in groups:
                shown = sorted((k for k in group if not placed[k].hidden), key=lambda k: placed[k].order)
                seq = [hl.Item(k, 1 if placed[k].narrow else here[k].width) for k in shown]
                assert hl.holes(seq, width) == 0, (trial, across)


def test_a_two_wide_card_moves_one_wide_cards_to_close_its_hole():
    # source: home-rest-G1.md §3.3 -- "if a hole remains, one-wide cards that are not pinned move to the end,
    # curiosities first, until none does"
    items = [hl.Item("a"), hl.Item("b"), hl.Item("w", 2, pinned=True), hl.Item("x", 2, pinned=True)]
    assert hl.holes(items, 3) == 3
    closed = hl.close_holes(items, 3)
    assert hl.holes(closed, 3) == 0
    assert keys(closed) == ["b", "w", "x", "a"]


def test_a_pinned_card_is_never_moved_to_close_a_hole():
    # source: home-rest-G1.md §3.3 -- "one-wide cards that are not pinned move to the end"
    items = [hl.Item("a", pinned=True), hl.Item("b", pinned=True), hl.Item("c", pinned=True), hl.Item("w", 2),
             hl.Item("d", pinned=True)]
    assert keys(hl.close_holes(items, 4)) == keys(items)


def test_a_pinned_one_wide_card_stays_and_leaves_the_hole():
    # source: home-rest-G1.md §3.3 -- only one-wide cards "that are not pinned" move
    items = [hl.Item("a", pinned=True), hl.Item("b", pinned=True), hl.Item("w", 2), hl.Item("x", 2)]
    assert hl.holes(items, 3) == 3 and keys(hl.close_holes(items, 3)) == ["a", "b", "w", "x"]


def test_a_curiosity_moves_before_a_card_does():
    # source: home-rest-G1.md §3.3 -- "curiosities first"
    items = [hl.Item("a"), hl.Item("c", curio=True), hl.Item("w", 2), hl.Item("x", 2)]
    assert keys(hl.close_holes(items, 3)) == ["a", "w", "x", "c"]


def test_two_cards_wanting_one_place_the_last_wins_and_the_other_takes_the_next():
    # source: home-rest-G1.md §3.2 -- "Two cards wanting one place: the one placed last wins and the other
    # takes the next open place"
    class Later(Chosen):
        def set_at(self, key):
            return {"night": "1", "scatter": "2"}.get(key, "")

    chosen = Later(places={"night": ("A", 1), "scatter": ("A", 1)})
    segments, _ = hl.fill_segments(TEN, chosen, shows(ALL))
    cards = [i.key for i in segments["A"] if not i.curio]
    # A1 goes to the one placed last; A2 is relative's, so night takes it and relative moves on.
    assert cards.index("scatter") == 1 and cards.index("night") == 2


def test_more_kept_cards_than_fit_lengthen_the_segment_by_whole_rows():
    # source: home-rest-G1.md §3.3 -- "Pinned cards that don't fit make the segment longer by whole rows"
    places = {k: ("A", n) for n, k in enumerate(TEN, 10)}
    segments, _ = hl.fill_segments([], Chosen(TEN, places), shows(ALL))
    assert cells(segments["A"]) == 16
    assert all(k in keys(segments["A"]) for k in TEN)


def test_a_new_accounts_few_cards_make_fewer_rows_and_none_leaves_the_segment_out():
    # source: home-rest-G1.md §3.3 -- "Too few cards (a new account): the segment gets shorter by whole rows, and
    # with none it is left out"
    few = {"sessions", "relative"}
    segments, _ = hl.fill_segments([], Chosen(), shows(few))
    assert cells(segments["A"]) == 4
    assert segments["B"] == []


def test_three_across_makes_one_sequence_and_splits_after_three_rows():
    # source: home-rest-G1.md §3.4 -- "A and B are then one sequence; the first 3 rows go above the lower
    # spotlight and the rest below it"
    segments, _ = hl.fill_segments(TEN, Chosen(), shows(ALL))
    placed = hl.plan(segments, 3, [hl.Item("wheel")])
    above = [k for k, p in placed.items() if p.above and not p.hidden]
    below = [k for k, p in placed.items() if not p.above and not p.hidden]
    widths = {i.key: i.width for s in segments.values() for i in s}
    assert sum(widths.get(k, 1) for k in above) == 9
    assert placed["wheel"].order == 0 and below
    assert max(placed[k].order for k in above) < min(placed[k].order for k in below)


def test_one_column_draws_every_card_in_order_and_narrow():
    # source: home-rest-G1.md §3.4 -- "1 across: every card in order"
    segments, _ = hl.fill_segments(TEN, Chosen(), shows(ALL))
    placed = hl.plan(segments, 1)
    assert [placed[k].order for k in keys(segments["A"])] == list(range(len(segments["A"])))
    assert all(p.narrow and not p.hidden for p in placed.values())


# -- the day ----------------------------------------------------------------------------------


@pytest.mark.parametrize("stamp, expected", [
    ("2026-06-15T04:59:59Z", "2026-06-14"), ("2026-06-15T05:00:00Z", "2026-06-15"),
    ("2026-06-15T00:00:00Z", "2026-06-14"), ("2026-06-14T23:59:59Z", "2026-06-14")])
def test_a_day_runs_from_five_am_and_midnight_changes_nothing(stamp, expected):
    # source: home-rest-G1.md §4 -- "home day = the local date five hours ago"; §17 "4:59 and 5:00 local differ,
    # and midnight does not"
    assert hl.home_day(listening.parse(stamp), "UTC") == expected


@pytest.mark.parametrize("stamp, expected", [
    # Spring forward: Toronto skips 2 to 3 am on 2026-03-08, so 5:00 EDT is 09:00 UTC.
    ("2026-03-08T08:59:59Z", "2026-03-07"), ("2026-03-08T09:00:00Z", "2026-03-08"),
    # Fall back on 2026-11-01: 1 am repeats, 5:00 EST is 10:00 UTC.
    ("2026-11-01T09:59:59Z", "2026-10-31"), ("2026-11-01T10:00:00Z", "2026-11-01")])
def test_the_day_turns_at_five_on_both_daylight_saving_nights(stamp, expected):
    # source: home-rest-G1.md §17 -- "Both daylight-saving nights"
    assert hl.home_day(listening.parse(stamp), "America/Toronto") == expected


def test_the_first_layout_fills_the_page_and_is_stored(conn):
    # source: home-rest-G1.md §4 -- "The first layout ever is a weighted draw that fills the page"
    flow, chosen = day(conn).layout()
    assert cells(i for i in hl.fill_segments(flow, chosen, shows(ALL))[0]["B"] if not i.curio) >= 10
    assert json.loads(conn.execute("SELECT layout_json FROM home_day").fetchone()[0]) == {"flow": flow}


def test_a_later_load_the_same_day_reads_the_stored_layout(conn):
    # source: home-rest-G1.md §4 -- "The first visit in a home day makes that day's layout and stores it;
    # every later load that day reads it"
    first, _ = day(conn, seed=1).layout()
    again, _ = day(conn, seed=99, now=NOW + 3600).layout()
    assert again == first


def test_two_connections_make_one_layout(conn):
    # source: home-rest-G1.md §17 -- "Two connections making the same day get one layout"
    import db
    other = db.connect(conn.account_id)
    try:
        a, _ = day(conn, seed=1).layout()
        b, _ = day(other, seed=2).layout()
    finally:
        other.close()
    assert a == b


def shown(conn):
    return {r["card_key"]: r["since"] for r in conn.execute("SELECT * FROM home_shown") if r["since"]}


def test_one_card_leaves_and_one_comes_a_day(conn):
    # source: home-rest-G1.md §4 -- "One rotating card leaves ... One comes in"
    first, _ = day(conn).layout()
    second, _ = day(conn, NOW + DAY, seed=2).layout()
    assert len(set(first) - set(second)) == 1 and len(set(second) - set(first)) == 1


def test_ten_days_away_swaps_once(conn):
    # source: home-rest-G1.md §4 -- "A person away for days gets one swap, not one per day missed"
    first, _ = day(conn).layout()
    later, _ = day(conn, NOW + 10 * DAY, seed=2).layout()
    assert len(set(first) - set(later)) == 1


def test_the_card_up_longest_leaves(conn):
    # source: home-rest-G1.md §4 -- "the unkept one that has been on the page longest"
    first, _ = day(conn).layout()
    for n, key in enumerate(first):
        conn.execute("UPDATE home_shown SET since = ? WHERE card_key = ?", (f"2026-06-{10 + n % 5}T00:00:00Z", key))
    oldest = first[3]
    conn.execute("UPDATE home_shown SET since = '2026-01-01T00:00:00Z' WHERE card_key = ?", (oldest,))
    conn.commit()
    second, _ = day(conn, NOW + DAY, seed=2).layout()
    assert oldest not in second


def test_a_kept_card_never_leaves(conn):
    # source: home-rest-G1.md §17 -- "The longest-standing leaves, never a kept one"
    first, _ = day(conn).layout()
    hl.act(day(conn), first[0], "keep")
    for n in range(1, 8):
        flow, chosen = day(conn, NOW + n * DAY, seed=n).layout()
        assert chosen.state(first[0]) == "kept" and first[0] not in flow
        assert first[0] in [i.key for s in hl.fill_segments(flow, chosen, shows(ALL))[0].values() for i in s]


def test_a_dragged_card_leaves_like_any_other_and_loses_its_place(conn):
    # source: home-rest-G1.md §4 -- "A dragged one leaves the same way"; §6 -- "pinned to that place until it
    # rotates out"
    first, _ = day(conn).layout()
    key = first[1]
    hl.move(day(conn), key, None, "B")
    conn.execute("UPDATE home_shown SET since = '2026-01-01T00:00:00Z' WHERE card_key = ?", (key,))
    conn.commit()
    second, chosen = day(conn, NOW + DAY, seed=2).layout()
    assert key not in second and chosen.place(key) is None


def test_a_card_that_stops_qualifying_is_replaced_in_the_same_place(conn):
    # source: home-rest-G1.md §4 -- "replaced at once by the next newcomer, in the same place"; "does not count
    # as the day's swap"
    first, _ = day(conn).layout()
    gone = first[2]
    second, _ = day(conn, can=ALL - {gone}, seed=5).layout()
    assert gone not in second and second[2] not in first and second[:2] == first[:2]
    assert second[3:] == first[3:]


def test_recently_shown_cards_wait_until_nothing_else_is_left(conn):
    # source: home-rest-G1.md §5.2 -- "Cards shown in the last 14 days are skipped unless nothing else is left,
    # and then the one gone longest comes"
    chosen = hl.Chosen(conn)
    chosen.shown = {"night": {"last_day": "2026-06-10"}, "early": {"last_day": "2026-06-05"},
                    "scatter": {"last_day": "2026-05-01"}}
    rest = [k for k in hl.ROTATING if k not in ("night", "early", "scatter", "oddall")]
    order = hl.candidates(chosen, set(rest), "2026-06-15", random.Random(1))
    assert order == ["scatter", "early", "night"]


@pytest.mark.parametrize("speed, shift, weight", [(hl.FAST, 0, 2.0), (hl.NORMAL, 0, 1.0), (hl.SLOW, 0, 0.5),
                                                  (hl.NORMAL, 1, 2.0), (hl.NORMAL, -1, 0.5)])
def test_a_newcomer_is_weighted_by_its_speed(conn, speed, shift, weight):
    # source: home-rest-G1.md §5.2 -- "fast 2, normal 1, slow 0.5", and a shifted card's (§17)
    asked = []

    class Spy(random.Random):
        def choices(self, population, weights=None, **k):
            asked.append(list(weights))
            return [0]

    key = {hl.FAST: "night", hl.NORMAL: "newfinds", hl.SLOW: "oddall"}[speed]
    chosen = hl.Chosen(conn)
    chosen.rows = {key: {"speed_shift": shift, "state": None}}
    others = set(hl.ROTATING) - {key}
    hl.candidates(chosen, others, "2026-06-15", Spy(), ended=("oddall",))
    assert asked[0] == [weight]


@pytest.mark.parametrize("index, weight", [(0, 2.0), (3, 2.0), (4, 1.0), (5, 1.5), (11, 1.5)])
def test_positions_are_weighted_top_third_two_and_bottom_half_one_and_a_half(index, weight):
    # source: home-rest-G1.md §4 -- "Position weights: top third 2, bottom half 1.5, the rest 1"
    assert hl.position_weight(index, 10 if index < 11 else 11) == weight


def test_two_copies_of_the_lifelines_are_never_beside_each_other():
    # source: home-rest-G1.md §5.2 -- "Never beside each other: two copies of 21"
    for seed in range(200):
        flow = ["night", "life1", "scatter", "cool"]
        hl.insert_at(flow, "life2", random.Random(seed))
        assert abs(flow.index("life2") - flow.index("life1")) > 1


def test_a_weekly_debut_card_waits_for_its_week_to_end(conn):
    # source: home-rest-G1.md §5.1, §17 -- "absent before its week ends and present after"
    chosen = hl.Chosen(conn)
    assert "oddall" not in hl.candidates(chosen, set(), "2026-06-15", random.Random(1))
    assert "oddall" in hl.candidates(chosen, set(), "2026-06-15", random.Random(1), ended=("oddall",))


def test_a_card_in_a_spotlight_is_not_in_the_grid(conn):
    # source: home-rest-G1.md §8.1 -- "A card in a spotlight is not also in a grid"
    flow, chosen = day(conn, excluded=("night",), can={"night"} | FIXED).layout()
    assert "night" not in flow


# -- the card menu, kept and hidden (§5.5 to §7) ----------------------------------------------


def test_keeping_a_card_pins_it_where_it_is(conn):
    # source: home-rest-G1.md §5.5 -- "Always show | Kept: pinned where it is now"
    flow, chosen = day(conn).layout()
    before = [i.key for i in hl.fill_segments(flow, chosen, shows(ALL))[0]["B"] if not i.curio]
    key = next(k for k in before if k in flow)
    hl.act(day(conn), key, "keep")
    assert (rows(conn)[key]["state"], rows(conn)[key]["segment"], rows(conn)[key]["place"]) == (
        "kept", "B", before.index(key))


def test_keeping_does_not_change_the_cells_rotating_takes(conn):
    # source: home-rest-G1.md §5.6, §17 -- "A kept card holds one of the rotating places"
    flow, _ = day(conn).layout()
    after = hl.act(day(conn), flow[0], "keep")
    assert len(after) == len(flow) - 1


def test_a_kept_card_that_cannot_show_lends_its_place(conn):
    # source: home-rest-G1.md §5.6 -- "A kept card that cannot show lends its place to rotation until it can"
    flow, _ = day(conn).layout()
    hl.act(day(conn), flow[0], "keep")
    lent, _ = day(conn, can=ALL - {flow[0]}).layout()
    assert len(lent) == len(flow)


def test_hiding_fills_the_place_at_once(conn):
    # source: home-rest-G1.md §5.5 -- "Hidden: leaves now, and the next newcomer takes its place"; §17 "doesn't
    # use the day's swap"
    flow, _ = day(conn).layout()
    after = hl.act(day(conn), flow[1], "hide")
    assert rows(conn)[flow[1]]["state"] == "hidden"
    assert after[0] == flow[0] and after[1] not in flow and len(after) == len(flow)


def test_bring_back_takes_the_place_of_the_card_up_longest(conn):
    # source: home-rest-G1.md §7.1 -- "Bring back puts the card on the page at once, in the place of the
    # rotating card that has been up longest"
    flow, _ = day(conn).layout()
    hidden = flow[1]
    after = hl.act(day(conn), hidden, "hide")
    conn.execute("UPDATE home_shown SET since = '2026-01-01T00:00:00Z' WHERE card_key = ?", (after[4],))
    conn.commit()
    back = hl.act(day(conn), hidden, "back")
    assert back.index(hidden) == 4 and after[4] not in back and rows(conn)[hidden]["state"] is None


def test_a_brought_back_card_that_cannot_show_only_returns_to_the_pool(conn):
    # source: home-rest-G1.md §7.1 -- "If it can't show, it only returns to the pool"
    flow, _ = day(conn).layout()
    hl.act(day(conn), flow[0], "hide")
    before, _ = day(conn).layout()
    after = hl.act(day(conn, can=ALL - {flow[0]}), flow[0], "back")
    assert flow[0] not in after and after == before


@pytest.mark.parametrize("key, action", [("night", "more"), ("oddall", "less"), ("sessions", "hide"),
                                         ("sessions", "keep"), ("night", "rotate"), ("night", "back"),
                                         ("every", "hide")])
def test_an_action_that_does_not_apply_is_a_409_and_changes_nothing(conn, key, action):
    # source: home-rest-G1.md §13 -- "An action that doesn't apply (`more` on a fast card, hiding a fixed card)
    # is a 409 and changes nothing"
    day(conn).layout()
    before = (rows(conn), conn.execute("SELECT layout_json FROM home_day").fetchone()[0])
    with pytest.raises(hl.Refused) as refused:
        hl.act(day(conn), key, action)
    conn.rollback()
    assert refused.value.status == 409
    assert (rows(conn), conn.execute("SELECT layout_json FROM home_day").fetchone()[0]) == before


@pytest.mark.parametrize("key, action", [("nope", "hide"), ("night", "explode")])
def test_an_unknown_key_or_action_is_a_400(conn, key, action):
    # source: home-rest-G1.md §13 -- "An unknown key or action is a 400"
    with pytest.raises(hl.Refused) as refused:
        hl.act(day(conn), key, action)
    assert refused.value.status == 400


def test_more_and_less_move_one_speed_and_stop_at_the_ends(conn):
    # source: home-rest-G1.md §5.5 -- "One speed faster for this account ... Not offered on a fast card"
    day(conn).layout()
    hl.act(day(conn), "newfinds", "more")
    assert rows(conn)["newfinds"]["speed_shift"] == 1
    with pytest.raises(hl.Refused):
        hl.act(day(conn), "newfinds", "more")
    conn.rollback()
    hl.act(day(conn), "newfinds", "less")
    hl.act(day(conn), "newfinds", "less")
    assert rows(conn)["newfinds"]["speed_shift"] == -1


def test_put_back_in_rotation_keeps_the_card_on_the_page_unpinned(conn):
    # source: home-rest-G1.md §5.5 -- "`Put back in rotation`"
    flow, _ = day(conn).layout()
    hl.act(day(conn), flow[2], "keep")
    after = hl.act(day(conn), flow[2], "rotate")
    row = rows(conn)[flow[2]]
    assert flow[2] in after and (row["state"], row["segment"], row["place"]) == (None, None, None)


def test_keeping_a_card_in_a_spotlight_places_it_once_it_leaves(conn):
    # source: home-rest-G1.md §8.1 -- "Always show puts it on the page once it leaves the spotlight"
    can = ALL | {"oddall"}
    day(conn, can=can, excluded=("oddall",)).layout()
    hl.act(day(conn, can=can, excluded=("oddall",)), "oddall", "keep")
    flow, chosen = day(conn, can=can).layout()
    assert "oddall" in [i.key for s in hl.fill_segments(flow, chosen, shows(can))[0].values() for i in s]


def test_a_drop_lands_before_the_named_card_and_stays_as_cards_arrive(conn):
    # source: home-rest-G1.md §17 -- "A dragged card keeps its place when a card arrives above it ... A drop at
    # 3 across lands before the same card at 4"
    flow, chosen = day(conn).layout()
    b = [i.key for i in hl.fill_segments(flow, chosen, shows(ALL))[0]["B"] if not i.curio]
    key, before = b[-1], b[1]
    assert hl.move(day(conn), key, before, "B") is (key in flow)
    for n in (1, 2, 3):
        flow, chosen = day(conn, NOW + n * DAY, seed=n).layout()
        if key not in flow:
            break
        segments = hl.fill_segments(flow, chosen, shows(ALL))[0]
        cards = [i.key for i in segments["B"] if not i.curio]
        assert cards.index(key) == 1
        three = hl.plan(segments, 3)
        assert three[key].order < three[cards[2]].order


def test_a_fixed_card_can_be_dragged_into_the_other_segment_and_never_asks(conn):
    # source: home-rest-G1.md §6 -- "the six fixed cards, rotating cards and kept cards move, between A and B
    # too ... Kept and fixed cards never ask"
    day(conn).layout()
    assert hl.move(day(conn), "sessions", None, "B") is False
    flow, chosen = day(conn).layout()
    assert "sessions" in keys(hl.fill_segments(flow, chosen, shows(ALL))[0]["B"])


def test_a_move_naming_nothing_on_the_page_is_refused(conn):
    # source: home-rest-G1.md §13 -- "An action that doesn't apply ... is a 409 and changes nothing"
    day(conn).layout()
    with pytest.raises(hl.Refused):
        hl.move(day(conn), "night", "night", "A")
    with pytest.raises(hl.Refused):
        hl.move(day(conn), "night", None, "C")


def test_reset_undoes_dragging_and_leaves_states_and_speeds(conn):
    # source: home-rest-G1.md §7.2 -- "Reset layout only undoes dragging: fixed cards go to their default places
    # ... kept cards stay kept ... Hidden cards and speeds are untouched"
    flow, _ = day(conn).layout()
    hl.act(day(conn), flow[0], "keep")
    hl.act(day(conn), flow[1], "hide")
    hl.act(day(conn), "newfinds", "more")
    hl.move(day(conn), "sessions", None, "B")
    hl.reset(day(conn))
    found = rows(conn)
    assert all(r["segment"] is None and r["place"] is None for r in found.values())
    assert found[flow[0]]["state"] == "kept" and found[flow[1]]["state"] == "hidden"
    assert found["newfinds"]["speed_shift"] == 1
    flow2, chosen = day(conn).layout()
    assert keys(hl.fill_segments(flow2, chosen, shows(ALL))[0]["A"])[0] == "sessions"


def test_a_key_the_code_no_longer_has_is_ignored(conn):
    # source: home-rest-G1.md §12 -- "A key no longer in the code is ignored everywhere, never an error"
    conn.execute("INSERT INTO home_card (card_key, state, speed_shift) VALUES ('gone', 'hidden', 0)")
    conn.execute("INSERT INTO home_day VALUES ('2026-06-15', '{\"flow\": [\"gone\"]}', 'x')")
    conn.commit()
    flow, chosen = day(conn).layout()
    assert "gone" not in flow and chosen.hidden() == []


# -- where cards land (§3.2, §5.5, §6) --------------------------------------------------------


def page(conn, now=NOW, can=ALL, **more):
    """{segment: [its cards in order]} as the page would show them now."""
    flow, chosen = day(conn, now, can, **more).layout()
    segments = hl.fill_segments(flow, chosen, shows(can), more.get("excluded", ()))[0]
    return {n: [i.key for i in segments[n] if not i.curio] for n in "AB"}


@pytest.mark.parametrize("state", ["kept", "dragged"])
def test_a_fixed_card_dropped_on_a_placed_cards_place_takes_it(conn, state):
    # source: home-rest-G1.md §3.2 -- "Two cards wanting one place: the one placed last wins", whichever kinds
    # they are
    target = next(k for k in page(conn)["B"][1:] if k not in FIXED)
    if state == "kept":
        hl.act(day(conn), target, "keep")
    else:
        hl.move(day(conn), target, "rising", "B")
    hl.move(day(conn, NOW + 1), "share", target, "B")
    b = page(conn)["B"]
    assert b.index("share") == b.index(target) - 1


def test_a_card_never_lands_behind_the_one_it_was_dropped_before(conn):
    # source: home-rest-G1.md §6 -- "the page posts the card and the card it was dropped before", and "a line
    # marks where it would land"
    rng, landed = random.Random(7), 0
    for trial in range(60):
        for table in ("home_card", "home_day", "home_shown"):
            conn.execute(f"DELETE FROM {table}")
        conn.commit()
        for step in range(4):
            cards = page(conn, seed=trial)
            key, segment = rng.choice(cards["A"] + cards["B"]), rng.choice("AB")
            target = rng.choice([k for k in cards[segment] if k != key])
            hl.move(day(conn, NOW + step), key, target, segment)
            now = page(conn, seed=trial)[segment]
            assert key in now
            # A drop into the other segment can push the next card out of it.
            if target in now:
                assert now.index(key) < now.index(target), (trial, step, key, target, now)
                landed += 1
    assert landed > 150


def test_a_drop_past_a_fixed_card_goes_ahead_of_the_card_named(conn):
    # source: home-rest-G1.md §6 -- the clock keeps B 3 while the card after it closes up behind the one that left
    conn.execute("INSERT INTO home_day (day, layout_json, made_at) VALUES ('2026-06-15', ?, 'x')",
                 (json.dumps({"flow": ["night", "scatter", "life1", "early", "slope", "cool", "oldest", "newfinds"]}),))
    conn.commit()
    cards = page(conn)["B"]
    assert cards.index("clock") == 3
    key, target = cards[2], cards[4]
    hl.move(day(conn), key, target, "B")
    after = page(conn)["B"]
    assert after.index(key) < after.index(target)


def test_a_drop_at_the_end_is_the_last_card(conn):
    # source: home-rest-G1.md §6 -- dropped after the last card
    key = page(conn)["B"][1]
    hl.move(day(conn), key, None, "B")
    assert page(conn)["B"][-1] == key


def placed(conn, key="scatter", state=None, seed=1):
    """A flow card dragged to a place far from its turn in the flow; its (segment, index)."""
    conn.execute("INSERT INTO home_day (day, layout_json, made_at) VALUES ('2026-06-15', ?, 'x')",
                 (json.dumps({"flow": [key, "night", "life1", "early", "slope", "cool", "oldest", "newfinds"]}),))
    conn.commit()
    hl.move(day(conn), key, "rising", "B")
    if state:
        hl.act(day(conn), key, state)
    return page(conn)["B"].index(key)


@pytest.mark.parametrize("seed", range(6))
@pytest.mark.parametrize("state", [None, "keep"])
def test_hiding_a_placed_card_puts_the_newcomer_in_its_place(conn, state, seed):
    # source: home-rest-G1.md §5.5 -- "Hidden: leaves now, and the next newcomer takes its place"
    index = placed(conn, state=state)
    before = page(conn)
    hl.act(day(conn, seed=seed), "scatter", "hide")
    after = page(conn)
    was = before["A"] + before["B"]
    assert after["A"] == before["A"] and len(after["B"]) == len(before["B"])
    assert after["B"][index] not in was
    assert after["B"][:index] + after["B"][index + 1:] == before["B"][:index] + before["B"][index + 1:]


def test_a_dragged_card_that_stops_qualifying_is_replaced_there_and_forgets_its_place(conn):
    # source: home-rest-G1.md §4 -- "replaced at once by the next newcomer, in the same place"; §6 -- "pinned to
    # that place until it rotates out"
    index = placed(conn)
    before = page(conn)
    after = page(conn, can=ALL - {"scatter"})
    assert after["B"][index] not in before["A"] + before["B"]
    assert after["B"][:index] == before["B"][:index]
    assert (rows(conn)["scatter"]["segment"], rows(conn)["scatter"]["place"]) == (None, None)


def test_a_dragged_card_in_a_spotlight_forgets_its_place_and_a_kept_one_does_not(conn):
    # source: home-rest-G1.md §6 -- a place lasts until the card leaves the page; §8.1 -- Always show "puts it on
    # the page once it leaves the spotlight"
    placed(conn)
    page(conn, excluded=("scatter",))
    assert rows(conn)["scatter"]["segment"] is None
    placed_night = page(conn)["B"][-1]
    hl.move(day(conn), "night", placed_night if placed_night != "night" else "rising", "B")
    hl.act(day(conn), "night", "keep")
    page(conn, excluded=("night",))
    assert rows(conn)["night"]["segment"] == "B"


def test_bring_back_takes_a_dragged_cards_place_on_the_page(conn):
    # source: home-rest-G1.md §7.1 -- "in the place of the rotating card that has been up longest"
    index = placed(conn)
    hl.act(day(conn), "night", "hide")
    conn.execute("UPDATE home_shown SET since = '2026-01-01T00:00:00Z' WHERE card_key = 'scatter'")
    conn.commit()
    hl.act(day(conn), "night", "back")
    after = page(conn)["B"]
    assert after[index] == "night" and rows(conn)["scatter"]["segment"] is None


def test_put_back_in_rotation_leaves_the_card_where_it_is(conn):
    # source: home-rest-G1.md §5.5 -- "Put back in rotation" unpins it; nothing says it moves
    placed(conn, state="keep")
    before = page(conn)
    hl.act(day(conn), "scatter", "rotate")
    assert page(conn) == before and rows(conn)["scatter"]["segment"] is None


def test_hiding_a_card_that_is_not_on_the_page_changes_nothing_on_it(conn):
    # source: home-rest-G1.md §5.5 -- a newcomer takes the hidden card's place, and this one had none
    before = page(conn)
    away = next(k for k in hl.ROTATING if k in ALL and k not in before["A"] + before["B"])
    hl.act(day(conn), away, "hide")
    assert page(conn) == before


@pytest.mark.parametrize("days, waits", [(14, True), (15, False)])
def test_a_card_shown_in_the_last_fourteen_days_waits(conn, days, waits):
    # source: home-rest-G1.md §5.2 -- "Cards shown in the last 14 days are skipped unless nothing else is left"
    last = f"2026-06-{15 - days:02d}" if days < 15 else "2026-05-31"
    conn.execute("INSERT INTO home_shown (card_key, since, last_day) VALUES ('night', NULL, ?)", (last,))
    firsts = {hl.candidates(hl.Chosen(conn), (), "2026-06-15", random.Random(s))[0] for s in range(200)}
    assert ("night" not in firsts) is waits


def test_a_reset_on_a_new_day_still_makes_that_days_swap(conn):
    # source: home-rest-G1.md §4 -- the first visit in a home day makes its layout
    first, _ = day(conn).layout()
    later = hl.reset(day(conn, NOW + DAY, seed=2))
    assert len(set(first) - set(later)) == 1


def test_a_day_with_more_cards_than_places_drops_the_one_up_longest(conn):
    # source: home-rest-G1.md §4 -- the flow holds the cards on the page and no others
    first, _ = day(conn).layout()
    extra = [k for k in hl.ROTATING if k in ALL and k not in first][:2]
    conn.execute("UPDATE home_day SET layout_json = ?", (json.dumps({"flow": first + extra}),))
    conn.commit()
    flow, _ = day(conn).layout()
    now = page(conn)
    assert set(flow) == set(now["A"] + now["B"]) - FIXED
    assert len(flow) < len(first) + 2


def test_hiding_a_kept_card_that_is_in_a_spotlight_moves_nothing(conn):
    # source: home-rest-G1.md §8.1 -- a spotlight stays up; the card is only kept out of the grids
    placed(conn, state="keep")
    before = page(conn, excluded=("scatter",))
    hl.act(day(conn, excluded=("scatter",)), "scatter", "hide")
    assert page(conn, excluded=("scatter",)) == before
    assert rows(conn)["scatter"]["state"] == "hidden"


@pytest.mark.parametrize("wrong", ["itself", "other_segment", "away", "target_unknown", "bad_segment"])
def test_a_drop_that_names_nothing_on_the_page_is_refused_and_changes_nothing(conn, wrong):
    # source: home-rest-G1.md §6 -- the drop posts a card on the page and the card it was dropped before there
    before = page(conn)
    key, away = before["B"][1], next(k for k in hl.ROTATING if k in ALL and k not in before["A"] + before["B"])
    args = {"itself": (key, key, "B"), "other_segment": (key, before["A"][1], "B"),
            "away": (away, before["B"][0], "B"), "target_unknown": (key, "bogus", "B"),
            "bad_segment": (key, before["B"][3], "Z")}[wrong]
    with pytest.raises(hl.Refused) as refused:
        hl.move(day(conn), *args)
    conn.rollback()
    assert refused.value.status == (400 if wrong in ("target_unknown", "bad_segment") else 409)
    assert page(conn) == before and not rows(conn)
