# AF2 — The admin portal

Step AF2 of `docs/Planning/roadmap.md` (§ *AF — Dev mode and the admin portal*). AF was split while planning AF1
(owner's call, 2026-12-12): AF1 (`docs/specs/advanced-mode-AF1.md`) took the dev pages apart into real pages and an
Advanced switch; **AF2** is this spec, the home for what acts on every account. Planned 2026-12-12 on
`feat/dev-mode-AF`, which both halves share.

**Where planning departed from the roadmap entry.**
- The roadmap left "a separate admin account or a portal on the owner's account" to this step: **a portal at
  `/admin`**, reachable by any account carrying the admin flag (owner's call). The flag already exists (AB2's
  `auth_accounts.is_admin`) and is on the owner's account only, so nothing is migrated at deploy. The owner's account
  is otherwise a normal one.
- "Behind the fresh-auth gate" is read as **every portal page and every action**, not only the writes (owner's call).
- Added by the owner while planning: **suspending an account** (§6), the admin's **per-account contribute switch**
  that AB2 left to this step (AB2 D17, §7), an **admin log** (§8), the **catalog exceptions** page (§5.5), and a new
  Advanced page, **Symr Stats** (§9), which also takes over the requests line from the Advanced sidebar.
- Two controls that write catalog-wide lists **leave the Advanced Round-trip page** for the portal (owner's call,
  §10.2): it was open to any account with Advanced on, which AF1's planning missed when it found "nothing acts on the
  whole catalog".
- **Not taken:** withdrawing a single shared decision (the contribute switch covers it, owner's call), and catalog
  figures on the portal (they went to Symr Stats instead).
- Said in the planning chat and not done: giving the dev sign-in "its own marker" now that several accounts may be
  admins. It keeps acting as the lowest-id admin (`store.admin_account_id`, unchanged), which is already
  deterministic and needs nothing new.

**Where the implementation departed (2026-12-12).**
- **An action that changes nothing is not an action** (§8): switching contributing to the state it is already in, or
  suspending a suspended account, writes no log row, bumps no version and asks for no run; the page flashes
  `Nothing changed.`
- **The log row is written after the action succeeded**, in `auth.db`, while the action itself is in the catalog or the
  auth tables: there is no transaction across them. A refused or failed action therefore leaves no row, and a failed log
  write answers 500 with the action already done (never swallowed, as §8 requires, but not rolled back either).
- **Redirects** (a confirm, a finished action) are Flask's 302, as `/settings`' are, not the auth layer's 303.
- `store.revoke_invite` lost its `made_by` argument (an admin revokes anyone's, §5.3) and `accounts.make_invite` returns
  `(code, id)`, since the log holds the id.
- **Every portal response is `Cache-Control: no-store`** (§3, added at verify on the owner's go-ahead): the portal
  shows every account's address and a new invite's one-time link, and `/account` sent that link no-store through
  the auth layer's page headers. Set in `_admin_only`, so a new portal route gets it too.

**Estimate.** Recorded: AF1's implement took ~2h05m for 77 files against ~1h–2h estimated, its verify ~1h; AE2's
implement ~25m. AF2 is narrower than AF1 (one new page set, one new module, one Advanced page) but reaches into the
sign-in flows (suspension), the shared-decision readers (the contribute switch) and two auth-side tables.
- Implement: ~1h15m–2h wall; ~5m of the owner's (questions only).
- Verify: ~1h–1h30m wall to the merge; ~30m of the owner's: the production round in §13, which needs a second email
  address for an invited test account, then `deploy/deploy.sh` after the merge. No review script: no new service,
  unit, account or bind. Both new tables migrate themselves at startup.

## 1. What this step is

1. **An admin portal at `/admin`** (§2–§5): five pages in a sidebar layout like Advanced's (Accounts, Invites,
   Auto-group, Catalog exceptions, Log), for accounts with the admin flag only, every page and action behind the
   fresh second factor.
2. **Suspending an account** (§6): its sign-ins end, it can't sign in or use its keys, and the background work skips
   it. Its data stays.
3. **A per-account contribute switch** set by an admin (§7): off withdraws the account's shared grouping and alias
   decisions; on brings all of them back.
4. **An admin log** (§8): every portal action, who did it and when.
5. **Symr Stats** (§9), a new Advanced page: catalog totals and the account's own figures, with the requests line
   moved there from the Advanced sidebar.
6. **What moves out of other pages** (§10): invites off `/account`, two catalog-wide clears off Round-trip.

## 2. Who is an admin

- **The flag is `auth_accounts.is_admin`** (AB2), unchanged: several accounts may carry it, and today only the
  owner's does (the AB2 migration set it; invited accounts were made with it off).
- **It is granted only by a command on the box**, never through the web, as now (`store.set_admin`; owner's call). No
  portal page grants or removes it. AF2 adds no command for it: a later grant can call `set_admin` from a one-off
  command when one is needed.
- **The dev sign-in** (a dev checkout only) is an admin and is always fresh: it has no second factor, and it only
  exists on a plain-HTTP dev origin, where the portal controls that checkout's own data and nothing on production.
  It keeps acting as the lowest-id admin account's library, as today.
- **An API key is never an admin**: keys are already refused (403) on every path outside `/api/v1` (AB3), and v1
  gains no admin endpoint.

## 3. The gate

One check, called first in every `/admin` view (the `_advanced_or_404` pattern), deciding in this order:
1. **Not an admin** (a user sign-in without the flag): **404**, the description an unknown page gets, so the portal's
   existence isn't advertised. Anonymous requests never reach it (the auth gate's login redirect / 401 comes first);
   keys never reach it (the auth gate's 403).
2. **An admin whose sign-in isn't fresh** (no second factor in the last `gate.FRESH_SECONDS`, 600): a GET redirects
   to `/account/fresh?next=<the path with its query>`; any other method redirects to `/account/fresh?next=/admin`
   **without doing anything**, since the form post is not replayed after the code.
3. Otherwise the view runs, and its response carries `Cache-Control: no-store`.

- `/admin` routes are plain `@app.route`s in `app.py` (no blueprint, as everywhere but v1).
- **`require_spotify` skips `/admin`**, as it skips `/settings`: nothing in the portal needs Symr's Spotify connection
  to the admin's own library, and an admin without one must still reach it.
- `tests/routes_catalog.py` gains `Case.admin`, the list a test reads to prove the gate (the `Case.advanced` pattern).

## 4. Layout and navigation

- **`admin_base.html`**, a sidebar layout like `advanced_base.html`, rendered from one list `_ADMIN_PAGES` in
  `app.py` (endpoint, label): Accounts, Invites, Auto-group, Catalog exceptions, Log. No requests line.
- **`/admin` redirects to `/admin/accounts`.**
- **The account menu** (`_navbar.html`) gains **Admin** between *Account* and *Sign out*, shown only to an admin. The
  dev sign-in, which has no menu, gets a plain `admin` link beside its `dev` label. No navbar icon.
- Pages extend `base.html` (Symr's shell). Writes are plain form POSTs that redirect back with a flash (AE2's
  `/settings` pattern); no new JS beyond the two-step confirms, which reuse what the site already does.

## 5. The pages

Every count renders with thousands separators. Times go through `datetime_span`.

### 5.1 Accounts (`/admin/accounts`)

One table, one row per account in `auth.db`, oldest first:
- **Email** (linking to the account's page, §5.2), **created**, **last sign-in** (the latest `last_used_at` of its
  sign-ins, or `—`).
- **Status badges**, each with a word and an icon, never colour alone: *admin*, *suspended*, *contributing off*.
- **Spotify connected** (the account has a stored token), **tracks in library** (distinct tracks in
  `counted_membership`'s live rows, the same figure Symr Stats shows), **last pull** (the later of
  `last_refresh_at` / `last_full_pull_at`), **scrobbler** (the last poll's time, and its error if it had one),
  **automatic refresh** (the stored failure time and reason, or nothing), **requests** (24h · 7d,
  `api_log.request_counts` for that account).
- An account with no account file yet (signed up, never got a library) shows `—` for the library figures, not an
  error.

The figures come from opening each account's file in turn; reading them is Flask-free in `admin.py` (§11).

### 5.2 An account (`/admin/accounts/<id>`)

The same figures for one account, plus its two controls. An unknown id is 404.
- **Contributing** (§7): a switch, on or off, with a Save. Allowed on any account, an admin's own included.
- **Suspend** (§6), behind a second click; **Unsuspend** when it is suspended. **Not offered for the admin's own
  account or any admin account**, and the route refuses them too (400, nothing written), so no one can lock out the
  portal.

### 5.3 Invites (`/admin/invites`)

Moved from `/account` (§10.1), otherwise flow-auth's invite mode as AB2 switched it on.
- Every open invite, **whoever made it** (an admin can revoke another admin's): made by, made, expires, *Revoke*.
- *Make an invite* shows the link once, as `/account` did.
- Outside `SYMR_SIGNUP_MODE=invite` the page lists nothing and has no button, only the line `Sign-up mode is not
  invite.`
- AB4 still reshapes invites into a typed code; that work now lands here.

### 5.4 Auto-group (`/admin/auto-group`)

- **Run now**: asks `canonical_autogroup.request_run()`, the coalescing worker the server already uses; the page
  flashes `Auto-group run requested.` It spends no Spotify request.
- Whether a run is in progress, and the current shared auto decisions: certain and guessed, as two counts.
- **The run log** (`catalog.auto_group_run`), newest first, 50 a page: started, finished, groups, tracks, changed,
  error. Shown nowhere until now.

### 5.5 Catalog exceptions (`/admin/exceptions`)

The two catalog-wide lists the round-trip writes, each 50 a page, newest first:
- **Failed URIs** (`roundtrip_failed_uri`): uri, state, detail, failed at, *Clear* per row, *Clear all* behind a
  second click. A cleared uri goes back into the round-trip's work list of every account that played or wants it.
- **No ISRC** (`track_isrc_absent`): the track (name and artists read from the catalog directly, **not** through any
  account's visibility, with the track id), confirmed at, *Clear* per row, *Clear all* behind a second click. A
  cleared track goes back onto the round-trip's ISRC arm for every account that played it.
- **Settle incomplete ISRCs** (moved from Round-trip, §10.2), behind a second click, showing how many it would
  settle: marks every catalog track with a uri and no ISRC as having none (`INSERT OR IGNORE` into
  `track_isrc_absent`). It replaces the per-account settle, which reached only that account's played tracks; the
  admin acts on the whole catalog.

### 5.6 Log (`/admin/log`)

The admin log (§8), newest first, 50 a page: when, by (the admin's email, marked *dev* for the dev sign-in), the
action in words, the target account's email if any, the detail.

## 6. Suspension

Stored as `auth_accounts.suspended_at` (NULL = not suspended).
- **Suspending** sets it, revokes every sign-in of the account at once, and records the log row. A request on an old
  cookie is refused anyway (the gate's principal lookup treats a suspended account's sign-in as none, so it reads as
  signed out).
- **Its API keys** resolve to nothing: the same 401 as an unknown key.
- **Signing in**: the check runs **only after every factor has passed** (password and second factor, a passkey, a
  recovery code, whichever completes the sign-in), so the answer reaches only someone who could have signed in. A
  suspended account then gets **`Failed to sign in.`** (403) and no sign-in is created. Before that point everything
  answers exactly as for any account: a wrong password still gets the usual message. Sign-up, forgot-password and the
  reset link behave as for any account; a reset completes, and the sign-in after it is refused.
- **Background work skips it**: the scrobbler, the automatic refresh and with it the automatic round-trip visit only
  accounts that aren't suspended (`scrobble.account_ids`, which `autorefresh` reuses). A job already running when the
  account is suspended is left to finish.
- **Nothing else changes**: its library, settings and shared decisions stay. The contribute switch is the control for
  its decisions.
- **Unsuspending** clears `suspended_at` and records the log row. Nothing else returns: its sign-ins were ended, so it
  signs in again.
- No email is sent either way.

## 7. The contribute switch

Replaces AB2's **D17, "contributing is always on"**. Default on, for new accounts too.
- **Stored in the catalog**, `contribution_off (account_id PRIMARY KEY, since)`: every account's build reads it, and
  the account file can't be read by the others.
- **Off withdraws** every shared hand decision of that account, grouping and alias, from everywhere a shared hand
  decision counts: other accounts' builds (`decisions.shared_hand_decisions`, `inherited_items`), the alias readers
  (`artists.shared_decisions`, `decisions.inherited_alias_pairs`) and auto-group's alias input
  (`artists.shared_alias_state`). It does
  this by **hiding** the rows, not deleting them.
- **While off, the account's new decisions are still recorded in the shared list**, hidden the same way, after the
  same D16 check (a decision conflicting with auto-group is never shared).
- **On brings back all of them**, those from before and those made while off (owner's call), with their original
  times: off then on is a full undo.
- **Pruning still sees hidden rows**: `prune_shared_conflicts` retires a hidden decision that conflicts with a later
  auto-group run exactly as a visible one, so turning contributing back on never revives a decision auto-group has
  since overruled. An `unmerge` still withdraws its author's `same` rows, hidden or not.
- **Either direction bumps `catalog_meta.shared_version`** (every account rebuilds) and asks for an auto-group run,
  since its alias input changed.
- **The account's own groups don't change**: its own decisions are its own either way, and its inherit switch is
  separate.
- **`/settings`** shows `Contributing groupings is off for your account.` beside the inherit switch while it is off
  (owner's wording), read-only. Nothing shows while on.

## 8. The admin log

`auth_admin_log` in `auth.db` (an `auth_schema` migration; `store.py` stays the only module running SQL on `auth_`
tables): when, the acting account's id, whether it was the dev sign-in, an action slug, the target account's id
(nullable), a detail text. **Kept forever.** No secret ever goes into it: an invite's row holds the invite's id, never
its link or code.

One row per action, written in the same request as the action; a failed log write is an error the page shows, never
swallowed. The actions:

| Slug | Target | Detail |
|---|---|---|
| `invite_made` / `invite_revoked` | — | the invite's id |
| `autogroup_run` | — | — |
| `contribute_off` / `contribute_on` | the account | — |
| `suspended` / `unsuspended` | the account | — |
| `failed_uri_cleared` | — | the uri |
| `failed_uris_cleared_all` | — | how many |
| `isrc_absent_cleared` | — | the track id |
| `isrc_absent_cleared_all` | — | how many |
| `isrc_settled_all` | — | how many |

Viewing a page is not logged.

## 9. Symr Stats (`/advanced/stats`)

A sixth Advanced page, last in `_ADVANCED_PAGES` ("Symr Stats", "Catalog totals and this account's figures."), behind
the Advanced switch like the others. Read-only, no Spotify request.
- **Catalog**: tracks, albums and artists in the **whole catalog** (owner's call: totals reveal no ids or names, so
  AB2's visibility rule still holds; they are read from `catalog.<table>`, past the visibility views), and the shared
  decisions in effect: certain auto, guessed auto, hand grouping, hand alias (hidden ones left out).
- **This account**: playlists (followed), tracks in library (as §5.1), plays, song groups, requests in 24h and 7d,
  own grouping decisions, own alias decisions, contributed (its shared rows, or `off` when its contributing is off),
  inherited (other accounts' hand decisions it applies, or `off` when its inherit switch is off). No file size
  (owner's call).
- **The requests line leaves the Advanced sidebar** (`advanced_base.html`); this page is its home.

## 10. What leaves other pages

### 10.1 `/account`

The invites block goes, and with it `POST /account/invites`, `POST /account/invites/<id>/revoke` and
`flows.can_invite`. Sign-up through an invite link is unchanged. The `invite_revoked` message moves with it.

### 10.2 Advanced Round-trip (`/advanced/round-trip`)

Both catalog-wide controls move to §5.5 (owner's call):
- **Clear failed URIs** goes, with `POST /api/roundtrip/clear-failures` and `roundtrip.clear_failures`. The failed
  uris table stays on the page, read-only.
- **The No-ISRC queue row's `[Clear]`** goes, with `POST /api/roundtrip/incomplete-isrc/clear` and
  `roundtrip.settle_incomplete_isrc`. The row stays, showing its count.

The alias picker on `/grouping#aliases`, which deletes a failed uri by resolving it, is not a clear and stays.

## 11. Where the code goes

- **`admin.py`** (new): the portal's read paths (`accounts_overview`, one account's figures, the auto-group page,
  the exceptions lists, the log) and its writes, each recording its log row; **no Flask**, like `entities.py`. It
  imports `db`, `api_log`, `canonical_autogroup`, `decisions` as needed and `auth.store` for the auth side; only
  `app.py` imports it.
- **`auth/store.py`**: migration 3 (`suspended_at`, `auth_admin_log`), and the functions for them plus listing every
  open invite. **`auth/gate.py`**: a suspended account's sign-in is no principal. **`auth/api_keys.py`**: a suspended
  account's key resolves to nothing. **`auth/flows.py`**: the post-factor check, the invites moved out.
- **`db.py`**: `contribution_off` in `CATALOG_SCHEMA` (a catalog migration, schema 4), and its reader and writer.
- **`decisions.py` / `artists.py` / `canonical_autogroup.py`**: the hidden-row filter in each shared reader, and none
  in `prune_shared_conflicts`.
- **`scrobble.account_ids`**: leaves out suspended accounts.
- **Symr Stats' read path** is one function in `admin.py`: it reads across several modules' data and owns none of it,
  so no existing owner is a better home.

### Routes and their checks

After this step every route is in one of: the auth gate's public list, a signed-in account's own (the gate plus
`require_spotify` unless exempt), Advanced (`_advanced_or_404`), generations (`_generations_or_404`), v1 (keys or a
sign-in, its permissions), or admin (§3). Nothing outside admin writes a catalog-wide list except ingest
(pulls, scrobbles, the round-trip and backfill writing tracks) and the shared-decision writes every account makes.

| Route | Check |
|---|---|
| `GET /admin` (redirect), `GET /admin/accounts`, `GET /admin/accounts/<id>`, `GET /admin/invites`, `GET /admin/auto-group`, `GET /admin/exceptions`, `GET /admin/log` | admin, fresh |
| `POST /admin/accounts/<id>/contribute` (`on`/`off`; anything else 400), `POST /admin/accounts/<id>/suspend`, `POST /admin/accounts/<id>/unsuspend` | admin, fresh |
| `POST /admin/invites`, `POST /admin/invites/<id>/revoke` | admin, fresh, invite mode |
| `POST /admin/auto-group/run` | admin, fresh |
| `POST /admin/exceptions/failed/clear` (`uri=` or `all=1`), `POST /admin/exceptions/isrc/clear` (`track=` or `all=1`), `POST /admin/exceptions/isrc/settle` | admin, fresh |
| `GET /advanced/stats` | Advanced |
| removed: `POST /account/invites`, `POST /account/invites/<id>/revoke`, `POST /api/roundtrip/clear-failures`, `POST /api/roundtrip/incomplete-isrc/clear` | — |

A clear naming an unknown uri or track is 404; a POST with neither or both of its arguments is 400.

## 12. Docs and other files

- `CLAUDE.md`'s Codebase Map: `admin.py`; the gate's admin check in `app.py`'s entry; `auth/`'s suspension and admin
  log; `db.py`'s `contribution_off`; `decisions.py` / `artists.py` / `canonical_autogroup.py`'s hidden-row rule;
  `scrobble.py`'s suspended accounts; `roundtrip.py` losing its two clears; templates (`admin_base.html`, the admin
  pages, `advanced_stats.html`, the sidebar's requests line gone).
- Roadmap: AF2's entry, the spec index row, AB2's D17 noted as replaced; **AB4**: invite codes now reshape the
  portal's Invites page, and account deletion can sit beside Suspend there; **AH**: the privacy policy says an admin
  sees each account's email address, activity and request counts, and that admin actions are logged.
- `.claude/flow/for-harvest.md`: suspending an account (checked after every factor so it reveals nothing, the keys
  refused, sign-ins ended) and the admin log, as flow-auth candidates.
- `/srv/fe-pro/`: nothing — no service, unit, bind or account changes.

## 13. Verify's production round

After `deploy/deploy.sh`, with the owner:
1. Sign in; open *Admin* from the account menu; the fresh code is asked; every portal page loads.
2. Make an invite on the portal; sign up a test account with it at a second email address of the owner's (the
   sign-up code arrives by mail). The test account has no Spotify app, so its pages send it to `/settings`.
3. As the test account: `/admin` is a 404; Symr Stats is behind its Advanced switch.
4. As the owner: turn the test account's contributing off (its `/settings` shows the line), then on.
5. Suspend it: its open sign-in is signed out; signing in with the right password and code gives `Failed to sign
   in.`; a wrong password gives the usual message. Unsuspend; it signs in again.
6. The Log page shows every one of those actions. The Round-trip page has no clear controls.
7. From outside the tailnet nothing new answers (the portal is under the same gate).

The test account stays afterwards (deletion is AB4's).

## 14. Tests

- **The gate**: every `Case.admin` route is 404 for a signed-in non-admin, a login redirect / 401 for nobody, 403 for
  a key, a redirect to `/account/fresh` for an admin who isn't fresh (**and for a POST the action did not happen**:
  assert the state is unchanged, not only the status), and answers for a fresh admin and for the dev sign-in. A test
  checks every `/admin` rule in `app.url_map` carries `Case.admin`, so a new admin route can't escape.
- **Suspension**: suspending ends every sign-in; an old cookie is no principal; the account's key is 401; a sign-in
  completing every factor gets `Failed to sign in.` and **no sign-in row is written**; **a wrong password on a
  suspended account gets the ordinary wrong-password answer** (the check must not move before the factors); the
  scrobbler and automatic refresh visit nothing for it (`account_ids`); suspending oneself or an admin is refused with
  nothing written; unsuspend lets a sign-in through.
- **The contribute switch (replaces AB2 D17, "always on")**: with account B inheriting a decision of A's, A's
  contributing off makes B's rebuild no longer apply it, and on applies it again; A's alias decision leaves and
  returns to auto-group's alias input; **a decision A makes while off is hidden, then shared when on**; a hidden
  decision conflicting with a later auto-group run is pruned, so on does not revive it; each toggle bumps
  `shared_version`; A's own groups are unchanged; `/settings` shows the line only while off.
- **Admin log**: each action in §8 writes exactly one row with its slug, target and detail; an invite's row holds no
  link or code.
- **Invites**: `/account` no longer renders the invites block and its two routes are gone; the portal lists every
  maker's open invites and revokes another admin's; outside invite mode the page offers nothing.
- **Exceptions**: clearing one failed uri puts it back in a fixture account's `remaining_uris`; *Clear all* empties
  the list; clearing a `track_isrc_absent` row puts the track back on the ISRC arm; settle marks every catalog track
  with a uri and no ISRC, **including one no account can see**; the two Round-trip routes are gone and its page
  renders no clear control.
- **Auto-group**: *Run now* asks `request_run` (a spy) and logs; the run log renders its rows.
- **Symr Stats**: catalog totals count a track invisible to the account while its own figures don't; contributed and
  inherited read `off` when their switch is; the requests line is on this page with thousands separators and gone
  from the sidebar.
- **Accounts page**: an account with no account file renders `—`, not a 500; counts over 999 carry separators.

## 15. Where the rest of AF went

Nothing of AF is left over: AF1 shipped the Advanced split, AF2 this portal. Account deletion stays AB4's; invite
codes stay AB4's and now reshape §5.3.
