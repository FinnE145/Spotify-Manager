"""The two kinds of SQLite file Symr keeps its library in (docs/specs/accounts-AB2.md §3).

**One catalog and one file per account.** `catalog.db` holds what Spotify itself says
and is fetched once for everyone: tracks, albums, artists and the facts about
Spotify's ids (CATALOG_SCHEMA). `accounts/<account id>.db` holds everything that is
one person's: their playlists and memberships, plays, groupings, scores, request
log and Spotify app (ACCOUNT_SCHEMA). A connection is the account's file with the
catalog ATTACHed, so a request can only ever open its own account's data and a
forgotten filter cannot show someone else's.

A table name lives in exactly one of the two, because queries stay unqualified and
SQLite resolves `temp -> main (the account) -> attached (the catalog)`; a test
asserts the two share no name. Foreign keys cannot cross files, so no account table
REFERENCES a catalog one. `symr.db` is the pre-AB2 single file: read by
migrate_accounts.py and by nothing else.
"""

import os
import functools
import re
import sqlite3
import threading
import zoneinfo

from flask import g

import config
import visibility

DEFAULT_BOARD_ID = 1

# -- The catalog ---------------------------------------------------------------
# Append-and-refresh only, as it was in symr.db: nothing an account does may shrink
# it or rewrite a fact in it wrongly (accounts-AB2.md §10).

CATALOG_SCHEMA = """
CREATE TABLE IF NOT EXISTS artist (
    artist_id    TEXT PRIMARY KEY,
    name         TEXT,
    external_url TEXT,
    raw_json     TEXT,
    -- The artist page's one-request-on-first-view detail fetch
    -- (docs/specs/entity-pages-K.md §7.1). Not raw_json: genres/followers/
    -- popularity are absent from GET /v1/artists/{id} for this app, so the
    -- only thing worth keeping is the image url.
    image_url        TEXT,
    detail_pulled_at TEXT
);

CREATE TABLE IF NOT EXISTS album (
    album_id               TEXT PRIMARY KEY,
    name                   TEXT,
    album_type             TEXT,
    release_date           TEXT,
    release_date_precision TEXT,
    release_year           INTEGER,
    release_date_sortable  TEXT,
    total_tracks           INTEGER,
    image_url              TEXT,
    external_url           TEXT,
    raw_json               TEXT,
    -- The album page's one-request-on-first-view tracklist fetch
    -- (docs/specs/entity-pages-K.md §5.3). Kept separate from raw_json,
    -- which the snapshot pull overwrites with the *simplified* album object
    -- embedded in every track -- storing the richer fetch there would be
    -- destroyed on the next pull.
    tracklist_json      TEXT,
    tracklist_pulled_at TEXT
);

CREATE TABLE IF NOT EXISTS track (
    track_id       TEXT PRIMARY KEY,
    name           TEXT,
    artists        TEXT,
    album_id       TEXT REFERENCES album(album_id),
    duration_ms    INTEGER,
    explicit       INTEGER,
    external_url   TEXT,
    uri            TEXT,
    isrc           TEXT,
    track_number   INTEGER,
    disc_number    INTEGER,
    is_playable    INTEGER,
    linked_from    TEXT,
    linked_from_id TEXT,
    raw_json       TEXT
);

CREATE INDEX IF NOT EXISTS idx_track_album ON track(album_id);
CREATE INDEX IF NOT EXISTS idx_track_linked_from ON track(linked_from_id);

CREATE TABLE IF NOT EXISTS track_artist (
    track_id  TEXT NOT NULL REFERENCES track(track_id),
    artist_id TEXT NOT NULL REFERENCES artist(artist_id),
    position  INTEGER NOT NULL,
    PRIMARY KEY (track_id, artist_id)
);

CREATE TABLE IF NOT EXISTS album_artist (
    album_id  TEXT NOT NULL REFERENCES album(album_id),
    artist_id TEXT NOT NULL REFERENCES artist(artist_id),
    position  INTEGER NOT NULL,
    PRIMARY KEY (album_id, artist_id)
);

CREATE INDEX IF NOT EXISTS idx_track_artist_artist ON track_artist(artist_id);
CREATE INDEX IF NOT EXISTS idx_album_artist_artist ON album_artist(artist_id);

-- A played uri that Spotify relinked onto a different track. We ask for X and
-- get back track Y with linked_from.id = X; Y's object is complete, X's is a
-- stub carrying only id/uri/type/href/external_urls -- no name, artists, album
-- or duration -- so X can never become a track row of its own. Many requested
-- uris can collapse onto one track, which is why this is a table and not a
-- column on track. track.linked_from / linked_from_id still record what the
-- returned track itself was linked from.
CREATE TABLE IF NOT EXISTS track_uri_alias (
    requested_uri TEXT PRIMARY KEY,
    track_id      TEXT NOT NULL REFERENCES track(track_id),
    created_at    TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))
);

CREATE INDEX IF NOT EXISTS idx_track_uri_alias_track ON track_uri_alias(track_id);

-- Uris a round-trip run could not resolve, so a later run doesn't retry them
-- forever and stall on the same batch. Clearable from /advanced/round-trip when a
-- failure looks transient.
-- `state` is control flow, not display copy: roundtrip.py equality-matches it
-- to decide what a later run may re-request. Slugs with a CHECK, mirroring
-- roundtrip_run.outcome below, so editing the wording shown on the page can
-- never change behaviour. Free text belongs in `detail`.
CREATE TABLE IF NOT EXISTS roundtrip_failed_uri (
    requested_uri TEXT PRIMARY KEY,
    state         TEXT NOT NULL CHECK (state IN
                      ('not_returned', 'dead', 'needs_review', 'load_failed')),
    detail        TEXT,
    failed_at     TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))
);

-- track.uri had no index; every play-resolution query probes it now.
CREATE INDEX IF NOT EXISTS idx_track_uri ON track(uri);

-- A track that resolved perfectly but Spotify gave no external_ids.isrc for
-- -- settled the same way as reviewed_pair: a track_id that's been asked
-- about and answered "no ISRC to give", so roundtrip.py's arm 3 stops
-- re-requesting it. Not roundtrip_failed_uri: that table's key is a *uri
-- that failed to resolve*, the opposite of this case, and its `state` CHECK
-- can't be widened without a table rebuild.
CREATE TABLE IF NOT EXISTS track_isrc_absent (
    track_id     TEXT PRIMARY KEY REFERENCES track(track_id),
    confirmed_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))
);

-- Every error state onboarding records, and every "Report a problem" (onboarding-AD1.md
-- §14). No foreign keys and kept forever, like the admin log: it must outlive an account.
-- `message` is built from an exception's kind and Spotify's status, never a response body,
-- a token or a request's text; a `report` row alone holds a person's own words, and
-- `error_id` ties it to the last error that account recorded within the hour.
CREATE TABLE IF NOT EXISTS problem_log (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    at         TEXT NOT NULL,
    account_id INTEGER NOT NULL,
    step       TEXT NOT NULL,
    kind       TEXT NOT NULL,
    message    TEXT NOT NULL,
    error_id   INTEGER
);
CREATE INDEX IF NOT EXISTS problem_log_account ON problem_log (account_id, id);

-- The colours of a cover image (home-new-look-F.md §6.3), shared because they are a
-- public image's. Written only by covers.py. `error` set means no palette; with
-- `retry_after` NULL that is final.
CREATE TABLE IF NOT EXISTS cover_palette (
    image_url   TEXT PRIMARY KEY,
    fetched_at  TEXT NOT NULL,
    error       TEXT,
    retry_after TEXT,
    light_json  TEXT,
    edge_light  INTEGER NOT NULL DEFAULT 0,
    edge_dark   INTEGER NOT NULL DEFAULT 0
);

-- The weekly visual (home-rest-G1.md §9, §12), shared by every account: the order the
-- visuals go up in, which week each one had, and the requests people send.
CREATE TABLE IF NOT EXISTS visual_queue (
    card_key TEXT PRIMARY KEY,
    position INTEGER NOT NULL,
    held     INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS visual_week (
    week_start TEXT PRIMARY KEY,
    card_key   TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS visual_request (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    account_id INTEGER NOT NULL,
    at         TEXT NOT NULL,
    card_key   TEXT,
    text       TEXT NOT NULL,
    done_at    TEXT
);

-- Key/value for the catalog as a whole (accounts-AB2.md §3.2). Named so it can
-- never collide with an account's own `meta`, which SQLite would resolve first.
CREATE TABLE IF NOT EXISTS catalog_meta (
    key TEXT PRIMARY KEY,
    value TEXT
);

-- Grouping and alias decisions shared between accounts (accounts-AB2.md §9). Decisions,
-- not partitions: each account builds its own groups from them (decisions.py). `hand`
-- rows are what an account contributed, `auto` rows are the server's auto-group run,
-- replaced wholesale by every run that changes them. No account's own state lives here.
CREATE TABLE IF NOT EXISTS shared_group_decision (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    source          TEXT NOT NULL CHECK (source IN ('auto', 'hand')),
    -- AE2 §5: an auto decision is certain (today's strict rule: applied, marked
    -- reviewed, beats other accounts' hand decisions) or a guess (the review
    -- queue's pre-fill: applied at the lowest precedence, marks nothing reviewed).
    -- Rows that predate the column are certain. Meaningless for a hand decision.
    certain         INTEGER NOT NULL DEFAULT 1,
    -- The contributing account, NULL for auto. Kept so a deleted account's decisions
    -- can follow it out (AB4), and so an account never inherits its own.
    account_id      INTEGER,
    own_decision_id INTEGER,
    decided_at      TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))
);

CREATE TABLE IF NOT EXISTS shared_group_decision_track (
    decision_id     INTEGER NOT NULL REFERENCES shared_group_decision(id) ON DELETE CASCADE,
    track_id        TEXT NOT NULL,
    song_label      TEXT NOT NULL,
    version_label   TEXT NOT NULL,
    recording_label TEXT NOT NULL,
    release_label   TEXT NOT NULL,
    PRIMARY KEY (decision_id, track_id)
);

CREATE INDEX IF NOT EXISTS idx_shared_group_decision_track ON shared_group_decision_track(track_id);

-- Reviewed pairs of a `hand` decision. An `auto` decision has none stored: every pair
-- inside it is reviewed, derived when it is applied.
CREATE TABLE IF NOT EXISTS shared_group_decision_pair (
    decision_id INTEGER NOT NULL REFERENCES shared_group_decision(id) ON DELETE CASCADE,
    track_id_a  TEXT NOT NULL,
    track_id_b  TEXT NOT NULL,
    PRIMARY KEY (decision_id, track_id_a, track_id_b)
);

-- Hand alias decisions only: nothing auto-aliases, and an unmerge withdraws its
-- author's earlier rows instead of being stored (artists.py).
CREATE TABLE IF NOT EXISTS shared_alias_decision (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    account_id          INTEGER NOT NULL,
    own_decision_id     INTEGER,
    kind                TEXT NOT NULL CHECK (kind IN ('same', 'not_same')),
    artist_id_a         TEXT NOT NULL,
    artist_id_b         TEXT NOT NULL,
    canonical_artist_id TEXT,
    mark_reviewed       INTEGER NOT NULL DEFAULT 1,
    decided_at          TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))
);

-- Accounts whose admin switched contributing off (admin-portal-AF2.md §7). Absent = on.
-- Kept in the catalog because every account's build reads it and the account files
-- cannot be read by each other. It hides an account's `hand` shared decisions at read
-- time and deletes nothing, so switching back on is a complete undo.
CREATE TABLE IF NOT EXISTS contribution_off (
    account_id INTEGER PRIMARY KEY,
    since      TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))
);

-- One row per server auto-group run (§9.5).
CREATE TABLE IF NOT EXISTS auto_group_run (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    started_at  TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    finished_at TEXT,
    groups      INTEGER,
    tracks      INTEGER,
    changed     INTEGER,
    error       TEXT
);
"""

# -- One account's file --------------------------------------------------------

ACCOUNT_SCHEMA = """
CREATE TABLE IF NOT EXISTS board (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS snapshot (
    playlist_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    image_url TEXT,
    owner TEXT,
    track_count INTEGER,
    pulled_at TEXT NOT NULL DEFAULT (datetime('now')),
    snapshot_id TEXT,
    last_changed_at TEXT,
    tracks_pulled_at TEXT,
    -- The snapshot_id in effect when this playlist's item read last
    -- succeeded (docs/specs/partial-pulls-J.md §2.1). snapshot_id itself is
    -- Spotify's change token, refreshed every run whether or not the item
    -- read happens -- this is the only column that means "the stored items
    -- are current".
    tracks_pulled_snapshot_id TEXT,
    unfollowed_at TEXT,
    description TEXT,
    last_pull_error TEXT,
    excluded INTEGER NOT NULL DEFAULT 0,
    -- Set when Finn answers "no" to the new-generation prompt (see
    -- generations.pending_new_generation), so it stops asking on every
    -- subsequent pull.
    generation_declined INTEGER NOT NULL DEFAULT 0,
    -- Who made the playlist and whether it is collaborative, from the playlist
    -- listing every pull already fetches (docs/specs/everyone-settings-AE1.md
    -- §4.1). NULL until a playlist's first pull after AE1 fills them, and an
    -- unknown owner counts as the account's own: the setting must not hide a
    -- playlist it cannot place.
    owner_id TEXT,
    collaborative INTEGER
);

CREATE TABLE IF NOT EXISTS membership (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    playlist_id TEXT NOT NULL REFERENCES snapshot(playlist_id),
    track_id TEXT NOT NULL,
    position INTEGER,
    added_at TEXT,
    removed_at TEXT
);

CREATE INDEX IF NOT EXISTS idx_membership_playlist ON membership(playlist_id);
CREATE INDEX IF NOT EXISTS idx_membership_track ON membership(track_id);

CREATE TABLE IF NOT EXISTS meta (
    key TEXT PRIMARY KEY,
    value TEXT
);

CREATE TABLE IF NOT EXISTS card (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    board_id INTEGER NOT NULL REFERENCES board(id),
    entity_type TEXT NOT NULL DEFAULT 'playlist',
    entity_id TEXT NOT NULL,
    display_name TEXT NOT NULL,
    image_url TEXT,
    note TEXT NOT NULL DEFAULT '',
    placement TEXT NOT NULL DEFAULT 'tray' CHECK (placement IN ('tray', 'placed')),
    x REAL,
    y REAL,
    UNIQUE (board_id, entity_type, entity_id)
);

CREATE TABLE IF NOT EXISTS label (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    board_id INTEGER NOT NULL REFERENCES board(id),
    text TEXT NOT NULL DEFAULT '',
    x REAL NOT NULL,
    y REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS canonical_group (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    tier TEXT NOT NULL CHECK (tier IN ('song', 'version', 'recording', 'release')),
    representative_track_id TEXT,
    -- ISO-8601 with an explicit Z, matching jobs.now_iso() and what
    -- static/js/format.js parses. Plain datetime('now') is naive UTC and
    -- renders as a local time, i.e. hours off.
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    -- The auto-group run that created this group, so a group that looks wrong
    -- while browsing is identifiable as machine-decided. No FK: a run's row
    -- outlives nothing, but a later manual edit that reconciles the group away
    -- correctly takes the flag with it.
    auto_run_id INTEGER
);

CREATE TABLE IF NOT EXISTS track_group (
    track_id TEXT PRIMARY KEY,
    song_id INTEGER NOT NULL REFERENCES canonical_group(id),
    version_id INTEGER NOT NULL REFERENCES canonical_group(id),
    recording_id INTEGER NOT NULL REFERENCES canonical_group(id),
    release_id INTEGER NOT NULL REFERENCES canonical_group(id)
);

CREATE INDEX IF NOT EXISTS idx_track_group_song ON track_group(song_id);
CREATE INDEX IF NOT EXISTS idx_track_group_version ON track_group(version_id);
CREATE INDEX IF NOT EXISTS idx_track_group_recording ON track_group(recording_id);
CREATE INDEX IF NOT EXISTS idx_track_group_release ON track_group(release_id);

CREATE TABLE IF NOT EXISTS reviewed_pair (
    track_id_a TEXT NOT NULL,
    track_id_b TEXT NOT NULL,
    decided_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    PRIMARY KEY (track_id_a, track_id_b)
);

-- A cross-artist assignment awaiting its version/recording/release pass
-- (docs/specs/grouping-catch-up-E.md §4.5).
--
-- Keyed on track id, not group id. The assignment isn't derivable from title
-- or artist overlap, so detection can never regenerate it -- it has to be
-- stored. But group ids are reconciled by apply_partition and a group can be
-- absorbed into another, leaving a stored group id pointing at nothing. Track
-- ids never move. Each row reads as "review whichever song group this track is
-- in right now", so two newcomers landing in one group dedupe at read time.
CREATE TABLE IF NOT EXISTS pending_tier_review (
    track_id TEXT PRIMARY KEY
);

-- Own decisions (accounts-AB2.md §9.1): what each apply_partition call (its labels) and
-- its mark_reviewed_pairs call (its pairs) was given, in the order they were made.
-- canonical_group / track_group / reviewed_pair above are the state built from these
-- plus the shared ones (decisions.py); a rebuild replays them oldest first.
CREATE TABLE IF NOT EXISTS grouping_decision (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    decided_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))
);

CREATE TABLE IF NOT EXISTS grouping_decision_track (
    decision_id     INTEGER NOT NULL REFERENCES grouping_decision(id) ON DELETE CASCADE,
    track_id        TEXT NOT NULL,
    song_label      TEXT NOT NULL,
    version_label   TEXT NOT NULL,
    recording_label TEXT NOT NULL,
    release_label   TEXT NOT NULL,
    PRIMARY KEY (decision_id, track_id)
);

CREATE TABLE IF NOT EXISTS grouping_decision_pair (
    decision_id INTEGER NOT NULL REFERENCES grouping_decision(id) ON DELETE CASCADE,
    track_id_a  TEXT NOT NULL,
    track_id_b  TEXT NOT NULL,
    PRIMARY KEY (decision_id, track_id_a, track_id_b)
);

-- One mark_same / mark_not_same / unmerge. `canonical_artist_id` is what mark_same
-- chose from the scores of its day, kept so a replay does not depend on today's.
-- `mark_reviewed` is 0 only for an alias the migration found with no reviewed pair.
CREATE TABLE IF NOT EXISTS alias_decision (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    kind                TEXT NOT NULL CHECK (kind IN ('same', 'not_same', 'unmerge')),
    artist_id_a         TEXT NOT NULL,
    artist_id_b         TEXT,
    canonical_artist_id TEXT,
    mark_reviewed       INTEGER NOT NULL DEFAULT 1,
    decided_at          TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))
);

-- A pinned representative, by track and tier, reapplied after every build because a
-- rebuild creates the group rows it would otherwise live on.
CREATE TABLE IF NOT EXISTS representative_pin (
    track_id TEXT PRIMARY KEY,
    tier     TEXT NOT NULL DEFAULT 'song' CHECK (tier = 'song')
);

-- Spotify issues more than one artist id for the same artist. Sparse: only
-- merged artists get a row, pointing at the canonical id. Resolution is
-- always COALESCE(artist_alias.canonical_artist_id, <raw id>).
CREATE TABLE IF NOT EXISTS artist_alias (
    artist_id           TEXT PRIMARY KEY,
    canonical_artist_id TEXT NOT NULL,
    decided_at          TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))
);

CREATE INDEX IF NOT EXISTS idx_artist_alias_canonical ON artist_alias(canonical_artist_id);

-- Mirrors reviewed_pair: records that a pair was judged, whatever the
-- verdict, so a decided pair stops resurfacing in the /grouping queue.
CREATE TABLE IF NOT EXISTS reviewed_artist_pair (
    artist_id_a TEXT NOT NULL,
    artist_id_b TEXT NOT NULL,
    decided_at  TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    PRIMARY KEY (artist_id_a, artist_id_b)
);

-- One row per import run of the GDPR extended-streaming-history export
-- (see docs/specs/play-history-C.md). Kept even when the run failed, so
-- the failure stays visible on /advanced/import.
CREATE TABLE IF NOT EXISTS play_import (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    kind          TEXT NOT NULL CHECK (kind IN ('upload', 'reimport')),
    source        TEXT NOT NULL DEFAULT 'export',
    -- ISO-8601 with an explicit Z, for the same reason as
    -- canonical_group.created_at above: this one is rendered.
    uploaded_at   TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    original_name TEXT,
    folder        TEXT NOT NULL,
    files_parsed  INTEGER,
    rows_read     INTEGER,
    rows_inserted INTEGER,
    range_start   TEXT,
    range_end     TEXT,
    error         TEXT,
    -- NULL when an import superseded nothing, so a 0 here is always a real zero
    -- (docs/specs/play-context-AC.md §3).
    contexts_carried   INTEGER,
    contexts_unmatched INTEGER
);

-- One row per play. No FK to track and no denormalized track_id: two thirds
-- of the played uris have no track row (foreign to the library), so
-- resolution is a query-time join on play.spotify_track_uri = track.uri,
-- which self-heals as those tracks get imported.
CREATE TABLE IF NOT EXISTS play (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    row_hash          TEXT NOT NULL UNIQUE,
    source            TEXT NOT NULL DEFAULT 'export',
    import_id         INTEGER REFERENCES play_import(id),
    source_file       TEXT,
    ts                TEXT NOT NULL,
    ms_played         INTEGER NOT NULL,
    spotify_track_uri TEXT NOT NULL,
    -- What the export claimed at play time, not resolved entities: never
    -- join these against track/artist/album names. reported_artist_name is
    -- the *album* artist, so it misses featured credits entirely.
    reported_track_name  TEXT,
    reported_artist_name TEXT,
    reported_album_name  TEXT,
    reason_start      TEXT,
    reason_end        TEXT,
    shuffle           INTEGER,
    skipped           INTEGER,
    platform          TEXT,
    conn_country      TEXT,
    ip_addr           TEXT,
    offline           INTEGER,
    offline_ts        TEXT,
    incognito_mode    INTEGER,
    -- NULL for every exported play: scrobbled ones point at the poll that
    -- fetched them, exactly as import_id is NULL for every scrobbled one.
    poll_id           INTEGER REFERENCES scrobble_poll(id),
    -- docs/specs/play-context-AC.md §2.1. Verbatim context uri; NULL = none known.
    context_uri       TEXT
);

-- One row per distinct play context ever seen (docs/specs/play-context-AC.md
-- §2.3): a playlist/album/artist/Liked Songs a scrobbled play was played from.
-- Holds only what has to be *remembered* -- that it was seen, and what the
-- one-off name fetch returned. Counts and last-played times are always
-- derived from `play`, so nothing here can go stale.
CREATE TABLE IF NOT EXISTS play_context (
    uri           TEXT PRIMARY KEY,
    first_seen_at TEXT NOT NULL,
    name          TEXT,
    image_url     TEXT,
    owner_name    TEXT,
    -- Stamped on success AND on failure, so a context that can't be fetched
    -- (an algorithmic playlist) costs one request ever. NULL = never tried.
    fetched_at    TEXT,
    fetch_error   TEXT
);

CREATE INDEX IF NOT EXISTS idx_play_uri ON play(spotify_track_uri);
CREATE INDEX IF NOT EXISTS idx_play_ts ON play(ts);
CREATE INDEX IF NOT EXISTS idx_play_import ON play(import_id);
CREATE INDEX IF NOT EXISTS idx_play_context ON play(context_uri);

-- One row per round-trip run (see docs/specs/foreign-roundtrip-D.md), kept
-- even when the run failed: the request count is the only way we learn where
-- the dev-mode app quota ceiling actually is.
CREATE TABLE IF NOT EXISTS roundtrip_run (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    started_at      TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    finished_at     TEXT,
    uris_attempted  INTEGER,
    tracks_stored   INTEGER,
    aliases_created INTEGER,
    uris_failed     INTEGER,
    requests        INTEGER,
    left_in_playlist INTEGER,
    -- How the run ended. 'stopped' is a deliberate user stop, not a fault, and
    -- must not render as an error; 'breaker' is the consecutive-failure trip.
    outcome         TEXT CHECK (outcome IN
                        ('running', 'completed', 'stopped', 'rate_limited',
                         'breaker', 'error')),
    error           TEXT
);

-- One row per current-favs generation (docs/specs/generations-B.md). No name
-- column -- the display name is snapshot.name, which already tracks in-place
-- minor/patch renames. ordinal is stored, not derived from sort order: for
-- 25-36 it is literally the major number in the playlist's own name, and
-- deriving it by sorting would let an inserted mid-chain generation silently
-- renumber everything above it. Seeded once by scripts/seed_generations.py
-- for the historical 36; new ones are added by the confirm-on-pull flow.
CREATE TABLE IF NOT EXISTS generation (
    ordinal INTEGER PRIMARY KEY,
    playlist_id TEXT NOT NULL UNIQUE REFERENCES snapshot(playlist_id)
);

-- Uris seen on an album tracklist with no track row of their own
-- (docs/specs/entity-pages-K.md §6, docs/specs/grouping-fixes-backfill-M.md
-- §4), merged into the round-trip's existing work list rather than a second
-- queue. `source` is 'album' (queued from browsing the album page) or
-- 'backfill' (queued by the album-backfill job). `album_id` is nullable --
-- a future source need not have one. Inserts stay INSERT OR IGNORE, so
-- whichever route queues a uri first keeps its source/album_id even if the
-- other route later meets the same uri.
CREATE TABLE IF NOT EXISTS wanted_uri (
    uri          TEXT PRIMARY KEY,
    source       TEXT NOT NULL,
    album_id     TEXT,
    requested_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))
);

-- Materialized scores (docs/specs/scoring-H.md), version/recording/release/
-- track only -- song, album, artist, playlist and arbitrary collections
-- aggregate at query time from these (§9.1). group_id is TEXT for both:
-- track tier stores a track_id verbatim, the other three tiers store
-- str(canonical_group.id) -- callers CAST(group_id AS INTEGER) when joining
-- against canonical_group. all_time/recent are display-space numbers (the
-- post-transform 0-100ish figure, §8) -- "score" means that number
-- everywhere outside scoring.py itself. Wholesale-replaced by
-- scoring.recompute(), never upserted row by row (§9.2).
CREATE TABLE IF NOT EXISTS score (
    tier       TEXT NOT NULL CHECK (tier IN ('version', 'recording', 'release', 'track')),
    group_id   TEXT NOT NULL,
    all_time   REAL NOT NULL,
    recent     REAL NOT NULL,
    PRIMARY KEY (tier, group_id)
);

-- One row per outbound Spotify request (docs/specs/partial-pulls-J.md §4),
-- written by api_log.LoggingSession regardless of caller -- a job, an entity
-- page's detail fetch, or the OAuth token refresh. host separates
-- quota-counting requests (api.spotify.com) from accounts.spotify.com token
-- refreshes. No headers, body or response content are ever stored -- only
-- retry_after (the one header value worth reading) and response_bytes (a
-- length, not the content). Kept forever; see the spec's retention analysis.
CREATE TABLE IF NOT EXISTS api_request (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    ts             TEXT NOT NULL,
    host           TEXT NOT NULL,
    method         TEXT NOT NULL,
    path           TEXT NOT NULL,
    query          TEXT,
    status         INTEGER,
    duration_ms    INTEGER,
    response_bytes INTEGER,
    retry_after    INTEGER,
    context        TEXT,
    error          TEXT
);
CREATE INDEX IF NOT EXISTS idx_api_request_ts ON api_request(ts);

-- One row per scrobble poll (docs/specs/scrobbling-R.md §3.1), kept forever
-- like roundtrip_run and api_request -- a poll that read 50 items and
-- inserted 0 is still a row, since that is the only way "the poller is
-- alive" is visible at all. play_import can't host this: its kind CHECK and
-- NOT NULL folder are meaningless for a poll, and widening it would need a
-- table rebuild to write dummies into four dead columns of a table whose own
-- comment calls it the per-run log of *export* imports.
CREATE TABLE IF NOT EXISTS scrobble_poll (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    started_at    TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    items_read    INTEGER,
    rows_inserted INTEGER,
    oldest_played TEXT,
    newest_played TEXT,
    gap_warning   INTEGER NOT NULL DEFAULT 0,
    retry_after   INTEGER,
    error         TEXT
);

-- This account's own Spotify developer app and its connection (accounts-AB2.md
-- §6.1): one row, id = 1. The secret and the token are encrypted with the key in
-- SYMR_AUTH_KEY_FILE (auth/keys.py), which is never in a database or a backup;
-- the client id is not a secret and is shown. Nothing here is ever read back into
-- a page or a log in the clear.
CREATE TABLE IF NOT EXISTS spotify_app (
    id                INTEGER PRIMARY KEY CHECK (id = 1),
    client_id         TEXT,
    client_secret_enc TEXT,
    token_enc         TEXT,
    spotify_user_id   TEXT,
    spotify_user_name TEXT
);

-- Home's rotating cards (home-rest-G1.md §12). `home_card` is what the person chose
-- (kept, hidden, faster or slower, a place from dragging), `home_day` the current day's
-- layout (only that row is read), `home_shown` when each card was last on the page.
CREATE TABLE IF NOT EXISTS home_card (
    card_key    TEXT PRIMARY KEY,
    state       TEXT,
    speed_shift INTEGER NOT NULL DEFAULT 0,
    segment     TEXT,
    place       INTEGER,
    set_at      TEXT
);

CREATE TABLE IF NOT EXISTS home_day (
    day         TEXT PRIMARY KEY,
    layout_json TEXT NOT NULL,
    made_at     TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS home_shown (
    card_key TEXT PRIMARY KEY,
    since    TEXT,
    last_day TEXT
);

-- Every curiosity ever shown, with its words as they were (home-rest-G1.md §10.2).
CREATE TABLE IF NOT EXISTS curiosity_shown (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    slot        INTEGER NOT NULL,
    fact_key    TEXT NOT NULL,
    category    TEXT NOT NULL,
    top         TEXT NOT NULL,
    big         TEXT NOT NULL,
    unit        TEXT NOT NULL,
    below       TEXT NOT NULL,
    entity_kind TEXT,
    entity_id   TEXT,
    shown_from  TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS curiosity_shown_from ON curiosity_shown (shown_from);
"""

# The setting behind `counted_membership` (AE1 §4.1): "1" means other people's
# playlists count as the account's own taste; absent or anything else is the
# default, off. Read through count_others()/set_count_others().
COUNT_OTHERS_KEY = "count_others_playlists"


def count_others(conn):
    return get_meta(conn, COUNT_OTHERS_KEY) == "1"


def set_count_others(conn, on):
    """The one writer of the switch. Caller commits, and recomputes scores: it is
    a scoring input."""
    changed = count_others(conn) != bool(on)
    set_meta(conn, COUNT_OTHERS_KEY, "1" if on else "0")
    return changed


ADVANCED_KEY = "advanced_enabled"


def advanced_enabled(conn):
    """Whether this account has switched Advanced options on (docs/specs/
    advanced-mode-AF1.md §2.1). Absent or anything but '1' is off, so there is
    no migration and a stray value can never open the Advanced pages."""
    return get_meta(conn, ADVANCED_KEY) == "1"


def set_advanced(conn, on):
    """The one writer of the switch. Caller commits. Unlike count_others it is
    not a scoring input, so nothing needs recomputing."""
    set_meta(conn, ADVANCED_KEY, "1" if on else "0")


# Created as TEMP views on every connection, fresh each time (so there is no
# definition hash to keep), and over unqualified names so they follow the
# resolution order described above -- including the filtered TEMP views
# that shadow the catalog (see _views_into).
VIEWS = """
-- Every play -> track resolution goes through here, so no read path ever
-- hand-rolls the relink-alias union: a played uri resolves either because it
-- is a track's own uri or because a round-trip recorded it as relinked onto
-- one.
CREATE TEMP VIEW played_uri_track AS
SELECT uri, track_id FROM track WHERE uri IS NOT NULL
UNION ALL
SELECT requested_uri, track_id FROM track_uri_alias;

-- Alias resolution, applied once per join table. Kept as its own view so
-- every downstream join is a plain equi-join: expressing the resolution
-- inline as a correlated subquery instead made a full scan take 17s.
CREATE TEMP VIEW resolved_track_artist AS
SELECT ta.track_id, ta.position,
       COALESCE(aa.canonical_artist_id, ta.artist_id) AS artist_id
FROM track_artist ta
LEFT JOIN artist_alias aa ON aa.artist_id = ta.artist_id;

CREATE TEMP VIEW resolved_album_artist AS
SELECT ab.album_id,
       COALESCE(aa.canonical_artist_id, ab.artist_id) AS artist_id
FROM album_artist ab
LEFT JOIN artist_alias aa ON aa.artist_id = ab.artist_id;

-- One row per track credit, resolved, with whether that artist also holds
-- an album credit on the track's own album.
CREATE TEMP VIEW track_artist_credit AS
SELECT rta.track_id,
       MIN(rta.position) AS position,
       rta.artist_id,
       ar.name AS name,
       MAX(CASE WHEN raa.artist_id IS NOT NULL THEN 1 ELSE 0 END) AS is_album_artist
FROM resolved_track_artist rta
JOIN track t ON t.track_id = rta.track_id
LEFT JOIN artist ar ON ar.artist_id = rta.artist_id
LEFT JOIN resolved_album_artist raa
       ON raa.album_id = t.album_id AND raa.artist_id = rta.artist_id
-- Grouped so that two credits aliased onto one artist collapse to one row
-- rather than rendering the canonical name twice.
GROUP BY rta.track_id, rta.artist_id;

-- primary = also an album artist, falling back to *every* credit when no
-- credit is one. Without that fallback the 63 tracks on Various Artists
-- compilations would classify their real artist as a feature.
-- The fallback is a join against a per-track aggregate, not a correlated
-- NOT EXISTS: as a subquery it re-materialised the whole credit view once
-- per credit row, turning a 0.1s scan into 19s.
CREATE TEMP VIEW track_artist_role AS
SELECT c.track_id, c.position, c.artist_id, c.name,
       CASE WHEN c.is_album_artist = 1 OR h.any_album_artist = 0
            THEN 'primary' ELSE 'featured' END AS role
FROM track_artist_credit c
JOIN (
    SELECT track_id, MAX(is_album_artist) AS any_album_artist
    FROM track_artist_credit
    GROUP BY track_id
) h ON h.track_id = c.track_id;

-- The rendered display string: "Primary A, Primary B (feat. Featured C)".
-- The single read path for artist names -- track.artists is write-only.
--
-- Deliberately built on track_artist_credit rather than track_artist_role,
-- with the primary-artist fallback folded into this one GROUP BY as CASE
-- expressions. Going through the role view instead costs a *second*,
-- ungrouped aggregate over the whole credit table, which a WHERE track_id=?
-- can't filter into -- that made every single-row lookup 44ms and took
-- /grouping (hundreds of such lookups) past 20s to render.
CREATE TEMP VIEW track_artists AS
SELECT track_id,
       COALESCE(primary_names, '')
       || CASE WHEN featured_names IS NOT NULL
               THEN ' (feat. ' || featured_names || ')' ELSE '' END AS artists,
       primary_names,
       featured_names
FROM (
    SELECT track_id,
           CASE WHEN MAX(is_album_artist) = 1
                THEN group_concat(CASE WHEN is_album_artist = 1 THEN name END, ', ' ORDER BY position)
                ELSE group_concat(name, ', ' ORDER BY position)
           END AS primary_names,
           CASE WHEN MAX(is_album_artist) = 1
                THEN group_concat(CASE WHEN is_album_artist = 0 THEN name END, ', ' ORDER BY position)
                ELSE NULL
           END AS featured_names
    FROM track_artist_credit
    GROUP BY track_id
);

-- The memberships that say something about the account's *taste* (AE1 §4). With
-- the setting on this is `membership`; with it off, playlists the account neither
-- made nor collaborates on are left out. Own = the owner is the account's Spotify
-- user, or collaborative, or Liked Songs, or **unknown** (owner_id NULL until the
-- playlist's first pull after AE1, or the account's user id unknown): the switch
-- must not hide a playlist it cannot place. The setting is read in the query, not
-- at connect, so flipping it takes effect on the connection that flipped it.
--
-- WHICH READERS USE IT is the rule db.py's header and CLAUDE.md's Codebase Map
-- record: everything that says something about a track *because a playlist holds
-- it* reads this; the diff, generations, visibility and a playlist's own page read
-- `membership`.
CREATE TEMP VIEW counted_membership AS
SELECT m.* FROM membership m
WHERE COALESCE((SELECT value FROM meta WHERE key = 'count_others_playlists'), '0') = '1'
   OR m.playlist_id IN (
        SELECT s.playlist_id FROM snapshot s
        WHERE s.owner_id IS NULL
           OR s.collaborative = 1
           OR s.playlist_id = '__liked__'
           OR s.owner_id = (SELECT spotify_user_id FROM spotify_app)
           OR (SELECT spotify_user_id FROM spotify_app) IS NULL
   );

-- Which canonical groups were in which generation's playlist
-- (docs/specs/generations-B.md). Since AE1 every membership the playlist ever
-- held counts, removed rows too (owner's call, docs/specs/everyone-settings-AE1.md
-- §3.3): an unfollowed playlist has all of its memberships ended, and a
-- generation is the history of its playlist. This reads `membership`, never
-- `counted_membership`: a generation picked by hand counts whoever made the
-- playlist. DISTINCT matters: membership is an
-- append-only log, so one track can hold several rows for the same
-- playlist. The join to track_group silently drops any track without a
-- track_group row -- every reader must call canonical.ensure_track_groups(conn)
-- first, exactly as the canonical pages do.
CREATE TEMP VIEW generation_presence AS
SELECT DISTINCT g.ordinal, m.track_id, tg.version_id, tg.song_id
FROM generation g
JOIN membership m ON m.playlist_id = g.playlist_id
JOIN track_group tg ON tg.track_id = m.track_id;

"""


_VIEW_NAMES = frozenset(re.findall(r"CREATE TEMP VIEW (\w+)", VIEWS))

# The shared tables, shadowed by filtered TEMP views on a connection that enforces
# visibility. Writers into them say `catalog.<table>` outright (an INSERT through a
# view fails, and a read-before-write through one would call a track the account
# cannot see "missing" and then collide with it on the primary key).
_VISIBLE_TABLES = {
    "track": "symr_track_visible(track_id)",
    "track_artist": "symr_track_visible(track_id)",
    "album": "symr_album_visible(album_id)",
    "album_artist": "symr_album_visible(album_id)",
    "artist": "symr_artist_visible(artist_id)",
}

# Tests that predate AB2 build one library and read it back, which is the world
# before the split; conftest turns this off for them and the isolation and
# visibility tests turn it on. Production never touches it.
ENFORCE_VISIBILITY = True

# Bumped when a schema below changes; a file whose `PRAGMA user_version` is behind
# it is created or migrated on its next connection, a file at it costs one pragma.
ACCOUNT_SCHEMA_VERSION = 4
CATALOG_SCHEMA_VERSION = 7


class _Visible:
    """The three id sets one connection filters through, refreshed after the
    connection commits. Holds no reference to the connection: it is captured by the
    functions registered on it, and a cycle would keep a closed connection alive."""

    def __init__(self, account_id):
        self.account_id = account_id
        self.sets = None
        # Ids this connection has written but not committed yet. The checker reads
        # committed data only, so without these an ingest could not read back what
        # it had just written.
        self.extra_tracks = set()
        self.extra_albums = set()
        self.extra_artists = set()

    def refresh(self):
        # The extras are *not* cleared here: a refresh happens on the first read
        # after a commit, which can come after an ingest has already noted rows
        # that this transaction has not committed. Only commit and rollback end
        # their usefulness (forget()).
        self.sets = visibility.get(self.account_id, account_path(self.account_id), config.CATALOG_DB)

    def forget(self):
        """The transaction ended: what it wrote is either committed (and in the
        next refresh) or gone."""
        self.sets = None
        self.extra_tracks.clear()
        self.extra_albums.clear()
        self.extra_artists.clear()

    def current(self):
        if self.sets is None:
            self.refresh()
        return self.sets


class Connection(sqlite3.Connection):
    """A subclass so callers can hang per-connection caches on it --
    sqlite3.Connection has no __dict__ and rejects attribute assignment. See
    canonical._artist_display. Also carries the account it was opened for."""

    account_id = None
    _visible = None

    def commit(self):
        super().commit()
        # Its own commit is what makes this connection's writes reach its own
        # visible set (the checker sees committed data only).
        if self._visible is not None:
            self._visible.forget()

    def rollback(self):
        super().rollback()
        if self._visible is not None:
            self._visible.forget()


def begin_write(conn):
    """Takes the write lock now, before a writer reads what it is about to change.
    Python's implicit BEGIN comes only at the first write, so a read-then-write
    writer could otherwise read groups or aliases that a background rebuild
    (decisions.build) then replaces before the write lands."""
    if not conn.in_transaction:
        conn.execute("BEGIN IMMEDIATE")


def note_ingested(conn, track_ids=(), album_ids=(), artist_ids=()):
    """Tells a connection that enforces visibility about rows it just wrote into the
    catalog, before they are committed. A no-op on one that does not."""
    visible = conn._visible
    if visible is not None:
        visible.extra_tracks.update(track_ids)
        visible.extra_albums.update(album_ids)
        visible.extra_artists.update(artist_ids)


# WAL means readers never block, but it still serializes *writers*: a
# background job holding a write transaction plus any request that writes
# (exclude toggle, canonical merge) races sqlite3's 5s default and raises
# "database is locked". Waiting is better than failing here, and the number of
# write paths only grows.
_BUSY_TIMEOUT_SECONDS = 30


def account_path(account_id):
    return os.path.join(config.ACCOUNTS_DIR, f"{int(account_id)}.db")


def _open(path):
    # IMMEDIATE, so the implicit BEGIN before a write locks the account's file and
    # the attached catalog together and in the same order every time (main first,
    # then the attachment). Two connections can then never each hold one file and
    # wait on the other's: the second one waits at the first lock it asks for.
    # Reads are untouched, since Python begins a transaction only before DML.
    conn = sqlite3.connect(path, factory=Connection, timeout=_BUSY_TIMEOUT_SECONDS,
                           isolation_level="IMMEDIATE")
    conn.row_factory = sqlite3.Row
    return conn


def _views_into(conn, account_id):
    conn.executescript(VIEWS)
    if not ENFORCE_VISIBILITY:
        return
    visible = _Visible(account_id)
    conn._visible = visible

    def seen(extra_name, sets_index):
        def check(item_id):
            return int(item_id in getattr(visible.current(), sets_index)
                       or item_id in getattr(visible, extra_name))
        return check

    conn.create_function("symr_track_visible", 1, seen("extra_tracks", "tracks"))
    conn.create_function("symr_album_visible", 1, seen("extra_albums", "albums"))
    conn.create_function("symr_artist_visible", 1, seen("extra_artists", "artists"))
    for table, predicate in _VISIBLE_TABLES.items():
        conn.execute(f"CREATE TEMP VIEW {table} AS SELECT * FROM catalog.{table} WHERE {predicate}")


def connect(account_id):
    """The signed-in account's file with the shared catalog attached as `catalog`
    and `VIEWS` created as TEMP views (docs/specs/accounts-AB2.md §3.3). A request
    gets one through get_db(); a background thread always passes the account it was
    started for. There is no "current account" here: a connection is for one."""
    if account_id is None:
        raise ValueError("db.connect needs an account")
    path = account_path(account_id)
    os.makedirs(config.ACCOUNTS_DIR, exist_ok=True)
    conn = _open(path)
    conn.account_id = account_id
    if _behind(conn, ACCOUNT_SCHEMA_VERSION):
        with _schema_lock:
            if _behind(conn, ACCOUNT_SCHEMA_VERSION):
                _create_account_file(conn)
    conn.execute("PRAGMA foreign_keys = ON")
    # An absent catalog is created empty by ATTACH, silently: refused at startup
    # (check_layout) for the real files, and brought up to schema here for any other.
    conn.execute("ATTACH DATABASE ? AS catalog", (config.CATALOG_DB,))
    if conn.execute("PRAGMA catalog.user_version").fetchone()[0] < CATALOG_SCHEMA_VERSION:
        init_catalog()
    _views_into(conn, account_id)
    return conn


def connect_catalog():
    """The catalog alone, for work that belongs to no account."""
    init_catalog()
    return _open(config.CATALOG_DB)


def get_db():
    if "db" not in g:
        if g.get("account_id") is None:
            # A route that reaches the library without an account is a bug in the
            # gate or the hook behind it, never a case to answer with someone's data.
            raise RuntimeError("no account is bound to this request")
        g.db = connect(g.account_id)
    return g.db


def close_db(e=None):
    conn = g.pop("db", None)
    if conn is not None:
        conn.close()


# -- Creating and checking the files ------------------------------------------

# One thread at a time creates or migrates a file, and the next one looks again before it
# starts. Switching a new file to WAL is the one step SQLite does not wait for: whatever the
# busy timeout, the second of two connections there got "database is locked" at once, so the
# first two requests of a new account could fail. In-process is enough: Symr is one process
# (docs/specs/host-on-fe-pro-Q.md §6.5).
_schema_lock = threading.Lock()


def _behind(conn, version):
    return conn.execute("PRAGMA user_version").fetchone()[0] < version


def init_catalog():
    """Creates or brings up to date catalog.db. Idempotent, and cheap when current."""
    os.makedirs(os.path.dirname(os.path.abspath(config.CATALOG_DB)), exist_ok=True)
    conn = sqlite3.connect(config.CATALOG_DB, timeout=_BUSY_TIMEOUT_SECONDS)
    try:
        if not _behind(conn, CATALOG_SCHEMA_VERSION):
            return
        with _schema_lock:
            if not _behind(conn, CATALOG_SCHEMA_VERSION):
                return
            conn.execute("PRAGMA journal_mode=WAL")
            conn.executescript(CATALOG_SCHEMA)
            _migrate_catalog(conn)
            conn.execute(f"PRAGMA user_version = {CATALOG_SCHEMA_VERSION}")
            conn.commit()
    finally:
        conn.close()


def _create_account_file(conn):
    conn.execute("PRAGMA journal_mode=WAL")
    conn.executescript(ACCOUNT_SCHEMA)
    _migrate_account(conn)
    conn.execute(
        "INSERT INTO board (id, name) SELECT 1, 'Default' "
        "WHERE NOT EXISTS (SELECT 1 FROM board WHERE id = 1)"
    )
    conn.execute(f"PRAGMA user_version = {ACCOUNT_SCHEMA_VERSION}")
    conn.commit()


def _migrate_catalog(conn):
    """Additive migrations for a catalog older than CATALOG_SCHEMA_VERSION. The
    files are born at the current schema, and the pre-AB2 migrations belonged to
    symr.db, which only migrate_accounts.py reads now. Version 3 (AE2 §5.2) adds
    `shared_group_decision.certain`: CREATE IF NOT EXISTS leaves an older table as
    it was, so it is added here, and only when missing, with every existing row
    certain. Version 4 (AF2 §7) adds `contribution_off`, a new table, which the
    schema script above has already created. Version 5 (AD1 §14) adds `problem_log`, likewise,
    and version 6 (F §6.3) `cover_palette`,
    and version 7 (G1 §12) the three `visual_*` tables."""
    have = {row[1] for row in conn.execute("PRAGMA table_info(shared_group_decision)")}
    if "certain" not in have:
        conn.execute("ALTER TABLE shared_group_decision ADD COLUMN certain INTEGER NOT NULL DEFAULT 1")


def _migrate_account(conn):
    """The same, for an account file. Version 3 (AE1 §4.1) adds the two ownership
    columns to `snapshot`: ACCOUNT_SCHEMA's CREATE IF NOT EXISTS leaves an older
    table as it was, so they are added here, and only when missing."""
    have = {row[1] for row in conn.execute("PRAGMA table_info(snapshot)")}
    for column, kind in (("owner_id", "TEXT"), ("collaborative", "INTEGER")):
        if column not in have:
            conn.execute(f"ALTER TABLE snapshot ADD COLUMN {column} {kind}")


def check_layout():
    """Refuses to start on the old single-file layout (§3.2): a quiet empty start
    beside a library the owner has not migrated yet would look like data loss."""
    if os.path.exists(config.DB_PATH) and not os.path.exists(config.CATALOG_DB):
        raise RuntimeError(
            f"{config.DB_PATH} exists and {config.CATALOG_DB} does not: this is the "
            "pre-AB2 layout. Run `python -m migrate_accounts` first (it never writes "
            f"{config.DB_PATH}), or move that file away to start an empty library."
        )


def init_db():
    """What startup runs: the layout check and the catalog. An account's file is
    made by its first connection."""
    check_layout()
    init_catalog()


def table_names(schema):
    return frozenset(re.findall(r"CREATE TABLE IF NOT EXISTS (\w+)", schema))


# -- The account's time zone (home-new-look-F.md §7) -----------------------------

TIME_ZONE_KEY = "time_zone"
DEFAULT_TIME_ZONE = "America/Toronto"


@functools.lru_cache(maxsize=1)
def time_zones():
    """Every IANA name this box knows, sorted, for the selects and the check."""
    return tuple(sorted(zoneinfo.available_timezones()))


def time_zone(conn):
    """The account's zone; absent or unknown is the default, so an account that has
    finished setup changes nothing. The one reader, set_time_zone the one writer."""
    value = get_meta(conn, TIME_ZONE_KEY)
    return value if value in time_zones() else DEFAULT_TIME_ZONE


def set_time_zone(conn, name):
    """ValueError for a name that is not a zone. Does not commit."""
    if name not in time_zones():
        raise ValueError(name)
    set_meta(conn, TIME_ZONE_KEY, name)


# -- Meta key/value stores ------------------------------------------------
#
# For app/job connections only -- get_meta() indexes by column name, so it
# needs the sqlite3.Row factory that connect() sets.


def set_meta(conn, key, value):
    conn.execute(
        "INSERT INTO meta (key, value) VALUES (?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (key, value),
    )


def get_meta(conn, key):
    row = conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else None


def set_catalog_meta(conn, key, value):
    conn.execute(
        "INSERT INTO catalog_meta (key, value) VALUES (?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (key, value),
    )


def get_catalog_meta(conn, key):
    row = conn.execute("SELECT value FROM catalog_meta WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else None


def shared_version(conn):
    """How many times the shared grouping/alias lists have changed. An account whose
    built state is at another number rebuilds (decisions.py)."""
    return int(get_catalog_meta(conn, "shared_version") or 0)


def contributing(conn, account_id):
    """False while an admin has contributing off for the account (AF2 §7)."""
    return conn.execute(
        "SELECT 1 FROM contribution_off WHERE account_id = ?", (account_id,)
    ).fetchone() is None


def set_contributing(conn, account_id, on):
    """The one writer of `contribution_off`. Returns whether anything changed, so a
    repeated click bumps nothing. The caller commits, and bumps the shared version
    and asks for the auto-group run (`admin.set_contributing` does both): the shared
    lists every account builds from just changed."""
    if on:
        return conn.execute(
            "DELETE FROM contribution_off WHERE account_id = ?", (account_id,)
        ).rowcount == 1
    return conn.execute(
        "INSERT OR IGNORE INTO contribution_off (account_id) VALUES (?)", (account_id,)
    ).rowcount == 1


def bump_shared_version(conn):
    """One atomic statement, so two accounts contributing at once cannot both write
    the same number and hide one change from every other account."""
    conn.execute(
        "INSERT INTO catalog_meta (key, value) VALUES ('shared_version', '1') "
        "ON CONFLICT(key) DO UPDATE SET value = CAST(value AS INTEGER) + 1"
    )
    return shared_version(conn)
