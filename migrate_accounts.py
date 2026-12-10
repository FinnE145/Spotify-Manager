"""Splits the pre-AB2 `symr.db` into `catalog.db` and one account file
(docs/specs/accounts-AB2.md §5). Run as `python -m migrate_accounts`, by the
owner, on the box and in the dev checkout. Never imported by the app.

Invariants: **`symr.db` is opened read-only and never written** -- every file this
makes is new, so a failed or wrong run is undone by deleting them, and `symr.db`
stays the backup of record. Files are built under staging names and renamed into
place only after the row counts match, so an interrupted run leaves no
`catalog.db` for the app's startup check to mistake for a finished migration.
Nothing it prints contains a secret or a token.

AB2b adds the grouping conversion and the auto-group run (§5 step 6); this is the
AB2 half.
"""

import json
import os
import pathlib
import shutil
import sqlite3
import sys

import config
import db
import roundtrip
import spotify_client
from auth import store

# The one account's round-trip playlist: today's hardcoded id, which AB2 turns into
# a per-account setting (§5 step 5). It is public (the id of a private playlist the
# owner made), and the guard still verifies name and owner live before every run.
OLD_LOADER_ID = "3Sr9aUZKYT8DDmWdcRQh00"

# D19 drops the auto-group run log and snapshot tables, but AB2 keeps them in the
# account schema until AB2b replaces them (the auto-group code still writes them),
# so they are copied like any other. AB2b fills this in.
DROPPED_TABLES = frozenset()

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
                if table not in old_tables:
                    continue  # new in AB2 (catalog_meta, spotify_app): starts empty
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
