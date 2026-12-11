"""Generations & tenure (docs/specs/generations-B.md). A generation is one
playlist in the chain of 36+ current-favs playlists; tenure is a version (or
song) group's presence across them, which is deliberately not the same thing
as membership (presence in any playlist).

generations() and tenures() are read-only and never commit, same as
canonical.py. Detection/confirm/decline own the generation table and
snapshot.generation_declined -- callers commit those.

Nothing here is materialized: tenure keys on version_id, which changes every
time a group is reviewed in the canonical queue, so this is all derived at
query time.

Since AE1 (docs/specs/everyone-settings-AE1.md §3) generations are a per-account
choice: three settings (whether generations exist for the account, whether new
playlists are suggested, and the name pattern the suggestion uses), generations
picked by hand, and an ordinal that is a generation's *position* ordered by
start date. This module is the one writer of those settings and of the
`generation` table. It never recomputes scores (scoring imports this module, so
the return edge would be a cycle): a caller that changes a generation or the
switch commits and then calls scoring.recompute, as app.py's routes do."""

from collections import defaultdict
from datetime import datetime

import db
import jobs

TIER_COLUMN = {"version": "version_id", "song": "song_id"}

# The settings live in the account's own `meta`; an absent key is the default,
# so nothing needs a migration or a row per account.
SETTING_ENABLED = "generations_enabled"
SETTING_SUGGEST = "generation_suggest"
SETTING_PATTERN = "generation_pattern"
DEFAULT_PATTERN = "v#.#.#"
MAX_PATTERN_LENGTH = 100


def enabled(conn):
    """Whether this account has generations at all (D2: on until switched off)."""
    return db.get_meta(conn, SETTING_ENABLED) != "0"


def suggesting(conn):
    """Whether a pull's new playlists are checked against the pattern."""
    return db.get_meta(conn, SETTING_SUGGEST) != "0"


def current_pattern(conn):
    return db.get_meta(conn, SETTING_PATTERN) or DEFAULT_PATTERN


def check_pattern(text):
    """The pattern as it would be stored, or ValueError saying why not. Trimmed;
    empty and over-long are refused (spec §3.2)."""
    text = (text or "").strip()
    if not text:
        raise ValueError("The pattern is empty.")
    if len(text) > MAX_PATTERN_LENGTH:
        raise ValueError(f"The pattern is longer than {MAX_PATTERN_LENGTH} characters.")
    return text


def matches(pat, name):
    """Whether the whole of `name` fits `pat`, ignoring case: `*` any run of
    characters (none included), `#` one or more digits, `?` exactly one
    character, everything else itself (spec §3.2, D17).

    **Not a regular expression.** The spec said to compile to one with
    everything else escaped; a table walk gives the same answers and cannot
    backtrack catastrophically, which fifty `*`s in a hundred-character pattern
    would make a `re` do on a playlist name that almost fits. The user's text
    never reaches `re` at all."""
    pat, name = pat.lower(), name.lower()
    # ok[j]: the pattern so far matches name[:j].
    ok = [True] + [False] * len(name)
    for ch in pat:
        new = [False] * (len(name) + 1)
        if ch == "*":
            new[0] = ok[0]
        for j in range(1, len(name) + 1):
            c = name[j - 1]
            if ch == "*":
                new[j] = ok[j] or new[j - 1]
            elif ch == "#":
                new[j] = c in "0123456789" and (ok[j - 1] or new[j - 1])
            elif ch == "?":
                new[j] = ok[j - 1]
            else:
                new[j] = c == ch and ok[j - 1]
        ok = new
    return ok[len(name)]


def set_settings(conn, on=None, suggest=None, pattern=None):
    """The one writer of the three settings; `None` leaves one alone. Raises
    ValueError for a pattern check_pattern refuses, before anything is written.
    Returns True when the switch changed, which is a scoring input, so the
    caller commits and recomputes. Caller commits."""
    stored = check_pattern(pattern) if pattern is not None else None
    changed = False
    if on is not None:
        changed = enabled(conn) != bool(on)
        db.set_meta(conn, SETTING_ENABLED, "1" if on else "0")
    if suggest is not None:
        db.set_meta(conn, SETTING_SUGGEST, "1" if suggest else "0")
    if stored is not None:
        db.set_meta(conn, SETTING_PATTERN, stored)
    return changed


def _tier_column(tier):
    try:
        return TIER_COLUMN[tier]
    except KeyError:
        raise ValueError(f"invalid tier: {tier!r}") from None


def generation_spans(conn):
    """Ordered per-generation rows with the tiled span: started_at is the
    earliest added_at in the generation's own playlist, **removed rows
    included** (AE1, owner's call: an unfollowed playlist's memberships are all
    ended, and a generation is the history of its playlist), ended_at is the
    next generation's started_at (None for the active one, whose span is
    still open). Tier-independent -- used directly by callers that just need
    the ordinal/name list (e.g. the tenure strip), and internally by
    generations() and tenures()."""
    rows = conn.execute(
        """
        SELECT g.ordinal, g.playlist_id, s.name, s.image_url,
               (SELECT MIN(m.added_at) FROM membership m
                WHERE m.playlist_id = g.playlist_id) AS started_at
        FROM generation g
        JOIN snapshot s ON s.playlist_id = g.playlist_id
        ORDER BY g.ordinal
        """
    ).fetchall()
    spans = [dict(row) for row in rows]
    for i, span in enumerate(spans):
        # The next span's started_at, skipping over any intervening
        # generation whose own started_at is NULL (a playlist with zero live
        # members) rather than taking spans[i + 1] unconditionally -- P1-015.
        # Without the skip, a mid-sequence empty generation would desync this
        # span's ended_at (falls back to "now" in tenures(), reading as still
        # open) even though a later, real generation already superseded it.
        span["ended_at"] = next(
            (s["started_at"] for s in spans[i + 1 :] if s["started_at"] is not None), None
        )
    return spans


def _presence_by_ordinal(conn, column):
    """{ordinal: {group_id, ...}} at the given tier column."""
    presence = defaultdict(set)
    for row in conn.execute(
        f"SELECT DISTINCT ordinal, {column} AS group_id FROM generation_presence"
    ):
        presence[row["ordinal"]].add(row["group_id"])
    return presence


def generations(conn, tier="version"):
    """The generation list, ordered by ordinal, with per-generation counts
    at the given tier. Requires canonical.ensure_track_groups(conn) to have
    already run (and committed) in this request -- generation_presence joins
    track_group and silently drops anything without a row there."""
    column = _tier_column(tier)
    spans = generation_spans(conn)
    presence = _presence_by_ordinal(conn, column)

    result = []
    for i, span in enumerate(spans):
        groups = presence.get(span["ordinal"], set())
        prev_groups = presence.get(spans[i - 1]["ordinal"], set()) if i > 0 else set()
        next_span = spans[i + 1] if i + 1 < len(spans) else None
        next_groups = presence.get(next_span["ordinal"], set()) if next_span else None

        carried_in = len(groups & prev_groups)
        result.append(
            {
                "ordinal": span["ordinal"],
                "playlist_id": span["playlist_id"],
                "name": span["name"],
                "image_url": span["image_url"],
                "started_at": span["started_at"],
                "ended_at": span["ended_at"],
                "group_count": len(groups),
                "carried_in": carried_in,
                "new_in": len(groups) - carried_in,
                "survived_out": len(groups & next_groups) if next_groups is not None else None,
            }
        )
    return result


def runs(ordinals):
    """Collapse a set of ordinals into (start, end) runs of consecutive
    integers, e.g. {5, 6, 7, 10} -> [(5, 7), (10, 10)]."""
    ordinals = sorted(ordinals)
    result = []
    start = prev = ordinals[0]
    for o in ordinals[1:]:
        if o == prev + 1:
            prev = o
        else:
            result.append((start, prev))
            start = prev = o
    result.append((start, prev))
    return result


def presence_for_tracks(conn, track_ids):
    """The sorted ordinals any of `track_ids` was present in, from
    generation_presence. Same ensure_track_groups precondition as
    generations()/tenures()."""
    if not track_ids:
        return []
    placeholders = ",".join("?" for _ in track_ids)
    rows = conn.execute(
        f"SELECT DISTINCT ordinal FROM generation_presence WHERE track_id IN ({placeholders})",
        list(track_ids),
    ).fetchall()
    return sorted(row["ordinal"] for row in rows)


def tenures(conn, tier="version"):
    """One entry per group ever present in a generation, at the given tier.
    Same ensure_track_groups precondition as generations().

    Ties for longest run (more than one run of the same max length -- common,
    since a group present in just two non-consecutive generations is two
    length-1 runs) favour the earliest run: its span becomes `days`."""
    column = _tier_column(tier)
    spans = {span["ordinal"]: span for span in generation_spans(conn)}

    group_ordinals = defaultdict(set)
    for row in conn.execute(
        f"SELECT DISTINCT ordinal, {column} AS group_id FROM generation_presence"
    ):
        group_ordinals[row["group_id"]].add(row["ordinal"])

    now = jobs.now_iso()
    result = []
    for group_id, ordinals in group_ordinals.items():
        group_runs = runs(ordinals)
        lengths = [end - start + 1 for start, end in group_runs]
        tenure = max(lengths)
        start_ordinal, end_ordinal = group_runs[lengths.index(tenure)]

        start_at = spans[start_ordinal]["started_at"]
        end_at = spans[end_ordinal]["ended_at"] or now
        days = (datetime.fromisoformat(end_at) - datetime.fromisoformat(start_at)).days

        result.append(
            {
                "group_id": group_id,
                "runs": group_runs,
                "tenure": tenure,
                "total_generations": sum(lengths),
                "run_count": len(group_runs),
                "first_ordinal": min(ordinals),
                "last_ordinal": max(ordinals),
                "days": days,
            }
        )
    return result


def generation_view(conn, ordinal, tier, track_ids):
    """What /playlist/<id>?generation=1 overlays onto the tracklist
    (docs/specs/generations-B.md, reshaped by ui-framework-W.md §9.19).

    Returns a per-track label -- "carried" for a group this generation shares
    with the one before it, "new" for one it does not -- plus the span and how
    many groups survive into the next generation. `survived_out` is None for
    the newest generation, which has no next to survive into, and which the
    template renders differently from a genuine zero.

    **Per track, not two lists of groups.** The page shows this as a column in
    the tracklist it already renders, so building a `track_display` for every
    carried and new group would be ~100 representative lookups per view for
    rows nobody draws.

    tier is "version" or "song"; the route owns parsing it off the query
    string, and _tier_column whitelists it rather than interpolating."""
    column = _tier_column(tier)

    spans = generation_spans(conn)
    idx = next(i for i, s in enumerate(spans) if s["ordinal"] == ordinal)

    def _groups_at(at_ordinal):
        return {
            r[0]
            for r in conn.execute(
                f"SELECT DISTINCT {column} FROM generation_presence WHERE ordinal = ?",
                (at_ordinal,),
            )
        }

    this_groups = _groups_at(ordinal)
    prev_groups = _groups_at(spans[idx - 1]["ordinal"]) if idx > 0 else set()
    next_groups = _groups_at(spans[idx + 1]["ordinal"]) if idx + 1 < len(spans) else None

    label_by_track = {}
    if track_ids:
        placeholders = ",".join("?" for _ in track_ids)
        for row in conn.execute(
            f"SELECT track_id, {column} AS group_id FROM track_group "
            f"WHERE track_id IN ({placeholders})",
            list(track_ids),
        ):
            gid = row["group_id"]
            if gid is None or gid not in this_groups:
                continue
            label_by_track[row["track_id"]] = "carried" if gid in prev_groups else "new"

    return {
        "ordinal": ordinal,
        "tier": tier,
        "span": spans[idx],
        "label_by_track": label_by_track,
        "carried_count": sum(1 for v in label_by_track.values() if v == "carried"),
        "new_count": sum(1 for v in label_by_track.values() if v == "new"),
        "survived_out": len(this_groups & next_groups) if next_groups is not None else None,
    }


def start_date(conn, playlist_id):
    """When a playlist's history begins: its earliest added_at, removed rows
    included, or None for a playlist that never held a dated track."""
    return conn.execute(
        "SELECT MIN(added_at) FROM membership WHERE playlist_id = ?", (playlist_id,)
    ).fetchone()[0]


def _by_start(rows):
    """Oldest start first, a playlist with none last, name as the tie-break so
    the order never depends on row order."""
    return sorted(rows, key=lambda r: (r["started_at"] is None, r["started_at"] or "", r["name"]))


def addable_playlists(conn):
    """Every playlist of the account that is not a generation, unfollowed ones
    included (§3.5), each with its start date; newest start first, undated last."""
    rows = [
        dict(r)
        for r in conn.execute(
            """
            SELECT s.playlist_id, s.name, s.unfollowed_at,
                   (SELECT MIN(m.added_at) FROM membership m WHERE m.playlist_id = s.playlist_id) AS started_at
            FROM snapshot s
            WHERE s.playlist_id NOT IN (SELECT playlist_id FROM generation)
            """
        )
    ]
    dated = sorted((r for r in rows if r["started_at"] is not None), key=lambda r: (r["started_at"], r["name"]), reverse=True)
    return dated + sorted((r for r in rows if r["started_at"] is None), key=lambda r: r["name"])


def pending_new_generation(conn):
    """The undeclared playlist that looks most like a new generation, or None.
    A candidate is any playlist that is not a generation, was not declined and
    whose name fits the account's pattern; the one with the oldest start date is
    offered, and the rest come up in turn as each is resolved. Nothing is
    offered while generations or suggestions are off."""
    if not enabled(conn) or not suggesting(conn):
        return None
    pat = current_pattern(conn)
    candidates = _by_start(
        dict(r)
        for r in conn.execute(
            """
            SELECT s.playlist_id, s.name,
                   (SELECT MIN(m.added_at) FROM membership m WHERE m.playlist_id = s.playlist_id) AS started_at
            FROM snapshot s
            WHERE s.generation_declined = 0
              AND s.playlist_id NOT IN (SELECT playlist_id FROM generation)
            """
        )
        if matches(pat, r["name"])
    )
    return candidates[0] if candidates else None


def add_generation(conn, playlist_id):
    """Makes the playlist a generation at the position its start date gives
    (§3.3): before the first generation that started later, else last; every
    later ordinal moves up one. A playlist with no start date goes last. Clears a
    decline, since adding is the owner's own statement. Returns the new ordinal;
    adding a playlist that already is one changes nothing and returns its
    ordinal. Caller commits."""
    row = conn.execute("SELECT 1 FROM snapshot WHERE playlist_id = ?", (playlist_id,)).fetchone()
    if row is None:
        raise ValueError(f"no snapshot row for playlist {playlist_id}")
    have = conn.execute("SELECT ordinal FROM generation WHERE playlist_id = ?", (playlist_id,)).fetchone()
    if have is not None:
        return have["ordinal"]
    started = start_date(conn, playlist_id)
    ordinal = conn.execute("SELECT COALESCE(MAX(ordinal), 0) + 1 FROM generation").fetchone()[0]
    if started is not None:
        later = [s["ordinal"] for s in generation_spans(conn) if s["started_at"] is not None and s["started_at"] > started]
        if later:
            ordinal = min(later)
            # Two steps through negatives: an UPDATE moving a primary key up by one
            # collides with the row it is about to move, in rowid order.
            conn.execute("UPDATE generation SET ordinal = -ordinal - 1 WHERE ordinal >= ?", (ordinal,))
            conn.execute("UPDATE generation SET ordinal = -ordinal WHERE ordinal < 0")
    conn.execute("INSERT INTO generation (ordinal, playlist_id) VALUES (?, ?)", (ordinal, playlist_id))
    conn.execute("UPDATE snapshot SET generation_declined = 0 WHERE playlist_id = ?", (playlist_id,))
    return ordinal


def confirm_generation(conn, playlist_id):
    """The suggestion's yes: the same insert as adding by hand (§3.4), whose
    position comes from the playlist's start date and never from its name.
    Caller commits."""
    add_generation(conn, playlist_id)


def remove_generation(conn, playlist_id):
    """Deletes the generation, closes the gap above it and marks the playlist
    declined so the suggestion never offers it again (§3.3). A playlist that is
    not a generation is left alone. Caller commits."""
    row = conn.execute("SELECT ordinal FROM generation WHERE playlist_id = ?", (playlist_id,)).fetchone()
    if row is None:
        return
    conn.execute("DELETE FROM generation WHERE playlist_id = ?", (playlist_id,))
    # Ascending, so each row moves into the place the one before just left.
    conn.execute("UPDATE generation SET ordinal = ordinal - 1 WHERE ordinal > ?", (row["ordinal"],))
    decline_generation(conn, playlist_id)


def move_generation(conn, playlist_id, direction):
    """Swaps the generation with its neighbour, `direction` -1 (earlier) or +1
    (later). Does nothing at either end or for a playlist that is not one.
    Caller commits."""
    if direction not in (-1, 1):
        raise ValueError("direction must be -1 or 1")
    row = conn.execute("SELECT ordinal FROM generation WHERE playlist_id = ?", (playlist_id,)).fetchone()
    if row is None:
        return
    here, there = row["ordinal"], row["ordinal"] + direction
    other = conn.execute("SELECT playlist_id FROM generation WHERE ordinal = ?", (there,)).fetchone()
    if other is None:
        return
    conn.execute("UPDATE generation SET ordinal = 0 WHERE ordinal = ?", (here,))
    conn.execute("UPDATE generation SET ordinal = ? WHERE ordinal = ?", (here, there))
    conn.execute("UPDATE generation SET ordinal = ? WHERE ordinal = 0", (there,))


def decline_generation(conn, playlist_id):
    """Stops pending_new_generation from asking about this playlist again.
    Caller commits."""
    conn.execute(
        "UPDATE snapshot SET generation_declined = 1 WHERE playlist_id = ?", (playlist_id,)
    )
