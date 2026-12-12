"""The owner's account update for AE2 (docs/specs/everyone-settings-AE2.md §6, D18, D19).

Run as `python -m migrate_ae2 --account <id> [--apply]`, by the owner, once, at deploy.
**Never imported by the app and never run from its startup** (a test reads the
imports): it rewrites an account's grouping decisions, which is the one thing nothing
else in the app may do on its own.

Without `--apply` it does everything below inside one transaction, prints what it
would change, and rolls back, so the account file is untouched. With `--apply` the
same run is committed, but only after every check passes; a failed check rolls
everything back. It names one account and touches no other. (The shared list, which
lives in the catalog, is written through the same connection and rolls back with it.)

1. Same ISRC within the tolerance is one recording: every pair of the account's tracks
   in one same-artist candidate group with the same ISRC and explicit flag and lengths
   within 5s that the account's groups put in different recordings is joined at song,
   version and recording (one new own decision per set of tracks linked that way).
2. Every voice memo that shares a song group with another track becomes its own song.
3. Own decisions that put tracks in one song and that the auto-group's certain and
   guessed decisions already agree with, at every tier for every pair, are deleted (one
   that only says its tracks are different songs is kept), and their reviewed pairs are recorded by a
   confirmation decision (pairs and no labels: the build marks them reviewed and
   otherwise ignores them, and it is never contributed to the shared list).
4. Before the commit: the account's groups rebuilt from its decisions equal the live
   state step 1 and 2 left, which differs from the state before the command only by
   exactly those joins and splits; every pair reviewed before is still reviewed;
   aliases and pins are unchanged.

It refuses unless the account's built state is current and the catalog's auto-group
decisions are what the current rules compute (the server runs auto-group at startup).

Its report names tracks, so it goes to the terminal and the review log and nowhere
else: never a file in the repo.
"""

import argparse
import os
import sys
from collections import defaultdict
from itertools import combinations

import canonical
import canonical_autogroup
import canonical_detect
import db
import decisions
import migrate_accounts

_TIERS = decisions._TIERS


class Refused(Exception):
    """A precondition or a check failed; nothing was changed."""


# -- Reading ----------------------------------------------------------------------


def _titles(conn, track_ids):
    rows = {
        r["track_id"]: r["name"]
        for r in conn.execute(
            f"SELECT track_id, name FROM track WHERE track_id IN ({','.join('?' * len(track_ids))})",
            list(track_ids),
        )
    } if track_ids else {}
    return "; ".join(f"{rows.get(t, '?')} [{t}]" for t in sorted(track_ids))


def _partitions(groups, index):
    """{frozenset of tracks sharing a group at one tier}: the relation, not the ids."""
    held = defaultdict(set)
    for track_id, ids in groups.items():
        held[ids[index]].add(track_id)
    return {frozenset(members) for members in held.values()}


def _union_find(items):
    parent = {i: i for i in items}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a, b):
        parent[find(a)] = find(b)

    return find, union


# -- Preconditions -------------------------------------------------------------------


def _check_ready(conn):
    if decisions.is_stale(conn):
        raise Refused(
            "the account's groups are not built against the current shared decisions; "
            "start the app and let it catch up, then run this again"
        )
    cconn = db.connect_catalog()
    try:
        current = canonical_autogroup.compute(cconn) == canonical_autogroup._stored(cconn)
    finally:
        cconn.close()
    if not current:
        raise Refused(
            "the catalog's auto-group decisions are not what the current rules compute; "
            "deploy, let the server's startup run finish, then run this again"
        )


# -- Step 1: same ISRC within the tolerance is one recording -------------------------


def _join_components(conn):
    """The sets of tracks linked by a pair in one same-artist candidate group that has
    recording identity (same ISRC, same explicit flag, within the tolerance) and that
    the account's groups put in different recordings."""
    tracks = canonical_detect._fetch_tracks(conn)
    pairs = []
    for _base, components in canonical_detect._bucket_components(tracks):
        for comp in components:
            for a, b in combinations(sorted(comp), 2):
                ga, gb = tracks[a]["real_groups"], tracks[b]["real_groups"]
                if (
                    ga and gb
                    and ga["recording"] != gb["recording"]
                    and canonical_detect._same_recording_identity(tracks, a, b)
                ):
                    pairs.append((a, b))
    if not pairs:
        return [], tracks
    named = {t for pair in pairs for t in pair}
    find, union = _union_find(named)
    for a, b in pairs:
        union(a, b)
    sets = defaultdict(set)
    for t in named:
        sets[find(t)].add(t)
    return sorted(sorted(members) for members in sets.values()), tracks


def _group_row(conn, track_id):
    return canonical.groups_for_track(conn, track_id)


def _step_joins(conn, out):
    joined, _tracks = _join_components(conn)
    for n, members in enumerate(joined, 1):
        labels = {}
        for t in members:
            release = _group_row(conn, t)["release"]
            labels[t] = {
                "song": f"ae2:join:{n}", "version": f"ae2:join:{n}", "recording": f"ae2:join:{n}",
                # Each keeps the release group it is in, so nothing else moves apart.
                "release": f"ae2:release:{release}",
            }
        decisions.apply(conn, labels, decisions.all_pairs(members))
        out(f"  join: {_titles(conn, members)}")
    return joined


# -- Step 2: every voice memo is its own song ------------------------------------------


def _voice_memos(conn):
    memos = []
    for row in conn.execute("SELECT track_id, name FROM track ORDER BY track_id"):
        _base, suffix = canonical_detect.normalize_title(row["name"])
        if canonical_detect._has_keyword(canonical_detect.normalize_suffix(suffix), ("voice memo",)):
            memos.append(row["track_id"])
    return memos


def _step_voice_memos(conn, out):
    split = []
    for memo in _voice_memos(conn):
        mine = _group_row(conn, memo)
        rest = [
            r["track_id"]
            for r in conn.execute(
                "SELECT track_id FROM track_group WHERE song_id = ? AND track_id != ? ORDER BY track_id",
                (mine["song"], memo),
            )
        ]
        if not rest:
            continue
        labels = {memo: {tier: f"ae2:memo:{memo}:{tier}" for tier in _TIERS}}
        for t in rest:
            row = _group_row(conn, t)
            # The rest of the group stays exactly as it is: one song, and each finer
            # group by its current id.
            labels[t] = {
                "song": f"ae2:rest:{memo}",
                "version": f"ae2:v:{row['version']}",
                "recording": f"ae2:r:{row['recording']}",
                "release": f"ae2:rel:{row['release']}",
            }
        decisions.apply(conn, labels, decisions.all_pairs([memo] + rest))
        split.append(memo)
        out(f"  split: {_titles(conn, [memo])} (away from {len(rest)} other track(s))")
    return split


# -- Step 3: decisions the rules already agree with ----------------------------------


def _rule_labels(conn):
    """{track_id: (auto decision id, labels)} over every auto decision, certain and
    guessed. A track is in at most one: the candidate groups they come from are
    disjoint."""
    held = {}
    for d in decisions.auto_decisions(conn):
        for track_id, labels in d["labels"].items():
            held[track_id] = (d["id"], labels)
    return held


def _agrees(labels, held):
    """True when the auto decisions relate every pair of `labels` at every tier exactly
    as the decision does."""
    for a, b in combinations(sorted(labels), 2):
        ra, rb = held.get(a), held.get(b)
        for tier in _TIERS:
            rules = bool(ra and rb and ra[0] == rb[0] and ra[1][tier] == rb[1][tier])
            if rules != (labels[a][tier] == labels[b][tier]):
                return False
    return True


def _contradicts(older, labels):
    """True when `older` relates two tracks both name differently from `labels` at some
    tier. A newer decision that does is what keeps `older` from winning again."""
    shared = sorted(set(older) & set(labels))
    return any(
        (older[a][tier] == older[b][tier]) != (labels[a][tier] == labels[b][tier])
        for a, b in combinations(shared, 2)
        for tier in _TIERS
    )


def _step_confirm(conn, out):
    held = _rule_labels(conn)
    visible = {r["track_id"] for r in conn.execute("SELECT track_id FROM track")}
    deleted = confirmed = withdrawn = 0
    # The own decisions that stay, by track, oldest first as they replay: a decision the
    # rules agree with is still needed when it overrides an older one that stays, or
    # deleting it would hand that older one the last word again.
    kept_by_track = defaultdict(list)
    for d in decisions.own_decisions(conn):
        labels = {t: l for t, l in d["labels"].items() if t in visible}
        older = {id(e): e for t in labels for e in kept_by_track[t]}.values()
        # Fewer than two labelled tracks relates nothing: it is already a bare
        # confirmation, or too small to compare, and stays as it is. A decision that
        # only says its tracks are different songs stays too (the owner's call at
        # Verify, 2026-12-12): the rules "agree" with it only by saying nothing about
        # those tracks, and once deleted, a later guess could join them with the pair
        # still reviewed, so the queue would never offer it again.
        only_apart = len({l["song"] for l in labels.values()}) == len(labels)
        if (
            len(labels) < 2
            or only_apart
            or not _agrees(labels, held)
            or any(_contradicts(e, labels) for e in older)
        ):
            for t in labels:
                kept_by_track[t].append(labels)
            continue
        pairs = [p for p in d["pairs"]]
        conn.execute("DELETE FROM grouping_decision WHERE id = ?", (d["id"],))
        deleted += 1
        if pairs:
            # Keeps the reviewed pairs' own time, so nothing reads as reviewed today.
            confirmation = conn.execute(
                "INSERT INTO grouping_decision (decided_at) VALUES (?)", (d["decided_at"],)
            ).lastrowid
            conn.executemany(
                "INSERT INTO grouping_decision_pair (decision_id, track_id_a, track_id_b) VALUES (?, ?, ?)",
                [(confirmation, a, b) for a, b in pairs],
            )
            confirmed += 1
        # Its copy in the shared list goes with it: an orphaned contribution would
        # outlive the decision it came from.
        withdrawn += conn.execute(
            "DELETE FROM shared_group_decision WHERE source = 'hand' AND account_id = ? "
            "AND own_decision_id = ?",
            (conn.account_id, d["id"]),
        ).rowcount
    if withdrawn:
        db.bump_shared_version(conn)
    out(f"  deleted {deleted} own decision(s) the rules agree with; {confirmed} confirmation(s) keep their pairs reviewed; "
        f"{withdrawn} shared copy(ies) withdrawn")
    return deleted, confirmed


# -- Step 4: the checks ---------------------------------------------------------------


def _check_changes(before, expected, joined, memos):
    """`expected` (the live state after steps 1 and 2) differs from `before` only by
    the joins and the splits: at every tier, every track in a group that changed was
    in a group that held a track those steps named; each join is one song, version
    and recording; and each voice memo shares a song only with what it shared a
    release with."""
    seeds = {t for members in joined for t in members} | set(memos)
    problems = []
    for index, tier in enumerate(_TIERS):
        old, new = _partitions(before["groups"], index), _partitions(expected["groups"], index)
        allowed = {t for group in old if group & seeds for t in group}
        moved = {t for group in (old ^ new) for t in group}
        if moved - allowed:
            problems.append(
                f"{len(moved - allowed)} track(s) changed {tier} group for no reason, e.g. {sorted(moved - allowed)[:3]}"
            )
    for members in joined:
        for index in range(3):
            if len({expected["groups"][t][index] for t in members}) != 1:
                problems.append(f"a join is not one {_TIERS[index]}: {members}")
    for memo in memos:
        mates = {t for t, ids in expected["groups"].items() if ids[0] == expected["groups"][memo][0]} - {memo}
        twins = {t for t, ids in before["groups"].items() if ids[3] == before["groups"][memo][3]} - {memo}
        if mates - twins:
            problems.append(f"a voice memo still shares a song with {sorted(mates - twins)[:3]}")
    return problems


def _check_rebuild(before, expected, rebuilt):
    problems = []
    for index, tier in enumerate(_TIERS):
        if _partitions(expected["groups"], index) != _partitions(rebuilt["groups"], index):
            problems.append(f"the rebuilt {tier} groups are not the live ones")
    lost = set(before["pairs"]) - set(rebuilt["pairs"])
    if lost:
        problems.append(f"{len(lost)} reviewed pair(s) were lost")
    lost_new = set(expected["pairs"]) - set(rebuilt["pairs"])
    if lost_new:
        problems.append(f"{len(lost_new)} pair(s) reviewed by this run are not after a rebuild")
    if before["aliases"] != rebuilt["aliases"]:
        problems.append("artist aliases or reviewed artist pairs differ")
    if before["pins"] != rebuilt["pins"]:
        problems.append("representative pins differ")
    return problems


# -- The run ----------------------------------------------------------------------------


def run(account_id, apply=False, out=print):
    """Returns the counts. Raises Refused, with the account untouched, on a failed
    precondition or check."""
    if not os.path.exists(db.account_path(account_id)):
        raise Refused(f"no account file for account {account_id}")
    conn = db.connect(account_id)
    try:
        _check_ready(conn)
        db.begin_write(conn)
        before = migrate_accounts._read_state(conn)
        try:
            out("Step 1: same ISRC within the tolerance is one recording")
            joined = _step_joins(conn, out)
            out(f"  {len(joined)} join(s)")
            out("Step 2: every voice memo is its own song")
            memos = _step_voice_memos(conn, out)
            out(f"  {len(memos)} split(s)")
            expected = migrate_accounts._read_state(conn)
            problems = _check_changes(before, expected, joined, memos)
            if problems:
                raise Refused("the live state differs from today's by more than the joins and splits: " + "; ".join(problems))
            out("Step 3: own decisions the rules already agree with")
            deleted, confirmed = _step_confirm(conn, out)
            decisions.rebuild(conn)
            problems = _check_rebuild(before, expected, migrate_accounts._read_state(conn))
            if problems:
                raise Refused("the rebuilt state is not the checked one: " + "; ".join(problems))
        except BaseException:
            conn.rollback()
            raise
        if apply:
            conn.commit()
            out("Applied.")
        else:
            conn.rollback()
            out("Dry run: nothing was changed. Run again with --apply to keep this.")
        return {"joins": len(joined), "splits": len(memos), "deleted": deleted, "confirmed": confirmed}
    finally:
        conn.close()


def main(argv=None):
    parser = argparse.ArgumentParser(prog="migrate_ae2", description=__doc__.split("\n")[0])
    parser.add_argument("--account", type=int, required=True)
    parser.add_argument("--apply", action="store_true", help="keep the changes (default: report and roll back)")
    args = parser.parse_args(argv)
    try:
        run(args.account, apply=args.apply)
    except Refused as exc:
        print(f"Refused, nothing changed: {exc}", file=sys.stderr)
        return 1
    except Exception as exc:
        print(f"Failed, nothing changed: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
