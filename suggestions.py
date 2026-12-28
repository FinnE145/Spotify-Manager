"""The navbar bell's items (docs/specs/advanced-mode-AF1.md §6, moved off the home page
by home-new-look-F.md §5.3): things that want this account's attention, gathered from the
pages that own them.

`for_bell(conn)` returns the rows to render, `dot(rows)` says what the bell shows,
`mark_seen(conn)` records what was on screen when it was opened and `dismiss(conn, kind)`
stores what was dismissed. **Dismissing hides a suggestion until something new arrives**: each
kind has a set of identities (the candidate pairs, the uris, the playlist id), a
dismissal stores the set as the *server* computes it at that moment -- never what the
browser says -- and a dismissed suggestion comes back once its current set has a
member the stored one lacks. A shrinking set therefore never brings one back, and
one new member does, whatever the total. **Once back, it stays** until it is
dismissed again or its set empties (owner's call at AF1's verify): coming back
deletes the stored dismissal, or acting on the new member alone would hide it
again while older ones are still waiting.

Reads `generations`, `artists` and `roundtrip` and the import and scrobble logs (the
Streaming history card, `history_reason`, and `scrobbling`); writes only its own `meta`
keys (`suggestion_dismissed:<kind>` and `bell_seen:<kind>`). `for_bell` deletes a
dismissal only when its kind comes back, and a seen set only when its kind empties, so a
bell fetch takes a write lock at most once per change. Nothing imports it but app.py. Later kinds (an
out-of-date versioned playlist name, a catch-all playlist missing tracks, ...) are
added here by the features that bring them.
"""

import json
import threading
from datetime import datetime, timezone

import api_log
import artists
import db
import generations
import listening
import roundtrip
import scoring

KEY_PREFIX = "suggestion_dismissed:"
SEEN_PREFIX = "bell_seen:"

# The closed set of kinds, in the order they are shown.
KINDS = ("scrobbling", "generation", "artists", "aliases", "loader", "history", "second_factor")

# How old the newest export may get before the history card says so, in months
# (docs/specs/onboarding-AD1.md §13.3). `meta.history_remind_months`; absent or unknown is
# the default.
REMIND_CHOICES = (1, 2, 3, 6, 12)
DEFAULT_REMIND_MONTHS = 3
REMIND_KEY = "history_remind_months"

# Measured on the dev library (15.7k tracks, 2026-12-12), warm: generation ~1ms,
# aliases <1ms, artists ~23ms, and the round-trip's work list ~78ms, which is over the
# ~50ms the spec allows the home page to spend on one kind. So that one -- and only
# that one -- is cached on the account's and catalog's `data_version`, through
# scoring's checker connection (the pragma is only meaningful relative to the one
# connection that reads it, and a cache keyed on anything cheaper would go stale
# whenever a pull or an import changed the queue).
_lock = threading.Lock()
_loader_cache = {}  # account id -> (data versions, the uris)


def reset_cache():
    with _lock:
        _loader_cache.clear()


def _remaining_uris_cached(conn):
    account_id = api_log.current_account()
    with _lock:
        version = scoring._versions(scoring._checker(account_id))
        hit = _loader_cache.get(account_id)
        if hit is None or hit[0] != version:
            hit = (version, set(roundtrip.remaining_uris(conn)))
            _loader_cache[account_id] = hit
        return hit[1]


def remind_months(conn):
    raw = db.get_meta(conn, REMIND_KEY)
    return int(raw) if raw in {str(n) for n in REMIND_CHOICES} else DEFAULT_REMIND_MONTHS


def set_remind_months(conn, months):
    """The one writer of the re-request interval. ValueError for anything but a choice.
    Does not commit."""
    if months not in REMIND_CHOICES:
        raise ValueError(months)
    db.set_meta(conn, REMIND_KEY, str(months))


def _months_before(moment, months):
    """`moment` less whole calendar months, the day clamped to the shorter month's."""
    index = moment.year * 12 + moment.month - 1 - months
    year, month = divmod(index, 12)
    month += 1
    for day in (moment.day, 30, 29, 28):
        try:
            return moment.replace(year=year, month=month, day=day)
        except ValueError:
            continue
    raise AssertionError("unreachable")


def _second(text):
    """A stored time to the second, as text, so an export's and a poll's compare."""
    return (text or "")[:19]


def history_reason(conn, now=None):
    """The one reason the Streaming history card shows, first that holds (§13.1), as
    `(reason, members, details)`, or None. `members` is what identifies the reason, so a
    dismissed card returns only for something new: `none`; `gap:<range_end>` and
    `poll:<id>`; `age:<range_end>`."""
    newest = conn.execute(
        "SELECT range_end FROM play_import WHERE error IS NULL AND range_end IS NOT NULL "
        "ORDER BY id DESC LIMIT 1"
    ).fetchone()
    if newest is None:
        return "none", {"none"}, {}
    ended = _second(newest["range_end"])
    members, details = set(), {}
    # No overlap: the first poll that read anything after the export starts later than
    # the export ends, so plays between the two are in neither.
    first = conn.execute(
        "SELECT oldest_played FROM scrobble_poll WHERE oldest_played IS NOT NULL "
        "AND substr(started_at, 1, 19) > ? ORDER BY id LIMIT 1", (ended,)
    ).fetchone()
    if first is not None and _second(first["oldest_played"]) > ended:
        members.add(f"gap:{newest['range_end']}")
        details.update(range_end=newest["range_end"], oldest_played=first["oldest_played"])
    for poll in conn.execute(
        "SELECT id, started_at FROM scrobble_poll WHERE gap_warning = 1 "
        "AND substr(started_at, 1, 19) > ? ORDER BY id", (ended,)
    ):
        members.add(f"poll:{poll['id']}")
        details["poll_at"] = poll["started_at"]
    if members:
        return "gap", members, details
    now = now or datetime.now(timezone.utc)
    cutoff = _months_before(now, remind_months(conn)).strftime("%Y-%m-%dT%H:%M:%S")
    if ended < cutoff:
        return "age", {f"age:{newest['range_end']}"}, {"range_end": newest["range_end"]}
    return None


def _members(conn, kind, extra=None):
    """The identities (a set of strings) that make up `kind` right now. Empty means
    there is nothing to suggest. `extra` carries what only the auth layer knows
    (`no_second_factor`), which the caller works out."""
    if kind == "scrobbling":
        states, good = listening.poller_stop(conn)
        return {f"{state}:{good['id'] if good else 0}" for state in states}
    if kind == "generation":
        pending = generations.pending_new_generation(conn)
        return {pending["playlist_id"]} if pending else set()
    if kind == "artists":
        # The identities only: candidate_pairs also hydrates sample tracks and a
        # score per pair, which this page does not show.
        return {f"{a}|{b}" for a, b in artists.candidate_pair_ids(conn)}
    if kind == "aliases":
        return set(roundtrip.review_uris(conn))
    if kind == "loader":
        # Without a playlist the round-trip cannot look anything up; with one,
        # the queue is its own business.
        if db.get_meta(conn, roundtrip.LOADER_META_KEY):
            return set()
        return _remaining_uris_cached(conn)
    if kind == "history":
        found = history_reason(conn)
        return found[1] if found else set()
    if kind == "second_factor":
        # One member that never changes, so a dismissal is permanent (§13.2).
        return {"none"} if (extra or {}).get("no_second_factor") else set()
    raise ValueError(kind)


def _stored(conn, key):
    raw = db.get_meta(conn, key)
    try:
        value = json.loads(raw) if raw else []
    except ValueError:
        return set()
    return set(value) if isinstance(value, list) else set()


def _shown(conn, kind, extra):
    """`kind`'s members and whether they are on the bell: not while a dismissal covers
    every one of them."""
    members = _members(conn, kind, extra)
    stored = _stored(conn, KEY_PREFIX + kind)
    return members, bool(members - stored), stored


def for_bell(conn, extra=None):
    """The rows to render, in KINDS order: `{"kind", "count", "new"}`, plus `playlist_id`
    and `name` for a generation. Absent kinds are simply not in the list. Deletes the
    dismissal of a kind that has come back and the seen set of one that has emptied; the
    caller commits."""
    rows = []
    for kind in KINDS:
        members, shown, stored = _shown(conn, kind, extra)
        if not members:
            if db.get_meta(conn, SEEN_PREFIX + kind) is not None:
                conn.execute("DELETE FROM meta WHERE key = ?", (SEEN_PREFIX + kind,))
        if not shown:
            continue
        if stored:
            conn.execute("DELETE FROM meta WHERE key = ?", (KEY_PREFIX + kind,))
        row = {"kind": kind, "count": len(members),
               "new": bool(members - _stored(conn, SEEN_PREFIX + kind))}
        if kind == "generation":
            pending = generations.pending_new_generation(conn)
            row["playlist_id"], row["name"] = pending["playlist_id"], pending["name"]
        elif kind == "history":
            row["reason"], _, details = history_reason(conn)
            row.update(details)
        elif kind == "scrobbling":
            states, good = listening.poller_stop(conn)
            row["states"] = states
            row["last_good"] = good["started_at"] if good else None
        rows.append(row)
    return rows


def dot(rows):
    """`new` while any item holds something not yet seen, `seen` once the bell has been
    opened, `none` when nothing is left."""
    if not rows:
        return "none"
    return "new" if any(row["new"] for row in rows) else "seen"


def mark_seen(conn, extra=None):
    """Stores, for every kind on the bell, the identities as the server computes them
    now -- never anything the request sent. Does not commit."""
    for kind in KINDS:
        members, shown, _ = _shown(conn, kind, extra)
        if shown:
            db.set_meta(conn, SEEN_PREFIX + kind, json.dumps(sorted(members)))


def dismiss(conn, kind, extra=None):
    """Stores `kind`'s current identities as dismissed. Raises ValueError for a kind
    outside KINDS. Does not commit."""
    if kind not in KINDS:
        raise ValueError(kind)
    db.set_meta(conn, KEY_PREFIX + kind, json.dumps(sorted(_members(conn, kind, extra))))
