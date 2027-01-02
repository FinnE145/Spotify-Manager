"""Home's rotating cards (docs/specs/home-rest-G1.md §3 to §7): the registry of cards, the
home day, the daily swap, the places, the packing, and the card menu's and drag's effects.

**No Flask, no Spotify request.** The one writer of `home_card`, `home_day` and
`home_shown`. Whether a card can show is its builder's answer, passed in as `can_show`
(§5.1): nothing here repeats a card's conditions. A refused action is `Refused`, and the
route turns it into a status. Any random choice takes its generator as an argument.

A key that is no longer in `CARDS` is ignored everywhere (§12).
"""

import copy
import json
import random
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import db

SLOW, NORMAL, FAST = 0, 1, 2
#: A newcomer's weight by its speed (§5.2).
WEIGHTS = {SLOW: 0.5, NORMAL: 1.0, FAST: 2.0}
#: Cards shown this recently are skipped unless nothing else is left (§5.2).
RECENT_DAYS = 14
#: Cells across at 4 across; A aims at 2 rows and B at 3 (§3.3).
CELLS = 4
ROWS = {"A": 2, "B": 3}
#: How short of full a segment takes rotating cards: A until 7 or 8, B until 10 to 12.
SLACK = {"A": 1, "B": 2}
#: Where a segment's curiosities go by default (§3.3): A 4, B 2; further ones spread out,
#: so no row is padded with more than two. A full segment has at most 1 in A and 2 in B;
#: only one short of cards needs three.
CURIOSITY_PLACES = {"A": (4, 1, 6), "B": (2, 5, 9)}


class Card:
    def __init__(self, key, number, title, width=1, speed=NORMAL, debut="rotation", session="a",
                 fixed=None, group=None):
        self.key, self.number, self.title = key, number, title
        self.width, self.speed, self.debut, self.session = width, speed, debut, session
        self.fixed = fixed  # (segment, place) for the six that never rotate
        self.group = group  # cards of one group are never put beside each other

    @property
    def rotating(self):
        return self.fixed is None


def _fixed(key, number, title, segment, place, width=1):
    return Card(key, number, title, width=width, fixed=(segment, place))


CARDS = {c.key: c for c in (
    _fixed("sessions", 13, "Listening sessions", "A", 0),
    _fixed("relative", 15, "Relative listening", "A", 2),
    _fixed("share", 16, "Top artists' share", "A", 3),
    _fixed("new", 20, "New vs familiar", "B", 0),
    _fixed("clock", 24, "Listening clock", "B", 3, width=2),
    _fixed("rising", 72, "Rising lately", "B", 6),
    Card("night", 14, "After midnight", speed=FAST),
    Card("early", 14, "Early morning", speed=FAST),
    Card("scatter", 19, "Short binges or steady favs", speed=FAST),
    Card("life1", 21, "Song lifelines", speed=FAST, group="life"),
    Card("life2", 21, "Song lifelines", speed=FAST, group="life"),
    Card("life3", 21, "Song lifelines", speed=FAST, group="life"),
    Card("share30", 23, "Top 5% artists' share", speed=FAST),
    Card("newfinds", 25, "Your top new finds"),
    Card("oldest", 26, "Oldest in rotation"),
    Card("slope", 27, "Risers and fallers", speed=FAST),
    Card("cool", 28, "Cooling off"),
    Card("albums", 29, "Albums to finish"),
    Card("comeback", 30, "Comebacks", speed=FAST),
    Card("known", 31, "How long you've known them", speed=FAST),
    Card("oddall", 41, "Songs out of their usual hours", width=2, speed=SLOW, debut="visual"),
    # A spotlight only, never in a grid (§8.4).
    Card("every", 33, "Every song you've loved", width=2, speed=SLOW, debut="spotlight"),
)}

ROTATING = tuple(k for k, c in CARDS.items() if c.rotating and c.debut != "spotlight")
FIXED = tuple(k for k, c in CARDS.items() if not c.rotating)
#: The curiosity places in the segments, as item keys.
CURIOSITY_PREFIX = "curio-"


class Refused(Exception):
    """An action that doesn't apply (a 409) or a request that names nothing (a 400)."""

    def __init__(self, status, reason):
        super().__init__(reason)
        self.status, self.reason = status, reason


# -- the day ------------------------------------------------------------------------


def home_day(now, zone):
    """The local date five hours ago, so a day runs 5 am to 5 am (§4). Wall-clock
    arithmetic: taking five real hours off would move the boundary on a DST night."""
    local = datetime.fromtimestamp(now, ZoneInfo(zone)).replace(tzinfo=None)
    return (local - timedelta(hours=5)).date().isoformat()


def _stamp(now):
    return datetime.fromtimestamp(now, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


# -- what the account chose -----------------------------------------------------------


class Chosen:
    """`home_card` and `home_shown` for the keys the code still has."""

    def __init__(self, conn):
        self.rows = {r["card_key"]: dict(r) for r in conn.execute("SELECT * FROM home_card")
                     if r["card_key"] in CARDS}
        self.shown = {r["card_key"]: dict(r) for r in conn.execute("SELECT * FROM home_shown")
                      if r["card_key"] in CARDS}

    def state(self, key):
        return self.rows.get(key, {}).get("state")

    def speed(self, key):
        return CARDS[key].speed + (self.rows.get(key, {}).get("speed_shift") or 0)

    def hidden(self):
        return [k for k in CARDS if self.state(k) == "hidden"]

    def kept(self):
        return [k for k in CARDS if CARDS[k].rotating and self.state(k) == "kept"]

    def place(self, key):
        row = self.rows.get(key)
        if row and row["segment"] in ROWS and row["place"] is not None:
            return row["segment"], row["place"]
        return None

    def set_at(self, key):
        return self.rows.get(key, {}).get("set_at") or ""


def _set_card(conn, key, **values):
    """Upserts one `home_card` row, keeping the columns not named."""
    row = conn.execute("SELECT * FROM home_card WHERE card_key = ?", (key,)).fetchone()
    data = {"state": None, "speed_shift": 0, "segment": None, "place": None, "set_at": None}
    if row:
        data.update({k: row[k] for k in data})
    data.update(values)
    conn.execute(
        "INSERT INTO home_card (card_key, state, speed_shift, segment, place, set_at) "
        "VALUES (:key, :state, :speed_shift, :segment, :place, :set_at) "
        "ON CONFLICT(card_key) DO UPDATE SET state = :state, speed_shift = :speed_shift, "
        "segment = :segment, place = :place, set_at = :set_at",
        {"key": key, **data},
    )


# -- places and packing -----------------------------------------------------------------


class Item:
    __slots__ = ("key", "width", "pinned", "curio")

    def __init__(self, key, width=1, pinned=False, curio=False):
        self.key, self.width, self.pinned, self.curio = key, width, pinned, curio

    def __repr__(self):
        return f"<{self.key} {self.width}>"


def pack(items, cells):
    """[(row, column)] for each item, packed the way `grid-auto-flow: row dense` does."""
    taken, out = set(), []
    for item in items:
        width = min(item.width, cells)
        row = 0
        while True:
            col = next((c for c in range(cells - width + 1)
                        if not any((row, c + i) in taken for i in range(width))), None)
            if col is not None:
                break
            row += 1
        taken.update((row, col + i) for i in range(width))
        out.append((row, col))
    return out


def holes(items, cells):
    """Empty cells in the rows the items use."""
    if not items:
        return 0
    places = pack(items, cells)
    rows = max(r for r, _ in places) + 1
    return rows * cells - sum(min(i.width, cells) for i in items)


def close_holes(items, cells):
    """Moves one-wide items that are not pinned to the end, curiosities first, while that
    removes holes (§3.3). Returns a new list."""
    items = list(items)
    for _ in range(len(items) * 2):
        now = holes(items, cells)
        if not now:
            break
        movable = sorted((i for i in items if not i.pinned and i.width == 1),
                         key=lambda i: not i.curio)
        for cand in movable:
            trial = [i for i in items if i is not cand] + [cand]
            if holes(trial, cells) < now:
                items = trial
                break
        else:
            break
    return items


def _claim(places, place, key):
    """`key` takes `place`; whoever had it takes the next open one (§3.2: the one placed
    last wins)."""
    holder = places.get(place)
    places[place] = key
    while holder is not None:
        place += 1
        holder, places[place] = places.get(place), holder


def fill_segments(flow, chosen, can_show, excluded=()):
    """The two segments' item lists and the flow cards that did not fit.

    `flow` is the day's unkept rotating cards in order. Returns
    ({"A": [Item], "B": [Item]}, [flow keys not placed])."""
    excluded = set(excluded)
    # (precedence, key, segment or None, place or None): the defaults first, then whatever was
    # placed by hand in the order it was, so the one placed last wins (§3.2).
    pinned = []
    for key in FIXED:
        if key not in excluded and can_show(key):
            moved = chosen.place(key)
            segment, place = moved or CARDS[key].fixed
            pinned.append(((1, chosen.set_at(key)) if moved else (0, ""), key, segment, place))
    for key in chosen.kept():
        # A kept card that cannot show lends its place to rotation (§5.6).
        if key not in excluded and can_show(key):
            where = chosen.place(key)
            pinned.append(((1, chosen.set_at(key)), key, *(where or (None, None))))
    loose = []
    for key in flow:
        if key in excluded:
            continue
        where = chosen.place(key)
        if where:
            pinned.append(((1, chosen.set_at(key)), key, *where))
        else:
            loose.append(key)
    pinned.sort(key=lambda p: p[0])

    places = {"A": {}, "B": {}}
    unplaced = []
    for _, key, segment, place in pinned:
        if segment is None:
            unplaced.append(key)
        else:
            _claim(places[segment], place, key)

    def cells_of(keys):
        return sum(CARDS[k].width for k in keys)

    # Kept cards with no place take the next open ones, A first (§7.2).
    for key in unplaced:
        segment = "A" if cells_of(places["A"].values()) + CARDS[key].width <= ROWS["A"] * CELLS else "B"
        place = 0
        while place in places[segment]:
            place += 1
        places[segment][place] = key

    segments = {}
    for name in ("A", "B"):
        rows = max(ROWS[name], -(-cells_of(places[name].values()) // CELLS))
        cap, least = rows * CELLS, rows * CELLS - SLACK[name]
        cells = cells_of(places[name].values())
        taken, rest = [], []
        for key in loose:
            width = CARDS[key].width
            if cells < least and cells + width <= cap:
                taken.append(key)
                cells += width
            else:
                rest.append(key)
        loose = rest
        # Too few cards: shorter by whole rows, and with none the segment is left out.
        if cells < least:
            rows = -(-cells // CELLS)
        cap = rows * CELLS

        ordered, queue = [], iter(taken)
        for index in range(len(places[name]) + len(taken)):
            if index in places[name]:
                ordered.append(Item(places[name][index], CARDS[places[name][index]].width, pinned=True))
            else:
                key = next(queue, None)
                if key is not None:
                    ordered.append(Item(key, CARDS[key].width))
        # A place past the end of the list: after everything, in place order.
        done = {i.key for i in ordered}
        ordered += [Item(k, CARDS[k].width, pinned=True)
                    for _, k in sorted(places[name].items()) if k not in done]
        ordered += [Item(k, CARDS[k].width) for k in queue]

        pad = max(cap - cells, 0)
        for n, at in enumerate(CURIOSITY_PLACES[name][:pad]):
            ordered.insert(min(at, len(ordered)), Item(f"{CURIOSITY_PREFIX}{name}{n}", curio=True))
        segments[name] = close_holes(ordered, CELLS)
    return segments, loose


class Placed:
    """One item at one width: its order, whether it is drawn narrow, left out, and which
    side of the lower spotlight it is on."""

    def __init__(self, key, order, narrow=False, hidden=False, above=True):
        self.key, self.order, self.narrow, self.hidden, self.above = key, order, narrow, hidden, above


def plan(segments, columns, lead=()):
    """{key: Placed} at 4 (`columns` 4), 3, 2 or 1 cards across (§3.4). `lead` is what
    band 1 moves below the rank pair at 3 across, ahead of A."""
    a, b = list(segments["A"]), list(segments["B"])
    out = {}
    if columns == 1:
        for above, items in ((True, a), (False, b)):
            for n, item in enumerate(items):
                out[item.key] = Placed(item.key, n, narrow=True, above=above)
        return out
    if columns != 3:
        cells = 4 if columns == 4 else 2
        for above, items in ((True, a), (False, b)):
            items = close_holes(items, cells)
            for n, item in enumerate(items):
                out[item.key] = Placed(item.key, n, above=above)
        return out

    seq = list(lead) + a + b
    total = sum(i.width for i in seq)
    # Curiosities are dropped until the count is a multiple of 3, B's last ones first.
    dropped = []
    for item in [i for i in reversed(seq) if i.curio]:
        if total % 3 == 0:
            break
        seq.remove(item)
        dropped.append(item)
        total -= 1
    seq = close_holes(seq, 3)
    narrow = set()
    while holes(seq, 3):
        # A two-wide card with no one-wide card left to sit beside it is drawn narrow.
        wide = [i for i in seq if i.width == 2]
        if not wide:
            break
        places = pack(seq, 3)
        rows = {}
        for item, (row, _) in zip(seq, places):
            rows.setdefault(row, []).append(item)
        lonely = next((i for row in sorted(rows) for i in rows[row]
                       if i.width == 2 and sum(x.width for x in rows[row]) < 3), wide[-1])
        narrow.add(lonely.key)
        seq = [Item(i.key, 1, i.pinned, i.curio) if i is lonely else i for i in seq]
        seq = close_holes(seq, 3)
    for n, (item, (row, _)) in enumerate(zip(seq, pack(seq, 3))):
        out[item.key] = Placed(item.key, n, narrow=item.key in narrow, above=row < 3)
    for item in dropped:
        out[item.key] = Placed(item.key, 0, hidden=True)
    return out


# -- who comes and goes ---------------------------------------------------------------


def _recent(chosen, key, today):
    last = chosen.shown.get(key, {}).get("last_day")
    if not last:
        return False
    return (datetime.fromisoformat(today) - datetime.fromisoformat(last)).days <= RECENT_DAYS


def in_rotation(chosen, excluded=(), ended=()):
    """The cards rotation may draw, whether or not they have the data: not hidden, not in a
    spotlight, and a weekly visual's only once its week is over (§5.1)."""
    return [k for k in ROTATING if k not in excluded and chosen.state(k) != "hidden"
            and (CARDS[k].debut != "visual" or k in ended)]


def candidates(chosen, on_page, today, rng, excluded=(), ended=()):
    """The pool in the order newcomers are tried: a weighted draw, cards shown in the last
    14 days only after everything else, the one gone longest first (§5.2)."""
    pool = [k for k in in_rotation(chosen, excluded, ended) if k not in on_page and chosen.state(k) != "kept"]
    fresh = [k for k in pool if not _recent(chosen, k, today)]
    out = []
    while fresh:
        weights = [WEIGHTS[min(max(chosen.speed(k), SLOW), FAST)] for k in fresh]
        pick = rng.choices(range(len(fresh)), weights=weights)[0]
        out.append(fresh.pop(pick))
    stale = sorted((k for k in pool if _recent(chosen, k, today)),
                   key=lambda k: (chosen.shown[k]["last_day"], k))
    return out + stale


def position_weight(index, length):
    """Position weights (§4): top third 2, bottom half 1.5, the rest 1."""
    at = index / length if length else 0
    if at < 1 / 3:
        return 2.0
    return 1.5 if at >= 0.5 else 1.0


def _beside(flow, index, key):
    group = CARDS[key].group
    if group is None:
        return False
    near = flow[max(0, index - 1):index + 1]
    return any(CARDS[k].group == group for k in near)


def insert_at(flow, key, rng):
    """`key` into the flow at a weighted random position, never beside its group."""
    spots = [i for i in range(len(flow) + 1) if not _beside(flow, i, key)] or list(range(len(flow) + 1))
    weights = [position_weight(i, len(flow)) for i in spots]
    flow.insert(spots[rng.choices(range(len(spots)), weights=weights)[0]], key)


class Day:
    """The day's layout: making it, settling it against what can show, and saving it."""

    def __init__(self, conn, now, zone, can_show, rng=None, excluded=(), ended=()):
        self.conn, self.now, self.zone = conn, now, zone
        self.can_show = can_show
        self.rng = rng or random.Random()
        self.excluded, self.ended = tuple(excluded), tuple(ended)
        self.today = home_day(now, zone)

    def _stored(self):
        row = self.conn.execute(
            "SELECT day, layout_json FROM home_day ORDER BY day DESC LIMIT 1").fetchone()
        if row is None:
            return None, []
        flow = json.loads(row["layout_json"]).get("flow", [])
        return row["day"], [k for k in flow if k in ROTATING]

    def _longest(self, chosen, flow):
        """The unkept rotating card up longest (ties: the flow's order)."""
        return min(flow, key=lambda k: (chosen.shown.get(k, {}).get("since") or "", flow.index(k)))

    def _newcomer(self, chosen, on_page):
        for key in candidates(chosen, on_page, self.today, self.rng, self.excluded, self.ended):
            if self.can_show(key):
                return key
        return None

    def replace(self, chosen, flow, key, newcomer):
        """`newcomer` where `key` is on the page now; `key` leaves the flow. Returns a new
        flow. `chosen` still holds `key`'s place.

        The flow's order is not the page's: a card with a place of its own can be anywhere in
        it. So for one of those the newcomer goes ahead of the next card the flow itself puts
        on the page."""
        flow = list(flow)
        if key in flow and chosen.place(key) is None:
            flow[flow.index(key)] = newcomer
            return flow
        segments, _ = fill_segments(flow, chosen, self.can_show, set(self.excluded) - {key})
        page = [i.key for name in ("A", "B") for i in segments[name]]
        after = page[page.index(key) + 1:] if key in page else []
        flow = [k for k in flow if k != key]
        following = next((k for k in after if k in flow and chosen.place(k) is None), None)
        flow.insert(flow.index(following) if following else len(flow), newcomer)
        return flow

    def settle(self, chosen, flow):
        """A card that can no longer show is replaced in its place; then the flow is
        grown or shrunk until the widths work out (§4). Returns a new flow."""
        flow = list(flow)
        for key in list(flow):
            gone = chosen.state(key) in ("kept", "hidden") or key in self.excluded
            if gone or not self.can_show(key):
                # A kept card left the flow for its own place: nothing replaces it.
                newcomer = None if chosen.state(key) == "kept" else self._newcomer(chosen, set(flow))
                if newcomer:
                    flow = self.replace(chosen, flow, key, newcomer)
                else:
                    flow.remove(key)
        while True:
            segments, rest = fill_segments(flow, chosen, self.can_show, self.excluded)
            loose = [k for k in rest if chosen.place(k) is None]
            if loose:
                flow.remove(self._longest(chosen, loose))
                continue
            short = any(sum(i.width for i in segments[s] if not i.curio) < ROWS[s] * CELLS - SLACK[s]
                        for s in ("A", "B"))
            if not short:
                return flow
            newcomer = self._newcomer(chosen, set(flow))
            if newcomer is None:
                return flow
            trial = list(flow)
            insert_at(trial, newcomer, self.rng)
            if fill_segments(trial, chosen, self.can_show, self.excluded)[1]:
                return flow  # no room for it: a two-wide card into a one-cell space
            flow = trial

    def make(self, chosen, previous):
        """Today's flow from the last one: one leaves, one comes, however long it has
        been (§4)."""
        flow = list(previous)
        leaving = [k for k in flow if chosen.state(k) not in ("kept", "hidden")]
        if leaving:
            gone = self._longest(chosen, leaving)
            flow.remove(gone)
            newcomer = self._newcomer(chosen, set(flow) | {gone})
            if newcomer:
                insert_at(flow, newcomer, self.rng)
            # Before the page is settled, or it could come straight back pinned.
            self._forget_place(chosen, gone)
        return self.settle(chosen, flow)

    def _forget_place(self, chosen, key):
        """A dragged card is pinned only until it leaves the page (§6)."""
        if chosen.place(key):
            _set_card(self.conn, key, segment=None, place=None, set_at=None)
            chosen.rows[key].update(segment=None, place=None, set_at=None)

    def layout(self):
        """(flow, chosen). Reads without a lock; takes the write lock before it reads
        again to change anything, so two tabs make one layout (§4)."""
        day, stored = self._stored()
        chosen = Chosen(self.conn)
        if day == self.today and self.settle_would_keep(chosen, stored):
            return stored, chosen
        db.begin_write(self.conn)
        day, stored = self._stored()
        chosen = Chosen(self.conn)
        flow = self.settle(chosen, stored) if day == self.today else self.make(chosen, stored)
        self.save(chosen, flow)
        self.conn.commit()
        return flow, Chosen(self.conn)

    def settle_would_keep(self, chosen, flow):
        """Whether today's stored flow still stands. The generator is put back, so asking
        doesn't move the draw that follows."""
        state = self.rng.getstate()
        try:
            return self.settle(chosen, flow) == flow
        finally:
            self.rng.setstate(state)

    def save(self, chosen, flow):
        """The day's row, `home_shown` for what is now on the page, and no place for a
        dragged card that has left it, whatever made it leave."""
        for key in ROTATING:
            if key not in flow and chosen.state(key) != "kept":
                self._forget_place(chosen, key)
        self.conn.execute("DELETE FROM home_day WHERE day != ?", (self.today,))
        self.conn.execute(
            "INSERT INTO home_day (day, layout_json, made_at) VALUES (?, ?, ?) "
            "ON CONFLICT(day) DO UPDATE SET layout_json = excluded.layout_json",
            (self.today, json.dumps({"flow": flow}), _stamp(self.now)))
        on_page = set(flow) | {k for k in chosen.kept() if k not in self.excluded}
        for key in on_page:
            since = chosen.shown.get(key, {}).get("since") or _stamp(self.now)
            self.conn.execute(
                "INSERT INTO home_shown (card_key, since, last_day) VALUES (?, ?, ?) "
                "ON CONFLICT(card_key) DO UPDATE SET since = excluded.since, last_day = excluded.last_day",
                (key, since, self.today))
        for key, row in chosen.shown.items():
            if key not in on_page and row["since"] is not None:
                self.conn.execute("UPDATE home_shown SET since = NULL WHERE card_key = ?", (key,))


# -- the card menu, drag and reset (§5.5, §6, §7) ----------------------------------------


def _where(segments, key):
    """(segment, index among its cards) of a card on the page, or None."""
    for name in ("A", "B"):
        cards = [i.key for i in segments[name] if not i.curio]
        if key in cards:
            return name, cards.index(key)
    return None


def act(day, key, action):
    """One card menu choice. Writes and commits, or raises `Refused` and writes nothing."""
    if key not in CARDS:
        raise Refused(400, "unknown_card")
    if action not in ("keep", "rotate", "more", "less", "hide", "back"):
        raise Refused(400, "unknown_action")
    card = CARDS[key]
    conn = day.conn
    db.begin_write(conn)
    stored_day, stored = day._stored()
    chosen = Chosen(conn)
    flow = day.settle(chosen, stored) if stored_day == day.today else day.make(chosen, stored)
    state, spot = chosen.state(key), key in day.excluded
    if not card.rotating or card.debut == "spotlight":
        raise Refused(409, "fixed_card")
    if action == "keep":
        if state == "hidden" or state == "kept" or not (spot or key in flow):
            raise Refused(409, "not_on_page")
        where = None if spot else _where(fill_segments(flow, chosen, day.can_show, day.excluded)[0], key)
        _set_card(conn, key, state="kept", segment=where and where[0], place=where and where[1],
                  set_at=_stamp(day.now))
        if key in flow:
            flow.remove(key)
    elif action == "rotate":
        if state != "kept":
            raise Refused(409, "not_kept")
        if not spot:
            flow = day.replace(chosen, flow, key, key)
        _set_card(conn, key, state=None, segment=None, place=None, set_at=None)
    elif action in ("more", "less"):
        step = 1 if action == "more" else -1
        if state == "hidden" or not SLOW <= chosen.speed(key) + step <= FAST:
            raise Refused(409, "no_such_speed")
        shift = (chosen.rows.get(key, {}).get("speed_shift") or 0) + step
        _set_card(conn, key, speed_shift=shift)
    elif action == "hide":
        if state == "hidden":
            raise Refused(409, "hidden_already")
        # A spotlight stays up; the card is only kept out of the grids and later ones.
        if key in flow or (state == "kept" and not spot and day.can_show(key)):
            newcomer = day._newcomer(chosen, set(flow) | {key})
            if newcomer:
                flow = day.replace(chosen, flow, key, newcomer)
            elif key in flow:
                flow.remove(key)
        _set_card(conn, key, state="hidden", segment=None, place=None, set_at=None)
    else:  # back
        if state != "hidden":
            raise Refused(409, "not_hidden")
        _set_card(conn, key, state=None)
        fresh = Chosen(conn)
        if not spot and key not in flow and CARDS[key].debut != "spotlight" and day.can_show(key):
            if flow:
                gone = day._longest(fresh, flow)
                flow = day.replace(fresh, flow, gone, key)
                day._forget_place(fresh, gone)
            else:
                flow.append(key)
    chosen = Chosen(conn)
    flow = day.settle(chosen, flow)
    day.save(chosen, flow)
    conn.commit()
    return flow


def _landing(day, chosen, flow, key, before, segment, cards):
    """The place that puts `key` where it was dropped among `cards`, the segment's others in
    order. Usually `before`'s index. But a card with a place of its own holds it while the
    rest close up behind the one that left, which can carry `before` past that index, so
    each place is tried and the one that comes out nearest to the drop is taken: ahead of
    `before` first, then with the fewest other cards on the wrong side."""
    drop = cards.index(before) if before is not None else len(cards)
    ahead = set(cards[:drop])
    trial = {"state": chosen.state(key), "speed_shift": 0, "segment": segment, "set_at": _stamp(day.now)}

    def off(place):
        there = copy.copy(chosen)
        there.rows = {**chosen.rows, key: {**trial, "place": place}}
        items = fill_segments(flow, there, day.can_show, day.excluded)[0][segment]
        page = [i.key for i in items if not i.curio]
        at = page.index(key)
        wrong = sum(1 for n, k in enumerate(page) if k in cards and (n < at) != (k in ahead))
        return before in page[:at], wrong, abs(place - drop)

    return min(range(len(cards) + 1), key=off)


def move(day, key, before, segment):
    """Pins `key` where it was dropped: in `segment`, ahead of `before` (the end with
    none). Returns whether the page should ask to keep it (§6)."""
    if key not in CARDS or segment not in ROWS or (before is not None and before not in CARDS):
        raise Refused(400, "unknown_card")
    conn = day.conn
    db.begin_write(conn)
    stored_day, stored = day._stored()
    chosen = Chosen(conn)
    flow = day.settle(chosen, stored) if stored_day == day.today else day.make(chosen, stored)
    segments = fill_segments(flow, chosen, day.can_show, day.excluded)[0]
    if _where(segments, key) is None or before == key:
        raise Refused(409, "not_on_page")
    cards = [i.key for i in segments[segment] if not i.curio and i.key != key]
    if before is not None and before not in cards:
        raise Refused(409, "not_on_page")
    place = _landing(day, chosen, flow, key, before, segment, cards)
    _set_card(conn, key, segment=segment, place=place, set_at=_stamp(day.now))
    chosen = Chosen(conn)
    flow = day.settle(chosen, flow)
    day.save(chosen, flow)
    conn.commit()
    return CARDS[key].rotating and chosen.state(key) != "kept"


def reset(day):
    """Undoes dragging only (§7.2): states and speeds stay."""
    conn = day.conn
    db.begin_write(conn)
    conn.execute("UPDATE home_card SET segment = NULL, place = NULL")
    stored_day, stored = day._stored()
    chosen = Chosen(conn)
    flow = day.settle(chosen, stored) if stored_day == day.today else day.make(chosen, stored)
    day.save(chosen, flow)
    conn.commit()
    return flow
