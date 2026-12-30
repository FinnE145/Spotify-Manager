"""The visual of the week (docs/specs/home-rest-G1.md §9, §11): its text files, the queue,
which week had which, and *Request a visual*.

**No Flask.** The one writer of the three catalog tables `visual_queue`, `visual_week` and
`visual_request`, and of `catalog_meta.weekly_visuals`. A file is read once at startup
(`load`); a bad one never stops the app, it is undrafted with the reason on the admin page.
Text is plain text: nothing here writes markup, and the templates escape it like
everything else. Callers pass a catalog connection (`db.connect_catalog()`), and these
functions commit, since each is one small write of its own.
"""

import pathlib
import random
import re
import tomllib
from datetime import date, datetime, timedelta, timezone

import db

FOLDER = pathlib.Path(__file__).resolve().parent / "visuals"
WEEKLY_KEY = "weekly_visuals"
#: The one that stands in the upper spotlight until the weekly visual is turned on.
FIRST = "oddall"
REQUEST_LENGTH = 1000
REQUESTS_PER_ACCOUNT = 3
MAILS_PER_HOUR = 10

#: What each card's file may use: the `{names}` and the marker names (§9.1).
OFFERS = {
    "oddall": (("morning_share", "best_song", "best_plays", "best_total", "best_part", "best_lift"),
               ("share", "best", "night")),
}

_NAME = re.compile(r"\{([^{}]*)\}")


class Visual:
    def __init__(self, path, card, title="", lede="", facts="", points=(), problem=None):
        self.path, self.card, self.title, self.lede, self.facts = path, card, title, lede, facts
        self.points, self.problem = list(points), problem

    @property
    def drafted(self):
        return self.problem is None


def _problem(card, title, lede, facts, points):
    if card not in OFFERS:
        return f"unknown card {card!r}"
    names, markers = OFFERS[card]
    if not title.strip():
        return "no title"
    if not lede.strip():
        return "no lede"
    if not any(p.get("head", "").strip() and p.get("body", "").strip() for p in points):
        return "no point"
    for point in points:
        if point.get("marker") not in markers:
            return f"unknown marker {point.get('marker')!r}"
    texts = [title, lede, facts] + [p.get(k, "") for p in points for k in ("head", "body")]
    for text in texts:
        for name in _NAME.findall(text):
            if name not in names:
                return f"unknown name {{{name}}}"
    return None


def read(path):
    """One file as a `Visual`; a file that can't be read is undrafted with the reason."""
    path = pathlib.Path(path)
    stem = path.stem.split("-", 1)[-1]
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
        card = str(data.get("card") or stem)
        title, lede, facts = (str(data.get(k, "")) for k in ("title", "lede", "facts"))
        points = [{k: str(v) for k, v in p.items()} for p in data.get("points", [])]
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError, AttributeError) as e:
        return Visual(path, stem, problem=f"can't be read: {type(e).__name__}")
    return Visual(path, card, title, lede, facts, points, _problem(card, title, lede, facts, points))


def load(folder=None):
    """{card key: Visual} in the files' order (their number)."""
    folder = pathlib.Path(folder or FOLDER)
    out = {}
    for path in sorted(folder.glob("*.toml")):
        visual = read(path)
        out[visual.card] = visual
    return out


FILES = load()


def fill(text, values):
    """`{name}` filled from `values`; a name with no value is left as written."""
    return _NAME.sub(lambda m: str(values.get(m[1], m[0])), text)


# -- the switch and the queue -------------------------------------------------------------


def weekly_on(cat):
    row = cat.execute("SELECT value FROM catalog_meta WHERE key = ?", (WEEKLY_KEY,)).fetchone()
    return bool(row) and row[0] == "on"


def week_start(now_day):
    """The Monday of the home day `now_day` (a 'YYYY-MM-DD' or a date): weeks run Monday 5 am
    to Monday 5 am, local to each account (§9.3)."""
    day = date.fromisoformat(now_day) if isinstance(now_day, str) else now_day
    return day - timedelta(days=day.weekday())


def set_weekly(cat, on, today):
    """Turning it on gives the first visual the week starting next Monday; turning it off
    removes any week that has not started (§9.3)."""
    monday = week_start(today)
    db.set_catalog_meta(cat, WEEKLY_KEY, "on" if on else "off")
    if on:
        if not cat.execute("SELECT 1 FROM visual_week LIMIT 1").fetchone():
            cat.execute("INSERT OR IGNORE INTO visual_week (week_start, card_key) VALUES (?, ?)",
                        ((monday + timedelta(days=7)).isoformat(), FIRST))
    else:
        cat.execute("DELETE FROM visual_week WHERE week_start > ?", (monday.isoformat(),))
    cat.commit()


def queue(cat, files=None):
    """The queue in order, adding any new file at its end. Rows:
    {"key", "visual", "position", "held", "finished", "week"}."""
    files = FILES if files is None else files
    known = {r[0] for r in cat.execute("SELECT card_key FROM visual_queue")}
    missing = [k for k in files if k not in known]
    if missing:
        top = cat.execute("SELECT COALESCE(MAX(position), 0) FROM visual_queue").fetchone()[0]
        for key in missing:
            top += 1
            cat.execute("INSERT OR IGNORE INTO visual_queue (card_key, position) VALUES (?, ?)", (key, top))
        cat.commit()
    weeks = {r[1]: r[0] for r in cat.execute("SELECT week_start, card_key FROM visual_week")}
    rows = []
    for r in cat.execute("SELECT card_key, position, held FROM visual_queue ORDER BY position, card_key"):
        visual = files.get(r[0])
        if visual is None:
            continue
        rows.append({"key": r[0], "visual": visual, "position": r[1], "held": bool(r[2]),
                     "finished": visual.drafted and not r[2], "week": weeks.get(r[0])})
    return rows


def move(cat, key, up, files=None):
    """Swaps a row with its neighbour; False when there is none or no such row."""
    rows = queue(cat, files)
    index = next((i for i, r in enumerate(rows) if r["key"] == key), None)
    other = None if index is None else index - 1 if up else index + 1
    if other is None or not 0 <= other < len(rows):
        return False
    rows[index], rows[other] = rows[other], rows[index]
    for position, row in enumerate(rows, 1):
        cat.execute("UPDATE visual_queue SET position = ? WHERE card_key = ?", (position, row["key"]))
    cat.commit()
    return True


def set_finished(cat, key, finished, files=None):
    """False for a card with no file or one that isn't drafted: it can't be marked (§9.2)."""
    files = FILES if files is None else files
    queue(cat, files)
    visual = files.get(key)
    if visual is None or (finished and not visual.drafted):
        return False
    cat.execute("UPDATE visual_queue SET held = ? WHERE card_key = ?", (0 if finished else 1, key))
    cat.commit()
    return True


# -- weeks ----------------------------------------------------------------------------------


class Week:
    """What the upper spotlight has this week: `key` is the visual (None for none),
    `scheduled` whether it is the week's own, `ended` the cards whose week is over."""

    def __init__(self, monday, key, scheduled, ended):
        self.monday, self.key, self.scheduled, self.ended = monday, key, scheduled, ended


def week(cat, today, files=None):
    """The week's visual for an account whose home day is `today`, giving a week one when
    the weekly visual is on and it has none (§9.3). Two accounts reaching Monday together
    agree, since the row is written with INSERT OR IGNORE."""
    monday = week_start(today).isoformat()
    began = cat.execute("SELECT 1 FROM visual_week WHERE week_start <= ? LIMIT 1", (monday,)).fetchone()
    ended = [r[0] for r in cat.execute("SELECT card_key FROM visual_week WHERE week_start < ?", (monday,))]
    if not began:
        # Never on (or not started yet): the first visual, as an ordinary spotlight.
        return Week(monday, FIRST, False, ended)
    row = cat.execute("SELECT card_key FROM visual_week WHERE week_start = ?", (monday,)).fetchone()
    if row is None and weekly_on(cat):
        ran = {r[0] for r in cat.execute("SELECT card_key FROM visual_week")}
        next_up = next((r["key"] for r in queue(cat, files) if r["finished"] and r["key"] not in ran), None)
        if next_up is not None:
            cat.execute("INSERT OR IGNORE INTO visual_week (week_start, card_key) VALUES (?, ?)",
                        (monday, next_up))
            cat.commit()
            row = cat.execute("SELECT card_key FROM visual_week WHERE week_start = ?", (monday,)).fetchone()
    return Week(monday, row[0] if row else None, row is not None, ended)


def stand_in(account_id, monday, pool):
    """An ordinary spotlight's pick: at random from `pool`, new each Monday and the same
    all week (§9.4)."""
    if not pool:
        return None
    return random.Random(f"{account_id}:{monday}").choice(sorted(pool))


def label(monday):
    """'Dec 14 to 20', or 'Dec 28 to Jan 3' across months."""
    a = date.fromisoformat(monday)
    b = a + timedelta(days=6)
    end = str(b.day) if a.month == b.month else f"{b:%b} {b.day}"
    return f"{a:%b} {a.day} to {end}"


# -- requests (§11) -------------------------------------------------------------------------


def _stamp(now):
    return datetime.fromtimestamp(now, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def add_request(cat, account_id, text, card_key, now):
    """Stores one request. Returns (status, mail): status "empty", "limit" or "stored", and
    whether a mail may be sent about it."""
    text = (text or "").strip()[:REQUEST_LENGTH]
    if not text:
        return "empty", False
    db.begin_write(cat)
    recent = cat.execute("SELECT COUNT(*) FROM visual_request WHERE account_id = ? AND at > ?",
                         (account_id, _stamp(now - 86400))).fetchone()[0]
    if recent >= REQUESTS_PER_ACCOUNT:
        cat.rollback()
        return "limit", False
    mails = cat.execute("SELECT COUNT(*) FROM visual_request WHERE at > ?",
                        (_stamp(now - 3600),)).fetchone()[0]
    cat.execute("INSERT INTO visual_request (account_id, at, card_key, text) VALUES (?, ?, ?, ?)",
                (account_id, _stamp(now), card_key, text))
    cat.commit()
    return "stored", mails < MAILS_PER_HOUR


def requests(cat):
    """Newest first."""
    return [dict(r) for r in cat.execute("SELECT * FROM visual_request ORDER BY id DESC")]


def set_done(cat, request_id, done, now):
    changed = cat.execute("UPDATE visual_request SET done_at = ? WHERE id = ?",
                          (_stamp(now) if done else None, request_id)).rowcount
    cat.commit()
    return bool(changed)
