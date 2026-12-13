# AB2 — Per-account data, with a shared catalog

Step AB2 of `docs/Planning/roadmap.md` (§ *AB — Accounts and real authentication*, § *AB2*). Planned
2026-12-10, on `feat/accounts-AB` (AB1 landed there; AB3 and AB4 follow on it).

One spec, two parts, **each its own implement session, one verify for both and one production
migration at the end** (owner's call, following M's M1/M2 precedent):
- **AB2** (§1–§8): the storage split, the owner's data moving into the owner's account, per-account
  Spotify, the settings page, per-account process state, invites, and what each account can see.
- **AB2b** (§9): grouping and artist aliases shared between accounts, and auto-group run by the
  server. It builds on AB2's storage and must not start before AB2's implement session has landed.

**Estimate.** No step like this has a recorded duration; AB1's implement took ~25 min but was mostly a
copy of flow-auth, and this is custom work across ~15 modules. Guesses, to be corrected by Verify:
- Implement AB2: 3–4 h wall, likely two sessions (context); ~15 min of the owner's (questions).
- Implement AB2b: 2–3 h wall; ~10 min of the owner's.
- Verify (both, with the dev migration, the production migration and the deploy): ~3 h wall; ~1 h of
  the owner's — one `run-reviewed` script, reading the migration's diff with the agent, the settings
  page, an invite and a second test account, sign-in on the phone (§12).

## Where the implementation departed (AB2 implement, 2026-12-10)

Each entry is a place the code differs from what the spec says, and why. The AB2b list is below this one.

1. **`auto_group_run` and the three `auto_group_snapshot_*` tables stayed in the account schema** (§3.2
   says they are dropped) until AB2b replaced them with the run log in the catalog. *Resolved by AB2b.*
2. **The search index is per account, keyed on both files' `data_version`** (§3.1's measurement used one
   shared index). What an account may see differs (§8), so a shared index would either leak or need a
   per-query filter over every candidate.
3. **Visibility is filtered TEMP views that shadow the catalog's tables** (`track`, `album`, `artist`,
   `track_artist`, `album_artist`), backed by SQL functions over id sets from `visibility.py`, plus a
   module flag `db.ENFORCE_VISIBILITY` that only the test fixtures turn off (the pre-AB2 tests build
   one library and read it back). A writer into those tables must say `catalog.<table>`, and a job
   that reads back what it just wrote registers the ids with `db.note_ingested`.
4. **A second contextvar, `api_log.account_context`,** carries the account beside the existing label
   (`jobs.try_start` and the scoring worker set it in their threads); `db.connect` itself always takes
   an explicit id, so §3.3's "no current-account global" still holds for connections.
5. **`auth.keys.encrypt` / `decrypt` take an optional `aad`.** The Spotify secret and token are sealed
   with an AAD naming the account and the field, so a ciphertext copied into another row does not open.
6. **The pre-AB2 migration tests in `tests/test_db_schema.py` were deleted**, not ported: they tested
   `_migrate` and `_ensure_views` against `symr.db`, which only `migrate_accounts.py` reads now. The
   view-body tests stayed; one new test checks the temp views exist on a connection.
7. **`/callback` redirects to `/settings` or to the page that started the login** (stored as
   `oauth_return`), not always to `/`.
8. **v1 acts as the admin even for a signed-in non-admin** (D9, as written): the isolation sweep
   therefore exempts `/api/v1`, and a test says so.
9. **`roundtrip.counts()["resolved_tracks"]` counts the tracks the account can see**, which includes
   visible ones it does not own.
10. **Saving a round-trip playlist on `/settings` compares the playlist's owner to the stored
    `spotify_user_id`** (one request, §6.2), which is stored when `/callback` completes. A migrated
    account has none until its owner reconnects once, so saving a *new* playlist id is refused until
    then ("Connect to Spotify first"); the migrated playlist itself is set and its guard still checks
    the owner live before every run.
11. **`ENFORCE_VISIBILITY`'s per-connection id sets are cleared on commit or rollback, not on refresh.**
    The first version cleared them on refresh, which hid an ingest's own uncommitted rows from the read
    that follows it whenever that read came first after a commit; `test_a_job_reads_back_a_track_it_has_ingested_before_it_commits` found it.
12. **`migrate_accounts.py` builds under staging names and renames into place** (catalog last), where §5
    says only "deletes what it made": an interrupted run then never leaves a `catalog.db` that startup
    would read as migrated. It refuses any table or column it does not know rather than dropping it.
13. **`tests/conftest.py`'s sqlite guard understands `file:` URIs** (`uri=True`), because the migration
    opens `symr.db` as `file:...?mode=ro`; the guard still judges the path inside.
14. **`tests/golden.py` is left inert and marked pre-AB2**; the one-off `scripts/` still open the old
    `symr.db` and are records, not tools (the Codebase Map says so).

## Where the implementation departed (AB2b implement, 2026-12-10)

1. **Pairs belong to a decision independently of its labels.** `apply_partition`'s call and
   `mark_reviewed_pairs`' call are one decision (§9.1), but the cross-artist queue's closing call marks
   pairs and moves nothing, so a decision may hold pairs and no tracks. A replay applies its labels only
   when two or more of its tracks are visible (§9.2) and its pairs whenever both tracks are.
2. **Alias decisions.** A `same` decision stores the canonical id its author's scores chose, and a
   `mark_reviewed` flag that is 0 only for an alias the migration found with no reviewed pair, so a replay
   reproduces the table exactly. `not_same` is "mark reviewed" and nothing else. **An `unmerge` is not
   contributed** (§9.3 says alias decisions always enter): with oldest-wins it would lose to the very
   `same` it undoes, so it instead withdraws its author's shared `same` decisions for that artist. Its own
   copy stays in the author's log and is replayed last.
3. **Singletons keep their ids at the start of a build,** not only the groups restored at the end: a
   build seeds a singleton group for each track whose four old groups were singletons, using the old ids,
   and `_keep_old_ids` hands back the id of every other group whose members did not change. A group may
   reuse one of its own members' old ids when its membership changed (that is `apply_partition`'s own rule);
   it never takes an unchanged group's.
4. **`apply_partition` gained `ensure=False`.** It ran `ensure_track_groups` (a scan of the visible
   `track` view, 63 million visibility checks over a rebuild) once per call. A build ensures once and
   skips it: **a full rebuild of the owner's account on the dev copy (15,674 tracks, 4,033 own decisions,
   1,049 auto groups) is 1.1 s, 18 s before this.** Ids came back identical and nothing changed (§9.2's
   "Implement measures" is this).
5. **What makes an account stale** is the shared version moving, the inherit switch flipping, *or
   `ensure_track_groups` inserting any row*: a track that has just become visible may already belong to a
   shared decision, and nothing else would tell the account. A repeatable build failure is remembered by
   the state that failed and not retried until it moves (scoring's `failed_fingerprint` rule).
6. **Auto-group does not go through detection's candidate groups** (§9.5 left this open). It reads the
   catalog's tracks directly and uses detection's pair rule and its component grouping
   (`canonical_detect.auto_group_closable`). Checked on the dev copy: it closed 1,049 groups over 2,283
   tracks, the migration deleted 1,048 of the owner's decisions as exactly agreed, and none disagreed,
   so it closes every group today's run did.
7. **A pin applies only while its group has company** (two or more members), reapplied by track after
   every build: a track ungrouped since, or a group a shared decision has since changed, is never handed a
   pin it no longer anchors.
8. **Inherited alias decisions can widen what an account sees:** visibility reads the account's alias
   table (§8), which now includes other accounts' merges, so a merge of an artist the account owns with
   one it does not makes that artist's tracks visible. They are catalog facts the account is one alias
   step from, nothing more.
9. **The recheck of a queue item** (§9.4) is `GET /api/canonical/queue/check` (`shared=1` for an item from
   the toggle, settled only by an own decision), called by the review page's JS before each next item.
10. **Auto decisions store no pairs** (every pair inside one is reviewed, derived when it is applied), and
    the account's `auto_group_*` tables are gone from the schema, so both schema versions are 2.
11. **Measured on the dev copy:** the whole migration 37 s; an auto-group run 0.13 s.

## Fixed at Verify (2026-12-10)

Bugs and gaps the verify pass found in both parts, each fixed with a test that fails without the fix.

1. **The round-trip's recheck (§6.5) dropped the whole ISRC arm.** It dropped every uri that resolved, and
   the third work-list arm is resolved tracks with no ISRC. A uri is now dropped only when its track has an
   ISRC or is settled in `track_isrc_absent`.
2. **The round-trip writes only to the playlist its guard verified** (`_guard` records the id on the run's
   connection; `_verified` reads it). Every write used to re-read the setting, which `/settings` can change
   mid-run (§10).
3. **Inherited artist merges showed other accounts' artists.** Visibility added both sides of every alias
   row, and the alias table holds merges inherited from other accounts. Now a visible artist brings only
   the artist it was merged into (§8). `/artist/<id>`'s alias redirect, the merged-id lists (page and v1)
   and `/dev/artists`' merges are filtered to visible artists too.
4. **`/settings`' two switches could not be turned back on:** a hidden `0` before each checkbox was read
   first. The hidden inputs are gone; an unchecked box sends nothing, which is off.
5. **`/settings` problems are fixed keys**, like its messages: `?problem=` no longer prints free text.
6. **The three coalescing workers** (scoring's recompute, the grouping build, auto-group) lower `alive`
   under the lock that decides to exit. Lowered later, an ask landing in between was cleared unrun.
7. **A hand decision and the artist writers take the write lock before reading** (`db.begin_write`), so a
   background rebuild cannot replace the group ids or aliases they read before they write.
8. **Auto-group also runs after a shared alias decision commits** (§9.5): it reads the shared aliases, and
   nothing else would have asked it to look again until the next job ended.
9. **The redirect to `/settings` for an account with no Spotify app says why** (`?problem=no_app`), the owner's
   call in the production round: without it every link on the site seemed to lead to Settings for no reason.

Equivalent mutants, left untested on purpose: the `track_artist` view's filter (a track crediting a
visible artist is itself visible, one step), `len(labels) >= 1` in a replay (a one-track partition is a
no-op), and `LoggingSession()` without an account (it falls back to the thread's, the same account on
every path that builds a client). `IMMEDIATE` is tested by two writers taking the files in opposite
orders.

## 1. What this step is

Today every table in `symr.db` is one person's library. After AB2 each account has its own library,
its own Spotify developer app and token, its own request log, round-trip playlist, scrobbler and
background jobs, while the Spotify catalog (tracks, albums, artists and the facts about Spotify's ids)
is fetched once and shared. The owner's existing library becomes the owner's account, losing nothing.

After AB2b the work of grouping tracks and merging duplicate artists is shared too: auto-group runs on
the server over the whole catalog and applies to every account, hand decisions are shared with
anyone who inherits them, and each account's own decisions always win for that account.

Nothing becomes reachable from outside the tailnet (that is AB4). Second accounts exist only for
testing until then: the owner's call, 2026-12-10.

## 2. Decisions

The owner's calls, from the plan session (2026-12-10):

- **D1 — storage: one catalog file plus one SQLite file per account,** joined with `ATTACH`. Chosen
  for isolation by construction (a request opens only its own account's file, so a forgotten filter
  cannot show another account's data), and measured as free (§3.1).
- **D2 — shared catalog:** `track`, `album`, `artist`, `track_artist`, `album_artist` (with `raw_json`,
  album tracklists, artist images, ISRCs), `track_uri_alias`, `track_isrc_absent`,
  `roundtrip_failed_uri`. Everything else is per account (§3.2).
- **D3 — `wanted_uri` and the album backfill are per account** (they spend that account's quota); the
  catalog they fill is shared, so each batch rechecks just before it is sent (§6.5).
- **D4 — one job slot per account,** so one person's hour-long pull blocks nobody else.
- **D5 — Spotify credentials:** client id, secret and token per account, encrypted with a key held in a
  file outside the database and outside backups (the TOTP secret's pattern), write-only in the UI.
  The owner's id and secret move from the environment into the owner's account; the environment
  variables are retired.
- **D6 — a new settings page,** `/settings`, plain Bootstrap. The line between it and AB1's `/account`
  page: whatever is flow-auth's goes on `/account`, whatever is Symr's goes on `/settings`. Unifying
  them is later work (G2, the site's UI).
- **D7 — the scrobbler starts on** for every account. Onboarding (AD) will offer to turn it off.
- **D8 — visibility:** an account sees only the catalog its own data reaches (§8). Anything else
  answers exactly like an unknown id.
- **D9 — the v1 API acts as the admin account** until AB3 gives each account its own keys (the desk
  dashboard calls it with no sign-in today).
- **D10 — no Spotify app yet:** every page sends the account to `/settings` until it has one.
- **D11 — invites:** flow-auth's existing invite mode is switched on, and only the admin may invite.
  AB4 reshapes it into a typed code. Accounts made before AB4 are for testing.
- **D12 — one admin, the owner's account,** marked by the migration. In AB2 it gates invites and
  nothing else; the admin portal (AF) gives it a home.
- **D13 — the migration is a command the owner runs on the box** after a backup (§5).
- **D14 — account deletion goes to AB4**, with its auth half sent back to flow-auth through
  `.claude/flow/for-harvest.md`. AB2 only keeps it possible: an account's data is one file, and its
  shared decisions carry its id.
- **D15 (AB2b) — grouping and aliases are shared, decided whole:** no voting. Precedence, lowest to
  highest: other accounts' hand decisions (oldest wins), auto-group, your own decisions (§9.2).
- **D16 (AB2b) — a hand decision enters the shared list only if it doesn't conflict with
  auto-group,** so nobody ever inherits someone else's correction of auto-group, by construction. A
  later auto-group run that conflicts with a shared hand decision takes that decision out of the
  shared list (it stays its author's own).
- **D17 (AB2b) — contributing is always on.** *Replaced by AF2 (`docs/specs/admin-portal-AF2.md` §7): an
  admin sets a per-account contribute switch, on by default.* Turning it off per account is the admin portal's (AF);
  until then there is no switch at all.
- **D18 (AB2b) — one inherit switch** for grouping and aliases together, on by default. It governs
  only other accounts' hand decisions: auto-group is nobody's opinion and applies to every account.
- **D19 (AB2b) — auto-group is no longer a button.** The server runs it over the whole catalog when
  new tracks appear; the button, the preview and the undo are removed. The roadmap item "run the
  auto-group automatically" moves here from AE (Symr for everyone); AE keeps "loosening what has to
  be grouped by hand".
- **D20 (AB2b) — no separate review queue for others' decisions:** a toggle on the existing review
  queue (and on `/dev/artists`) shows what others grouped or aliased by hand, as it currently stands,
  in the usual editor; saving it, edited or not, makes it your own decision.
- **D21 (AB2b) — the owner's existing groupings and aliases become the owner's own decisions;** the
  migration then runs auto-group, deletes the owner's decisions auto-group fully agrees with (the
  owner inherits those), keeps and shares the rest, and prints the ones that disagree. That list is
  migration output only, read with the agent; nothing in the app keeps it.
- **D22 — a stable link to a group,** by one of its tracks (§8.1), since group ids are per account
  and retired by merges.

## 3. Storage (AB2)

### 3.1 Measured 2026-12-10

On a scratch copy of the dev `symr.db` (125 MB), split into `catalog.db` + one account file, with the
catalog attached and `db.VIEWS` created as `TEMP` views, median of three (ms):

| read path | one file | split |
|---|---|---|
| open + `ATTACH` + temp views | — | 0.4 |
| `scoring.recompute` | 877.5 | 877.7 |
| `canonical_detect._fetch_tracks` | 341.4 | 338.4 |
| `search._build_index` | 223.3 | 209.6 |
| `snapshot.index_data` | 68.2 | 67.7 |
| `generations.tenures` | 8.5 | 8.3 |
| each of the 7 views, full scan | 0.3–78.4 | identical |

The single-file alternative (an account id on every per-account table) would be about as fast; it
was rejected for its ~390 `execute` sites, each a possible leak.

### 3.2 Files

All under the directory that holds `auth.db` (production `/srv/stacks/symr/data`, mounted at `/data`):

- `catalog.db` — the D2 tables, plus `catalog_meta` (key/value, named so it never collides with an
  account's `meta`) and, from AB2b, the shared decision tables (§9.1).
- `accounts/<account id>.db` — every other table: `snapshot`, `membership`, `meta`, `board` / `card`
  / `label`, the grouping tables, `artist_alias` / `reviewed_artist_pair`, `play_import`, `play`,
  `play_context`, `roundtrip_run`, `generation`, `wanted_uri`, `score`, `api_request`,
  `scrobble_poll`, `pending_tier_review`. The account id is `auth_accounts.id`.
- `auto_group_run` and the three `auto_group_snapshot_*` tables are dropped (D19); AB2b's run log is
  in the catalog (§9.6).
- `symr.db` is read by the migration and nothing else. The app refuses to start while `symr.db`
  exists and `catalog.db` does not, naming the migration command — never a silent empty start.
- Uploaded exports go to `<upload root>/<account id>/<timestamp>/`.

`db.SCHEMA` splits into a catalog schema and an account schema, each with its own `_migrate`. A table
name must exist in only one of the two, because every query keeps using unqualified names and SQLite
resolves them temp → main (the account) → attached (the catalog); that resolution is what keeps
almost every query unchanged, and a test asserts the two schemas share no name.

**Foreign keys cannot cross files.** `REFERENCES track(...)` and the like on account tables are
removed (SQLite refuses them under `foreign_keys = ON` with the parent in another schema); FKs within a
file stay. Nothing is lost that a query relied on: no `ON DELETE` behaviour crosses the line.

### 3.3 Connections

- `db.get_db()` (request) opens the signed-in account's file, attaches `catalog.db` as `catalog`,
  and creates `db.VIEWS` as `TEMP` views. The account comes from the gate's principal: a `user`
  principal's `account_id`; the `dev` sign-in and every v1 request act as the admin account (D9). A
  request with no account (the sign-in pages, `/health`) never opens an account file.
- `db.connect(account_id)` is the same for background threads, which always pass their account
  explicitly — there is no "current account" global.
- `db.connect_catalog()` opens the catalog alone, for work that belongs to no account (AB2b's
  auto-group).
- An account file is created and migrated on its first connection.
- The views-hash check (`meta.views_hash`) is gone: temp views are created fresh per connection.
- **Writes that touch both files:** a write transaction may lock both files. Two connections must
  never be able to wait on each other (one holding the catalog and wanting an account file, the other
  the reverse) — implement chooses the mechanism (e.g. `BEGIN IMMEDIATE` on any transaction that will
  write, which locks main then the attached file in one fixed order) and a test runs two writers at
  once, one per account and two for the same account. The existing rule widens: **no write
  transaction, on either file, is open across a Spotify request.**
- A transaction across two files is atomic per file but not across them under WAL. The only
  consequence a crash can leave is catalog rows nobody's account references yet, which is harmless
  (the catalog only ever grows with true facts) and is why catalog writes come first.

### 3.4 Config

`SYMR_DB_PATH` keeps naming the old `symr.db` (the migration's input). New: `SYMR_CATALOG_DB` and
`SYMR_ACCOUNTS_DIR`, defaulting beside `auth.db`. `SPOTIFY_CLIENT_ID` / `SPOTIFY_CLIENT_SECRET` are no
longer read by the app (only by the migration, §5); `SPOTIFY_REDIRECT_URI` stays — it is Symr's
callback, shared by every account's app. `SYMR_SPOTIPY_CACHE` and the cache file go (§6.1).

## 4. Per-account process state (AB2)

Each of these is in-process module state today and becomes keyed by account id. Still one process
(Q §6.5's constraint is unchanged).

- **`jobs.py`:** one slot per account (`_active[account_id]`), one set of `JobStatus` objects per
  account, stop flags per account. `drain()` drains every account. A job records its account in
  `api_log.api_context`.
- **`scoring.py`:** one coalescing recompute worker per account, one `ensure_fresh` checker connection
  per account (its `PRAGMA data_version` is the account file's), the failure fingerprint and
  `recompute_status` per account. The "defer to a running job" rule looks at that account's slot.
- **`search.py`:** the catalog-wide name index is cached once, keyed on the catalog's data version;
  each account's playlists and its visible set (§8) are cached per account, keyed on that account's.
- **`scrobble.py`:** one thread that serves every account with scrobbling on and Spotify connected,
  each on its own 100-minute schedule; `_next_wake_at`, the backoff and the enable flag per account
  (the last two stay in that account's `meta`). One account's failure, including a locked database,
  never stops the others (today's catch-around-`poll()` rule, per account).
- **`api_log.py`:** `api_context` carries the account; `record()` writes to that account's file, so a
  token refresh is logged against the account whose token it is and `/dev`'s counts are that
  account's quota. A request with no account in context is a bug and is logged nowhere, with a
  warning to stderr (it must never raise, as today).

## 5. The migration (AB2 + AB2b)

`python -m migrate_accounts` (a module at the repo root), run by the owner, on the box in production
and in the dev checkout:

1. Refuses unless: `symr.db` exists, `catalog.db` and `accounts/` do not, `auth.db` holds exactly one
   account, and `SPOTIFY_CLIENT_ID` / `SPOTIFY_CLIENT_SECRET` and the auth key file are present.
2. **Never writes `symr.db`** — it opens it read-only. Everything it makes is new files, so a failed or
   wrong migration is undone by deleting them, and `symr.db` itself stays the backup of record until
   Verify is done.
3. Copies every D2 table into `catalog.db` and every other table into `accounts/<id>.db`, row for row.
4. Stores the environment's client id and secret, encrypted, as that account's Spotify app, and
   carries the existing token (from the spotipy cache file) into the account, so the owner needn't
   reconnect.
5. Sets that account's round-trip playlist to today's `LOADER_ID` and marks the account admin.
6. (AB2b) Converts the owner's groupings and aliases into the owner's own decisions, runs auto-group
   over the catalog, and applies D21 (§9.7).
7. Checks itself before it reports success: the row count of every table in the new files equals the
   old one, except the tables §3.2 drops; every account file opens with the views; and (AB2b) §9.7's
   fidelity check. Any failure deletes what it made and exits non-zero.
8. Prints the counts, and (AB2b) the diff report.

The run-reviewed script that wraps it in production is Verify's (§12).

## 6. Spotify per account (AB2)

### 6.1 Credentials

- Stored in the account file, in a one-row `spotify_app` table: the client id (not a secret, shown),
  the client secret and the token JSON, both encrypted with `auth/keys.py`'s `encrypt` under the auth
  key file (`SYMR_AUTH_KEY_FILE`), which is never in a database or a backup.
- `spotify_client.get_auth_manager(account_id)` / `get_spotify_client(account_id)` build from that
  row. The token goes through a spotipy `CacheHandler` of Symr's own that reads and writes the
  encrypted column, never a file. Both sessions keep `api_log.LoggingSession` and the two separate
  instances (the retry-policy reason is unchanged).
- A secret, a token or a decrypted value never reaches a log, a page, a response, an error message or
  a backup in the clear.

### 6.2 `/settings`

Plain Bootstrap: one card per section, a form each.

- **Spotify app:** the client id; the secret as **Set** / **Not set** with Replace and Remove, never
  shown back; the redirect URI to register in the developer dashboard (copyable). Setting or
  replacing the id or secret **needs a fresh second factor** (CLAUDE.md: changing a credential);
  removing them doesn't (making things safer never does). Setting or replacing sends a security email
  through `auth/mail.py`, as AB1's credential changes do; removing does too.
- **Spotify connection:** Connect (the OAuth round trip, `/spotify/login` → `/callback`, as today, the
  token stored in the signed-in account) or Disconnect, with the connected Spotify user's display
  name.
- **Round-trip playlist:** a playlist link or id (the id is parsed out and only the id is kept; share
  links carry account-scoped `si`/`pt` parameters). Saving verifies the name + owner guard live, one
  request; the round-trip still verifies both before every run (§6.4).
- **Scrobbler:** on/off — the same `scrobble_enabled` flag `/dev/scrobble`'s Pause/Resume sets.
- (AB2b) **Shared grouping and aliases:** the inherit switch (D18).

### 6.3 The Spotify guard

`require_spotify` asks about the signed-in account: no app → pages redirect to `/settings` (D10), which
says that an app is needed first (Fixed at Verify 9); an
app but no token → `/spotify/login`, as today; the internal `/api/*` still answers 503
`spotify_not_connected` in both cases. `/settings` and `/account` are exempt, or nobody could set an
app up. v1 keeps its exemption (it acts as the admin, D9).

### 6.4 The round-trip playlist

`LOADER_ID` goes; the id is the account's setting. The guard is unchanged in substance and is now the
only thing standing between a typo'd id and someone's real playlist: name equals `LOADER_NAME` and
owner equals the account's own Spotify user, both read live, zero writes if either fails. Every write
of a run goes to the id its guard verified, never the setting re-read (Fixed at Verify 2). No setting
means the round-trip refuses to start, with that reason on the page.

### 6.5 Rechecks against a shared catalog

What another account fetched can arrive between queueing and running. Nothing changes live on a page
(the owner's call: page load and run time are enough), but:
- the round-trip drops, just before each batch, every uri that now resolves through
  `played_uri_track` to a track with an ISRC, or one settled in `track_isrc_absent` (resolving alone
  is not done: the ISRC arm's uris resolve by definition — Fixed at Verify 1);
- the backfill re-derives an album's missing count just before fetching it, and skips an album whose
  tracklist another account has stored since (zero requests);
- `entities.fetch_album_tracklist` / `fetch_artist_image` keep "first view only" against the shared
  columns, so a tracklist fetched by anyone is never fetched again.

## 7. Admin, invites, v1 (AB2)

- `auth_accounts` gains `is_admin` (an `auth_schema` migration in `auth/store.py`); the migration sets
  it on the owner's account. Nothing in the web UI can set or clear it.
- `auth/settings.ALLOWED_SIGNUP_MODES` becomes `("owner", "invite")`; production switches to
  `invite` (§12). `flows.can_invite` becomes "a signed-in admin". The invite form stays on `/account`
  (it is flow-auth's).
- v1 acts as the admin account (D9). AB3 replaces this.

## 8. What an account can see (AB2)

An account's **own tracks**: every track that has ever been in one of its playlists (any membership
row, current or removed, including playlists it follows but doesn't own, and Liked Songs), every track
its plays resolve to through `played_uri_track`, and every track in its `wanted_uri` queue.

Its **visible tracks**: its own tracks, plus every catalog track on the same album as one of them,
plus every catalog track crediting an artist (alias-resolved, the account's own aliases) credited on
one of them. **One step out, never chained.** Its visible albums and artists are those of its visible
tracks, plus the artist a visible artist was merged into (never the reverse, and never from an alias
row alone: inherited merges name other accounts' artists — Fixed at Verify 3).

- Search, every entity page (`/track`, `/album`, `/artist`, the four group tiers), every listing and
  every v1 representation show only visible things. Anything not visible answers exactly as an
  unknown id does (same status, same body). Playlists, plays, scores and generations are already
  per account by the file split.
- An account's grouping tables cover its visible tracks only: `ensure_track_groups` creates singletons
  for visible tracks, not the whole catalog.
- The review queue and the cross-artist queue offer only candidates containing at least one of the
  account's own tracks.
- The set is derived, never stored, and cached per account on both files' data versions.

### 8.1 Stable links to a group (D22)

Group ids (`/song/<id>` and the other three tiers) are an account's own row numbers: a merge retires
one, and after the split the same number names a different group, or none, in another account. So
each tier gains a link that names a group by one of its tracks, a Spotify id that never changes and
is the same for everyone:

- `/song/by-track/<track id>`, `/version/by-track/…`, `/recording/by-track/…`, `/release/by-track/…`
  redirect (302) to the group holding that track at that tier, in the viewer's own account. A track
  the viewer can't see, or that isn't in the catalog, answers exactly as an unknown id does.
- v1's `url` for a song, version, recording or release uses this form, built from the group's
  representative track, so a link the desk dashboard keeps survives a merge.
- Pages keep linking by id for everyday browsing; `entity_link` is unchanged.

## 9. Shared grouping and aliases (AB2b)

### 9.1 Decisions, not partitions

Today the groups are the stored truth. From AB2b, **decisions** are stored and each account's groups
are built from them. The account's `canonical_group` / `track_group` / `reviewed_pair` /
`artist_alias` / `reviewed_artist_pair` stay — as the **built** state every reader already uses, so
detection, the viewers, scoring and the entity pages don't change.

- A **grouping decision** records what one `apply_partition` call (its labels) and its
  `mark_reviewed_pairs` call (its pairs) were given. An **alias decision** records one `mark_same`,
  `mark_not_same` or `unmerge`.
- Own decisions live in the account file. Shared ones live in the catalog: `source` (`auto` or
  `hand`), the contributing account for `hand`, `decided_at`.
- Representative pins are per account, stored by track and tier, and reapplied after every build.
- `pending_tier_review` stays as it is (per account, keyed by track).

### 9.2 Building an account's state

Start from singletons for the account's visible tracks and replay, lowest precedence first, so the
last applied wins (which is what `apply_partition`'s own semantics give: it hard-separates only within
its item and preserves outside group-mates):

1. if the account inherits (D18): other accounts' shared hand decisions, **newest first**, so the
   oldest is applied last among them and wins;
2. every shared auto-group decision;
3. the account's own decisions, oldest first.

Members outside the visible set are dropped from a decision before it is applied, and a decision left
with fewer than two members is skipped. Aliases replay the same way, before grouping (detection reads
the alias-resolved artists).

**Group ids stay stable:** after a build, a group whose membership is unchanged keeps its old id, so
`/song/<id>` links survive. Scores are recomputed after every build that changed anything.

**When a build runs:** an own decision is applied directly, as today (it is last in precedence, so
applying it on top equals a full rebuild). A change to the shared lists bumps `catalog_meta`'s
`shared_version`; an account whose built version differs rebuilds in a coalescing background worker
of its own, like the recompute worker, and its pages show the last built state until it finishes.
Implement measures a full rebuild of the owner's account on the dev copy and records it here.

### 9.3 Contributing (D16, D17)

Every own grouping decision is offered to the shared list. It enters only if, for every pair of its
tracks that also share an auto-group decision, it relates them at every tier exactly as auto-group
does; otherwise it stays own-only. Alias decisions always enter (nothing auto-aliases). After every
auto-group run, any shared hand decision that now conflicts is removed from the shared list.

### 9.4 The inherit switch and the review toggle

- The switch (on `/settings`, default on) includes or excludes step 1 of §9.2. Flipping it bumps
  that account's build only.
- The review queue (`/dev/canonical/review`) and `/dev/artists` get a **Show others' decisions**
  toggle: off, the queue holds what is unsettled for you; on, it also holds every inherited hand
  decision you have no own decision over, shown as it currently stands in the same editor. Saving,
  edited or not, records an own decision. Whose decision it was is never shown — only that it is
  shared.
- Each queue item is rechecked just before it is shown; one now settled for the account is skipped.
  No locking between accounts: two people can only duplicate work, never conflict.

### 9.5 Auto-group on the server (D19)

- The rule is unchanged (same ISRC, identical normalized full title, duration within 2 s; a release
  group per album). It runs over the **whole catalog** with the **shared alias list only** (never any
  account's own aliases, so its result is the same for everyone), ignoring every account's reviewed
  state: it is a pure function of the catalog.
- It runs after anything that adds catalog tracks commits (a pull, the round-trip, a scrobble, the
  album backfill, a history import) and after any shared alias decision commits, through one
  coalescing worker. Each run replaces the shared auto
  decisions wholesale and bumps `shared_version` only if they changed.
- `/dev/canonical` loses the auto-group button, preview and undo; it shows the last server run's time
  and count instead. `canonical_autogroup.py`'s undo and snapshot go.
- Whether the run still goes through detection's candidate groups is implement's call; the check is
  that on the dev copy the catalog-wide run closes every group today's run would.

### 9.6 Tables

Catalog: the shared grouping decisions (with their tracks and labels, and their reviewed pairs), the
shared alias decisions, and `auto_group_run` (one row per server run: started, finished, decisions
written, changed or not). Account: the own grouping decisions, own alias decisions, pins, and
`meta.shared_built_version`. Exact shapes are implement's.

### 9.7 The owner's existing groupings (D21)

1. Every existing song group with two or more tracks becomes one own decision (its tracks, labelled by
   their current ids at all four tiers, every pair inside reviewed). Every reviewed pair whose two
   tracks are in different song groups becomes a two-track decision labelling them apart. Every
   alias and reviewed artist pair becomes an alias decision.
2. **Fidelity check, before anything else:** replaying only those own decisions reproduces today's
   partition at all four tiers and today's reviewed pairs and aliases exactly. The migration fails
   otherwise.
3. Auto-group runs over the catalog.
4. For each own grouping decision: fully covered by auto-group and agreeing → deleted (inherited
   instead); conflicting with auto-group → kept own-only and listed in the report; otherwise → kept and
   contributed.
5. **Second check:** the owner's built state after the migration equals today's, except where
   auto-group merged in tracks the owner never decided (each counted in the report).
6. The report: every disagreement, with track names, the owner's grouping and auto-group's, and the
   count of tracks auto-group newly grouped. AE (Symr for everyone) will reuse the same comparison to
   score a looser auto-group against the owner's confirmed groupings.

## 10. What must never happen

- **One account's data reaching another's page, response, search result or job.** Isolation is by
  file; everything else in §8 is a filter on top of it, and both are tested.
- **A Spotify request on one account's credentials made for another,** or logged against another.
- **A secret or token in the clear** anywhere but in memory for the one request that uses it.
- **The round-trip writing to any playlist its guard did not just verify** for that account.
- **The migration writing `symr.db`,** or reporting success on a mismatch.
- **Someone else's hand decision overriding auto-group, or anything overriding your own decision,**
  in your account.
- **The catalog shrinking or a fact in it being rewritten wrongly** by one account's activity (the
  catalog is append-and-refresh only, as today).

## 11. Docs this step changes

- `CLAUDE.md`'s Codebase Map: `db.py` (two schemas, connections), `config.py`, `spotify_client.py`,
  `jobs.py`, `scoring.py`, `search.py`, `scrobble.py`, `api_log.py`, `roundtrip.py`, `backfill.py`,
  `canonical.py`, `canonical_autogroup.py`, `artists.py`, `entities.py`, `app.py` (`/settings`, the
  guard), `auth/` (admin, invites), `deploy/`, `migrate_accounts.py`, `templates/settings.html`.
- `deploy/backup.sh`: back up `catalog.db`, every `accounts/*.db` and `auth.db`; never the key.
  `deploy/symr.env.example`: drop the two Spotify app variables, `SYMR_SIGNUP_MODE=invite`.
  `deploy/bootstrap.md` to match.
- `/srv/fe-pro/services/symr.md` (Verify, with the deploy): the data layout, the backups, the env.
- Roadmap (this plan's second commit): AB2's entry points here; AE loses "run the auto-group
  automatically" and gains the reuse note of §9.7.6; AB4 gains account deletion (D14); AD gains
  the scrobbler opt-out (D7); the Spec index gains this spec.
- `.claude/flow/for-harvest.md`: account deletion for flow-auth (D14); an admin flag and
  admin-only invites as a contributed example.

## 12. Verify's production round

1. **Dev first:** run the migration on the dev checkout; read its report with the owner in chat; the
   app runs on the dev port signed in as the owner with the library intact.
2. **One `run-reviewed` script** (`/srv/fe-pro/review/symr-AB2.sh`), tested as far as `agent` can:
   stops the container, runs `backup.sh` and checks the backup, brings the deploy clone to the tested
   commit and builds, runs the migration in a one-off container, backs up `symr.env` and drops the
   two Spotify variables and sets `SYMR_SIGNUP_MODE=invite`, starts the container and checks
   `/health`. Its log (readable by the agent) carries the migration's report; the agent restates it.
3. In the browser: the owner's pages and counts as before; `/settings` shows the app as Set, the
   connection, the playlist; a round-trip guard check; `/dev`'s request counts move.
4. An invite from `/account`, a second test account signed up with it: it sees nothing of the owner's
   (search, an owner's track id, an owner's group id, a playlist id all answer as unknown), lands on
   `/settings`, and cannot invite.
5. `symr.db` is kept until the owner is satisfied, then retired per SERVER.md's backups convention.

## Tests

- **Isolation (replaces "there is one library"):** with two accounts holding different data, every
  route in `routes_catalog.py` answers for account B without any of account A's ids, names or counts
  — a sweep, not a sample, since a route added later must be covered by default. Background jobs,
  the recompute worker and the scrobbler, run for B, write nothing into A's file.
- **Visibility (§8):** each inclusion rule (removed membership, followed-not-owned playlist, Liked,
  a play, a wanted uri, same album, same artist through an alias) admits exactly its tracks; the
  rule is **one step** — a track reachable only through two steps is invisible; an invisible id's
  response is byte-identical to an unknown id's.
- **Stable links (§8.1):** each tier's `by-track` route redirects to the group holding the track in the
  viewer's account — two accounts with different groupings of one track land on different ids; after
  a merge the link still lands on the merged group; an invisible or unknown track answers as an
  unknown id does; v1's group `url`s use the form.
- **Schemas:** the catalog and account schemas share no table name; no account table carries a
  `REFERENCES` to a catalog table.
- **Two writers:** two accounts' jobs writing the catalog at once both finish; the same for two
  connections of one account.
- **Per-account state:** two accounts each hold a job slot at once; a recompute requested for A does
  not recompute B; `api_request` rows land in the account whose credentials made the request,
  including a token refresh.
- **Credentials:** the secret and token are not in the account file in the clear (read the raw bytes);
  `/settings` never renders the secret; setting it without a fresh second factor is refused; setting
  it sends the security email; a page with no app redirects to `/settings` (replaces "no token →
  `/spotify/login`" for that case).
- **Round-trip guard:** no playlist set → refuses; a set playlist with the wrong name or owner → zero
  writes; share-link parameters never stored.
- **Rechecks:** a uri another account resolved between queueing and a batch is not sent; an album
  another account fetched is not fetched again.
- **Invites:** a non-admin can't make one; startup accepts `invite` and still refuses `open`
  (replaces AB1's "only `owner`").
- **v1 and dev sign-in** act as the admin's account.
- **Migration:** refuses each precondition separately; never writes `symr.db` (its bytes and mtime are
  unchanged); every table's rows survive; a forced mismatch deletes the new files and exits non-zero;
  the app refuses to start on the old layout.
- **AB2b, precedence (§9.2):** an own decision beats auto-group and a shared hand one; auto-group
  beats a shared hand one; between two shared hand decisions the older wins; with the switch off,
  others' hand decisions don't apply but auto-group still does (the rule D18 replaces: "switching
  off copies auto-group into your account").
- **AB2b, contributing (§9.3):** a decision conflicting with auto-group never enters the shared list;
  a later auto-group run removes a shared hand decision it now conflicts with.
- **AB2b, ids:** a rebuild keeps the id of every group whose membership didn't change.
- **AB2b, the toggle:** with it on, an inherited hand decision appears in the queue; saving it
  unchanged creates an own decision; the queue never says whose a decision was.
- **AB2b, auto-group:** it is a pure function of the catalog and the shared aliases — the same result
  whichever account's ingest triggered it, and an account's own aliases don't change it; no button,
  no undo route remains.
- **AB2b, the migration's fidelity (§9.7):** on a fixture with hand groups, auto-groupable tracks, a
  cross-group reviewed pair and an alias, replaying the converted decisions reproduces the partition
  exactly; a decision auto-group agrees with is deleted from the owner and still holds through
  inheritance; a disagreeing one is kept and reported.
