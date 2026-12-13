"""Artist identity: Spotify issues more than one artist id for the same
artist, so detection and every artist-level aggregate must compare resolved
ids (see docs/specs/detection-artist-model.md). Owns artist_alias and
reviewed_artist_pair only; never touches track or membership.

Read-only w.r.t. Spotify -- no calls here."""

from collections import defaultdict

import db
import normalize
import scoring


def _pair_key(a, b):
    return (a, b) if a < b else (b, a)


# -- Per-track artist sets, for detection --------------------------------


def artist_sets(conn):
    """{track_id: {"artist_ids", "primary_ids", "featured_ids"}} with every
    id resolved through artist_alias. Tracks with no credits are absent."""
    sets = defaultdict(lambda: {"artist_ids": set(), "primary_ids": set(), "featured_ids": set()})
    for row in conn.execute("SELECT track_id, artist_id, role FROM track_artist_role"):
        rec = sets[row["track_id"]]
        rec["artist_ids"].add(row["artist_id"])
        rec["primary_ids" if row["role"] == "primary" else "featured_ids"].add(row["artist_id"])
    return sets


# -- The alias engine ----------------------------------------------------
#
# Pure: a state in, a decision applied, a state out. One implementation for the
# live writers below, for an account's rebuild (decisions.py) and for the server's
# auto-group, which needs the shared aliases alone -- three callers that must never
# disagree about what "same" does (accounts-AB2.md §9.2).
#
# State is {"aliases": {artist_id: (canonical_id, decided_at)},
#           "reviewed": {(artist_id_a, artist_id_b): decided_at}}.


def new_state():
    return {"aliases": {}, "reviewed": {}}


def _state_group(state, artist_id):
    """Every id that resolves to the same canonical artist as artist_id,
    including artist_id and the canonical id itself."""
    aliases = state["aliases"]
    canonical = aliases[artist_id][0] if artist_id in aliases else artist_id
    members = {a for a, (c, _at) in aliases.items() if c == canonical}
    return members | {canonical, artist_id}


def apply_decision(state, decision):
    """One mark_same / mark_not_same / unmerge applied to `state`, in place.

    A `same` merges both artists' alias groups onto one canonical id, so a third
    id joining two doesn't strand the first pair. The canonical is the one the
    decision recorded when its author made it (chosen from scores that day); if
    that id is no longer in the merged group the lowest id stands in, so a replay
    never depends on today's scores."""
    kind, a, b = decision["kind"], decision["artist_id_a"], decision.get("artist_id_b")
    at = decision["decided_at"]
    aliases, reviewed = state["aliases"], state["reviewed"]
    if kind == "same":
        group = _state_group(state, a) | _state_group(state, b)
        canonical = decision.get("canonical_artist_id")
        if canonical not in group:
            canonical = min(group)
        for artist_id in [x for x, (c, _t) in aliases.items() if x in group or c in group]:
            del aliases[artist_id]
        for artist_id in sorted(group):
            if artist_id != canonical:
                aliases[artist_id] = (canonical, at)
        if decision.get("mark_reviewed", 1):
            reviewed.setdefault(_pair_key(a, b), at)
    elif kind == "not_same":
        reviewed.setdefault(_pair_key(a, b), at)
    elif kind == "unmerge":
        # Drops the alias row and forgets every review tying this artist to its
        # former group, returning those pairs to the queue -- nothing here is a
        # one-way door. Clearing only the pair against the canonical id would
        # strand the rest: in a 3+-id group the review that merged this artist may
        # have been recorded against a sibling, so the group is read before the
        # alias row goes.
        if a not in aliases:
            return
        group = _state_group(state, a)
        del aliases[a]
        for other in group - {a}:
            reviewed.pop(_pair_key(a, other), None)
    else:
        raise ValueError(f"unknown alias decision kind {kind!r}")


def replay(decisions):
    """The state after `decisions`, applied in the order given."""
    state = new_state()
    for decision in decisions:
        apply_decision(state, decision)
    return state


def load_state(conn):
    return {
        "aliases": {
            r["artist_id"]: (r["canonical_artist_id"], r["decided_at"])
            for r in conn.execute("SELECT artist_id, canonical_artist_id, decided_at FROM artist_alias")
        },
        "reviewed": {
            (r["artist_id_a"], r["artist_id_b"]): r["decided_at"]
            for r in conn.execute("SELECT artist_id_a, artist_id_b, decided_at FROM reviewed_artist_pair")
        },
    }


def store_state(conn, state):
    """Replaces artist_alias and reviewed_artist_pair with `state`. Both are small
    (hundreds of rows), so wholesale beats working out a diff."""
    conn.execute("DELETE FROM artist_alias")
    conn.execute("DELETE FROM reviewed_artist_pair")
    conn.executemany(
        "INSERT INTO artist_alias (artist_id, canonical_artist_id, decided_at) VALUES (?, ?, ?)",
        [(a, c, at) for a, (c, at) in sorted(state["aliases"].items())],
    )
    conn.executemany(
        "INSERT INTO reviewed_artist_pair (artist_id_a, artist_id_b, decided_at) VALUES (?, ?, ?)",
        [(a, b, at) for (a, b), at in sorted(state["reviewed"].items())],
    )


# -- Recording decisions (accounts-AB2.md §9.1, §9.3) --------------------------
#
# Every curation write is applied to the account's tables, recorded as an own
# decision, and offered to the shared list. Nothing auto-aliases, so an alias
# decision always enters it.

_NOW = "strftime('%Y-%m-%dT%H:%M:%SZ', 'now')"


def own_decisions(conn):
    return [
        dict(r)
        for r in conn.execute("SELECT * FROM alias_decision ORDER BY decided_at, id")
    ]


def shared_decisions(conn, exclude_account=None, newest_first=True):
    """The shared hand alias decisions, optionally without one account's own. Those
    of an account with contributing off are hidden (admin-portal-AF2.md §7)."""
    order = "DESC" if newest_first else "ASC"
    return [
        dict(r)
        for r in conn.execute(
            "SELECT * FROM catalog.shared_alias_decision WHERE (? IS NULL OR account_id != ?) "
            "AND account_id NOT IN (SELECT account_id FROM catalog.contribution_off) "
            f"ORDER BY decided_at {order}, id {order}",
            (exclude_account, exclude_account),
        )
    ]


def rebuild(conn, inherit):
    """The account's alias tables from its decisions: other accounts' shared
    ones first (newest first, so the oldest is applied last and wins), then its
    own oldest first, which beat everything (§9.2). Returns whether the tables
    changed."""
    before = load_state(conn)
    decisions = []
    if inherit:
        decisions += shared_decisions(conn, exclude_account=conn.account_id)
    decisions += own_decisions(conn)
    after = replay(decisions)
    if after != before:
        store_state(conn, after)
        return True
    return False


def _record(conn, kind, a, b, canonical, mark_reviewed=1):
    """Applies, records and contributes one decision; the caller commits."""
    decision = {
        "kind": kind, "artist_id_a": a, "artist_id_b": b,
        "canonical_artist_id": canonical, "mark_reviewed": mark_reviewed,
        "decided_at": conn.execute(f"SELECT {_NOW}").fetchone()[0],
    }
    state = load_state(conn)
    apply_decision(state, decision)
    store_state(conn, state)
    own_id = conn.execute(
        "INSERT INTO alias_decision (kind, artist_id_a, artist_id_b, canonical_artist_id, "
        "mark_reviewed, decided_at) VALUES (?, ?, ?, ?, ?, ?)",
        (kind, a, b, canonical, mark_reviewed, decision["decided_at"]),
    ).lastrowid
    return decision, own_id


def _contribute(conn, decision, own_id):
    conn.execute(
        "INSERT INTO catalog.shared_alias_decision (account_id, own_decision_id, kind, artist_id_a, "
        "artist_id_b, canonical_artist_id, mark_reviewed, decided_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (conn.account_id, own_id, decision["kind"], decision["artist_id_a"], decision["artist_id_b"],
         decision["canonical_artist_id"], decision["mark_reviewed"], decision["decided_at"]),
    )


def _alias_group(conn, artist_id):
    return _state_group(load_state(conn), artist_id)


def _canonical_of(conn, artist_ids):
    """The id with the highest all_time score (docs/specs/scoring-H.md
    §11.3); ties broken by id ascending, so the choice is stable across
    runs."""
    scores = scoring.artist_scores(conn, list(artist_ids))
    return sorted(artist_ids, key=lambda a: (-scores.get(a, {}).get("all_time", 0.0), a))[0]


def mark_same(conn, artist_id_a, artist_id_b):
    db.begin_write(conn)
    group = _alias_group(conn, artist_id_a) | _alias_group(conn, artist_id_b)
    decision, own_id = _record(conn, "same", artist_id_a, artist_id_b, _canonical_of(conn, group))
    _contribute(conn, decision, own_id)
    _shared_changed(conn)
    conn.commit()
    _request_auto_group()
    scoring.request_recompute()


def mark_not_same(conn, artist_id_a, artist_id_b):
    db.begin_write(conn)
    decision, own_id = _record(conn, "not_same", artist_id_a, artist_id_b, None)
    _contribute(conn, decision, own_id)
    _shared_changed(conn)
    conn.commit()
    _request_auto_group()


def unmerge(conn, artist_id):
    """Drops the alias row and forgets the reviews tying this artist to its
    former group (apply_decision). Withdraws this account's own shared `same`
    decisions that merged the artist, rather than contributing the unmerge: with
    oldest-wins an unmerge would lose to the very decision it undoes, and the
    point of it is to take back an opinion, not to add one."""
    db.begin_write(conn)
    state = load_state(conn)
    if artist_id not in state["aliases"]:
        return
    group = _state_group(state, artist_id)
    _record(conn, "unmerge", artist_id, None, None)
    conn.execute(
        "DELETE FROM catalog.shared_alias_decision WHERE account_id = ? AND kind = 'same' "
        "AND (artist_id_a = ? OR artist_id_b = ?)",
        (conn.account_id, artist_id, artist_id),
    )
    _shared_changed(conn)
    conn.commit()
    _request_auto_group()
    scoring.request_recompute()


def _shared_changed(conn):
    """Tells every other account its shared inputs moved (decisions.py reads it)."""
    db.bump_shared_version(conn)


def _request_auto_group():
    """The server's auto-group reads the shared alias decisions (shared_alias_state),
    so a change to them can change what it groups, and nothing else would ask it to
    look again until the next job ended. Called after the commit: its worker reads
    through a connection of its own. Imported here because canonical_autogroup
    imports this module."""
    import canonical_autogroup

    canonical_autogroup.request_run()


def shared_alias_state(conn):
    """The alias state the server's auto-group reads: every account's hand
    decisions and nothing else, never any account's own state (§9.5) -- so its
    result is the same whoever's ingest triggered it. Hidden ones (contributing off,
    admin-portal-AF2.md §7) are not read."""
    return replay(
        dict(r)
        for r in conn.execute(
            "SELECT * FROM shared_alias_decision WHERE account_id NOT IN "
            "(SELECT account_id FROM contribution_off) ORDER BY decided_at DESC, id DESC"
        )
    )


def is_alias(conn, artist_id):
    return artist_id in load_state(conn)["aliases"]


def are_merged(conn, artist_id_a, artist_id_b):
    state = load_state(conn)
    return artist_id_b in _state_group(state, artist_id_a)


def shared_pair_rows(conn):
    """For /grouping's "Show others' decisions": the alias decisions other accounts
    made by hand over artists this account can see and has no decision over, each
    with both artists and whether they are merged here now."""
    from decisions import inherited_alias_pairs  # decisions imports this module

    rows = _artist_rows(conn)
    resolved = {
        r["artist_id"]: r["canonical_artist_id"]
        for r in conn.execute("SELECT artist_id, canonical_artist_id FROM artist_alias")
    }
    out = []
    for p in inherited_alias_pairs(conn):
        a, b = p["artist_id_a"], p["artist_id_b"]
        out.append({
            "a": {**rows[a], "sample_tracks": _sample_tracks(conn, a)},
            "b": {**rows[b], "sample_tracks": _sample_tracks(conn, b)},
            "merged": resolved.get(a, a) == resolved.get(b, b),
        })
    return out


# -- Candidate detection -------------------------------------------------


def _artist_rows(conn):
    counts_t = {
        r["artist_id"]: r["n"]
        for r in conn.execute("SELECT artist_id, COUNT(*) AS n FROM track_artist GROUP BY artist_id")
    }
    counts_a = {
        r["artist_id"]: r["n"]
        for r in conn.execute("SELECT artist_id, COUNT(*) AS n FROM album_artist GROUP BY artist_id")
    }
    rows = {}
    for r in conn.execute("SELECT artist_id, name, external_url FROM artist"):
        rows[r["artist_id"]] = {
            "artist_id": r["artist_id"],
            "name": r["name"],
            "external_url": r["external_url"],
            "track_count": counts_t.get(r["artist_id"], 0),
            "album_count": counts_a.get(r["artist_id"], 0),
        }
    return rows


def _sample_tracks(conn, artist_id, limit=4):
    """A few of the artist's tracks, `{"track_id", "name"}`, so the page can link each
    one the way it links the artist (owner's call at AF1's verify)."""
    return [
        {"track_id": r["track_id"], "name": r["name"]}
        for r in conn.execute(
            "SELECT t.track_id, t.name FROM track_artist ta JOIN track t ON t.track_id = ta.track_id "
            "WHERE ta.artist_id = ? ORDER BY t.name, t.track_id LIMIT ?",
            (artist_id, limit),
        )
    ]


def _candidate_id_pairs(conn, rows):
    """`(a, b)` artist ids, a < b, for every candidate pair: the decision of which
    pairs exist, with none of the per-pair detail candidate_pairs hydrates (the
    suggestions queue needs only the identities)."""
    reviewed = {
        (r["artist_id_a"], r["artist_id_b"])
        for r in conn.execute("SELECT artist_id_a, artist_id_b FROM reviewed_artist_pair")
    }
    resolved = {
        r["artist_id"]: r["canonical_artist_id"]
        for r in conn.execute("SELECT artist_id, canonical_artist_id FROM artist_alias")
    }

    buckets = defaultdict(list)
    for artist_id, rec in rows.items():
        buckets[normalize.base_string(rec["name"])].append(artist_id)

    pairs = []
    for _norm, ids in buckets.items():
        ids.sort()
        for i in range(len(ids)):
            for j in range(i + 1, len(ids)):
                a, b = ids[i], ids[j]
                if _pair_key(a, b) in reviewed:
                    continue
                if resolved.get(a, a) == resolved.get(b, b):
                    continue
                pairs.append((a, b))
    return pairs


def candidate_pair_ids(conn):
    """The candidate pairs as `(a, b)` id tuples, cheaply."""
    return _candidate_id_pairs(conn, _artist_rows(conn))


def candidate_pairs(conn):
    """Pairs whose names normalize equal but whose ids differ, minus those
    already judged or already resolving to the same canonical artist.

    Name collision is the only automatic signal, so a Kanye West / Ye split
    needs a hand-written row -- nothing depends on this being exhaustive."""
    rows = _artist_rows(conn)
    pairs = [
        {
            "a": {**rows[a], "sample_tracks": _sample_tracks(conn, a)},
            "b": {**rows[b], "sample_tracks": _sample_tracks(conn, b)},
        }
        for a, b in _candidate_id_pairs(conn, rows)
    ]
    # Scored as one 2-artist collection rather than comparing two separate
    # numbers (docs/specs/scoring-H.md §11.1) -- the combiner doesn't know or
    # care whether it's combining one artist or several, and "the pair's
    # score" is the score of everything either one credits.
    for p in pairs:
        p["score"] = scoring.artist_group_score(
            conn, [p["a"]["artist_id"], p["b"]["artist_id"]]
        )["all_time"]
    pairs.sort(key=lambda p: (-p["score"], p["a"]["name"].casefold(), p["a"]["artist_id"]))
    return pairs


def merged_groups(conn):
    """Existing merges, for the unmerge list: one entry per canonical artist
    carrying the aliased ids folded into it."""
    rows = _artist_rows(conn)
    groups = defaultdict(list)
    for r in conn.execute(
        "SELECT artist_id, canonical_artist_id, decided_at FROM artist_alias "
        "ORDER BY decided_at DESC"
    ):
        # The alias table also holds merges inherited from other accounts, over
        # artists this account may not be able to see: listing those would show it
        # another account's artist ids. A merge it can see half of still lists.
        if r["artist_id"] not in rows and r["canonical_artist_id"] not in rows:
            continue
        groups[r["canonical_artist_id"]].append(
            {**rows.get(r["artist_id"], {"artist_id": r["artist_id"], "name": "(unknown)"}),
             "decided_at": r["decided_at"]}
        )
    return [
        {"canonical": rows.get(cid, {"artist_id": cid, "name": "(unknown)"}), "aliases": aliases}
        for cid, aliases in groups.items()
    ]
