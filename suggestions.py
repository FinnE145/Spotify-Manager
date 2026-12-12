"""The home page's suggestions queue (docs/specs/advanced-mode-AF1.md §6): things
that want this account's attention, gathered from the pages that own them.

`for_home(conn)` returns the rows to render and `dismiss(conn, kind)` stores what
was dismissed. **Dismissing hides a suggestion until something new arrives**: each
kind has a set of identities (the candidate pairs, the uris, the playlist id), a
dismissal stores the set as the *server* computes it at that moment -- never what the
browser says -- and a dismissed suggestion comes back once its current set has a
member the stored one lacks. A shrinking set therefore never brings one back, and
one new member does, whatever the total. **Once back, it stays** until it is
dismissed again or its set empties (owner's call at AF1's verify): coming back
deletes the stored dismissal, or acting on the new member alone would hide it
again while older ones are still waiting.

Reads `generations`, `artists` and `roundtrip`; writes only its own `meta` keys
(`suggestion_dismissed:<kind>`), and `for_home` deletes one only when its kind
comes back, so a home page load takes a write lock at most once per return. Nothing imports it but app.py. Later kinds (an
out-of-date versioned playlist name, a catch-all playlist missing tracks, ...) are
added here by the features that bring them.
"""

import json
import threading

import api_log
import artists
import db
import generations
import roundtrip
import scoring

KEY_PREFIX = "suggestion_dismissed:"

# The closed set of kinds, in the order they are shown.
KINDS = ("generation", "artists", "aliases", "loader")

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


def _members(conn, kind):
    """The identities (a set of strings) that make up `kind` right now. Empty means
    there is nothing to suggest."""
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
    raise ValueError(kind)


def _stored(conn, kind):
    raw = db.get_meta(conn, KEY_PREFIX + kind)
    try:
        value = json.loads(raw) if raw else []
    except ValueError:
        return set()
    return set(value) if isinstance(value, list) else set()


def for_home(conn):
    """The rows to render, in KINDS order: `{"kind", "count"}`, plus `playlist_id`
    and `name` for a generation. Absent kinds are simply not in the list. Deletes the
    dismissal of a kind that has come back; the caller commits."""
    rows = []
    for kind in KINDS:
        members = _members(conn, kind)
        stored = _stored(conn, kind)
        if not members - stored:
            continue
        if stored:
            conn.execute("DELETE FROM meta WHERE key = ?", (KEY_PREFIX + kind,))
        row = {"kind": kind, "count": len(members)}
        if kind == "generation":
            pending = generations.pending_new_generation(conn)
            row["playlist_id"], row["name"] = pending["playlist_id"], pending["name"]
        rows.append(row)
    return rows


def dismiss(conn, kind):
    """Stores `kind`'s current identities as dismissed. Raises ValueError for a kind
    outside KINDS. Does not commit."""
    if kind not in KINDS:
        raise ValueError(kind)
    db.set_meta(conn, KEY_PREFIX + kind, json.dumps(sorted(_members(conn, kind))))
