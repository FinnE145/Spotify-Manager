"""The server's auto-group run (docs/specs/accounts-AB2.md §9.5; the certain rule is
docs/specs/grouping-catch-up-E.md §3, widened and joined by a guess in
docs/specs/everyone-settings-AE2.md §5).

Two kinds of shared decision, in one pass. **Certain**: every candidate group whose
tracks are pairwise "same ISRC + identical normalized full title + duration within
5s", one song / version / recording and a release per album; applied, marked reviewed,
and the only kind a hand decision is checked against. Scored 114/114 against the
491-pair reviewed baseline before it was adopted (at 2s) -- re-score after any change to
canonical_detect._auto_group_pair, because that baseline is the only ground truth in
the project. **Guessed**: over every other same-artist candidate group of two or more
tracks, the review queue's pre-fill (`canonical_detect._prefill_labels`) run with no
saved state; applied at the lowest precedence and marking nothing reviewed, so every
guessed group is still in the queue.

**A pure function of the catalog and the shared aliases.** It reads every track in
`catalog.db` and the shared hand alias decisions, never any account's own aliases or
reviewed pairs, so the result is the same whoever's ingest triggered it. Each run
replaces the shared auto decisions wholesale, bumps `shared_version` only if they
changed, and then takes out of the shared list any hand decision they now conflict
with (D16). It is not a button: no preview, no undo.

It runs after anything that adds catalog tracks commits, through one coalescing
worker (`request_run`): a job ending, a scrobble poll, and startup. No Spotify
requests. Unlike canonical.py, these functions commit.
"""

import logging
import threading
from collections import defaultdict

import artists
import canonical_detect
import db
import decisions
import normalize

log = logging.getLogger(__name__)

_NOW = "strftime('%Y-%m-%dT%H:%M:%SZ', 'now')"


def _catalog_tracks(conn, alias_state):
    """Every catalog track with the fields the rules read. `conn` is the catalog
    alone, so these are the real tables, with no visibility filter and no account's
    alias view: credits resolve through the shared aliases only.

    Primary and featured credits are worked out here the way the `track_artist_role`
    view does for an account (primary = also an album artist on the track's own album,
    every credit when none is): that view needs an account's file, and a test holds
    the two to the same answer."""
    aliases = alias_state["aliases"]

    def resolve(artist_id):
        return aliases[artist_id][0] if artist_id in aliases else artist_id

    credits = defaultdict(set)
    for row in conn.execute("SELECT track_id, artist_id FROM track_artist"):
        credits[row["track_id"]].add(resolve(row["artist_id"]))
    album_artists = defaultdict(set)
    for row in conn.execute("SELECT album_id, artist_id FROM album_artist"):
        album_artists[row["album_id"]].add(resolve(row["artist_id"]))
    tracks = {}
    for row in conn.execute(
        "SELECT t.track_id, t.name, t.duration_ms, t.explicit, t.isrc, t.album_id, a.name AS album_name "
        "FROM track t LEFT JOIN album a ON a.album_id = t.album_id"
    ):
        base, suffix = canonical_detect.normalize_title(row["name"])
        artist_ids = credits.get(row["track_id"], set())
        primary = artist_ids & album_artists.get(row["album_id"], set()) or artist_ids
        tracks[row["track_id"]] = {
            "base": base,
            "suffix": suffix,
            "suffix_norm": canonical_detect.normalize_suffix(suffix),
            "suffix_class": canonical_detect.classify_suffix(suffix),
            "artist_ids": artist_ids,
            "primary_ids": primary,
            "featured_ids": artist_ids - primary,
            "isrc": canonical_detect.normalize_isrc(row["isrc"]),
            "duration_ms": row["duration_ms"],
            "explicit": row["explicit"],
            "album_norm": normalize.base_string(row["album_name"] or ""),
            # No saved state: a guess is a function of the catalog and the shared
            # aliases alone, like the certain rule (AE2 §5.2).
            "real_groups": None,
        }
    return tracks


def compute(conn):
    """The decisions a run would store, as {(certain, frozenset of (track_id, song,
    version, recording, release) labels)}. Writes nothing."""
    tracks = _catalog_tracks(conn, artists.shared_alias_state(conn))
    wanted = set()
    closed = set()
    for group in canonical_detect.auto_group_closable(tracks):
        closed.update(group["track_ids"])
        # Song, version and recording are one label for the whole group; the release
        # label is what tells the albums apart.
        wanted.add(
            (
                True,
                frozenset(
                    (tid, "auto:song", "auto:version", "auto:recording", f"auto:release:{group['album_norms'][tid]}")
                    for tid in group["track_ids"]
                ),
            )
        )
    for _base, components in canonical_detect._bucket_components(tracks):
        for comp in components:
            if len(comp) < 2 or comp[0] in closed:
                continue
            labels = canonical_detect._prefill_labels(sorted(comp), tracks)
            # A guess that relates no two tracks at any tier decides nothing.
            if not any(
                len({labels[tid][tier] for tid in comp}) < len(comp)
                for tier in ("song", "version", "recording", "release")
            ):
                continue
            wanted.add(
                (
                    False,
                    frozenset(
                        (tid, labels[tid]["song"], labels[tid]["version"], labels[tid]["recording"], labels[tid]["release"])
                        for tid in comp
                    ),
                )
            )
    return wanted


def _stored(conn):
    held = defaultdict(set)
    certain = {}
    for row in conn.execute(
        "SELECT t.decision_id, d.certain, t.track_id, t.song_label, t.version_label, t.recording_label, "
        "t.release_label FROM shared_group_decision_track t "
        "JOIN shared_group_decision d ON d.id = t.decision_id WHERE d.source = 'auto'"
    ):
        held[row["decision_id"]].add(
            (row["track_id"], row["song_label"], row["version_label"], row["recording_label"], row["release_label"])
        )
        certain[row["decision_id"]] = bool(row["certain"])
    return {(certain[i], frozenset(members)) for i, members in held.items()}


def run(conn):
    """One run, on a catalog connection (db.connect_catalog()); commits. Returns the
    run's log row as a dict."""
    run_id = conn.execute("INSERT INTO auto_group_run DEFAULT VALUES").lastrowid
    conn.commit()
    try:
        wanted = compute(conn)
        changed = wanted != _stored(conn)
        if changed:
            conn.execute("DELETE FROM shared_group_decision WHERE source = 'auto'")
            for certain, members in sorted(wanted, key=lambda w: (not w[0], sorted(w[1]))):
                decision_id = conn.execute(
                    "INSERT INTO shared_group_decision (source, certain) VALUES ('auto', ?)", (int(certain),)
                ).lastrowid
                conn.executemany(
                    "INSERT INTO shared_group_decision_track (decision_id, track_id, song_label, "
                    "version_label, recording_label, release_label) VALUES (?, ?, ?, ?, ?, ?)",
                    [(decision_id, *member) for member in sorted(members)],
                )
            # Auto-group is what a hand decision must agree with to be shared, so a
            # changed run can retire shared ones that were fine until now. Against the
            # certain decisions only (decisions.auto_index).
            decisions.prune_shared_conflicts(conn)
            db.bump_shared_version(conn)
        certain_runs = [members for certain, members in wanted if certain]
        conn.execute(
            f"UPDATE auto_group_run SET finished_at = {_NOW}, groups = ?, tracks = ?, changed = ? "
            "WHERE id = ?",
            (len(certain_runs), sum(len(m) for m in certain_runs), int(changed), run_id),
        )
        conn.commit()
    except Exception as exc:
        conn.rollback()
        conn.execute(
            f"UPDATE auto_group_run SET finished_at = {_NOW}, error = ? WHERE id = ?",
            (f"{type(exc).__name__}: {exc}"[:300], run_id),
        )
        conn.commit()
        raise
    return dict(conn.execute("SELECT * FROM auto_group_run WHERE id = ?", (run_id,)).fetchone())


def last_run(conn):
    """The most recent finished run, or None -- what /advanced/grouping shows instead of
    the old button."""
    row = conn.execute(
        "SELECT * FROM auto_group_run WHERE finished_at IS NOT NULL ORDER BY id DESC LIMIT 1"
    ).fetchone()
    return dict(row) if row else None


# -- The worker -----------------------------------------------------------------

_lock = threading.Lock()
_pending = False
_alive = False


def request_run():
    """Asks for a run and returns at once. Coalescing: asks that arrive during a run
    are absorbed by one more pass, so a burst of job endings costs two runs."""
    global _pending, _alive
    with _lock:
        _pending = True
        if _alive:
            return
        _alive = True
    try:
        threading.Thread(target=_worker, daemon=True).start()
    except Exception:
        with _lock:
            _alive = False
        raise


def _worker():
    global _pending, _alive
    idle = False
    try:
        while True:
            with _lock:
                if not _pending:
                    # Down under the same lock that saw nothing pending. Lowered only
                    # in the finally, an ask landing in between saw a live worker,
                    # left its flag for it, and had the finally clear it: a run asked
                    # for and never made, with nothing to ask again.
                    _alive = False
                    idle = True
                    return
                _pending = False
            conn = db.connect_catalog()
            try:
                run(conn)
            except Exception:
                # run() has logged the failure on its own row. A deterministic failure
                # must not spin: stop until the next ask.
                log.exception("auto-group run failed")
                return
            finally:
                conn.close()
    finally:
        # Every other way out brings the flag down here: a stuck one would mean
        # auto-group never runs again, silently, for the life of the process.
        if not idle:
            with _lock:
                _pending = False
                _alive = False


def running():
    """True while the worker is alive: a run is going or asked for (the portal's
    Auto-group page says so)."""
    with _lock:
        return _alive


def reset_state():
    global _pending, _alive
    with _lock:
        _pending = False
        _alive = False
