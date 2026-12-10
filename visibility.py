"""What an account can see of the shared catalog (docs/specs/accounts-AB2.md §8).

**Derived, never stored.** An account's *own* tracks are every track that has ever
been in one of its playlists (any membership row, removed ones included), every
track its plays resolve to through the played-uri relation, and every track in its
`wanted_uri` queue. Its *visible* tracks are the own ones, plus every catalog track
on the same album as one of them, plus every catalog track crediting an artist
(alias-resolved, by the account's own aliases) credited on one of them. **One step
out, never chained.** Its visible albums and artists are those of its visible
tracks.

`db.py` turns the result into TEMP views named `track`, `album`, `artist`,
`track_artist` and `album_artist`, which shadow the catalog's tables for the whole
connection, so every unqualified read in the app is filtered by construction and no
query has to remember to. This module only answers "which ids".

Cached per account, keyed on both files' `PRAGMA data_version` read through a
dedicated long-lived connection (scoring.py's checker, for the same reason: the
pragma is only meaningful relative to the connection that reads it, and it never
moves for that connection's own writes, so the checker must never be one that
writes). Every other connection's commit moves it, which is what makes a job's own
commit visible to its next read.

It imports nothing project-level and must not start: db.py imports it.
"""

import os
import sqlite3
import threading
from typing import NamedTuple

_lock = threading.Lock()
_checkers = {}  # account_id -> autocommit connection, account file + attached catalog
_cache = {}     # account_id -> (data_version key, Sets)


class Sets(NamedTuple):
    tracks: frozenset
    albums: frozenset
    artists: frozenset


# `uri_track` is db.VIEWS' played_uri_track spelled out: this runs on a connection
# that has no views, deliberately, so nothing here can be filtered by itself.
_VISIBLE_SQL = """
WITH uri_track AS (
    SELECT uri, track_id FROM track WHERE uri IS NOT NULL
    UNION ALL
    SELECT requested_uri, track_id FROM track_uri_alias
),
own AS (
    SELECT track_id FROM membership
    UNION
    SELECT ut.track_id FROM (SELECT DISTINCT spotify_track_uri AS u FROM play) pl
        JOIN uri_track ut ON ut.uri = pl.u
    UNION
    SELECT ut.track_id FROM wanted_uri w JOIN uri_track ut ON ut.uri = w.uri
),
own_albums AS (
    SELECT DISTINCT album_id FROM track
    WHERE track_id IN (SELECT track_id FROM own) AND album_id IS NOT NULL
),
own_artists AS (
    SELECT DISTINCT COALESCE(aa.canonical_artist_id, ta.artist_id) AS artist_id
    FROM track_artist ta LEFT JOIN artist_alias aa ON aa.artist_id = ta.artist_id
    WHERE ta.track_id IN (SELECT track_id FROM own)
)
SELECT track_id FROM own
UNION
SELECT track_id FROM track WHERE album_id IN (SELECT album_id FROM own_albums)
UNION
SELECT ta.track_id FROM track_artist ta
    LEFT JOIN artist_alias aa ON aa.artist_id = ta.artist_id
    WHERE COALESCE(aa.canonical_artist_id, ta.artist_id) IN (SELECT artist_id FROM own_artists)
"""


def _inodes(account_path, catalog_path):
    return os.stat(account_path).st_ino, os.stat(catalog_path).st_ino


def _checker(account_id, account_path, catalog_path):
    inodes = _inodes(account_path, catalog_path)
    held = _checkers.get(account_id)
    # A file replaced under its path (a restore, a test's wipe) leaves a handle on
    # the unlinked one, which would answer for data nobody can reach any more.
    if held is not None and held[1] != inodes:
        held[0].close()
        _checkers.pop(account_id)
        _cache.pop(account_id, None)
        held = None
    if held is None:
        # check_same_thread=False and autocommit: shared across threads under
        # _lock, and never pinning the WAL. It issues SELECT and PRAGMA only.
        conn = sqlite3.connect(account_path, check_same_thread=False, isolation_level=None)
        conn.execute("ATTACH DATABASE ? AS catalog", (catalog_path,))
        held = _checkers[account_id] = (conn, inodes)
    return held[0]


def _compute(conn):
    tracks = frozenset(row[0] for row in conn.execute(_VISIBLE_SQL))
    albums = frozenset(
        row[0] for row in conn.execute("SELECT DISTINCT album_id, track_id FROM track")
        if row[1] in tracks and row[0] is not None
    )
    artists = {
        row[0] for row in conn.execute("SELECT artist_id, track_id FROM track_artist")
        if row[1] in tracks
    }
    artists.update(
        row[0] for row in conn.execute("SELECT artist_id, album_id FROM album_artist")
        if row[1] in albums
    )
    # A visible artist merged into another brings its canonical with it, or the
    # merged artist's page loses the artist it now resolves to. Only that way round,
    # and only from what is already visible: the alias table holds merges inherited
    # from other accounts too (decisions.build), so adding both sides of every row
    # showed an account with an empty library the artist pages of someone else's.
    for alias, canonical in conn.execute("SELECT artist_id, canonical_artist_id FROM artist_alias"):
        if alias in artists:
            artists.add(canonical)
    return Sets(tracks, albums, frozenset(artists))


def get(account_id, account_path, catalog_path):
    """The account's visible ids as of the last commit anyone made to either file."""
    with _lock:
        conn = _checker(account_id, account_path, catalog_path)
        key = (
            conn.execute("PRAGMA data_version").fetchone()[0],
            conn.execute("PRAGMA catalog.data_version").fetchone()[0],
        )
        cached = _cache.get(account_id)
        if cached is not None and cached[0] == key:
            return cached[1]
        sets = _compute(conn)
        _cache[account_id] = (key, sets)
        return sets


def reset():
    """Drops every checker and cached set: for a test that replaces the files
    under the paths, and for nothing else."""
    with _lock:
        for conn, _ in _checkers.values():
            conn.close()
        _checkers.clear()
        _cache.clear()
