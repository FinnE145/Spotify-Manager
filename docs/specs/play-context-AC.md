# AC — Play context

Step **AC** of `docs/Planning/roadmap.md` (added to the roadmap in this step's plan session, its own
step rather than part of Z2, Finn's call 2026-12-01).

Branch: `feat/play-context-AC`.

**What it is.** Every play Symr scrobbles starts recording *where it was played from* — the
playlist, album, artist or Liked Songs it came from (Spotify calls this the play's **context**).
Symr then counts "plays from here" for every playlist, album and artist, shows it on their pages and
the track page, and serves it through the v1 API — above all as one endpoint a dashboard can call to
show the playlists Finn has most recently been playing.

**Why it's needed.** The closest existing measure is the `plays` metric on a playlist, which counts
plays *of tracks the playlist holds*, however they were played. Measured on production 2026-12-01:
`/api/v1/playlists?sort=-plays` ranks by size (Finn All, Home music, ATG, ✨Leafy✨ …), and
`sort=-recent_score` gets the last three generations right and then lists small playlists of
recurring favourites that stay high almost permanently. Neither knows what Finn pressed play on.

**This reverses one earlier decision.** `docs/specs/scrobbling-R.md` §9 put `context` out of scope,
on the grounds that a scrobble-only column would be "populated for a shrinking sliver of `play` that
§6 then deletes". §3 below removes that objection: the context is carried over onto the export row
that replaces the scrobble, so it is no longer deleted with it.

---

## 1. Facts this rests on

- `GET /v1/me/player/recently-played` returns a `context` per item: `{type, uri, href,
  external_urls}`, or `null` when the play had no surrounding context. Already in
  `docs/spotify_constraints.md` and R §1.5; nothing about it was stored until now.
- **The export has no context.** History accrues from the day AC ships, for scrobbled plays only.
  There is no backfill, by any number of requests.
- `played_at` is the **stop** time, the same as the export's `ts` (R §1.3, measured). That is what
  makes §3's matching possible at all. **How closely the two agree for the same play has never been
  measured** — R's supersession only ever compared them against a cutoff, never pairwise.
- **Algorithmic and editorial playlists (Daily Mix, Discover Weekly, Release Radar, Blends) cannot be
  fetched by this app** (`docs/spotify_constraints.md`, the 2024-11-27 policy change). They will
  appear as contexts — Finn plays them — but their names can never be learned. Other users'
  playlists Finn doesn't follow *can* be fetched with `GET /v1/playlists/{id}`.
- **Unverified, to be checked in Verify against a real poll:** the context `type` values seen in
  practice. Spotify documents `playlist`, `album`, `artist` and `show`; Liked Songs is reported as
  `type: "collection"` with a uri of the form `spotify:user:<user_id>:collection`. §2.2's parser is
  written to store anything it does not recognise verbatim rather than fail, so a wrong guess here
  costs a missing link, never a lost play.

---

## 2. Data

### 2.1 `play.context_uri`

One additive column, `context_uri TEXT` (nullable), plus an index on it. Stored **verbatim** as
Spotify gave it. `NULL` means no context is known — every export row that §3 did not reach, every
pre-AC scrobble, and every play whose `context` was `null`.

No `context_type` column: the type is derivable from the uri (§2.2) and a second column could
disagree with it.

### 2.2 Parsing a context uri

One helper (in a new module, §6) maps a uri to `(kind, id)`:

| uri | kind | id |
|---|---|---|
| `spotify:playlist:<id>` | `playlist` | `<id>` |
| `spotify:album:<id>` | `album` | `<id>` |
| `spotify:artist:<id>` | `artist` | `<id>` (raw — alias resolution happens at read time) |
| any uri ending `:collection` | `liked` | `snapshot.LIKED_PLAYLIST_ID` (`__liked__`) |
| anything else | `other` | `None` |

`liked` is its own kind rather than `playlist`, because nothing about it can be fetched and its uri
carries a user id rather than a playlist id; it still resolves to the Liked Songs `snapshot` row, so
it links, counts and summarises exactly like a playlist everywhere a reader sees it.

### 2.3 `play_context` — one row per distinct context ever seen

```
play_context (
    uri            TEXT PRIMARY KEY,
    first_seen_at  TEXT NOT NULL,
    name           TEXT,     -- from the fetch (§4); NULL until fetched or when it can't be
    image_url      TEXT,
    owner_name     TEXT,     -- playlists only
    fetched_at     TEXT,     -- stamped on success AND failure; NULL = never attempted
    fetch_error    TEXT      -- NULL on success
)
```

Written by the scrobbler (`INSERT OR IGNORE` on every context it sees, §4.1). It is **not** where
counts or last-played times live — those are always derived from `play` at read time, so nothing
here can go stale. It holds only what has to be remembered: that a context was seen, and what the
one-off fetch returned. Kept forever, like `scrobble_poll`.

It deliberately writes **no** `album`, `artist` or `snapshot` row: a fetched name is display data for
the context, not an ingest. A half-populated `album` row would present as owned elsewhere.

---

## 3. Surviving the export (Finn's call: carry it over)

When an import supersedes scrobbles (`history_import._finish`, R §6), each scrobble row being deleted
that carries a `context_uri` first **gives it to the matching export row**:

- **Match:** same `spotify_track_uri`, export `ts` within **±10 seconds** of the scrobble's `ts`, and
  the export row's `context_uri` still `NULL`. When several qualify, the nearest in time wins; each
  export row receives at most one context. Then the existing `DELETE` runs unchanged.
- **Unmatched contexts are counted, not guessed.** Two new `play_import` columns,
  `contexts_carried` and `contexts_unmatched`, record the outcome per import, and
  `/dev/import`'s run history shows them. A rising unmatched count is how a too-tight tolerance gets
  noticed, since §1 says it has never been measured.

The same carry-over runs on the scrobbler's side of R §6.1's guard: when `_ingest` skips an item
because it is at or before the newest export play, and that item has a context, it offers the
context to the matching export row by the same rule. Without this, a play the scrobbler first sees
*after* an import that already covers it would lose its context outright.

One helper does the matching for both callers, so the two paths cannot disagree about what a match
is.

---

## 4. The scrobbler

### 4.1 Storing

`scrobble._ingest` writes `item["context"]["uri"]` (or `NULL`) into the new column on each play it
inserts, and `INSERT OR IGNORE`s a `play_context` row for each distinct non-null uri in the batch.
Nothing else about ingest, deduplication or `row_hash` changes — the context is **not** part of the
hash, so a play already stored before AC is never re-inserted to pick one up.

### 4.2 Fetching names (Finn's call: in the poll, not on first view)

After the play ingest commits, the same `poll()` call fetches details for contexts that need them:

- **Eligible:** `fetched_at IS NULL`, kind is `playlist`, `album` or `artist`, and Symr has **no row
  of its own** for it (`snapshot.playlist_id`, `album.album_id`, `artist.artist_id` respectively — a
  known entity is summarised from Symr's own data, §5, and needs no request). `liked` and `other`
  are never fetched.
- **At most 5 per poll**, oldest `first_seen_at` first. A backlog drains over successive polls
  rather than bursting.
- **One request each, attempted once.** Success writes name / image / owner and stamps
  `fetched_at`; any failure writes `fetch_error` and stamps `fetched_at` too, so an algorithmic
  playlist costs exactly one request ever and is never retried. **The exception is a 429**: it sets
  `scrobble_backoff_until` exactly as the poll's own 429 does, stamps nothing, and stops the
  fetches for this poll, so those contexts are tried again after the backoff.
- Requests: `sp.playlist(id, fields="name,images,owner(display_name)")`, `sp.album(id)`,
  `sp.artist(id)`. Read-only, same client as the poll. They go through `api_log` like every request,
  labelled `scrobble`.
- Rationale, Finn's: requests stay predictable — paid as new contexts appear, never as a side
  effect of browsing — and the dashboard gets names immediately.

The manual **Poll now** button on `/dev/scrobble` runs the same `poll()`, so it fetches too.

---

## 5. Reading it

**"Plays from" an entity** is the plays whose `context_uri` resolves to it:

- a **playlist** — `spotify:playlist:<id>`; for `__liked__`, every `:collection` uri;
- an **album** — `spotify:album:<id>`;
- an **artist** — `spotify:artist:<x>` for every `x` that alias-resolves to the canonical artist (so
  a merged duplicate's context counts toward the artist it was merged into, per the
  artist-identity rule everywhere else).

Its counts take **exactly the shape and rules the existing `plays` object has**: `{total, past_30d,
past_7d, window, data_through}`, the rolling windows `None` only when the play data ends before they
start. Finn's call: no special "since tracking began" treatment — the early weeks undercount and that
resolves itself. Plus **`last_played_at`**, the newest such play's `ts`, or `null` if never.

### 5.1 v1 API (all additive; nothing existing changes shape)

- **`GET /api/v1/contexts`** — new, and what the dashboard calls. Every context in `play_context`,
  one item each:
  `{uri, kind, id, name, image_url, owner_name, spotify_url, url, entity, last_played_at, plays,
  last_track}`.
  - `entity` is Symr's own summary (`playlist_summaries` / `album_summaries` / `artist_summaries`,
    unchanged shapes) when Symr knows it, else `null`.
  - `name` / `image_url` / `owner_name` come **from the entity summary when there is one**, else
    from `play_context`'s fetched fields, so a caller reads one set of fields regardless. Liked Songs
    is named `Liked Songs`.
  - `url` is the Symr page (`entity_url`) or `null`; `spotify_url` is derived from the uri, `null`
    for `liked` and `other`.
  - `plays` is §5's shape; `last_track` is the summary of the track most recently played from it.
  - Params: `kind` (filter), `sort` (`-last_played` default, `last_played`, `-plays`, `plays` —
    `plays` sorts by the window count when `from`/`to` are given, else the total, exactly as the
    entity lists do), the standard window params, and the standard paging. Same id tie-break rule as
    every other list (Z1 §5.5).
  - The dashboard's "my most recent playlists" is `GET /api/v1/contexts?kind=playlist&per_page=8`.
- **Entity lists** — `playlists`, `albums`, `artists` gain `metrics.context_plays` (§5's shape with
  `last_played_at` inside) and two sort keys, `context_plays` and `last_played`. An entity never
  played from sorts lowest, as an unscored entity does for `score`.
- **Entity details** — playlist, album and artist details gain a `context_plays` section, same shape.
- **Track detail** gains `contexts`: every context this track's plays came from, each
  `{context, plays, last_played_at}`, ordered `last_played_at` descending (`plays` is a total, not
  windowed). `context` is the **compact context shape** —
  `{uri, kind, id, name, image_url, owner_name, spotify_url, url, entity}`, i.e. a `/contexts` item
  without `last_played_at`, `plays` or `last_track`. *(As built — this spec first said "without its
  plays/last_track", which kept the context's own `last_played_at`; that is meaningless on a single
  play and duplicates the track's own `last_played_at` here, so Verify settled it.)*
- **`GET /api/v1/plays`** — each play gains `context` (the compact context shape, or `null`),
  and the endpoint gains a `context=<uri>` filter. It combines with the existing entity filter
  rather than counting as one, so "plays of this song from this playlist" is one call.
  **`/plays/timeline` takes the same `context=` filter** (as built: the two share one filter
  declaration, and Z1 §9.2 documents the timeline as "same filters as /plays", so accepting the
  param while ignoring it would have broken Z1's never-silently-ignored rule).
- `GET /api/v1/` documents all of the above from the same param declarations as everything else.

### 5.2 Pages (Finn's call: all of them, matching existing layout and style)

- **Playlist, album and artist pages** — under the existing `Plays` heading, a second line beside
  `play_stats`, rendered by a new `played_from_stats` macro in `_macros.html` so all three pages match (named
  so as built — `context_stats` is the template variable it renders, and a macro of the same name
  would shadow it):
  `Played from here: 12 plays · 5 in 30d · 2 in 7d · last 3 days ago` (or `Never played from here`
  when the total is 0). Same separators, same `datetime_span`, same thousands rule.
- **Track page** — a new collapsible `Played from` section in the same style as the page's existing
  collapsible tables: one row per context with a `cover_cell` (kind decides the glyph, `liked` →
  `bi-heart-fill`, `other` → the bare placeholder), the name linked through `entity_link` when Symr
  knows the entity and to Spotify otherwise, the play count, and last played. Absent when the track
  has no context-bearing plays.
- **`/dev/scrobble`** — the plays table gains a `Context` column, rendered the same way, `—` when
  none. The column comes from `_recent_plays`, so the `_scrobble_plays_rows.html` fragment the two
  endpoints re-render carries it too.
- **`/dev/import`** — run history shows `contexts_carried` / `contexts_unmatched` (§3).
- **The home page is unchanged.** A "recently played from" list there was considered and dropped,
  Finn's call: the home page's useful content still needs filling out first.

---

## 6. Where the code goes

- **`play_context.py`** (new) — the uri parser (§2.2), the carry-over matcher (§3), the fetch pass
  (§4.2), and the read side (§5's counts, the `/contexts` builder's queries). One owner for "what a
  context is", since four modules need it. It may import `db` and `snapshot` (for
  `LIKED_PLAYLIST_ID`); nothing it imports may import it back.
- `scrobble.py` calls it from `_ingest` and `poll()`; `history_import.py` calls the matcher;
  `resources.py` and `api.py` call the read side; `entities.py` gets the page data from it.
- `db.py` — the column, its index, the table, and the two `play_import` columns, as additive
  migrations.
- `tests/fakes.py` — `current_user_recently_played` items gain a `context`, and the fake gains
  `playlist` / `album` / `artist` fetches with a way to make one fail or 429.

---

## 6.1 Verify notes (2026-12-01)

- **Driven against a real poll on the laptop.** 50 plays stored with their context, no duplicates,
  the 173 pre-AC scrobbles left at `NULL`. Two contexts: Finn's `v39.0.1` (unknown to the laptop's
  stale snapshot, so fetched and named) and a Spotify-owned `37i9dQZF1…` playlist, which **404'd
  exactly as §1 predicted, was stamped, and is never retried**. Three Spotify requests in all.
- **Still unverified: Liked Songs' `:collection` form.** No Liked Songs plays were in the window.
  If the guess is wrong those plays store fine and surface as `kind: other` rather than linking —
  `/api/v1/contexts?kind=other` on production is where to look.
- `_is_known` checks only `artist`, not `artist_alias`: `artist_alias.artist_id` is a foreign key into
  `artist`, so an alias id always has a row of its own.

---

## 7. Side fix: generation-confirm buttons

Finn, during this plan: the **Yes / No buttons on the new-generation prompt** (`/dev/snapshot`, and
`/dev/generations`, which shares the macro) are unstyled — W missed them. They become Bootstrap
buttons in `_macros.html`'s `generation_confirm_banner`: **Yes** `btn btn-primary btn-sm`, **No**
`btn btn-outline-secondary btn-sm`. Any `style.css` rule that fights them is removed. The form's
`id`, names and values are untouched — `generation_confirm.js` binds to them. *(Planned as its own commit; it landed with the pages'
commit instead, since `_macros.html` holds both changes and commits are whole files, per
`CLAUDE.md`.)*

---

## 8. Out of scope

- **Feeding context plays into scoring.** A playlist actually played from could reasonably score
  higher, but that changes `scoring.py`'s parameters and recomputes everything. Recorded in
  `docs/Planning/feature_ideas.md`.
- **The home-page "recently played from" list** — dropped by Finn (§5.2).
- **Backfilling context for pre-AC plays** — impossible (§1).
- **Re-fetching a context's name later** (a renamed playlist keeps its first-fetched name). A known
  entity is always summarised from Symr's own fresh data; only unknown ones carry the snapshot of
  their first fetch.

---

## Tests

- **Parsing (§2.2):** each of playlist / album / artist / `:collection` → its kind and id, and an
  unrecognised uri → `other` with no id, without raising.
- **Storing (§4.1):** a polled item's context uri lands in `play.context_uri`; a `null` context lands
  as `NULL`; `play_context` gets one row per distinct uri however often it recurs in the batch; and
  `row_hash` is **unchanged** by the context (two items identical but for context hash the same) —
  this replaces nothing, but a hash that grew the context would silently re-insert every pre-AC
  play.
- **Carry-over (§3)** — *replaces R §6's "deleted, not merged" for this one field*, so the fixture
  must have a scrobble that is still deleted **and** whose context survives on the export row:
  nearest-in-time wins among two candidates; a candidate outside ±10s is not matched and counts as
  unmatched; an export row that already has a context is not overwritten; one export row never takes
  two contexts; the two `play_import` counts are what happened. And the scrobbler-side path: an item
  skipped by R §6.1's guard still hands its context over.
- **Fetching (§4.2):** a known entity is never fetched; `liked`/`other` never; more than 5 eligible →
  exactly 5 requests, oldest first; a failure is stamped and **not** retried on the next poll; a 429
  stamps nothing, sets `scrobble_backoff_until`, and stops the remaining fetches.
- **Reading (§5):** an artist context under a merged alias id counts toward the canonical artist;
  `:collection` plays count toward `__liked__`; `last_played_at` is the newest; the windows follow the
  existing `plays` rule (assert a window that *is* `None` and one that is a real `0`).
  `/api/v1/contexts`: default order is `-last_played`; `kind` filters; `name` comes from the entity
  summary for a known entity even when `play_context` holds a different fetched name; an unknown,
  unfetched context has `name: null`, `url: null` and a `spotify_url`. Each new sort key orders a
  list in a way the default order would not. `context=` on `/plays` combines with an entity filter.
- **Pages:** the route catalog gains `/api/v1/contexts` (the both-ways check will demand it), and a
  semantic assertion that the track page's `Played from` section renders a known and an unknown
  context differently (linked in Symr vs. to Spotify).
- **Side fix (§7):** a `test_macros.py` assertion that both buttons carry their `btn` classes and the
  form keeps `id="generation-confirm-form"` and the `decision` values.
