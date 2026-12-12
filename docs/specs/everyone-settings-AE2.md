# AE2 — Symr for everyone: automatic refresh, a looser auto-group, notices

Step AE2 of `docs/Planning/roadmap.md` (§ *AE — Symr for everyone*). AE was split while planning (owner's call,
2026-12-10): AE1 (`docs/specs/everyone-settings-AE1.md`, landed 2026-12-11) made generations a choice; **AE2** is
this spec: automatic library refresh and loosening what has to be grouped by hand, both listed in the roadmap's AE
entry. It also takes **flash notices** (§4), which the owner pulled in while planning. Planned 2026-12-11 on
`feat/everyone-settings-AE`, the branch AE1 merged from.

**Where the implementation departed (2026-12-11).**
- **Back-off.** A run that ends `RateLimited` stores `autorefresh_backoff_until` whoever started it, a click included, since nothing may spend a request into it. The "fall back to one interval" is dropped: `jobs.call` always has a `Retry-After` (1 second when the header is missing), so the stored time is always the run's own.
- **Failure and back-off keys** are named and written in `snapshot.py` (`AUTO_FAILED_AT_KEY`, `AUTO_FAILED_ERROR_KEY`, `AUTO_BACKOFF_KEY`, `record_auto_failure`), not `autorefresh.py`: the run knows the outcome and `autorefresh` imports `snapshot`. The reason is built from the exception's kind (`Spotify answered 403`, `unexpected error (KeyError)`), never its text. A scheduler error outside a run (a locked database) is recorded the same way as `scheduler error (<class>)`.
- **Default's skip** has no separate "and `last` is under 24h ago" test: once `last` is that old, `last + 24h` is already past, so the plain "held to `last + 24h`" is the same rule (a mutation of the clause survived, which is how this was found).
- **Run state** is two in-process holds: the busy-slot retries of D5 and one interval after any started run, so a run that never completes is tried once per interval and not every minute. A pull completing after a hold was set ends it (Verify, below).
- **The partial** is `auth/templates/auth/_notices.html`, not `templates/`: the auth layer's own tests render its shell with no app templates folder. It also carries the scoring-failure banner, which now shows on the account pages too, and the auth shell loads the Bootstrap bundle for every page so an alert dismisses.
- **"Finished" auto-group** (§6) is checked by the catalog's stored auto decisions equalling what `canonical_autogroup.compute` returns now, which is stronger than looking for a finished log row.
- **§6 step 1** writes one own decision per set of tracks linked by joining pairs, not one per pair, and marks the joined pairs reviewed. **Step 3** keeps an agreeing decision that overrides an older kept one, because deleting it would give the older decision the last word again (the owner's own splits of same-ISRC pairs are the case); the rebuild check would otherwise refuse the whole run. It also withdraws each deleted decision's copy in the shared list, since a contribution without its author's decision is orphaned. The confirmation keeps the deleted decision's own `decided_at`.
- **`decisions.rebuild(conn)`** is `build` without its commit, which the command needs to check a rebuild before keeping it.

**Changed at Verify (2026-12-12), the owner's calls.**
- **§6 step 3 keeps a decision that only says its tracks are different songs.** On the production copy step 3 as first built deleted 2,936 of 2,991 own decisions: 489 were decisions putting tracks together (the measurement's population), and about 2,460 only kept tracks apart (the old cross-group reviewed pairs), which the rules "agreed" with by saying nothing about them. Deleted, a later guess could join those tracks while the pair stayed reviewed, so the queue would never offer it.
- **A scheduler hold ends once a pull completes after it was set.** The one-try-per-interval hold was set from the old interval and outlived a change to a shorter one (Weekly to 6 hours after a run waited a week). It stands in for a run that may never complete, so a completed one ends it and the plan counts from that pull (D8).

**Changed after AF1 shipped (2026-12-11, the owner's call).**
- **The next-refresh line counts from a pull that has just completed.** It showed the scheduler's answer from its
  last visit, so after a click's refresh it kept the replaced time until the next tick and a reload. Within one tick
  (60s) of the last completed pull, `autorefresh.page_status` works it out from the stored times (`plan`) instead,
  and only then, so a disagreement between the two could show for a minute at most. `/api/snapshot/status` carries
  the line (`_next_refresh.html`), which `snapshot.js` swaps in, so it moves the moment a refresh finishes.

**Estimate.** From the recorded times: AE1's verify took ~1h55m against ~1h30m, and its implement's elapsed time
spans a night and says little; the AB steps' implements ran ~10m–55m each against estimates that were high every
time. AE2 touches about as much as AE1: a scheduler, a setting, the notices, a second kind of auto decision through
`decisions.py`'s build, and a one-time command with its own checks.
- Implement: ~2h–3h wall; ~5m of the owner's (nothing is planned that needs them; questions only).
- Verify: ~2h wall to the merge; ~40m of the owner's: the dev round in the browser (the setting, the banners, the
  notices, the review queue), reading the command's dry-run report on the production copy, then after the merge
  running `deploy/deploy.sh` and the `run-reviewed` script (§8).

## 1. What this step is

Three things, so that an account that is not the owner's gets a library that keeps itself current and grouped:

1. **Automatic refresh** (§3): each connected account's library refreshes on a schedule it picks, spending its
   own quota, from the production server only.
2. **A looser auto-group** (§5): what the review queue already guesses is applied by default; today's strict rule
   stays as the *certain* half and the queue still offers every guess. Chosen from a measurement against the
   owner's own groupings (§7). Then the owner's account is brought into line with the new rules once, by a command
   run at deploy (§6).
3. **Notices** (§4): Flask flash messages in the shared page shell, replacing `/settings`' query-string messages,
   and two standing banners for automatic refresh.

## 2. Decisions

| # | Decision | By |
|---|---|---|
| D1 | One default for everyone, changeable per account: **Default** (every 12h, adaptive), or a fixed 6h / 12h / daily / 2 days / 3 days / weekly, or Off | owner |
| D2 | Default's adaptive skip: a due refresh is skipped when the account logged more than 150 requests in the last 24h **and** a refresh completed less than 24h ago, so at most one skip in a row and never more than 24h between refreshes. A fixed interval never skips | owner (the cap: recommended, accepted) |
| D3 | On by default for every account, the owner's included | owner |
| D4 | Refresh only, never a full pull. (A refresh updates every playlist's name, cover and description; only unchanged playlists' items are skipped) | owner |
| D5 | Job slot busy: retry in 5 minutes, then 10; after that, skip to the next interval | owner |
| D6 | Nothing chained: no backfill, no round-trip. Scores and auto-group follow a refresh as they follow every job. (An automatic album backfill may come later: `feature_ideas.md`) | owner |
| D7 | Production-only, like the scrobbler: a dev checkout never makes a Spotify request it was not asked for | owner |
| D8 | The next automatic refresh counts from the last completed refresh of any kind, manual included | owner |
| D9 | A banner on every page while the latest automatic refresh failed, cleared by any successful refresh | owner |
| D10 | Flask flash messages in the shell, as dismissible banners at the top of every page including the account pages; `/settings`' four query-string notices move to them | owner |
| D11 | Automatic refresh waits for an account's first completed pull, with a banner saying it is waiting | owner |
| D12 | The measurement ran in planning, on AE1's production copy (§7) | owner |
| D13 | Certain auto-group: today's rule with a **5-second** length tolerance (was 2s) and ISRCs compared case-insensitively. The tolerance is one constant for every recording-identity check | owner |
| D14 | Guessed auto-group: the review queue's pre-fill plus three fixes (§5.2), over every same-artist candidate group the certain rule did not close. Applied by default; still listed in the queue | owner |
| D15 | Cross-artist candidates stay manual | owner |
| D16 | Another account's hand decision beats a guess (and is shared even when it contradicts one); certain auto still beats another account's hand decision | owner |
| D17 | Voice memos and alternate-artist versions stay versions of the same song in the rule; the owner's own splits stay as own decisions | owner |
| D18 | The owner's account update (§6) is a command run at deploy, never automatic and never in the app's startup | owner |
| D19 | The command: same-ISRC pairs within 5s become one recording; every voice memo becomes its own song; own decisions the new rules fully agree with are deleted with their groups kept reviewed | owner |

## 3. Automatic refresh

### 3.1 The setting

On `/settings`, a select **Automatic refresh** in the library section: Default, 6 hours, 12 hours, Daily, 2 days,
3 days, Weekly, Off. Stored as the account's `meta.autorefresh_interval`; absent means Default, so every existing
account, the owner's included, starts on Default with no migration (D3). A help popover says what Default does in
one or two plain lines (12 hours, or once a day when the account is busy). Saved through its own form
(`POST /settings/refresh`, gated like every route), which flashes "Automatic refresh saved." (§4). One writer and
one reader for the value, in the new module.

### 3.2 The scheduler: `autorefresh.py`

A new module, shaped like `scrobble.py`'s loop and deliberately **not a job**: it only decides *when* and then
calls `snapshot.start_refresh()`, which takes the account's job slot like the button does.

- `start()` is called **only from `serve.py`** (D7), beside `scrobble.start()`; `app.py`'s `app.run()` never
  starts it. A test asserts nothing but `serve.py` calls it.
- One daemon thread wakes every minute and visits each account that has a Spotify connection (the scrobbler's own
  account listing; reuse it, don't copy it). For each it sets the account context, decides, and catches around
  the whole visit: one account's failure is recorded for that account and never stops the others or the thread
  (the scrobbler's `_loop` lesson, CLAUDE.md's `scrobble.py` entry).
- **When it is due**, derived and never checkpointed: `last` is the later of `meta.last_refresh_at` and
  `meta.last_full_pull_at` (both already written only when a pull *completes*), and the account is due at
  `last + interval` (D8). Off is never due. With neither key set the account has never completed a pull, and is
  never due (D11).
- **Default's skip** (D2): when due on Default, if the account's `api_log.request_counts(conn)["last_24h"]` (quota
  requests only, host `api.spotify.com`, so it includes the account's API keys' Spotify use) is over 150 **and**
  `last` is under 24h ago, the account is held until `last + 24h`, when it runs whatever the count. A fixed
  interval never skips.
- **Slot busy** (D5): `start_refresh()` refused means another job holds the slot: retry at +5 and +10 minutes;
  a third refusal holds the account until one interval after the first attempt. These holds are in-process: a
  restart clears them, which costs at most one extra attempt.
- **Rate limited**: a refresh that ends on a 429 (`RateLimited`) stores `meta.autorefresh_backoff_until` from its
  `Retry-After` (falling back to one interval), and nothing is attempted before it. Persisted, because an app-quota
  `Retry-After` can be about a day and a restart must not spend a request into it.
- **Outcome**: `snapshot.start_refresh(auto=True)` tells the run it is automatic. A run that aborts (not
  connected, rate limited, any exception the run itself does not absorb) writes `meta.autorefresh_failed_at` and
  `meta.autorefresh_error` (a short reason, never a token or a response body). A playlist that fails inside the run
  (some followed playlists always 403) is not a failure of the run, as today. **Any** completed refresh or full
  pull, manual or automatic, clears both keys (D9). A stopped run is neither.
- `next_refresh_at(account_id)` is the public reader, `None` while no scheduler runs in this process (the
  scrobbler's convention), for `/dev/snapshot`.

### 3.3 What the pages show

- `/dev/snapshot`'s status line gains: next automatic refresh (a time, "Off", "Waiting for the first pull", or
  "Not running here" when this process has no scheduler) and the last automatic failure if one stands. (Since AF1
  the line is on Playlists and Library pulls; within a tick of a completed pull it counts from that pull, above.)
- The two banners of §4.2.

## 4. Notices

### 4.1 Flash messages

`templates/base.html` and `auth/templates/auth/base.html` both render `get_flashed_messages(with_categories=True)`
in one place near the top of the content, as dismissible Bootstrap alerts (`.alert-dismissible`, the bundle both
shells already load). Two categories: `info` and `problem`. A problem carries an icon as well as its colour (the
owner is red-green colourblind, CLAUDE.md *Frontend*); copy stays terse. Nothing inline: the auth shell's CSP holds.
One shared partial renders them, included by both shells, so the two cannot drift.

`/settings` stops reading `?msg=`, `?problem=`, `?status=` and `?mail=`: every writer that redirected with them
flashes the same text and redirects to plain `/settings`, including the two `problem="no_app"` redirects
(`require_spotify` and `/spotify/login`). The closed message tables stay (a flash is still never free text from a
request); the loader-create status is still shown only as a number in the HTTP range. An old link carrying
`?msg=` now shows nothing.

### 4.2 Standing banners

Not flashes: a flash lives in the browser's session cookie, and a background refresh has no browser. These are
conditions read on every page by a context processor, beside the existing scoring-failure banner and in the same
slot, on both shells:

- **Refresh failed** (D9): while `meta.autorefresh_failed_at` is set. "Automatic refresh failed: <reason>." plus
  when, linking to `/dev/snapshot`.
- **Waiting for the first pull** (D11): the account has a Spotify connection, automatic refresh is not Off, and no
  pull has ever completed. "Automatic refresh starts after your first library pull." linking to `/dev/snapshot`.
  Expected to be seen by nobody once onboarding pulls first (step AD, onboarding); it exists so a skipped step is
  visible.

Neither is dismissible: each clears itself when its condition does.

## 5. Auto-group: certain and guessed

### 5.1 Certain (today's rule, wider)

`canonical_detect.auto_group_closable` keeps its shape: a same-artist candidate group closes only when every pair
has the same ISRC, length and explicit flag and the same normalized full title, and is written as one song,
version and recording with releases by album. Two changes (D13):
- `_DURATION_TOLERANCE_MS` becomes **5000**. It is the one constant behind every recording-identity check, so the
  pre-fill's recording and release tiers and the clean/explicit version pair widen with it. Its comment records why
  (the owner's choice for consistency; §7's numbers).
- ISRCs compare case-insensitively (one track on the copy stores one in lowercase). Normalize where tracks are read
  for detection (`_fetch_tracks`, `canonical_autogroup._catalog_tracks`), not in the stored column.

Certain groups are what they are today: never listed in the review queue, marked reviewed by the build, and the
only auto decisions D16's contribution rule checks against.

### 5.2 Guessed (the review queue's pre-fill)

`_prefill_labels` is the guess, run with **no saved state** (no `_same_real`) so its answer is a function of the
catalog and the shared aliases alone, like the certain rule. Three fixes go into `_prefill_labels` itself, so the
queue's pre-fill and the guess cannot differ:
1. **Same ISRC is the same song** even with no shared primary artist (a soundtrack credited to its composer on one
   release and its singer on another). Inside a same-artist candidate group only (D15).
2. **The same non-empty suffix on two tracks is one version** when their lengths are within 10s (two releases of
   "- 1947 Version"), where a version- or neutral-class suffix otherwise stands alone.
3. **A generic title is one song only by recording identity**: base titles `intro`, `outro`, `interlude`, `skit`,
   `prelude`, `untitled`.

The server's auto-group run (`canonical_autogroup.py`, same triggers, same coalescing worker) computes both kinds
in one pass: the certain groups, then the guess over every remaining same-artist candidate group of two or more
tracks. Both are written to `shared_group_decision*` with `source = 'auto'` and a new column
`certain INTEGER NOT NULL DEFAULT 1` (added by the catalog's migration, `ALTER TABLE ... ADD COLUMN`, so existing
rows stay certain); a run replaces both wholesale and bumps `shared_version` if either changed. Measured cost: the
whole guess over the copy's catalog is well under a second.

### 5.3 The build

`decisions.build` applies, lowest priority first: **guesses**, then other accounts' hand decisions (when the
account inherits), then **certain** auto decisions, then the account's own (D16). Only certain and own decisions
mark pairs reviewed; a guess marks nothing, which is what keeps every guessed group in the review queue, pre-filled
exactly as it is now (the queue reads the current groups, which are the guess). Saving a guessed item in the queue
is an ordinary own decision, as today. `_flag_auto` flags certain groups only. The inherit switch on `/settings`
governs other accounts' hand decisions only, as today; auto decisions of both kinds apply regardless.

`conflicts_with_auto` and `prune_shared_conflicts` (D16 of AB2b) read certain decisions only: a hand decision that
contradicts a guess is still contributed and still beats the guess for everyone who inherits it.

### 5.4 What it changes

On the copy: 3,707 tracks grouped with at least one other, against 2,288 today. For the owner nothing visible
changes but the 67 candidate groups not fully judged, which take the guess and stay in the queue.

## 6. The owner's account update (D18, D19)

`python -m migrate_ae2 --account <id> [--apply]`, **never imported by the app** (a test reads the imports), run
once by the owner at deploy (§8). Without `--apply` it changes nothing and prints what it would do; with it, all of
it happens in one transaction, checked before the commit, and any failed check rolls everything back. It requires
that the account's built state is current (`decisions.is_stale` false) and that an auto-group run with the new rules
has finished, and refuses otherwise.

1. **Same ISRC within 5s is one recording.** Every pair of the account's tracks in one same-artist candidate group
   with the same ISRC, the same explicit flag and lengths within 5s, that the account's groups put in different
   recordings, is joined: one new own decision putting each such pair in one recording, version and song (labels
   from the pair's existing groups, so nothing else in those groups moves apart).
2. **Every voice memo is its own song.** Every account track whose title's suffix carries "voice memo" and that
   shares a song group with another track becomes its own song (a new own decision labelling it apart from the rest
   of that group, every pair reviewed).
3. **Own decisions the rules fully agree with are deleted, their groups kept reviewed.** After 1 and 2, each own
   grouping decision that puts at least two tracks in one song and whose every pair, at every tier, the certain and
   guessed decisions already relate exactly as it does is deleted (a decision that only keeps tracks apart stays), and its pairs are recorded as reviewed by a new **confirmation** own decision: pairs and no
   labels, which the build marks reviewed and otherwise ignores, never contributed to the shared list. So the queue
   does not offer those groups again, and the account inherits whatever the rules say about them from now on.
4. **Checks before the commit:** the account rebuilt from its decisions equals its state before the command plus
   exactly the joins of step 1 and the splits of step 2, at all four tiers; every pair reviewed before is reviewed
   after; aliases and pins unchanged. A mismatch prints the difference and rolls back.

The report: counts for each step, and for steps 1 and 2 each change with track names (the owner's terminal and the
`run-reviewed` log only, never a file in the repo).

## 7. The measurement (D12)

`docs/everyone-settings-AE2/measure_autogroup.py` scored candidate rules against the owner's groupings on AE1's
production copy, read-only through a scratch copy; `docs/everyone-settings-AE2/autogroup_measurement.md` is its
counts-only output, and the disagreements with track names stayed agent-local in `data/ae2-measure/`. Of 1,548
candidate groups the owner fully judged:

| rule | groups reproduced exactly | of 543 own decisions inside one group, agrees with | tracks grouped |
|---|---:|---:|---:|
| today's strict rule | 1,055 | 29 | 2,288 |
| strict without the suffix requirement | 1,076 | 50 | 2,334 |
| the queue's pre-fill | 1,505 | 486 | 3,697 |
| pre-fill, understood suffixes only | 1,109 | 200 | 2,580 |
| pre-fill + the three fixes | 1,514 | 503 | 3,707 |
| **pre-fill + the three fixes, 5s (chosen)** | **1,505** | **494** | **3,707** |

Two more fixes were measured and dropped: splitting off a longer cut by a length gap over 15s (14 more of the
owner's groups wrong) and, at first, the 5s tolerance (7 more wrong). The owner chose 5s anyway: the owner's own
choices on same-ISRC pairs 2–5s apart split both ways (one recording in 5 groups, separate in about 12), and §6
step 1 makes the owner's account consistent with it. The remaining differences were reviewed with the owner while
planning: a few were the owner's mistakes (same ISRC and length made separate recordings, which §6 step 1 fixes),
the rest personal calls that stay own decisions (voice memos, alternate-artist versions, longer cuts as their own
version, generic and medley titles).

## 8. Deploy

After the merge, in this order (Verify's finish-up gives the owner both commands):
1. Verify runs `migrate_ae2` without `--apply`, then with it, against a fresh scratch copy of the production copy
   and reads the report with the owner, then deletes `data/prod-copy/` and `data/ae2-measure/` (the roadmap's
   AE2 entry: AE2's Verify deletes the copy).
2. The owner runs `deploy/deploy.sh`. On startup the server runs auto-group with the new rules (it already runs it
   at startup).
3. The owner runs `run-reviewed -s /srv/fe-pro/review/symr-AE2.sh`, written and tested by Verify as far as `agent`
   can: refuse unless root; check the container is up and the deploy clone is at the merged commit; stop the
   container; run `deploy/backup.sh` and check the backup files exist and are
   non-empty; run `migrate_ae2 --account <the owner's id> --apply` in a one-off container from the same image with
   the same volumes and env; start the container; check `/health`. A failed command leaves the data untouched (one
   transaction) and the script still starts the container (the memory note on review scripts: they undo themselves
   on failure). Verify reads the whole log and restates it.

No new unit, port, account or bind: `/srv/fe-pro/services/symr.md` gains only a line that the server refreshes each
account's library on a schedule (recurring Spotify spend), in Verify's finish-up.

## 9. What must never happen

- **A dev checkout or a test making an automatic Spotify request.** `autorefresh.start()` is called by `serve.py`
  alone.
- **An automatic full pull**, or an automatic refresh for an account that has never completed a pull.
- **A request before `autorefresh_backoff_until`**, or the scheduler blocking on a `Retry-After`.
- **One account's schedule, request count, failure or back-off touching another's.**
- **A guess marking anything reviewed**, or a guess overriding a hand decision of any account, or a certain
  decision or another account's hand decision overriding the account's own.
- **`migrate_ae2` running from the app**, writing without `--apply`, committing past a failed check, or touching an
  account other than the one named.
- **Free text from a query string or a form rendered as a notice.**

## 10. Docs this step changes

- `CLAUDE.md`'s Codebase Map: a new `autorefresh.py` entry and `migrate_ae2.py`; `serve.py` (starts both loops);
  `snapshot.py` (`start_refresh(auto=True)`, clearing the failure keys); `canonical_detect.py` (the tolerance, the
  ISRC case, the three fixes, the guess); `canonical_autogroup.py` (two kinds); `decisions.py` (build order,
  confirmation decisions, contribution against certain only); `db.py` (`certain` column); `app.py` (`/settings/refresh`,
  flash in place of `/settings`' query strings, the two banners' context processor); `templates/` (the notices
  partial in both shells).
- `docs/Planning/roadmap.md` (this plan's second commit): AE2 points here, the Spec index gains this spec; AD
  (onboarding) gains "the first pull is part of onboarding, since automatic refresh waits for it".
- `docs/Planning/feature_ideas.md`: an automatic album backfill (D6).
- `.claude/flow/for-harvest.md`: flash messages in the page shell from the first notice, never query-string
  notices (they pile up per page).
- `/srv/fe-pro/services/symr.md` (Verify, §8).

## Tests

- **Production-only:** `autorefresh.start` is referenced by `serve.py` and nothing else; `create_app()` starts no
  thread that makes requests.
- **When due** (replaces "a refresh happens only when someone clicks"): due at `last + interval` with `last` the
  later of the two completion keys; a manual refresh pushes the next one back; Off is never due; an account with
  neither key is never due and shows the waiting banner. A fixture whose last refresh is 11h59m old on 12 hours must
  not be due, and at 12h01m must be: a scheduler that ignored the interval would fail one of the two.
- **Default's skip:** over 150 requests in 24h and a refresh 12h ago → skipped, held to `last + 24h`; at that time
  it runs **even with the count still over 150**; 150 or fewer → runs; a fixed 12-hour interval with the count over
  150 → runs. Count only `api.spotify.com` rows (a token refresh row must not tip it).
- **Busy slot:** two refusals then a start → the refresh ran on the third try; three refusals → nothing until one
  interval after the first attempt.
- **Back-off:** a refresh ending in `RateLimited` with `Retry-After` stores the hold; no `start_refresh` before it;
  survives a fresh module state (persisted). Refresh only: the scheduler never starts a full pull (assert the job's
  `force_all` is false).
- **Outcome:** an aborted automatic run sets the failure keys and the banner renders on a page and on an account
  page; a per-playlist failure does not; a completed **manual** refresh clears them. Accounts are isolated: account
  A's failure, hold and count leave account B due and bannerless.
- **Notices:** each `/settings` writer flashes its message and redirects to plain `/settings`; the message renders
  once and is gone on the next load; `?msg=app_saved` renders nothing (replaces the query-string rule); a problem
  carries its icon; the loader-create status renders only for 100–599. Flashes render on the auth shell under its
  CSP (no inline script).
- **Certain rule** (replaces the 2s tolerance): a same-title, same-ISRC pair 4.9s apart closes, 5.1s does not; a
  pair whose ISRCs differ only in case closes.
- **Guess:** each of the three fixes on a fixture that today's pre-fill gets wrong (credits swapped with one ISRC;
  "- 1947 Version" twice; three different "Intro"s by one artist, plus two of one recording which must still
  group); with no saved state the guess equals the queue's pre-fill on the same tracks.
- **Build order and review state** (replaces "every auto decision is reviewed and beats every other account"):
  a guessed group is applied and **not** reviewed, so it is in the queue; another account's hand decision beats a
  guess and is contributed though it contradicts one; a certain decision still beats another account's hand
  decision; the account's own beats all three. A hand decision contradicting a certain decision is still not
  contributed (AB2b's D16 unchanged there).
- **`migrate_ae2`:** without `--apply` the account file's bytes are unchanged; with it, a fixture covering all three
  steps ends with: the same-ISRC 3s pair one recording; a voice memo its own song; an agreeing own decision deleted
  and its pairs still reviewed (the queue's item set is the same before and after); a disagreeing one kept. A
  sabotaged rebuild (a check forced to mismatch) rolls back everything. Refuses while the account's build is stale.
