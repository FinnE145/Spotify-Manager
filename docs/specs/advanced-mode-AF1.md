# AF1 — Advanced options: the everyday tools become pages, the rest goes behind a switch

Step AF1 of `docs/Planning/roadmap.md` (§ *AF — Dev mode and the admin portal*). AF was split while planning (owner's
call, 2026-12-12): **AF1** is this spec, the half that splits today's `/dev` into real pages and what stays behind a
per-account switch; **AF2** is the admin portal for catalog-wide controls, planned later in its own session. Planned
2026-12-12 on `feat/dev-mode-AF`, which AF2 shares.

**Where planning departed from the roadmap entry.**
- "Dev mode" is called **Advanced options** in the UI (the setting) and **Advanced** for its pages, and `/advanced`
  in URLs (owner's call). Nothing user-facing says "dev" any more, except the dev sign-in, which is a different thing.
- The roadmap's list of what moves (pulling the library, importing history, the round-trip, the review queue, artist
  curation) was reshaped by the owner page by page (§3): the review queues go *behind* Advanced, since nobody wants to
  review guesses that are almost always right; the round-trip is automated (§7) and its controls go behind Advanced.
- Added by the owner while planning: a **recent plays page** (§3.7), a **suggestions queue on the home page** (§6),
  an **Advanced layout with a sidebar** and **cross-links** between each normal page and its Advanced counterpart
  (§2.3, §2.4), an **excluded-playlists section** (§3.2), and the **automatic round-trip** (§7).
- The admin portal is AF2's, not dropped. Planning found that nothing on today's dev pages acts on the whole catalog
  (every control is per account; the auto-group run log is shown nowhere), so AF1 needs no admin gate at all and the
  Advanced switch is open to every account.

**Where the implementation departed (2026-12-12).**
- `jobs.try_start` gained an `after=None` callback, run in the job's thread once the slot is free and only when the
  target returned. §7's second start needs something that runs after the slot is released, and `try_start` was the
  only place that knows when that is.
- The navigation lists are one context processor, `inject_navigation`, giving `advanced_on`, `advanced_pages` and
  `nav_pages` to both page shells, in place of `inject_dev_pages`.
- `canonical_detect.stats_data` and `artists.candidate_pair_ids` were split out of `index_data` and
  `candidate_pairs`, so `/advanced/grouping` and the artists suggestion get the counts without building listings.
- `/advanced/grouping` also holds the button for the review with other accounts' decisions included (`?others=1`),
  which had no other home once `/dev/canonical` was gone.
- `roundtrip.maybe_auto_start` reads whether the scheduler is running through a lazy `autorefresh` import, since
  `autorefresh` imports `roundtrip`. A stray stored `roundtrip_auto` value counts as off.
- A rate-limited round-trip stores the back-off from `_run`'s `RateLimited` branch itself, so a click's run protects
  the scheduler too, as §7 says; the write is committed by `_record_run`.
- Verify (2026-12-12, owner's call): the `artists` suggestion reads "n possible duplicate artist pairs to check",
  since n counts candidate pairs (four same-named artists are six pairs), not artists.
- Verify (owner's calls): Library pulls' **Recent changes** is a collapse, closed by default, like the playlist table
  above it; Grouping and Aliases' Duplicate candidates link each **sample track** to its page, as they link the
  artist; Data Import's round-trip line reads `roundtrip.remaining_count`, the one query of `counts()` it shows.
- Verify (owner's call): a suggestion that has come back after a dismissal stays until dismissed again or empty.
  Before, acting on only the new members hid it again while members from before the dismissal still waited. The home
  page deletes that kind's stored set when it comes back, which is its only write.

**Estimate.** From the recorded times: AE2's implement took ~25m against 2h–3h estimated and its verify ~50m; the AB
implements ran ~10m–55m each, every estimate high. AF1 is wider than AE2 but shallower: mostly templates and route
moves, one setting with a gate over about twenty endpoints, one new small module, and one scheduler addition.
- Implement: ~1h–2h wall; ~5m of the owner's (questions only).
- Verify: ~1h30m–2h wall to the merge; ~30m of the owner's: the browser round over every moved page with Advanced on
  and off, then after the merge running `deploy/deploy.sh`. Nothing needs a review script: no new service, unit,
  account or bind.

## 1. What this step is

1. **An Advanced options switch** per account (§2). Off by default, the owner's account included. With it off, the
   Advanced pages and the endpoints only they use answer 404, and the navbar's icon for them is gone.
2. **Today's seven `/dev` pages are taken apart** (§3) into four normal pages (Playlists, Plays, Grouping and Aliases,
   Data Import) and five Advanced pages (Library pulls, Grouping, Data Import, Round-trip, Scoring) that share a
   sidebar layout.
3. **A suggestions queue on the home page** (§6): things that want the account's attention, gathered from the other
   pages, each with its action buttons and a dismiss.
4. **The round-trip runs by itself** (§7) in production: after each completed pull, and right after a history import.
5. **The two list pages that have a v1 equivalent draw from v1's builders** (§8), in-process.

## 2. Advanced options

### 2.1 The setting
- Stored in the account's `meta` as `advanced_enabled` (`'1'` on; absent or anything else is off, so no migration).
  One reader and one writer, `db.advanced_enabled(conn)` / `db.set_advanced(conn, on)`, beside
  `count_others` / `set_count_others`, which are the same shape.
- **`/settings` gains an "Advanced options" card** with one switch, saved by `POST /settings/advanced` (form post,
  flash on success, `_settings_redirect` like every other settings write; an unknown value is a 400). No help popover:
  the label is the whole explanation.
- Any signed-in account may turn it on. The dev sign-in has an account and is treated like any other.

### 2.2 What "off" does
- A context processor exposes `advanced_on` to both page shells (the `generations_on` pattern).
- **Every Advanced page route and every endpoint only Advanced pages use answers 404** while it is off, through one
  helper `_advanced_or_404(conn)` called first in each view, exactly as `_generations_or_404` is. The description is
  "Advanced options are off." The error handlers already render it as a page for a page and as JSON for `/api/*`.
  §4 lists which routes are which; a route not listed as Advanced is never gated by it.
- The navbar's Advanced icon (today's terminal icon and hover menu) renders only while it is on, titled "Advanced".
- The playlist page's exclude toggle renders only while it is on (§3.2).
- Cross-links to Advanced pages (§2.4) render only while it is on.

### 2.3 The Advanced layout
- One base template, `advanced_base.html`, extending `base.html`: a **left sidebar** and the page in the main area
  (Bootstrap grid, sidebar `col-md-3 col-lg-2`, stacking above the page on a narrow screen).
- The sidebar holds, top to bottom: the requests line (`Requests: x in 24h · y in 7d`, moved from `dev.html`, both
  counts with thousands separators), then the five Advanced pages as a vertical nav with the current one active.
- **`_ADVANCED_PAGES`** replaces `_DEV_PAGES`: still the one list both the navbar's hover menu and the sidebar render
  from, now `(endpoint, name, blurb)` for the five pages in §3's order: Library pulls, Grouping, Data Import,
  Round-trip, Scoring.
- **`/advanced`** (endpoint `advanced_index`, replacing `dev_index`) renders the same layout with the list of the five
  pages and their blurbs in the main area.
- The two full-screen review screens (§3.3) keep their immersive layout with no sidebar, as today.

### 2.4 Cross-links
While Advanced is on, each normal page that has an Advanced counterpart shows a small link to it in its heading row
(icon `bi-sliders` plus the Advanced page's name), and each Advanced page links back to its normal page(s) the same
way (icon `bi-arrow-left` plus the page name):

| normal page | Advanced page |
|---|---|
| Playlists | Library pulls |
| Grouping and Aliases | Grouping |
| Data Import | Data Import (Advanced), Round-trip |
| — | Scoring (no normal counterpart; no back link) |

Round-trip links back to both Data Import and Grouping and Aliases (where its alias picker now lives). The artist
page's "manage in /dev/artists" link becomes "Manage aliases" pointing at Grouping and Aliases' artists section, and
is shown whatever the switch, since that page is normal.

## 3. The pages

Every link to an entity still goes through `entity_link`, every cover through `cover_cell`, every count that can pass
999 with thousands separators on both the server-rendered and the live-updated path. UI copy follows CLAUDE.md's
*Frontend* rules (terse, no em dashes, explanations only in a popover where one is needed). Page layouts beyond
what is named here are the implementer's, kept plain: G2 (the UI clean-up of the non-stats pages) redoes them.

| today | becomes |
|---|---|
| `/dev/snapshot` | **Playlists** `/playlists` (normal) + **Library pulls** `/advanced/library` |
| `/dev/canonical`, `/dev/artists` | **Grouping and Aliases** `/grouping` (normal) + **Grouping** `/advanced/grouping` |
| `/dev/canonical/review` | `/grouping/review?tracks=…` (ad-hoc, normal) and `/advanced/grouping/review` (the queues) |
| `/dev/canonical/cross` | `/advanced/grouping/cross` |
| `/dev/canonical/group/<id>` | `/grouping/group/<id>` (the deep link, redirecting into `/grouping`) |
| `/dev/import`, `/dev/scrobble` | **Data Import** `/import` (normal) + **Data Import** `/advanced/import` |
| `/dev/roundtrip` | **Round-trip** `/advanced/round-trip`, its manual-alias picker moving to `/grouping` |
| `/dev/scoring` | **Scoring** `/advanced/scoring` |
| — | **Plays** `/plays` (normal, new) |
| `/dev` | `/advanced` |

**Every old `/dev/...` URL simply stops existing** (404, no redirects; owner's call). `/dev-login`, the dev sign-in,
is unrelated and unchanged.

### 3.1 Playlists (`/playlists`)
- One table of the account's followed playlists plus Liked Songs, never an unfollowed one: cover, name (linked),
  owner, tracks (live count), last changed, score. Sorted last changed first, then name; a playlist that has never
  changed last. 100 a page with page links when there are more.
- Built from v1's playlist list builder in-process (§8).
- Above the table: a **Refresh** button and the line saying when the library last refreshed and the automatic-refresh
  status (today's `/dev/snapshot` status line, `autorefresh.page_status`). While a pull runs the button disables and
  the line shows progress, polling `/api/snapshot/status` as `snapshot.js` does today; Full pull, Backfill and Stop
  are not here.

### 3.2 Library pulls (`/advanced/library`)
- Everything else from `/dev/snapshot`: Full pull, Refresh, Backfill, Stop, the status line with the stale count, the
  progress bar, the request counter, **Recent changes**, and a compact per-playlist pull-status table (name, last
  pulled, stale, excluded).
- **Excluded playlists**, a new section: the excluded playlists as a list, each with a Remove button, and below it a
  dropdown of the followed, not-excluded playlists with an Add button. Both go through the existing
  `POST /api/snapshot/exclude`.
- The pending-generation banner that `/dev/snapshot` carried is not here; the home page's queue (§6) and
  `/generations` carry it.
- The playlist page's exclude toggle stays where it is, rendered only while Advanced is on.

### 3.3 Grouping and Aliases (`/grouping`) and Grouping (`/advanced/grouping`)
**Grouping and Aliases**, the normal page, merges today's Canonical Tracks and Artists pages:
- *Tracks*: Search & group (search, select tracks, **Group selected**, Clear selection) and the groups listing with its
  filter, exactly as on `/dev/canonical`.
- *Artists* (anchor `#artists`): everything from `/dev/artists`: the Shared section, Duplicate candidates with Same
  artist / Not the same, and the merged list with Unmerge.
- *Track aliases* (anchor `#aliases`): the round-trip's manual-alias picker, moved whole from `/dev/roundtrip`
  (the pick-a-track table and Save aliases, through the existing `POST /api/roundtrip/alias`).

**Grouping** (Advanced) holds: the buttons into the review queue, the others-included review, pending tier review and
the cross-artist queue; the cross-artist listing with its filter (still fetched after paint from
`/api/canonical/cross/listing`); and the Stats tables.

**The review screen serves two uses**, one template and one view under two routes:
- `/grouping/review?tracks=…` is the ad-hoc review **Group selected** opens. It is normal, and without `tracks=`
  (or with fewer than two) it answers as today (400).
- `/advanced/grouping/review` (with `queue=pending` / `others=1` as today) is the queues, Advanced only.
- Exit links lead back to `/grouping` from the ad-hoc screen and to `/advanced/grouping` from the queues; the
  viewer-selection `sessionStorage` behaviour is unchanged.
- `/api/canonical/queue` serves both: with `tracks=` it is normal; without it, Advanced only.

### 3.4 Data Import (`/import`) and Data Import (`/advanced/import`)
**Data Import**, the normal page (navbar label and page title "Data Import"):
- The export upload (Upload & import) with its progress, and one coverage line (known to Symr / in your library, as
  the two headline figures of today's coverage).
- **The round-trip's status line**: how many tracks are waiting to be looked up on Spotify (`roundtrip.counts`'
  `remaining_uris`); when a round-trip playlist is not set and that count is above zero, a link to `/settings`'
  round-trip card to set one. Nothing else of the round-trip is here.

**Data Import** (Advanced):
- The coverage tables, the import history, and the Re-import button.
- **The whole Scrobble page merged in** as its own section: poller status, Poll now, Pause / Resume and the last 50
  plays, with the export-cutover divider, all as `/dev/scrobble` has them today (`scrobble.js`, `_scrobble_payload`).

### 3.5 Round-trip (`/advanced/round-trip`)
Everything from `/dev/roundtrip` except the manual-alias picker (moved to §3.3): the sticky action bar with Start,
Reconcile, Stop and the live feed, the queue box with its Clear / Re-add, the album backfill box, Stats, Known-failed
URIs and run history. A line under the heading says whether the automatic round-trip is on (§7), linking to
`/settings`.

### 3.6 Scoring (`/advanced/scoring`)
`/dev/scoring` unchanged, in the Advanced layout.

### 3.7 Plays (`/plays`)
- A new normal page: the account's plays, newest first, **50 a page** with Newer / Older links and the page number.
  No filters in AF1.
- Columns: **When** (relative, the raw time on hover, through `datetime_span`), **Track** (cover + linked name), **Artist**
  (linked names), **Album** (linked), **Played from** (`context_link`, empty when none is known).
- A play that does not resolve to a track shows the names the export reported for it, unlinked, with no cover image
  (the placeholder cell).
- Built from v1's plays builder in-process (§8).

## 4. Routes and their checks

Every route stays behind the gate (unchanged, `auth/gate.py`); this table adds only the Advanced check. The internal
`/api/*` paths keep their names (they are not user-facing), so only the pages move.

**Advanced only** (404 while off): `/advanced` and every `/advanced/...` page; `/api/snapshot/pull`,
`/api/snapshot/backfill`, `/api/snapshot/stop`, `/api/snapshot/exclude`; `/api/history/reimport`; `/api/roundtrip/start`,
`/reconcile`, `/stop`, `/status`, `/clear-failures`, `/wanted/clear`, `/listening/mute`, `/incomplete-isrc/clear`;
`/api/backfill/start`, `/stop`, `/status`; `/api/scoring/recompute`; `/api/scrobble/poll`, `/api/scrobble/toggle`;
`/api/canonical/cross`, `/api/canonical/cross/listing`, `/api/canonical/cross/apply`; `/api/canonical/queue` without
`tracks=`.

**Normal** (the gate only): `/`, `/playlists`, `/plays`, `/grouping`, `/grouping/review` (with `tracks=`),
`/grouping/group/<id>`, `/import`; `/api/snapshot/refresh`, `/api/snapshot/status` (Playlists polls it);
`/api/history/import`, `/api/history/status`; `/api/canonical/queue` with `tracks=`, `/api/canonical/queue/check`,
`/api/canonical/apply`, `/api/canonical/pin`; `/api/artists/alias`, `/api/artists/unmerge`; `/api/roundtrip/alias`;
`POST /settings/advanced`; `POST /suggestions/dismiss` (§6). Every other existing route is untouched.

Endpoint names follow the pages (`playlists_page`, `plays_page`, `grouping_page`, `import_page`, `advanced_library`,
`advanced_grouping`, `advanced_import`, `advanced_roundtrip`, `advanced_scoring`, …); the implementer picks the exact
names and updates `tests/routes_catalog.py`, which must carry every new route and every `?arg=` variant
(`/plays?page=2`, `/playlists?page=2`, the review screen's `tracks=` / `queue=pending` / `others=1`).

## 5. Navigation
- **Navbar**, left to right: Home, Playlists, Plays, Grouping, Data Import, Canvas, Generations (while generations are
  on). The label for Grouping and Aliases is "Grouping" in the navbar and the full name as the page title. G (the
  stats pages and the site-wide navbar redo) rebuilds the navbar later.
- **Home's Jump to cards mirror the navbar links** exactly, Home itself excluded: one list both render from, so the two
  cannot drift (the `_DEV_PAGES` lesson). Generations appears in both only while on.
- The Advanced icon sits in the utility slot as today, only while Advanced is on (§2.2).

## 6. The home page's suggestions queue

A **Suggestions** section on the home page, above Jump to, and absent when it has nothing to show. Each suggestion is
one row (`list-group-item`): its text on the left, then one or two buttons on the right, then a dismiss (`btn-close`,
labelled "Dismiss"). A suggestion that only links somewhere has one button, an arrow (`bi-arrow-right`, labelled with
where it goes).

The four kinds, each computed from data the account already has, in this order:

| kind | shown when | text | buttons |
|---|---|---|---|
| `generation` | `generations.pending_new_generation(conn)` returns a playlist (it is already `None` while generations or suggestions are off) | the playlist's name, asking whether it is a new generation | **Yes** / **No**: the existing `/generations/confirm` form, returning to `/` |
| `artists` | there are duplicate-artist candidates not yet decided, as `/grouping`'s Duplicate candidates section lists them | n possible duplicate artist pairs to check (n counts pairs) | arrow to `/grouping#artists` |
| `aliases` | the round-trip has uris waiting for a manual alias (`roundtrip.manual_alias_rows`) | n tracks need a manual alias | arrow to `/grouping#aliases` |
| `loader` | no round-trip playlist is set and `remaining_uris` is above zero | n tracks can't be looked up without a round-trip playlist | arrow to `/settings`' round-trip card |

**Dismissing hides a suggestion until something new arrives** (owner's call), remembered per account. Each kind has a
set of identities: the candidate pairs for `artists`, the uris for `aliases` and `loader`, the playlist id for
`generation`. `POST /suggestions/dismiss` with the kind (a closed set; anything else is a 400) recomputes that set on
the server, never trusting the browser, stores it in `meta` as `suggestion_dismissed:<kind>` (JSON), and redirects to
`/`. A dismissed suggestion comes back when its current set has a member the stored set lacks. A shrinking set
therefore never brings one back, and one new member does, whatever the total. **Once back, it stays** until it is
dismissed again or its set empties: coming back deletes the stored set (owner's call at verify). The generation suggestion's No is not its dismiss: No declines the playlist
(as on `/generations`), while the X hides the suggestion and leaves the playlist pending on `/generations`.

`/generations/confirm`'s closed `return_to` set becomes `{index, generations_page}` (`dev_snapshot` is gone).

The queue lives in a new module, **`suggestions.py`**: `for_home(conn)` returns the rows to render and `dismiss(conn,
kind)` stores the set; it reads `generations`, `artists` and `roundtrip` and writes only its own `meta` keys. Nothing
imports it but `app.py`. **The home page must stay fast:** Implement measures each kind's cost on the dev database
and writes the numbers into this spec; any kind over ~50ms is cached on the account's and catalog's `data_version`
the way `search.py` caches its index. Later kinds (an out-of-date versioned playlist name, a catch-all playlist missing
tracks, …) are added here by the features that bring them.

**Measured (Implement, 2026-12-12, dev database, one account, 15.7k tracks, warm unless stated).** Generation ~1.4ms;
aliases under 1ms; artists ~23ms (141ms cold); loader, which is `roundtrip.remaining_uris`, ~78ms (193ms cold). Only
the loader work list is over the line, so only it is cached, on `scoring._versions` for the account (the same
`data_version` pair `search.py` uses), and it is only queried at all while no round-trip playlist is set.

## 7. The automatic round-trip

The round-trip is the only module that writes to the Spotify library, and its write is the loader playlist only,
replaced 100 uris at a time after a guard that verifies the playlist's name and owner live with zero writes if either
is wrong (`foreign-roundtrip-D.md`, `accounts-AB2.md` §6). **None of that changes.** What changes is who starts it.

- **A setting:** `meta.roundtrip_auto`, absent or `'1'` on, `'0'` off (on by default; owner's call), with one reader
  and writer in `roundtrip.py` (`auto_enabled` / `set_auto`). `/settings`' Round-trip playlist card gains a
  **Run automatically** switch, saved by its own form post.
- **Production only.** Both starts below happen only in the process `serve.py` runs: the scheduler lives in
  `autorefresh.py`'s thread, which only `serve.py` starts, and the import's start checks that that thread is running
  in this process. A dev checkout and the test suite never start a round-trip nobody clicked.
- **Start 1, after a completed pull.** On each tick, for an account the scheduler did not start a refresh for, it
  starts a round-trip when all hold: automatic round-trip on; a round-trip playlist set; no back-off stored
  (`snapshot.AUTO_BACKOFF_KEY`) or it is past; the account's latest completed pull (manual or automatic) is later
  than its latest round-trip run's `started_at`; and `remaining_uris` is above zero. The cheap checks come first, so
  most ticks read only `meta` and one row. A refused start (the slot is busy) is simply tried again next tick, since
  every condition still holds. That ordering makes it **at most one automatic run per completed pull**, whatever
  the run's outcome, including a guard failure.
- **Start 2, right after a history import** (owner's call): when an import job finishes successfully in production,
  it starts the round-trip under the same conditions minus the pull ordering. `jobs.py` holds the slot until the job
  function returns, so the start has to happen after the slot is released; the mechanism is the implementer's (an
  after-release callback on `jobs.try_start` is the natural one). This is the one place a job's end starts another
  job, a deliberate exception to AE2's "nothing chained" (its D6), which stays true for automatic refresh.
- **A rate limit backs off both.** A round-trip that ends `RateLimited` stores `snapshot.AUTO_BACKOFF_KEY` from its
  `Retry-After`, whoever started it, exactly as a refresh does today, so neither an automatic refresh nor an automatic
  round-trip spends a request into it.
- An automatic run is an ordinary run (`roundtrip.start()`), including its reconciliation pass, and appears in the run
  history like a clicked one. Cost on the owner's library: new unknown uris arrive at ~91 a month (roadmap, *Verified
  facts*), plus the ISRC-less tracks the scrobbler stores, so a routine run is about 5 requests; a new account's first
  import is the one large run (~125 requests for ~6,000 uris).

**Must never:** start without a round-trip playlist set; start while a back-off stands; start twice for one completed
pull; start in a process `serve.py` did not start; write anywhere but the playlist the run's own guard verified.

## 8. The pages that use the API
- **Playlists** and **Plays** render server-side from `resources.py`'s builders in-process (no JS fetch, no HTTP hop):
  the first of the two ways the Z2 step (convert existing pages onto the API) allows.
- v1 has no last-changed sort, so it gains one: `last_changed` as a sort key for playlists (descending puts the most
  recent first; a never-changed playlist sorts as oldest), and playlist summaries gain `last_changed_at`. Both are
  documented in the view docstrings the v1 index serves.
- The other redone pages have no v1 equivalent (grouping, artists, history and scrobbling are internal `/api/*`; the
  round-trip never moves to v1, Z1 §3.2) and keep their internal endpoints.

## 9. Docs and other files
- **`CLAUDE.md`**: the Codebase Map's `app.py` entry (`_ADVANCED_PAGES`, the routes, `_advanced_or_404`, the new
  context processor), `db.py` (the setting's reader/writer), `roundtrip.py` (automatic starts and the setting),
  `autorefresh.py` (it now also starts the round-trip), `jobs.py` if it gains the after-release hook, the new
  `suggestions.py`, `templates/` (the new and renamed templates, `advanced_base.html`), `static/js/`, and every
  `/dev/...` path the map names.
- **`/srv/fe-pro/services/symr.md`**: only if it names a `/dev` page; nothing about the deployment changes.
- **`docs/spotify_constraints.md`**: nothing new is called; no change.

## 10. Tests

What the suite should assert (each test names this spec's clause):

- **The switch** (§2.2): with Advanced off, every route in §4's Advanced list answers 404, read from the route catalog
  rather than a second hand list, and every route in the Normal list does not. With it on, the Advanced pages render.
  *Replaces the rule that every `/dev` page was always reachable by any signed-in account*, so the fixture must start
  with the setting off and the assertion must fail if the gate is removed.
- `/api/canonical/queue` with `tracks=` answers with Advanced off; without it, 404 (§3.3).
- The navbar's Advanced icon, the playlist page's exclude toggle and the cross-links render only with Advanced on
  (§2.2, §2.4). *Replaces the always-present gear.*
- `POST /settings/advanced` saves the setting and the value changes (assert the change, not just presence: the
  fixture must start off).
- Every old `/dev/...` path is a 404 (§3), and the route catalog carries every new route and query variant (§4).
- **Home's cards and the navbar render from the one list** (§5): a link in one is in the other.
- **Suggestions** (§6): each kind shows when its condition holds and not otherwise; dismissing hides it; it stays
  hidden while its set only shrinks or stays the same; one new member brings it back; an unknown kind is a 400; the
  stored set is the server's, not the request's. The generation row's Yes and No post the existing form and return
  to `/`. *Replaces `/generations/confirm`'s `return_to` set*, which named `dev_snapshot`.
- **Automatic round-trip** (§7), each as its own test with the fake `sp`: it starts after a completed pull when every
  condition holds; it does not start with the setting off, with no round-trip playlist, with a back-off in the
  future, with nothing queued, or a second time for the same pull (a run already started after that pull, whatever
  its outcome); a refused start is retried on the next tick. An import's success starts it in production and does
  not when the scheduler is not running in the process. A round-trip ending `RateLimited` stores the back-off.
  *Replaces the rule that the round-trip only ever ran on a click.* `create_app()` alone still starts nothing.
- **Playlists** (§3.1): sorted last changed first with never-changed last, unfollowed playlists absent, Liked Songs
  present. **Plays** (§3.7): newest first, 50 a page, page 2 shows the 51st, an unresolved play shows its reported
  name unlinked.
- v1's `sort=-last_changed` on playlists orders by `last_changed_at`, and the summary carries it (§8). *Replaces the
  list of playlist sort keys without it*, so the test must fail with the key removed.
- Excluded playlists (§3.2): Add excludes the chosen playlist and Remove includes it again.
- Data Import's round-trip line shows the count and the settings link only when no playlist is set (§3.4).

## 11. Where the rest of AF went
- **The admin portal** (catalog-wide controls, a separate admin account or a portal on the owner's account, behind
  the fresh second factor) is **AF2**, planned in its own session right after AF1.
- Nothing of the roadmap's AF entry is dropped.
