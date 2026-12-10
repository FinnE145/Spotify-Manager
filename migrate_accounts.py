"""Splits the pre-AB2 `symr.db` into `catalog.db` and one account file
(docs/specs/accounts-AB2.md §5). Run as `python -m migrate_accounts`, by the
owner, on the box and in the dev checkout. Never imported by the app.

Invariants: **`symr.db` is opened read-only and never written** -- every file this
makes is new, so a failed or wrong run is undone by deleting them, and `symr.db`
stays the backup of record. Files are built under staging names and renamed into
place only after the row counts match, so an interrupted run leaves no
`catalog.db` for the app's startup check to mistake for a finished migration.
Nothing it prints contains a secret or a token.

AB2b is the grouping conversion (§5 step 6, §9.7): the owner's groups, reviewed pairs,
aliases and pins become the owner's own decisions, checked to replay to exactly what
they were; auto-group runs over the catalog; the owner's decisions it fully agrees with
are dropped (inherited instead), those it disagrees with are kept and reported, and the
rest are shared; and the result is checked against the old state again.
"""

import json
import os
import pathlib
import shutil
import sqlite3
import sys

import artists
import canonical
import canonical_autogroup
import config
import db
import decisions
import roundtrip
import spotify_client
from auth import store

# The one account's round-trip playlist: today's hardcoded id, which AB2 turns into
# a per-account setting (§5 step 5). It is public (the id of a private playlist the
# owner made), and the guard still verifies name and owner live before every run.
OLD_LOADER_ID = "3Sr9aUZKYT8DDmWdcRQh00"

# D19: auto-group is the server's now, with its run log in the catalog and no undo, so
# the account's run log and its three snapshot tables are not carried over. (The
# catalog has an `auto_group_run` of its own, with other columns: this is why _copy
# checks this set before it looks for a table of that name in symr.db.)
DROPPED_TABLES = frozenset({
    "auto_group_run",
    "auto_group_snapshot_canonical_group",
    "auto_group_snapshot_track_group",
    "auto_group_snapshot_reviewed_pair",
})

# Rows of the old `meta` that mean nothing in an account file: the views-hash check
# is gone (temp views are made per connection, §3.3).
DROPPED_META_KEYS = ("views_hash",)


class MigrationError(Exception):
    pass


def _uri(path):
    # Percent-encoded, and always with uri=True on the connection: without it a
    # `file:` name is just a filename and sqlite would create a file called that.
    return pathlib.Path(path).absolute().as_uri()


def _tables(conn, schema="main"):
    return {r[0] for r in conn.execute(
        f"SELECT name FROM {schema}.sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'")}


def _columns(conn, schema, table):
    return [r[1] for r in conn.execute(f"PRAGMA {schema}.table_info({table})")]


def _count(conn, schema, table, where=""):
    return conn.execute(f"SELECT COUNT(*) FROM {schema}.{table} {where}").fetchone()[0]


def _read_token(path):
    """The spotipy cache's token JSON, or None when there is no usable file."""
    if not os.path.exists(path):
        return None
    try:
        with open(path, encoding="utf-8") as f:
            token = json.load(f)
    except (OSError, ValueError):
        return None
    return token if isinstance(token, dict) and token.get("refresh_token") else None


def _preconditions(old_path, catalog_path, accounts_dir):
    """Returns the one account's id; raises MigrationError naming what is wrong."""
    if not os.path.exists(old_path):
        raise MigrationError(f"{old_path} does not exist: nothing to migrate")
    if os.path.exists(catalog_path):
        raise MigrationError(f"{catalog_path} already exists: already migrated, or a half-run to delete by hand")
    if os.path.exists(accounts_dir):
        raise MigrationError(f"{accounts_dir} already exists: delete it by hand if it holds nothing worth keeping")
    for var in ("SPOTIFY_CLIENT_ID", "SPOTIFY_CLIENT_SECRET"):
        if not os.environ.get(var):
            raise MigrationError(f"{var} is not set: the owner's Spotify app is read from the environment once, here")
    if not config.AUTH_KEY_FILE or not os.path.exists(config.AUTH_KEY_FILE):
        raise MigrationError("the auth key file is missing: the app's secret and token cannot be sealed without it")
    if not os.path.exists(config.AUTH_DB):
        raise MigrationError(f"{config.AUTH_DB} does not exist: sign in once first, so there is an account to own the library")
    store.migrate(config.AUTH_DB)
    auth = store.connect(config.AUTH_DB)
    try:
        ids = [r["id"] for r in auth.execute("SELECT id FROM auth_accounts ORDER BY id")]
    finally:
        auth.close()
    if len(ids) != 1:
        raise MigrationError(f"auth.db holds {len(ids)} accounts, and the migration needs exactly one to own the library")
    return ids[0]


def _copy(stage_catalog, stage_account, old_path):
    """Builds both staging files; returns {table: (old_count, new_count, file)}."""
    catalog_tables = db.table_names(db.CATALOG_SCHEMA)
    account_tables = db.table_names(db.ACCOUNT_SCHEMA)
    report = {}

    for path, schema, tables, version, which in (
        (stage_catalog, db.CATALOG_SCHEMA, catalog_tables, db.CATALOG_SCHEMA_VERSION, "catalog"),
        (stage_account, db.ACCOUNT_SCHEMA, account_tables, db.ACCOUNT_SCHEMA_VERSION, "account"),
    ):
        conn = sqlite3.connect(_uri(path), uri=True)
        try:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.executescript(schema)
            conn.commit()
            # Parents and children copy in any order; the foreign_key_check at the
            # end is what says nothing dangles.
            conn.execute("PRAGMA foreign_keys = OFF")
            conn.execute("ATTACH DATABASE ? AS old", (_uri(old_path) + "?mode=ro",))
            old_tables = _tables(conn, "old")
            for table in sorted(tables):
                if table not in old_tables or table in DROPPED_TABLES:
                    continue  # new in AB2 (catalog_meta, spotify_app) or dropped: starts empty
                old_cols = _columns(conn, "old", table)
                new_cols = _columns(conn, "main", table)
                lost = [c for c in old_cols if c not in new_cols]
                if lost:
                    raise MigrationError(f"{table} has columns in symr.db the new schema has no place for: {', '.join(lost)}")
                shared = [c for c in new_cols if c in old_cols]
                cols = ", ".join(shared)
                conn.execute(f"INSERT INTO main.{table} ({cols}) SELECT {cols} FROM old.{table}")
                if table == "meta":
                    marks = ", ".join("?" for _ in DROPPED_META_KEYS)
                    conn.execute(f"DELETE FROM main.meta WHERE key IN ({marks})", DROPPED_META_KEYS)
                    expected = _count(conn, "old", "meta",
                                      f"WHERE key NOT IN ({', '.join(repr(k) for k in DROPPED_META_KEYS)})")
                else:
                    expected = _count(conn, "old", table)
                report[table] = (expected, _count(conn, "main", table), which)
            if which == "account":
                # What a fresh account file starts with (db._create_account_file),
                # only where the copy brought no board of its own.
                conn.execute("INSERT INTO board (id, name) SELECT 1, 'Default' "
                             "WHERE NOT EXISTS (SELECT 1 FROM board WHERE id = 1)")
            conn.commit()
            conn.execute("DETACH DATABASE old")
            conn.execute(f"PRAGMA user_version = {version}")
            problems = conn.execute("PRAGMA foreign_key_check").fetchall()
            if problems:
                raise MigrationError(f"{len(problems)} rows in the {which} file point at nothing "
                                     f"(first: {tuple(problems[0])})")
            conn.commit()
        finally:
            conn.close()
    return report


# -- Grouping (AB2b, §9.7) -------------------------------------------------------


def _read_state(conn):
    """The old, copied state, restricted to what the account can see: {track: (song,
    version, recording, release)}, {(a, b): decided_at}, the alias state and the
    pins. Pairs naming a track the catalog does not hold are returned apart, because
    they can never be replayed and are reported, not silently lost."""
    visible = {r["track_id"] for r in conn.execute("SELECT track_id FROM track")}
    groups = {
        r["track_id"]: (r["song_id"], r["version_id"], r["recording_id"], r["release_id"])
        for r in conn.execute("SELECT track_id, song_id, version_id, recording_id, release_id FROM track_group")
        if r["track_id"] in visible
    }
    pairs, orphan_pairs = {}, 0
    for r in conn.execute("SELECT track_id_a, track_id_b, decided_at FROM reviewed_pair"):
        if r["track_id_a"] in visible and r["track_id_b"] in visible:
            pairs[(r["track_id_a"], r["track_id_b"])] = r["decided_at"]
        else:
            orphan_pairs += 1
    pins = {
        r["representative_track_id"]
        for r in conn.execute(
            "SELECT representative_track_id FROM canonical_group "
            "WHERE tier = 'song' AND representative_track_id IS NOT NULL"
        )
        if r["representative_track_id"] in groups
    }
    return {"groups": groups, "pairs": pairs, "orphan_pairs": orphan_pairs,
            "aliases": artists.load_state(conn), "pins": pins}


def _unique_labels(track_id):
    return {tier: f"{tier}:{track_id}" for tier in decisions._TIERS}


def _convert_to_decisions(conn, state):
    """Writes the owner's own decisions (§9.7.1): one per song group of two or more,
    labelled by its current ids at all four tiers with the reviewed pairs inside it,
    one per reviewed pair that crosses groups, labelling its two tracks apart, and one
    per alias and per reviewed artist pair. Returns the number of grouping decisions."""
    by_song = {}
    for track_id, ids in state["groups"].items():
        by_song.setdefault(ids[0], []).append(track_id)
    song_of = {t: ids[0] for t, ids in state["groups"].items()}

    planned = []  # (decided_at, labels, pairs)
    inside = {}
    cross = []
    for pair, decided_at in state["pairs"].items():
        a, b = pair
        if song_of.get(a) is not None and song_of.get(a) == song_of.get(b):
            inside.setdefault(song_of[a], []).append((pair, decided_at))
        else:
            cross.append((pair, decided_at))
    for song_id, members in by_song.items():
        if len(members) < 2:
            continue
        labels = {t: dict(zip(decisions._TIERS, map(str, state["groups"][t]))) for t in members}
        pairs = inside.get(song_id, [])
        decided_at = max((d for _p, d in pairs), default=None) or conn.execute(
            "SELECT created_at FROM canonical_group WHERE id = ?", (song_id,)
        ).fetchone()["created_at"]
        planned.append((decided_at, labels, [p for p, _d in pairs]))
    for (a, b), decided_at in cross:
        planned.append((decided_at, {a: _unique_labels(a), b: _unique_labels(b)}, [(a, b)]))

    for decided_at, labels, pairs in sorted(planned, key=lambda p: (p[0], sorted(p[1]))):
        own_id = conn.execute("INSERT INTO grouping_decision (decided_at) VALUES (?)", (decided_at,)).lastrowid
        conn.executemany(
            "INSERT INTO grouping_decision_track (decision_id, track_id, song_label, version_label, "
            "recording_label, release_label) VALUES (?, ?, ?, ?, ?, ?)",
            [(own_id, *decisions._label_row(t, l)) for t, l in labels.items()],
        )
        conn.executemany(
            "INSERT INTO grouping_decision_pair (decision_id, track_id_a, track_id_b) VALUES (?, ?, ?)",
            [(own_id, a, b) for a, b in pairs],
        )

    aliases, reviewed = state["aliases"]["aliases"], state["aliases"]["reviewed"]
    alias_rows = [(at, "same", a, c, c, 0) for a, (c, at) in aliases.items()]
    alias_rows += [(at, "not_same", a, b, None, 1) for (a, b), at in reviewed.items()]
    for decided_at, kind, a, b, canonical_id, mark in sorted(alias_rows):
        own_id = conn.execute(
            "INSERT INTO alias_decision (kind, artist_id_a, artist_id_b, canonical_artist_id, "
            "mark_reviewed, decided_at) VALUES (?, ?, ?, ?, ?, ?)",
            (kind, a, b, canonical_id, mark, decided_at),
        ).lastrowid
        # Nothing auto-aliases, so every alias decision is shared (§9.3) -- and the
        # server's auto-group reads the shared aliases only, so they go in first.
        conn.execute(
            "INSERT INTO catalog.shared_alias_decision (account_id, own_decision_id, kind, artist_id_a, "
            "artist_id_b, canonical_artist_id, mark_reviewed, decided_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (conn.account_id, own_id, kind, a, b, canonical_id, mark, decided_at),
        )
    conn.executemany(
        "INSERT OR IGNORE INTO representative_pin (track_id, tier) VALUES (?, 'song')",
        [(t,) for t in sorted(state["pins"])],
    )
    db.bump_shared_version(conn)
    return len(planned)


def _partitions(groups):
    out = []
    for index in range(4):
        by_id = {}
        for track_id, ids in groups.items():
            by_id.setdefault(ids[index], set()).add(track_id)
        out.append({frozenset(m) for m in by_id.values()})
    return out


def _check_replay(conn, old):
    """§9.7.2: the own decisions alone must replay to exactly the old state. Run
    before anything shared exists in the groups, so this tests the conversion and
    nothing else."""
    decisions.build(conn)
    new = _read_state(conn)
    problems = []
    for tier, (o, n) in zip(decisions._TIERS, zip(_partitions(old["groups"]), _partitions(new["groups"]))):
        if o != n:
            problems.append(f"{tier} groups differ ({len(o ^ n)} groups)")
    if old["pairs"].keys() != new["pairs"].keys():
        problems.append(f"reviewed pairs differ ({len(old['pairs'].keys() ^ new['pairs'].keys())})")
    if old["aliases"] != new["aliases"]:
        problems.append("artist aliases or reviewed artist pairs differ")
    sizes = {}
    for ids in new["groups"].values():
        sizes[ids[0]] = sizes.get(ids[0], 0) + 1
    pinned_new = {
        r["representative_track_id"]
        for r in conn.execute("SELECT representative_track_id FROM canonical_group WHERE representative_track_id IS NOT NULL")
    }
    old_pins = {t for t in old["pins"] if sizes.get(new["groups"][t][0], 0) >= 2}
    if old_pins != pinned_new & set(old["groups"]):
        problems.append("pinned representatives differ")
    if problems:
        raise MigrationError("the converted decisions do not replay to today's state: " + "; ".join(problems))


def _track_names(conn, track_ids):
    rows = {
        r["track_id"]: r["name"]
        for r in conn.execute(
            f"SELECT track_id, name FROM track WHERE track_id IN ({','.join('?' * len(track_ids))})", list(track_ids)
        )
    }
    return [f"{rows.get(t, '?')} [{t}]" for t in sorted(track_ids)]


def _sort_out_decisions(conn):
    """§9.7.4: each own grouping decision, against the auto-group decisions just made:
    fully covered and agreeing -> deleted (inherited instead); conflicting -> kept
    own-only and listed; otherwise kept and contributed. Returns the counts and the
    conflicts, as dicts the report prints."""
    index = decisions.auto_index(conn)
    by_auto = {}
    for track_id, (auto_id, _release) in index.items():
        by_auto.setdefault(auto_id, set()).add(track_id)
    deleted = contributed = 0
    conflicts = []
    for d in decisions.own_decisions(conn):
        labels = d["labels"]
        held = {index[t][0] for t in labels if t in index}
        if decisions.conflicts_with_auto(labels, index):
            auto_ids = sorted({index[t][0] for t in labels if t in index})
            conflicts.append({
                "own": _track_names(conn, list(labels)),
                "labels": {t: dict(l) for t, l in labels.items()},
                "auto": [_track_names(conn, by_auto[a]) for a in auto_ids],
            })
            continue
        if len(labels) >= 2 and len(held) == 1 and all(t in index for t in labels):
            conn.execute("DELETE FROM grouping_decision WHERE id = ?", (d["id"],))
            deleted += 1
            continue
        decisions._insert_shared(conn, conn.account_id, d["id"], d["decided_at"], labels, d["pairs"])
        contributed += 1
    db.bump_shared_version(conn)
    return deleted, contributed, conflicts


def _check_final(conn, old):
    """§9.7.5: the built state after the migration is today's, except where auto-group
    merged in tracks the owner never decided. Nothing the owner had grouped may be
    split, no pair the owner separated or reviewed may now be merged, and aliases are
    exactly as they were. Returns how many tracks and groups auto-group newly merged."""
    new = _read_state(conn)
    problems = []
    for tier, index in zip(decisions._TIERS, range(4)):
        old_by, new_by = {}, {}
        for t, ids in old["groups"].items():
            old_by.setdefault(ids[index], set()).add(t)
        for t, ids in new["groups"].items():
            new_by.setdefault(ids[index], set()).add(t)
        split = [m for m in old_by.values() if len({new["groups"][t][index] for t in m if t in new["groups"]}) > 1]
        if split:
            problems.append(f"{len(split)} {tier} groups were split")
        merged_pairs = [
            (a, b) for (a, b) in old["pairs"]
            if old["groups"][a][index] != old["groups"][b][index]
            and new["groups"][a][index] == new["groups"][b][index]
        ]
        if merged_pairs:
            problems.append(f"{len(merged_pairs)} pairs you had separated are merged at {tier}")
    if not set(old["pairs"]) <= set(new["pairs"]):
        problems.append("a reviewed pair was lost")
    if old["aliases"] != new["aliases"]:
        problems.append("artist aliases or reviewed artist pairs differ")
    if problems:
        raise MigrationError("the migrated state is not today's: " + "; ".join(problems))
    old_songs, new_songs = {}, {}
    for t, ids in old["groups"].items():
        old_songs.setdefault(ids[0], set()).add(t)
    for t, ids in new["groups"].items():
        new_songs.setdefault(ids[0], set()).add(t)
    old_multi = {t for m in old_songs.values() if len(m) > 1 for t in m}
    new_multi = {t for m in new_songs.values() if len(m) > 1 for t in m}
    grown = len(set(map(frozenset, new_songs.values())) - set(map(frozenset, old_songs.values())))
    return len(new_multi - old_multi), grown


def convert_grouping(account_id, out):
    """§9.7 in order. Raises MigrationError on any check failing; the caller deletes
    everything the migration made."""
    conn = db.connect(account_id)
    try:
        # A track the old file never grouped (ingested since its last visit to a
        # page that calls this) is a singleton, which is what replaying from nothing
        # gives it: make that explicit first, so the comparison below is like for like.
        canonical.ensure_track_groups(conn)
        conn.commit()
        old = _read_state(conn)
        n_decisions = _convert_to_decisions(conn, old)
        conn.commit()
        _check_replay(conn, old)

        cconn = db.connect_catalog()
        try:
            run = canonical_autogroup.run(cconn)
        finally:
            cconn.close()

        deleted, contributed, conflicts = _sort_out_decisions(conn)
        conn.commit()
        decisions.build(conn)
        newly, grown = _check_final(conn, old)
        report = {
            "decisions": n_decisions, "orphan_pairs": old["orphan_pairs"],
            "auto_groups": run["groups"], "auto_tracks": run["tracks"],
            "deleted": deleted, "contributed": contributed, "conflicts": conflicts,
            "newly_grouped": newly, "groups_grown": grown,
        }
        return report
    finally:
        conn.close()


def print_grouping_report(report, out):
    out("Grouping:")
    out(f"  converted into {report['decisions']:,} own decisions; replaying them reproduced the old state exactly")
    out(f"  auto-group: {report['auto_groups']:,} groups over {report['auto_tracks']:,} tracks")
    out(f"  deleted as inherited from auto-group: {report['deleted']:,}; kept and shared: {report['contributed']:,}")
    out(f"  tracks auto-group newly grouped: {report['newly_grouped']:,} (in {report['groups_grown']:,} groups)")
    if report["orphan_pairs"]:
        out(f"  reviewed pairs naming a track the catalog lacks, not carried over: {report['orphan_pairs']:,}")
    out(f"  kept as your own because auto-group disagrees: {len(report['conflicts']):,}")
    for item in report["conflicts"]:
        out("    yours:      " + "; ".join(item["own"]))
        for auto in item["auto"]:
            out("    auto-group: " + "; ".join(auto))



def _unknown_old_tables(old_path):
    conn = sqlite3.connect(_uri(old_path) + "?mode=ro", uri=True)
    try:
        old = _tables(conn)
    finally:
        conn.close()
    known = db.table_names(db.CATALOG_SCHEMA) | db.table_names(db.ACCOUNT_SCHEMA) | DROPPED_TABLES
    return sorted(old - known)


def _remove(*paths):
    for path in paths:
        for suffix in ("", "-wal", "-shm", "-journal"):
            try:
                os.remove(path + suffix)
            except FileNotFoundError:
                pass


def migrate(out=print):
    old_path = config.DB_PATH
    catalog_path = config.CATALOG_DB
    accounts_dir = config.ACCOUNTS_DIR
    account_id = _preconditions(old_path, catalog_path, accounts_dir)

    unknown = _unknown_old_tables(old_path)
    if unknown:
        raise MigrationError(f"symr.db has tables this migration does not know: {', '.join(unknown)}")

    account_path = db.account_path(account_id)
    stage_catalog = catalog_path + ".migrating"
    stage_account = account_path + ".migrating"
    made_dir = False
    placed = []
    try:
        _remove(stage_catalog, stage_account)
        os.makedirs(accounts_dir)
        made_dir = True
        os.makedirs(os.path.dirname(os.path.abspath(catalog_path)), exist_ok=True)

        report = _copy(stage_catalog, stage_account, old_path)
        bad = [f"{t}: {o} in symr.db, {n} now" for t, (o, n, _f) in report.items() if o != n]
        if bad:
            raise MigrationError("row counts differ: " + "; ".join(bad))

        # The account's own settings go in before it is placed, so the file that
        # appears is complete.
        conn = sqlite3.connect(stage_account)
        try:
            conn.execute(
                "INSERT INTO meta (key, value) VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (roundtrip.LOADER_META_KEY, OLD_LOADER_ID),
            )
            conn.commit()
        finally:
            conn.close()

        # Atomic per file; the catalog goes last, because its presence is what the
        # startup check reads as "migrated".
        os.replace(stage_account, account_path)
        placed.append(account_path)
        os.replace(stage_catalog, catalog_path)
        placed.append(catalog_path)

        # The environment's app and the spotipy token, sealed in the account file.
        token = _read_token(os.environ.get("SYMR_SPOTIPY_CACHE", ".spotipy_cache"))
        conn = db.connect(account_id)
        try:
            if token:
                spotify_client.put_app_for_migration(
                    conn, os.environ["SPOTIFY_CLIENT_ID"], os.environ["SPOTIFY_CLIENT_SECRET"], token)
            else:
                spotify_client.set_app(
                    conn, os.environ["SPOTIFY_CLIENT_ID"], os.environ["SPOTIFY_CLIENT_SECRET"])
            if not spotify_client.has_app(conn):
                raise MigrationError("the Spotify app did not store")
            # The views opened with the connection; read through them once.
            conn.execute("SELECT COUNT(*) FROM track_group").fetchone()
            conn.execute("SELECT COUNT(*) FROM resolved_track_artist").fetchone()
        finally:
            conn.close()

        grouping = convert_grouping(account_id, out)

        auth = store.connect(config.AUTH_DB)
        try:
            store.set_admin(auth, account_id)
        finally:
            auth.close()
    except BaseException:
        _remove(stage_catalog, stage_account, *placed)
        if made_dir:
            shutil.rmtree(accounts_dir, ignore_errors=True)
        raise

    out(f"Migrated into {catalog_path} and {account_path} (account {account_id}, now admin).")
    for table in sorted(report):
        o, n, which = report[table]
        out(f"  {which:8} {table:32} {o:>10,} -> {n:>10,}")
    if DROPPED_TABLES:
        out(f"Dropped: {', '.join(sorted(DROPPED_TABLES))}")
    out("Spotify token: " + ("carried over." if token else "none found, reconnect in /settings."))
    print_grouping_report(grouping, out)
    out(f"{old_path} was not touched.")
    return account_id


def main():
    try:
        migrate()
    except MigrationError as exc:
        print(f"Refused: {exc}", file=sys.stderr)
        return 1
    except Exception as exc:  # a failure must say what and leave nothing behind
        print(f"Failed, nothing left behind: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
