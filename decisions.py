"""Grouping decisions, shared and own, and the build that turns them into an
account's groups (docs/specs/accounts-AB2.md §9).

**Decisions are stored; groups are built.** One `apply_partition` call (its labels)
plus its `mark_reviewed_pairs` call (its pairs) is one decision. An account keeps its
own in `grouping_decision*`; what accounts offer each other, and what the server's
auto-group decided, is in the catalog's `shared_group_decision*`. The account's
`canonical_group` / `track_group` / `reviewed_pair` stay as the *built* state every
reader already uses, so detection, scoring and the pages do not know any of this.

A build starts from singletons of the tracks the account can see and replays, lowest
precedence first so the last applied wins (§9.2, AE2 §5.3): the auto-group's guesses,
other accounts' hand decisions (newest first, so the oldest wins among them), the
certain auto-group decisions, then the account's own, oldest first. Only certain and
own decisions mark pairs reviewed. A group whose members did not change keeps its id, so
`/song/<id>` links survive a rebuild.

An own decision is applied to the built state directly *and* recorded; because own
decisions are last in precedence that equals a rebuild. A change to the shared lists
bumps `catalog_meta.shared_version`, and an account whose built version differs
rebuilds in a coalescing worker of its own (`request_build`), showing the last built
state until it finishes.

Imports canonical and artists; nothing they import imports this, and neither does
scoring, so a build can ask for a recompute without a cycle.
"""

import logging
import threading
from collections import defaultdict
from itertools import combinations

import api_log
import artists
import canonical
import db
import jobs
import scoring

log = logging.getLogger(__name__)

BUILT_KEY = "shared_built_version"
INHERIT_KEY = "inherit_shared"
# The order track_group and the decision tables keep their columns in. Not
# canonical.TIER_ORDER, which runs finest first.
_TIERS = ("song", "version", "recording", "release")
_CHUNK = 500


# -- Labels and pairs ------------------------------------------------------


def _pair(a, b):
    return (a, b) if a < b else (b, a)


def all_pairs(track_ids):
    return [_pair(a, b) for a, b in combinations(sorted(set(track_ids)), 2)]


def _chunks(items, size=_CHUNK):
    items = list(items)
    for start in range(0, len(items), size):
        yield items[start : start + size]


def _label_row(track_id, tier_labels):
    return (track_id, *(str(tier_labels[tier]) for tier in _TIERS))


# -- Reading decisions ----------------------------------------------------
#
# A decision is {"id", "decided_at", "labels": {track: {tier: label}}, "pairs": [(a, b)],
# "auto": bool}. The three sources have the same tables in different files, so one
# loader serves them with the table names swapped.


def _load(conn, head, track_table, pair_table, where="", params=(), order="ASC", auto=False):
    decisions = {}
    for row in conn.execute(
        f"SELECT * FROM {head} {where} ORDER BY decided_at {order}, id {order}", params
    ):
        decisions[row["id"]] = {
            "id": row["id"], "decided_at": row["decided_at"], "labels": {}, "pairs": [], "auto": auto,
            # Only an auto decision says: a guess is certain = False (AE2 §5.2).
            "certain": bool(row["certain"]) if auto else True,
        }
    if not decisions:
        return []
    for row in conn.execute(f"SELECT * FROM {track_table}"):
        d = decisions.get(row["decision_id"])
        if d is not None:
            d["labels"][row["track_id"]] = {tier: row[f"{tier}_label"] for tier in _TIERS}
    if pair_table:
        for row in conn.execute(f"SELECT * FROM {pair_table}"):
            d = decisions.get(row["decision_id"])
            if d is not None:
                d["pairs"].append((row["track_id_a"], row["track_id_b"]))
    return list(decisions.values())


def own_decisions(conn):
    return _load(conn, "grouping_decision", "grouping_decision_track", "grouping_decision_pair")


#: The hidden-row rule (admin-portal-AF2.md §7): a hand decision of an account whose
#: contributing an admin turned off is in the table and counts nowhere, until it is
#: turned back on. Every reader of shared hand decisions says this, and the pruner
#: alone does not.
NOT_HIDDEN = "account_id NOT IN (SELECT account_id FROM contribution_off)"


def shared_hand_decisions(conn, exclude_account=None, include_hidden=False):
    """Other accounts' contributed decisions, newest first. Those of an account with
    contributing off are left out unless `include_hidden` (only the pruner asks)."""
    where = "WHERE source = 'hand' AND (? IS NULL OR account_id != ?)"
    if not include_hidden:
        where += f" AND {NOT_HIDDEN}"
    return _load(
        conn, "shared_group_decision", "shared_group_decision_track", "shared_group_decision_pair",
        where=where, params=(exclude_account, exclude_account), order="DESC",
    )


def auto_decisions(conn):
    """The server's auto-group decisions, certain and guessed. Only a certain one
    carries pairs: every pair inside it is reviewed. A guess marks nothing, which is
    what keeps its groups in the review queue (AE2 §5.3)."""
    decisions = _load(
        conn, "shared_group_decision", "shared_group_decision_track", None,
        where="WHERE source = 'auto'", auto=True,
    )
    for d in decisions:
        d["pairs"] = all_pairs(d["labels"]) if d["certain"] else []
    return decisions


# -- Contributing (D16) ----------------------------------------------------


def auto_index(conn, track_ids=None):
    """{track_id: (auto decision id, release label)} for the tracks given, or for
    every track a *certain* auto decision holds. A guess is not here on purpose: a
    hand decision that contradicts one is still contributed (AE2 §5.3)."""
    index = {}
    base = (
        "SELECT t.track_id, t.decision_id, t.release_label FROM shared_group_decision_track t "
        "JOIN shared_group_decision d ON d.id = t.decision_id "
        "WHERE d.source = 'auto' AND d.certain = 1"
    )
    if track_ids is None:
        rows = conn.execute(base).fetchall()
    else:
        rows = []
        for chunk in _chunks(track_ids):
            rows += conn.execute(
                f"{base} AND t.track_id IN ({','.join('?' * len(chunk))})", chunk
            ).fetchall()
    for r in rows:
        index[r["track_id"]] = (r["decision_id"], r["release_label"])
    return index


def conflicts_with_auto(labels, index):
    """True when `labels` relates any two tracks that share an auto decision any
    other way than auto-group does: the same song, version and recording, and the
    same release exactly when auto-group put them on the same album. A hand decision
    that does is somebody's correction of auto-group, and nobody inherits those
    (D16)."""
    held = defaultdict(list)
    for track_id in labels:
        if track_id in index:
            held[index[track_id][0]].append(track_id)
    for tracks in held.values():
        for a, b in combinations(tracks, 2):
            la, lb = labels[a], labels[b]
            if any(la[t] != lb[t] for t in ("song", "version", "recording")):
                return True
            if (la["release"] == lb["release"]) != (index[a][1] == index[b][1]):
                return True
    return False


def _insert_shared(conn, account_id, own_id, decided_at, labels, pairs):
    shared_id = conn.execute(
        "INSERT INTO shared_group_decision (source, account_id, own_decision_id, decided_at) "
        "VALUES ('hand', ?, ?, ?)",
        (account_id, own_id, decided_at),
    ).lastrowid
    conn.executemany(
        "INSERT INTO shared_group_decision_track (decision_id, track_id, song_label, version_label, "
        "recording_label, release_label) VALUES (?, ?, ?, ?, ?, ?)",
        [(shared_id, *_label_row(t, l)) for t, l in labels.items()],
    )
    conn.executemany(
        "INSERT INTO shared_group_decision_pair (decision_id, track_id_a, track_id_b) VALUES (?, ?, ?)",
        [(shared_id, a, b) for a, b in pairs],
    )


def prune_shared_conflicts(conn):
    """After an auto-group run: takes out of the shared list every hand decision that
    now conflicts with it. The decision stays its author's own. Returns how many.
    Hidden decisions are pruned too (AF2 §7): turning contributing back on must not
    revive a decision auto-group has since overruled."""
    index = auto_index(conn)
    removed = 0
    for d in shared_hand_decisions(conn, include_hidden=True):
        if conflicts_with_auto(d["labels"], index):
            conn.execute("DELETE FROM shared_group_decision WHERE id = ?", (d["id"],))
            removed += 1
    return removed


# -- Recording own decisions ---------------------------------------------------


def _record(conn, labels, pairs):
    decided_at = conn.execute("SELECT strftime('%Y-%m-%dT%H:%M:%SZ', 'now')").fetchone()[0]
    own_id = conn.execute(
        "INSERT INTO grouping_decision (decided_at) VALUES (?)", (decided_at,)
    ).lastrowid
    conn.executemany(
        "INSERT INTO grouping_decision_track (decision_id, track_id, song_label, version_label, "
        "recording_label, release_label) VALUES (?, ?, ?, ?, ?, ?)",
        [(own_id, *_label_row(t, l)) for t, l in labels.items()],
    )
    conn.executemany(
        "INSERT INTO grouping_decision_pair (decision_id, track_id_a, track_id_b) VALUES (?, ?, ?)",
        [(own_id, a, b) for a, b in pairs],
    )
    return own_id, decided_at


def apply(conn, labels, pairs):
    """One grouping decision: applied to the account's groups, recorded as its own,
    and offered to the shared list. `labels` may be empty for a decision that only
    marks pairs reviewed. The caller commits, and asks for the recompute after.

    Raises ValueError from apply_partition for labels it refuses, before anything
    is recorded."""
    db.begin_write(conn)
    pairs = sorted({_pair(a, b) for a, b in pairs})
    result = canonical.apply_partition(conn, labels) if labels else {"tracks": {}, "dragged_in": []}
    canonical.mark_reviewed_pairs(conn, pairs)
    own_id, decided_at = _record(conn, labels, pairs)
    if not conflicts_with_auto(labels, auto_index(conn, list(labels))):
        before = db.shared_version(conn)
        _insert_shared(conn, conn.account_id, own_id, decided_at, labels, pairs)
        after = db.bump_shared_version(conn)
        # This account already holds what it just contributed: don't make it rebuild
        # for its own decision, but only if it was current before.
        if db.get_meta(conn, BUILT_KEY) == str(before):
            db.set_meta(conn, BUILT_KEY, str(after))
    return result


# -- The inherit switch (D18) -----------------------------------------------------


def inherits(conn):
    return db.get_meta(conn, INHERIT_KEY) != "0"


def set_inherit(conn, on):
    """Flipping it makes this account rebuild, and nobody else."""
    db.set_meta(conn, INHERIT_KEY, "1" if on else "0")
    conn.execute("DELETE FROM meta WHERE key = ?", (BUILT_KEY,))


# -- Building (§9.2) ------------------------------------------------------------


def _group_dump(conn):
    """{track_id: (song, version, recording, release)}, and the created_at of each
    group id."""
    tracks = {
        r["track_id"]: (r["song_id"], r["version_id"], r["recording_id"], r["release_id"])
        for r in conn.execute(
            "SELECT track_id, song_id, version_id, recording_id, release_id FROM track_group"
        )
    }
    created = {r["id"]: r["created_at"] for r in conn.execute("SELECT id, created_at FROM canonical_group")}
    return tracks, created


def _members(tracks, tier_index):
    members = defaultdict(set)
    for track_id, ids in tracks.items():
        members[ids[tier_index]].add(track_id)
    return members


def _seed_singletons(conn, old_tracks, old_created, old_members):
    """Starts the rebuild from singletons that keep the ids an old singleton group
    had, so the common case (an untouched track) costs no remapping at all. A track
    whose four old groups were not all singletons gets fresh ones from
    ensure_track_groups, and the id it had is handed back by _keep_old_ids."""
    for index, tier in enumerate(_TIERS):
        conn.executemany(
            "INSERT INTO canonical_group (id, tier, created_at) VALUES (?, ?, ?)",
            [(gid, tier, old_created[gid]) for gid, m in old_members[index].items() if len(m) == 1],
        )
    visible = {r["track_id"] for r in conn.execute("SELECT track_id FROM track")}
    conn.executemany(
        "INSERT INTO track_group (track_id, song_id, version_id, recording_id, release_id) "
        "VALUES (?, ?, ?, ?, ?)",
        [
            (t, *ids)
            for t, ids in old_tracks.items()
            if t in visible and all(len(old_members[i][ids[i]]) == 1 for i in range(4))
        ],
    )


def _apply_decision(conn, decision, group_tracks):
    """Replays one decision onto the build in progress, dropping members the account
    cannot see. A grouping left with fewer than two members is skipped."""
    labels = {t: l for t, l in decision["labels"].items() if t in group_tracks}
    applied = {}
    if len(labels) >= 2:
        applied = canonical.apply_partition(conn, labels, cleanup=False, ensure=False)["tracks"]
    pairs = [(a, b) for a, b in decision["pairs"] if a in group_tracks and b in group_tracks]
    canonical.mark_reviewed_pairs(conn, pairs, decided_at=decision["decided_at"])
    return applied


def build(conn):
    """Rebuilds the account's groups, reviewed pairs and aliases from decisions, in
    one transaction, and commits. Returns whether anything changed."""
    changed = rebuild(conn)
    conn.commit()
    return changed


def rebuild(conn):
    """build() without the commit, for a caller that checks the result before it keeps
    it (migrate_ae2.py). Takes the write lock before reading anything, so a decision
    saved while this runs waits for it instead of being missed by the lists it loaded."""
    if not conn.in_transaction:
        conn.execute("BEGIN IMMEDIATE")
    inherit = inherits(conn)
    version = db.shared_version(conn)
    old_tracks, old_created = _group_dump(conn)
    old_pairs = {
        (r["track_id_a"], r["track_id_b"]) for r in conn.execute("SELECT track_id_a, track_id_b FROM reviewed_pair")
    }

    # Loaded up front: after the reset below the tables hold a half-built state.
    shared = shared_hand_decisions(conn, exclude_account=conn.account_id) if inherit else []
    autos = auto_decisions(conn)
    owns = own_decisions(conn)
    pins = [r["track_id"] for r in conn.execute("SELECT track_id FROM representative_pin")]
    auto_run = conn.execute("SELECT COALESCE(MAX(id), 0) FROM auto_group_run").fetchone()[0]

    alias_changed = artists.rebuild(conn, inherit)

    conn.execute("PRAGMA defer_foreign_keys = ON")
    conn.execute("DELETE FROM track_group")
    conn.execute("DELETE FROM canonical_group")
    conn.execute("DELETE FROM reviewed_pair")
    # A new id is always above every old one (AUTOINCREMENT), unless sqlite_sequence
    # was left behind by a restored file -- keep it ahead so the remap below can never
    # collide with a fresh group.
    top = max(old_created, default=0)
    conn.execute(
        "UPDATE sqlite_sequence SET seq = MAX(seq, ?) WHERE name = 'canonical_group'", (top,)
    )
    _seed_singletons(conn, old_tracks, old_created, [_members(old_tracks, i) for i in range(4)])
    canonical.ensure_track_groups(conn)
    group_tracks = {r["track_id"] for r in conn.execute("SELECT track_id FROM track_group")}

    # Lowest precedence first (AE2 §5.3): the guesses, then other accounts' hand
    # decisions, then the certain auto decisions, then the account's own. A guess
    # carries no pairs, so only certain and own decisions mark anything reviewed.
    for decision in autos:
        if not decision["certain"]:
            _apply_decision(conn, decision, group_tracks)
    for decision in shared:
        _apply_decision(conn, decision, group_tracks)
    auto_ids = set()
    for decision in autos:
        if decision["certain"]:
            for tiers in _apply_decision(conn, decision, group_tracks).values():
                auto_ids.update(tiers.values())
    auto_signatures = set()
    if auto_ids:
        mid_tracks, _ = _group_dump(conn)
        for index, tier in enumerate(_TIERS):
            for gid, members in _members(mid_tracks, index).items():
                if gid in auto_ids:
                    auto_signatures.add((tier, frozenset(members)))
    for decision in owns:
        _apply_decision(conn, decision, group_tracks)
    canonical.cleanup_all_tiers(conn)

    _keep_old_ids(conn, old_tracks, old_created)
    _flag_auto(conn, auto_signatures, auto_run)
    _reapply_pins(conn, pins)

    new_tracks, _ = _group_dump(conn)
    new_pairs = {
        (r["track_id_a"], r["track_id_b"]) for r in conn.execute("SELECT track_id_a, track_id_b FROM reviewed_pair")
    }
    changed = alias_changed or new_tracks != old_tracks or new_pairs != old_pairs
    db.set_meta(conn, BUILT_KEY, str(version))
    return changed


def _keep_old_ids(conn, old_tracks, old_created):
    """A group whose members are exactly an old group's gets the old id back (§9.2).
    Run after cleanup, so every row is final."""
    new_tracks, _ = _group_dump(conn)
    in_use = {r["id"] for r in conn.execute("SELECT id FROM canonical_group")}
    for index, tier in enumerate(_TIERS):
        old_by_members = {frozenset(m): gid for gid, m in _members(old_tracks, index).items()}
        column = f"{tier}_id"
        for gid, members in _members(new_tracks, index).items():
            wanted = old_by_members.get(frozenset(members))
            # An old id that a different group holds now (a seeded singleton's id can
            # end up on the rest of a group its track then left) is left alone: a
            # group with a new id is a cost, a primary key collision is a failed build.
            if wanted is None or wanted == gid or wanted in in_use:
                continue
            in_use.add(wanted)
            conn.execute(
                "INSERT INTO canonical_group (id, tier, created_at) VALUES (?, ?, ?)",
                (wanted, tier, old_created[wanted]),
            )
            conn.execute(f"UPDATE track_group SET {column} = ? WHERE {column} = ?", (wanted, gid))
            conn.execute("DELETE FROM canonical_group WHERE id = ?", (gid,))


def _flag_auto(conn, signatures, run_id):
    if not signatures:
        return
    tracks, _ = _group_dump(conn)
    for index, tier in enumerate(_TIERS):
        for gid, members in _members(tracks, index).items():
            if (tier, frozenset(members)) in signatures:
                conn.execute("UPDATE canonical_group SET auto_run_id = ? WHERE id = ?", (run_id, gid))


def _reapply_pins(conn, pins):
    """A pin counts only while its group still has company: a track that was ungrouped
    since, or whose group a shared decision has since changed, must not be handed the
    pin of a group it no longer anchors."""
    for track_id in pins:
        row = conn.execute("SELECT song_id FROM track_group WHERE track_id = ?", (track_id,)).fetchone()
        if row is None:
            continue
        size = conn.execute("SELECT COUNT(*) FROM track_group WHERE song_id = ?", (row["song_id"],)).fetchone()[0]
        if size >= 2:
            conn.execute(
                "UPDATE canonical_group SET representative_track_id = ? WHERE id = ?",
                (track_id, row["song_id"]),
            )


# -- Staying built --------------------------------------------------------------


def is_stale(conn):
    return db.get_meta(conn, BUILT_KEY) != str(db.shared_version(conn))


class _State:
    def __init__(self):
        self.lock = threading.Lock()
        self.pending = False
        self.alive = False
        self.failed_key = None


_states = {}
_states_lock = threading.Lock()


def _state(account_id):
    with _states_lock:
        return _states.setdefault(account_id, _State())


def reset_state():
    with _states_lock:
        _states.clear()


def worker_alive(account_id):
    return _state(account_id).alive


def request_build():
    """Asks for the thread's account to be rebuilt in the background, and returns at
    once. Coalescing, like scoring's recompute worker: a request during a build is
    absorbed by one more pass."""
    account_id = api_log.current_account()
    state = _state(account_id)
    with state.lock:
        state.pending = True
        if state.alive:
            return
        state.alive = True
    try:
        threading.Thread(target=_worker, args=(account_id,), daemon=True).start()
    except Exception:
        with state.lock:
            state.alive = False
        raise


def _worker(account_id):
    state = _state(account_id)
    idle = False
    try:
        api_log.account_context.set(account_id)
        conn = db.connect(account_id)
        try:
            while True:
                with state.lock:
                    # Exits while the account's job holds its slot, dropping the ask:
                    # nothing is lost, because ensure_built re-asks on the next request
                    # for as long as the built version is behind.
                    if not state.pending or jobs.active(account_id):
                        # Down under the lock that decided to exit, so an ask landing
                        # next starts a new worker instead of being cleared by this
                        # one's finally.
                        state.pending = False
                        state.alive = False
                        idle = True
                        return
                    state.pending = False
                key = (db.get_meta(conn, BUILT_KEY), db.shared_version(conn))
                try:
                    if build(conn):
                        scoring.recompute(conn)
                    state.failed_key = None
                except Exception:
                    conn.rollback()
                    state.failed_key = key
                    log.exception("grouping build failed for account %s", account_id)
                    return
        finally:
            conn.close()
    finally:
        if not idle:
            with state.lock:
                state.pending = False
                state.alive = False


def ensure_built(conn):
    """The request-time check: two small reads. Asks for a rebuild when the account's
    built version is behind the shared lists, unless that exact state just failed (a
    repeatable failure must not spin). Never builds inline."""
    account_id = conn.account_id
    state = _state(account_id)
    if not is_stale(conn) or state.alive or jobs.active(account_id):
        return False
    key = (db.get_meta(conn, BUILT_KEY), db.shared_version(conn))
    if key == state.failed_key:
        return False
    request_build()
    return True


# -- What others decided, for the review toggle (D20) -------------------------------


def inherited_items(conn):
    """Other accounts' hand grouping decisions this account can see and has no own
    decision over, as lists of the track ids it can see, for the review queue's
    "Show others' decisions" toggle. Each is shown as it currently stands in this
    account, so the editor is the usual one; saving it records an own decision, which
    is what takes it out of this list. Empty while the account does not inherit.

    Never says whose a decision was, or that there was more than one: decisions over
    the same visible tracks are one item."""
    if not inherits(conn):
        return []
    visible = {r["track_id"] for r in conn.execute("SELECT track_id FROM track")}
    own_pairs = {
        (r["track_id_a"], r["track_id_b"]) for r in conn.execute("SELECT track_id_a, track_id_b FROM grouping_decision_pair")
    }
    seen, items = set(), []
    for d in shared_hand_decisions(conn, exclude_account=conn.account_id):
        tracks = sorted(t for t in d["labels"] if t in visible)
        key = tuple(tracks)
        if len(tracks) < 2 or key in seen:
            continue
        seen.add(key)
        pairs = [p for p in d["pairs"] if p[0] in visible and p[1] in visible] or all_pairs(tracks)
        if set(pairs) <= own_pairs:
            continue
        items.append(tracks)
    return items


def own_covers(conn, track_ids):
    """Whether every pair among `track_ids` is inside an own decision -- what makes a
    shared queue item settled for this account."""
    own_pairs = {
        (r["track_id_a"], r["track_id_b"]) for r in conn.execute("SELECT track_id_a, track_id_b FROM grouping_decision_pair")
    }
    return set(all_pairs(track_ids)) <= own_pairs


def inherited_alias_pairs(conn):
    """The alias counterpart: other accounts' hand alias decisions over artists this
    account can see, without the author, newest first, one entry per pair."""
    if not inherits(conn):
        return []
    mine = {
        artists._pair_key(r["artist_id_a"], r["artist_id_b"])
        for r in conn.execute("SELECT artist_id_a, artist_id_b FROM alias_decision WHERE artist_id_b IS NOT NULL")
    }
    seen, out = set(), []
    for d in artists.shared_decisions(conn, exclude_account=conn.account_id):
        key = artists._pair_key(d["artist_id_a"], d["artist_id_b"])
        if key in seen or key in mine:
            continue
        known = {
            r["artist_id"]
            for r in conn.execute(
                "SELECT artist_id FROM artist WHERE artist_id IN (?, ?)", key
            )
        }
        if len(known) < 2:
            continue
        seen.add(key)
        out.append({"artist_id_a": key[0], "artist_id_b": key[1], "kind": d["kind"]})
    return out
