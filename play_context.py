"""Play context (docs/specs/play-context-AC.md): where each scrobbled play was
played from -- a playlist, album, artist or Liked Songs -- and everything
derived from that.

One owner for "what a context is", since four modules need it: the scrobbler
stores and fetches them, the history import carries them across a supersession,
the API serves them and the entity pages show them. It imports `db`-free
helpers only (`snapshot` for LIKED_PLAYLIST_ID) and nothing that imports it
back, so `resources.py` and `entities.py` can both sit above it.

Counts and last-played times are never stored: they are derived from
`play.context_uri` on every read, so nothing here can go stale.
"""

from spotipy.exceptions import SpotifyException

import jobs
import snapshot

#: A play counts from 30 seconds (home-new-look-F.md §8). Every count of an entity's
#: plays uses it, on the site and in v1; the play log, the timeline, minute totals and
#: scoring do not. It lives here because this is the lowest module that needs it.
MIN_COUNTED_MS = 30000

# §3: how far apart (seconds) a scrobble's stop time and the export's may be
# for the two to be the same play. Both sources stamp the *stop* time (R §1.3)
# but how closely they agree for one play has never been measured -- which is
# why every import records how many contexts it could not place.
CARRY_TOLERANCE_SECONDS = 10

# §4.2: a backlog of unknown contexts drains over successive polls rather than
# bursting. A module constant with a warning, per H §10: not environment-tunable.
FETCHES_PER_POLL = 5

LIKED_NAME = "Liked Songs"

_ENTITY_KINDS = ("playlist", "album", "artist")


# -- Parsing (§2.2) -------------------------------------------------------------


def parse_uri(uri):
    """(kind, id) for a context uri. kind is playlist / album / artist / liked /
    other; id is None for other. Anything unrecognised is `other` rather than
    an error -- a wrong guess about Spotify's uri forms costs a missing link,
    never a lost play."""
    if not uri:
        return "other", None
    parts = uri.split(":")
    if parts[-1] == "collection":
        return "liked", snapshot.LIKED_PLAYLIST_ID
    if len(parts) == 3 and parts[0] == "spotify" and parts[1] in _ENTITY_KINDS and parts[2]:
        return parts[1], parts[2]
    return "other", None


def _entity_of(kind, ident):
    """The Symr entity type a context kind belongs to, or None."""
    if kind in ("playlist", "liked"):
        return "playlist"
    if kind in ("album", "artist"):
        return kind
    return None


def spotify_url(kind, ident):
    """Derived from the uri; None for liked and other (nothing to open)."""
    if kind in _ENTITY_KINDS:
        return f"https://open.spotify.com/{kind}/{ident}"
    return None


# -- Storing (§4.1) -------------------------------------------------------------


def note_contexts(conn, uris, now):
    """One play_context row per distinct non-null uri. INSERT OR IGNORE, so a
    context already fetched keeps what the fetch found."""
    for uri in dict.fromkeys(u for u in uris if u):
        conn.execute(
            "INSERT OR IGNORE INTO play_context (uri, first_seen_at) VALUES (?, ?)", (uri, now)
        )


# -- Carrying a context onto the export (§3) -------------------------------------


def carry_over(conn, scrobbles):
    """Gives each scrobble's context to the export row that is the same play.

    `scrobbles` is a list of (track_uri, ts, context_uri). A match is the same
    spotify_track_uri with an export `ts` within CARRY_TOLERANCE_SECONDS whose
    context_uri is still NULL; the nearest wins and each export row takes at
    most one context. Returns (carried, unmatched).

    The one matcher for both callers -- the import's supersession and the
    scrobbler's own guard -- so the two cannot disagree about what a match is.
    Does not commit and does not delete anything."""
    pairs = []
    for index, (uri, ts, _context) in enumerate(scrobbles):
        rows = conn.execute(
            "SELECT id, ABS(CAST(strftime('%s', ts) AS INTEGER) "
            "- CAST(strftime('%s', ?) AS INTEGER)) AS gap "
            "FROM play WHERE source = 'export' AND context_uri IS NULL "
            "AND spotify_track_uri = ? "
            "AND ABS(CAST(strftime('%s', ts) AS INTEGER) "
            "- CAST(strftime('%s', ?) AS INTEGER)) <= ?",
            (ts, uri, ts, CARRY_TOLERANCE_SECONDS),
        ).fetchall()
        pairs.extend((row["gap"], index, row["id"]) for row in rows)

    matched, used = set(), set()
    for _gap, index, export_id in sorted(pairs):
        if index in matched or export_id in used:
            continue
        conn.execute(
            "UPDATE play SET context_uri = ? WHERE id = ?", (scrobbles[index][2], export_id)
        )
        matched.add(index)
        used.add(export_id)
    return len(matched), len(scrobbles) - len(matched)


# -- Fetching names for unknown contexts (§4.2) ----------------------------------


def _is_known(conn, kind, ident):
    """Symr already has this entity, so it is summarised from Symr's own data
    and needs no request."""
    if kind == "playlist":
        return conn.execute("SELECT 1 FROM snapshot WHERE playlist_id = ?", (ident,)).fetchone()
    if kind == "album":
        return conn.execute("SELECT 1 FROM album WHERE album_id = ?", (ident,)).fetchone()
    # An alias id has an `artist` row of its own (artist_alias.artist_id is a
    # foreign key into it), so this one lookup covers merged ids too.
    return conn.execute("SELECT 1 FROM artist WHERE artist_id = ?", (ident,)).fetchone()


def _fetch(sp, kind, ident):
    """(name, image_url, owner_name) from one request."""
    if kind == "playlist":
        data = sp.playlist(ident, fields="name,images,owner(display_name)")
        images = data.get("images") or []
        return (
            data.get("name"),
            images[0]["url"] if images else None,
            (data.get("owner") or {}).get("display_name"),
        )
    if kind == "album":
        data = sp.album(ident)
        return data.get("name"), snapshot._album_image_url(data), None
    data = sp.artist(ident)
    images = data.get("images") or []
    biggest = max(images, key=lambda im: im.get("width") or 0)["url"] if images else None
    return data.get("name"), biggest, None


def fetch_pending(conn, sp):
    """Fetches details for contexts that need them: never attempted, a
    playlist/album/artist, and unknown to Symr -- at most FETCHES_PER_POLL,
    oldest first, one request each, attempted once.

    A failure is stamped and never retried (an algorithmic playlist costs one
    request ever). A 429 is the exception: it stamps nothing and stops the
    pass, returning the Retry-After in seconds (0 when the response gave none)
    so the caller can set its backoff; otherwise returns None.

    Commits after every context: each request must start with no write
    transaction open (api_log's rule -- a held write blocks its own log row)."""
    rows = conn.execute(
        "SELECT uri FROM play_context WHERE fetched_at IS NULL ORDER BY first_seen_at, uri"
    ).fetchall()
    attempted = 0
    for row in rows:
        if attempted >= FETCHES_PER_POLL:
            break
        kind, ident = parse_uri(row["uri"])
        if kind not in _ENTITY_KINDS or _is_known(conn, kind, ident):
            continue
        attempted += 1
        try:
            name, image_url, owner_name = _fetch(sp, kind, ident)
        except SpotifyException as e:
            if e.http_status == 429:
                return int((e.headers or {}).get("Retry-After") or 0)
            _stamp_failure(conn, row["uri"], str(e))
        except Exception as e:
            _stamp_failure(conn, row["uri"], str(e))
        else:
            conn.execute(
                "UPDATE play_context SET name = ?, image_url = ?, owner_name = ?, "
                "fetched_at = ?, fetch_error = NULL WHERE uri = ?",
                (name, image_url, owner_name, jobs.now_iso(), row["uri"]),
            )
            conn.commit()
    return None


def _stamp_failure(conn, uri, error):
    conn.execute(
        "UPDATE play_context SET fetched_at = ?, fetch_error = ? WHERE uri = ?",
        (jobs.now_iso(), error, uri),
    )
    conn.commit()


# -- Counting plays from a context (§5) -------------------------------------------


def _window_sql(lo, hi):
    conds, params = [], []
    if lo is not None:
        conds.append("ts >= ?")
        params.append(lo)
    if hi is not None:
        conds.append("ts < ?")
        params.append(hi)
    return (" AND ".join(conds), params) if conds else ("0", [])


def uri_stats(conn, month_start, week_start, lo=None, hi=None, min_played_ms=None):
    """{context_uri: {total, month, week, window, last}} over every play that
    has a context. `min_played_ms` filters every count, as it does for the
    entity `plays` metric (MIN_COUNTED_MS when None); `window` is 0 when no range was given (the caller
    decides whether that renders as None). `last` is the newest play's ts."""
    win_sql, win_params = _window_sql(lo, hi)
    where = "context_uri IS NOT NULL AND ms_played >= ?"
    where_params = [MIN_COUNTED_MS if min_played_ms is None else min_played_ms]
    rows = conn.execute(
        "SELECT context_uri, COUNT(*) AS total, SUM(ts >= ?) AS month, SUM(ts >= ?) AS week, "
        f"SUM({win_sql}) AS win, MAX(ts) AS last FROM play WHERE {where} GROUP BY context_uri",
        [month_start, week_start, *win_params, *where_params],
    )
    return {
        r["context_uri"]: {
            "total": r["total"], "month": r["month"] or 0, "week": r["week"] or 0,
            "window": r["win"] or 0, "last": r["last"],
        }
        for r in rows
    }


def _alias_map(conn):
    return {
        r[0]: r[1]
        for r in conn.execute("SELECT artist_id, canonical_artist_id FROM artist_alias")
    }


def stats_by_entity(conn, month_start, week_start, lo=None, hi=None, min_played_ms=None):
    """{(entity_type, entity_id): stats} -- uri_stats rolled up to the entity
    each context belongs to. An artist context under an alias id counts toward
    the canonical artist (the artist-identity rule every artist-level number
    follows); every `:collection` uri counts toward Liked Songs."""
    aliases = _alias_map(conn)
    out = {}
    for uri, s in uri_stats(conn, month_start, week_start, lo, hi, min_played_ms).items():
        kind, ident = parse_uri(uri)
        entity_type = _entity_of(kind, ident)
        if entity_type is None:
            continue
        if entity_type == "artist":
            ident = aliases.get(ident, ident)
        merged = out.setdefault(
            (entity_type, ident), {"total": 0, "month": 0, "week": 0, "window": 0, "last": None}
        )
        for key in ("total", "month", "week", "window"):
            merged[key] += s[key]
        if s["last"] and (merged["last"] is None or s["last"] > merged["last"]):
            merged["last"] = s["last"]
    return out


ZERO_STATS = {"total": 0, "month": 0, "week": 0, "window": 0, "last": None}


def track_contexts(conn, track_id):
    """[(context_uri, plays, last_played_at)] for plays of one track that came
    from a context, newest first. Resolved through played_uri_track, so a
    relinked uri's plays count."""
    return [
        (r[0], r[1], r[2])
        for r in conn.execute(
            "SELECT p.context_uri, COUNT(*), MAX(p.ts) FROM play p "
            "JOIN played_uri_track x ON x.uri = p.spotify_track_uri "
            "WHERE x.track_id = ? AND p.context_uri IS NOT NULL AND p.ms_played >= ? "
            "GROUP BY p.context_uri ORDER BY MAX(p.ts) DESC, p.context_uri",
            (track_id, MIN_COUNTED_MS),
        )
    ]


# -- Describing a context ----------------------------------------------------------


def describe(conn, uris):
    """{uri: description} -- the light, Flask-free shape both the pages and the
    API build on: `uri, kind, id, entity_type, entity_id, known, name,
    image_url, owner_name, spotify_url`.

    `known` is whether Symr has the entity; when it does, name / image / owner
    come from Symr's own current data, otherwise from the one-off fetch stored
    in play_context (None until fetched, and forever for an algorithmic
    playlist). Liked Songs is named even with no snapshot row."""
    uris = list(dict.fromkeys(u for u in uris if u))
    fetched = {}
    for uri in uris:
        row = conn.execute(
            "SELECT name, image_url, owner_name FROM play_context WHERE uri = ?", (uri,)
        ).fetchone()
        fetched[uri] = row
    aliases = _alias_map(conn)

    out = {}
    for uri in uris:
        kind, ident = parse_uri(uri)
        entity_type = _entity_of(kind, ident)
        entity_id = ident
        if entity_type == "artist":
            entity_id = aliases.get(ident, ident)
        own = _own_data(conn, entity_type, entity_id) if entity_type else None
        stored = fetched[uri]
        if own is not None:
            name, image_url, owner_name = own
        else:
            name = stored["name"] if stored else None
            image_url = stored["image_url"] if stored else None
            owner_name = stored["owner_name"] if stored else None
        if kind == "liked" and not name:
            name = LIKED_NAME
        out[uri] = {
            "uri": uri, "kind": kind, "id": ident,
            "entity_type": entity_type, "entity_id": entity_id, "known": own is not None,
            "name": name, "image_url": image_url, "owner_name": owner_name,
            "spotify_url": spotify_url(kind, ident),
        }
    return out


def _own_data(conn, entity_type, entity_id):
    """(name, image_url, owner_name) from Symr's own row, or None."""
    if entity_type == "playlist":
        row = conn.execute(
            "SELECT name, image_url, owner FROM snapshot WHERE playlist_id = ?", (entity_id,)
        ).fetchone()
    elif entity_type == "album":
        row = conn.execute(
            "SELECT name, image_url, NULL FROM album WHERE album_id = ?", (entity_id,)
        ).fetchone()
    else:
        row = conn.execute(
            "SELECT name, image_url, NULL FROM artist WHERE artist_id = ?", (entity_id,)
        ).fetchone()
    return (row[0], row[1], row[2]) if row else None
