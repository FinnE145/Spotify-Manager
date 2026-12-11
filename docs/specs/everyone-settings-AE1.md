# AE1 — Symr for everyone: generations as a choice, whose playlists count

Step AE1 of `docs/Planning/roadmap.md` (§ *AE — Symr for everyone*). AE was split while planning (owner's call,
2026-12-10): **AE1** is this spec; **AE2** takes automatic library refresh and the looser auto-group, both of
which the roadmap's AE entry listed. Planned 2026-12-10 on `feat/everyone-settings-AE`; AE2 is planned, built
and verified on the same branch with its own spec.

**Estimate.** From the recorded times of the AB steps (accounts and per-account data): implement ran ~25m
(AB1), ~55m + ~30m (AB2, AB2b) and ~10m (AB3) against estimates that were high every time; verify ran ~1h50m,
~1h55m and ~25m. AE1 is wider than AB3 (scoring, generations, ~30 membership read sites, four pages) and adds a
measurement round with a decision in the middle of Implement.
- Implement: ~1h30m–2h30m wall; ~20m of the owner's: running the copy script (§9, one command), and the
  scoring decision (§5.4), which Implement stops for.
- Verify: ~1h30m wall to the merge; ~20m of the owner's: the dev round on the new pages and settings, and
  permission for, then cleaning up after, the one real playlist creation (§7.3).
- After the merge: the owner runs `deploy/deploy.sh` (§10).

## Where the implementation departed (2026-12-11)

Written by Implement. Each item is also fixed in place below where the spec's text still says otherwise
(sections not yet amended are named).

1. **A generation counts every membership its playlist ever held, removed rows included** (owner's call, asked
   mid-Implement). The spec's §3.3 start date and tenure read live rows only, which gave a generation picked from
   an unfollowed playlist no tracks (unfollowing ends every membership). `generation_spans` and the
   `generation_presence` view read `membership`, never `counted_membership`. On the production copy this adds 12 of
   4,726 presence rows and changes no start date, and ordering the 39 generations by start date reproduces
   today's ordinals 1 to 39 exactly (§3.3's check passed).
2. **The pattern matcher is not a regex** (§3.2 says it compiles to one). It is a table walk over the name, so a
   hostile pattern cannot backtrack catastrophically and user text never reaches `re`. Syntax and results are as
   specified.
3. **The production-copy script dumps with the host's Python** (`VACUUM INTO` on a read-only open, as
   `deploy/backup.sh` does), not "through the running container" (§9). Nothing is stopped. If a read-only open of
   the live write-ahead log were to fail it stops with nothing changed; it ran once on 2026-12-11 and copied both
   files.
4. **`backfill.py` imports `scoring`** to read scores for the top-songs buttons (§6). That is a read, not the
   recompute call its no-chaining invariant is about.
5. **The v1 status field `library.generations` is `null`** while generations are off, rather than being omitted
   (§3.6 left it open).
6. **The account pages' navbar has no search box** (§8). Its dropdown draws Spotify covers, which the account
   pages' strict content policy (`img-src 'self' data:`) forbids; widening that policy for a search box was not
   worth it.
7. **The home page's "Problems at a glance" panel went with the four stub pages** it linked to (§8).
8. **The create call is `POST /v1/me/playlists`** (§7.2 named the endpoint family only): see
   `docs/spotify_constraints.md`.
9. **§5.4's measurement ran, the owner chose, and §5.5 records the choice.** The measurement files are
   `docs/everyone-settings-AE1/scoring_measurement.md`, `scoring_exploration.md` and `scoring_findings.md`. The
   chosen formula is a candidate the spec did not list (total weighted plays replacing T, with a baseline bucket
   by playlists held), and it carries a rule the spec did not state (a new account has generations on and no
   generations, so T needs the same no-information rule as M).
10. **The account pages keep their own shell and gain the navbar there** (owner's call at Verify, 2026-12-11).
   §8 said they would render inside the app's `base.html`. Instead `auth/templates/auth/base.html` includes
   the shared `templates/_navbar.html` (and the Bootstrap bundle and `theme.js` it needs) whenever an account
   is signed in, and leaves it out otherwise, so the sign-in pages stay bare. The result is the same navbar
   under the auth layer's strict content policy.
11. **Remove's second click is the generations page's own** (`static/js/generations.js`): §3.5 called it the
   site's existing two-step confirm, but the site has none to share, only per-page ones.
12. **The followed-playlists switch was renamed at Verify** (owner, 2026-12-11): "Other people's playlists count
   as yours" read as something to turn off at once. It is now "All followed playlists contribute to my taste",
   with a popup saying what it changes (§4.1). Behaviour is unchanged.

## 1. What this step is

Symr is built around the owner's own habits. AE finds each one and makes it a setting, a feature flag or
automatic. AE1 does the part that changes what Symr *believes about a library*:

- **Generations become a choice** (§3): a per-account switch, generations picked by hand from any of the
  account's playlists, and the `vXX.Y.Z` rule kept as a suggestion with a pattern the account can change.
- **Whose playlists count** (§4): a per-account switch deciding whether playlists the account neither owns nor
  collaborates on count as its taste. **Off by default, the owner's account included.**
- **The score without generations** (§5): tenure (H's third input) needs a replacement for an account with
  generations off, and the memberships half-value comes from the account's own data. Candidates were
  measured on the owner's real library and four simulated ones; **the owner picked total weighted plays in
  tenure's place** (§5.4, §5.5).
- **The album backfill without generations** (§6): two buttons scoped by score instead.
- **Creating the round-trip playlist for the user** (§7).
- **Navigation** (§8): generations get a real page, the four "coming soon" stubs go, and the account pages get
  the navbar.

**What AE1 does not build.** The onboarding quiz that sets these switches is **AD**'s (onboarding — setup
guides and a walkthrough). AE1 only makes every choice a per-account setting with one writer, editable on
`/settings`, so the quiz can set the same settings later. The owner's flow chart and question wording are kept
in AD's roadmap entry. Finn All, ATG and CI/CL appear nowhere in the running code (every feature built on them
is still a feature idea), so AE1 has nothing to flag for them. The rule that each such feature ships behind its
own setting is written into `docs/Planning/feature_ideas.md`.

**Where the roadmap's AE scope went.** Generation flag, hand-picked generations, scoring without tenure: here.
Automatic library refresh and loosening auto-group: **AE2**. Running auto-group automatically: already shipped
in AB2b (`docs/specs/accounts-AB2.md` §9.5).

## 2. Decisions

| # | Decision | Whose |
|---|---|---|
| D1 | AE split into AE1 (this) and AE2 (automatic refresh, looser auto-group) | owner |
| D2 | Generations default **on** for a new account; AD's quiz sets it from the start, so the default barely matters | owner |
| D3 | With generations off, everything generation-related disappears: the strip, the generations pages, the new-generation prompt, the playlist page's generation view, the generation backfill buttons, and v1's generation surface (§3.6). The data is kept, and turning the switch back on restores everything as it was | owner (disappear); keeping the data is the plan's |
| D4 | Scoring with generations off: candidates (a), (b), (c) of §5.2 are tried; the owner expected (c) but picks after seeing the measurement | owner |
| D5 | The memberships half-value is derived from each account's own data, and the input drops out when it carries no information (§5.3) | owner |
| D6 | Two Liked-Songs-only users are simulated: *likes and unlikes* (only the latest generation's songs) and *always likes* (every generation's songs, deduplicated) | owner |
| D7 | Generations are declared by hand **and** suggested by a name pattern the account can change; the suggestion can be switched off | owner |
| D8 | Generations are ordered by start date; the account can reorder and remove them, the owner's 37 included | owner |
| D9 | The album backfill keeps its generation buttons when generations are on; when they are off it shows two score buttons instead, top 50 and top 200 **songs** (counts to be revisited once their request cost is measured) | owner |
| D10 | `/settings`'s round-trip card gets a "Create it for me" button; AD will later move it into onboarding | owner |
| D11 | Future features built on Finn All, ATG or CI/CL ship behind their own setting | owner |
| D12 | The production copy for measurement (§9) | owner |
| D13 | "Other people's playlists count as yours" switch, default **off**; the owner wants it off for their account too | owner |
| D14 | A collaborative playlist counts as the account's own; no separate switch | owner |
| D15 | With the switch off, other people's playlists drop out **everywhere** a playlist says something about a track (§4.2), not only in the score | owner |
| D16 | Generations get a real, non-dev page; the navbar's stub pages go; the account pages get the navbar | owner |
| D17 | Pattern syntax: `*` any text, `#` a number, `?` any one character | owner |

## 3. Generations

### 3.1 The settings

Three per-account settings, on a new **Generations** card on `/settings`:

- **Generations** (switch): on or off. Default on (D2).
- **Suggest new generations** (switch): whether a pull's new playlists are checked against the pattern. Default
  on. Shown only while generations are on.
- **Pattern** (text): default `v#.#.#`. Shown only while generations are on. Help popover: what `*`, `#` and `?`
  mean.

Each is stored in the account's `meta` and written by one function in `generations.py`, which `/settings`
calls and AD's quiz will call. Changing the switch or removing/adding/reordering a generation recomputes
scores. The switch changes a scoring input and the generations are one (`generation` is already in scoring's
fingerprint). That is a click-and-wait write, so it is synchronous by `docs/specs/async-recompute-N.md` §4.1's rule.

### 3.2 The pattern

`*` matches any run of characters (including none), `#` one or more digits, `?` exactly one character;
everything else matches itself. A pattern matches the **whole** playlist name, ignoring case. It is compiled
to a regular expression by escaping everything else, never by passing the user's text to `re` directly. A
pattern that is empty or longer than 100 characters is refused on save with a message. Today's
`_GENERATION_NAME_RE` (`^v(\d+)\.\d+\.\d+$`) is what `v#.#.#` compiles to, minus the capture: the major number
no longer decides anything (§3.3).

### 3.3 Order: by start date, then by hand

A generation's **ordinal is its position**, 1..n, and is still stored (`generation.ordinal`), as today.
- A generation added by hand or by accepting a suggestion is placed by its **start date**: the earliest live
  `added_at` in its playlist, `generation_spans()`'s existing definition. Every later ordinal shifts up one.
  A playlist with no live memberships has no start date, so it goes last.
- **Reorder** moves one generation up or down one place (two buttons per row), swapping two ordinals.
- **Remove** deletes the row, closes the gap and marks the playlist declined (`snapshot.generation_declined`),
  so the suggestion never offers it again. Adding it back by hand clears the flag.
- Renumbering happens in one transaction. `generation_presence` and everything derived from it read ordinals
  at query time, so nothing materialized goes stale apart from scores, which §3.1 recomputes.

**The owner's 37.** The first 24 were named before the numbering scheme, and from 25 on the ordinal is the
playlist's major number (`scripts/seed_generations.py`). Implement checks on the production copy (§9) that
ordering by start date reproduces today's 1..37 exactly. If it doesn't, Implement stops and shows the owner the
differences. Nothing is renumbered on deploy either way: existing rows keep their ordinals, and date
ordering applies only when a generation is added.

### 3.4 The suggestion

`pending_new_generation()` keeps its contract (one suggestion at a time, declined playlists never offered), with
two changes: a candidate is any non-declined, non-generation playlist whose name matches the account's
pattern, and candidates are offered **oldest start date first**, not lowest major. With suggestion off, or
generations off, it returns None. `confirm_generation()` stops deriving an ordinal from the name and inserts by
§3.3. The confirm banner (`generation_confirm_banner`) still shows on `/dev/snapshot` after a pull, and now also
on `/generations`.

### 3.5 The Generations page

`/generations` and `/generations/tenure` replace `/dev/generations` and `/dev/generations/tenure` (the old paths
are deleted, not redirected, and leave `_DEV_PAGES`). `/generations/confirm` replaces
`/dev/generations/confirm`. `/generations` keeps today's table and adds, per row, up / down / remove buttons,
plus an **Add a generation** control: a select of every playlist in the account that isn't already a
generation, **unfollowed ones included**. Someone who deletes a playlist when they tire of it has the history
of one, which is exactly a generation. The select is sorted by start date, newest first, and labelled with
name and start date. Remove asks for a second click (`static/js/generations.js`). A navbar link
**Generations** appears only while generations are on. Styling stays as plain as today; making it look good is
**G**'s (the visual stats pages, which list "generation info made more accessible and prettier").

### 3.6 Generations off

With the switch off, an account sees no generations anywhere:
- **Pages:** no strip on any entity page, no `?generation=1` view on the playlist page (the parameter is
  ignored, as an unread arg is), no navbar link, and `/generations` and its sub-pages answer 404. No confirm
  banner on `/dev/snapshot`. The album backfill shows §6's score buttons instead of the generation ones.
- **v1:** `/generations`, `/generations/pending` and `/generations/<n>` answer **404 `generations_off`**. The
  `generation` filter and the `generations` / `tenure` sort keys answer **400 `generations_off`**. Detail
  representations omit their `generations` section, and a playlist's `generation` is null. The v1 index
  documents this.
- **Scoring:** §5.
- **Kept:** the `generation` rows, `generation_declined` flags and the three settings. Turning the switch on
  again restores every page and the score inputs exactly.

## 4. Whose playlists count

### 4.1 The setting

**All followed playlists contribute to my taste** (switch, on a new **Library** card on `/settings`): off by
default (D13). Help popover: "When this is on, song membership, scores, and other features will count playlists you follow,
even if they weren't made by you." A playlist
is **the account's own** when its owner is the account's Spotify user (`spotify_app.spotify_user_id`), or it is
collaborative (D14), or it is Liked Songs. It is **someone else's** otherwise.

This needs two new `snapshot` columns, `owner_id` and `collaborative`, filled from the playlist listing every
pull already fetches, so no request is added. Until a playlist's first pull after deploy fills them, its owner
is unknown, and **unknown counts as own**: the switch can't hide a playlist it can't place. The deploy note
(§10) says to run a Refresh after deploying.

### 4.2 Where it applies (D15)

With the switch off, someone else's playlist drops out of **everything that says something about a track
because a playlist holds it**:
- scoring's memberships input, all-time and recent;
- the playlist lists on track, group, album and artist pages (`entities.playlists_for_tracks`, `track_detail`'s
  memberships), and any "in N playlists" count;
- v1's `playlists` sections and `memberships` metric and sort;
- history import's and the round-trip's **"in your library"** counts;
- candidate detection and the canonical pages wherever they read membership to mean "in the library".

It does **not** apply to:
- the playlist itself: its page, its own tracklist (v1's `playlist` filter included, which is that
  tracklist), search, its v1 representation, play contexts that name it;
- the pull, which still reads it (the per-playlist exclude toggle is how to stop that, as today);
- `visibility.py`, which decides what catalog rows the account may see at all. Hiding a playlist's tracks
  from the account would empty that playlist's own page;
- generations: a generation picked by hand counts whoever made it, since picking it is the account's own
  statement.

**Mechanism (internal):** one filtered TEMP view, `counted_membership`, created on every account connection
beside the visibility views, reading the setting. Every read site in the first list switches from `membership`
to it, and the diff, visibility and generation readers keep `membership`. Implement classifies every one of
the ~30 membership read sites (`grep -n "membership" *.py`) into one list or the other, and writes the
classification into the Codebase Map's `db.py` entry, so the next query added has a rule to follow.

## 5. The score without generations

### 5.1 What is fixed

The score keeps its shape (`docs/specs/scoring-H.md`): three saturated inputs (rate R, memberships M, tenure T)
weighted 0.40 / 0.35 / 0.25, shrunk toward a bucket baseline, on one absolute display scale, both horizons.
Whatever is chosen must keep **the same absolute scale**: a song an account loves scores near where a song the
owner loves scores today. Parameters stay module constants (H's rule). What becomes per-account is only a
value **derived from the account's own data** by a constant rule, computed inside `recompute()`, never typed in.

### 5.2 Tenure: three candidates (D4)

- **(a) Drop T.** With generations off, the score is the weighted sum of R and M with their weights rescaled
  to sum to 1 (0.40/0.75, 0.35/0.75). The range is kept by construction, but a song's score moves when the
  switch flips.
- **(b) A generation-free tenure for every account, the owner included:** how long a version has been live in
  any counted playlist (§4): the union of its membership intervals, in days. All-time, its half-value is
  chosen so the owner's distribution of the new T matches today's T at the median. On the recent horizon it is
  the share of the 90-day window covered. This changes the owner's scores, and `docs/scoring/tuning_prototype.py`
  must be re-run with it.
- **(c) (b)'s measure only for accounts with generations off**; generations-on accounts keep today's T.

### 5.3 Memberships: the account's own half-value (D5)

`K_MEM` (all-time, 4.0) and `K_MEM_RECENT` (recent, 1.0) become **derived per account**. The rule is chosen in
the measurement (§5.4), starting from *the median live counted-membership count over versions with at least
one*, scaled so the owner's library yields today's 4.0 and 1.0. When the input carries no information, M drops
out and the weights rescale exactly as (a) does for T. Implement defines "no information" from the
measurement, starting from *fewer than 5% of versions with M ≥ 2*. The Liked-Songs-only users of D6 are the
cases this exists for.

### 5.4 The measurement and the decision

On the production copy (§9), Implement scores **five libraries**:
1. the owner's, as it is;
2. the owner's with generations off;
3. *likes and unlikes*: generations off, memberships replaced by one Liked Songs playlist holding exactly the
   latest generation's tracks (added at the dates they entered that playlist);
4. *always likes*: generations off, one Liked Songs playlist holding every track ever in any generation,
   deduplicated, each added at its first appearance and never removed;
5. the owner's with other people's playlists off (§4), generations on: the owner's own new default.

Plays are the owner's real plays in all five. Each library is scored under (a), (b) and (c), each with the
derived memberships half-value and with today's fixed one. For each, Implement reports a percentile table of
version scores (p10, p25, p50, p75, p90, p99, max) on both horizons, and how many of today's top 100 songs stay
in that library's top 100. The table goes into `docs/everyone-settings-AE1/scoring_measurement.md`. The
measurement script is `docs/everyone-settings-AE1/measure_scoring.py`, committed and run against the copy
only. **Implement stops there and asks the owner which combination ships**; the spec is amended with the
choice and its numbers before the scoring change is written. If the choice changes the owner's scores
((b), or a derived half-value that doesn't land on 4.0), `tuning_prototype.py` is updated to match in the same
step, since it is the scoring algorithm's executable reference.

### 5.5 The decision (owner, 2026-12-11)

Measured on the production copy (`scoring_findings.md` has every table). Against the owner's current scores, with
generations off, all-time: (a) keeps 84 of the top 100 versions but leaves the 20 to 50 band about 13 points off;
(b) is the worst, keeping 60; total weighted plays in T's place with a baseline bucket by playlists held keeps 83,
with the 20 to 50 band about 3 points off and 3.8% of versions moving more than 5 points. On the two Liked-Songs-only
libraries (3 and 4) it keeps 60 and 68 where (a) keeps 32. A formula with every weight fitted gained 2 points of
top-100 retention and nothing else, so the weights stay.

**Shipped:**
- **Generations on and in use** (at least 5% of the account's versions have been in a generation): today's
  formula, untouched. The owner's scores and `tuning_prototype.py` do not change, and `K_MEM` / `K_MEM_RECENT`
  stay 4.0 / 1.0 for such an account (the derived half-value would be 4.0 for the owner anyway).
- **Otherwise** (generations off, or on with fewer than 5% of versions in one, which is every new account):
  - T is replaced by W, the version's total weighted plays on that horizon, saturated with half-value
    `K_PLAYS` = 20 on both horizons. Weights stay 0.40 / 0.35 / 0.25.
  - The baseline bucket is by playlists held: C = held in at least two distinct counted playlists ever, B = held
    in one, A = never held (removed memberships included, as T's own bucket does).
  - The all-time memberships half-value is **derived**: the median live counted-membership count over versions
    that have one, divided by 0.75 (4.0 for the owner). The recent half-value stays 1.0, since that is what the
    measurement used.
  - When fewer than 5% of versions have M of 2 or more, M drops out and the other two weights rescale to sum to 1
    (0.40/0.65 and 0.25/0.65), on both horizons.

The generation-free score is a function of the account's plays and playlists only, so flipping generations off and
on moves an account between the two formulas and nothing else. Known cost, from the measurement: a song the owner
scores 55 to 61 for one generation but has barely played falls about 30 under it, and a song in two ordinary
playlists with a few plays rises about 25.

## 6. The album backfill without generations (D9)

With generations on, `/dev/roundtrip`'s Album backfill box is unchanged. With them off, its two buttons are
**Top 50 songs** and **Top 200 songs**: the account's songs ranked by all-time score (`scoring`'s song tier,
aggregated at query time as everywhere). Their albums are **every album any track of the song is on**. Both
buttons go through `backfill._derive()` with a different album source, so settled/missing arithmetic,
`queued_uris` and the request estimate on each button work exactly as for generations, at zero new cost to
preview. The job's `JobStatus` names which button ran (`top 50` / `top 200` beside today's 7 / 2). The counts
50 and 200 are module constants. Verify records each button's estimated requests on the owner's copy in the
roadmap, so the counts can be revisited (D9).

## 7. Creating the round-trip playlist (D10)

### 7.1 Behaviour

`/settings`'s round-trip card shows **Create it for me** beside the playlist field when the account has a
Spotify connection. One click makes a **private** playlist named `<Play History Loader>` with no tracks, saves
its id as the account's round-trip playlist, and re-renders the card. If one is already set, the button still
shows: creating replaces the setting and never touches the old playlist. A failure shows on the card with
Spotify's status, never silently.

### 7.2 The write path

`roundtrip.py` stays **the only module that writes to the Spotify library**: the creation is
`roundtrip.create_loader(conn)` there. It makes **exactly one request**, a playlist create with `public: false`,
under the existing `playlist-modify-private` scope (no new scope). It must never add, remove or reorder a track,
rename, follow, unfollow or change any other playlist. The round-trip guard (name + owner verified live)
still runs before every round-trip, unchanged; the created playlist passes it by construction. The endpoint is
chosen from Spotify's current Web API reference at Implement time (not from memory, since Spotify has changed
playlist endpoints for development-mode apps), and `docs/spotify_constraints.md` records it.

### 7.3 Measured once, with permission

Nobody has created a playlist through this app. Verify asks the owner before the first real creation (on the
dev server, on the owner's real Spotify account), records the request and result, dated, in
`docs/spotify_constraints.md`, and then the owner deletes the test playlist in Spotify. The suite's fake
reproduces exactly that recorded response.

## 8. Navigation (D16)

- **Navbar:** Audit, Cover Library, Folder Structure and Analytics leave it, and their routes and
  `coming_soon.html` are deleted. Each comes back as a real page when built. Home and Canvas stay; Generations
  joins (§3.5).
- **Account pages get the navbar.** `/account`, `/account/keys`, and the signed-in account steps (password,
  authenticator, passkey) keep `auth/templates/auth/base.html`, which includes the app's navbar
  (`templates/_navbar.html`, shared with `base.html`) whenever an account is signed in. The sign-in, sign-up,
  recovery and reset pages stay bare, since nobody is signed in on them. The pages keep the auth layer's
  response headers (`PAGE_HEADERS`' CSP). So everything the navbar needs must satisfy that CSP: no inline
  script beyond the hashed theme script, nothing off-site (which is why it has no search box there, whose
  dropdown draws Spotify covers). Checked in a browser (no CSP console errors on any account page), not only
  by reading.

## 9. The production copy (D12)

The owner's library lives only in production's files, which `agent` cannot read. One `run-reviewed` script,
`/srv/fe-pro/review/symr-AE1-copy.sh`:
- copies the catalog and the owner's account file with `VACUUM INTO` (consistent while the app runs, WAL
  included), through the running container, into a staging file;
- in the copy, sets `spotify_app`'s sealed columns (client secret, token) to NULL and empties `api_request`,
  keeping `spotify_user_id` (needed by §4);
- never copies `auth.db`, the auth key or `symr.env`;
- moves the result to `/home/agent/symr/data/prod-copy/` (`catalog.db`, `account.db`), owned by `agent`,
  mode 600;
- refuses unless root, checks every path first, and is safe to re-run (it replaces the previous copy).

The copy is **read only by the measurement scripts**, never served by the dev app, never written back. Nothing
goes from it to the server. AE2's auto-group measurement reuses it, and AE2's Verify deletes it. Implement
writes the script, tests what it can as `agent` (`bash -n`, its checks, `VACUUM INTO` and the scrub on a
scratch database), and gives the owner `run-reviewed -s /srv/fe-pro/review/symr-AE1-copy.sh`.

## 10. Deploy

Additive schema only: `snapshot.owner_id`, `snapshot.collaborative`, and new `meta` keys with defaults read in
code (absent = default). No migration script. After `deploy.sh`, the owner runs one **Refresh** so §4's
ownership columns fill. Until then the owner's switch has no effect (§4.1). Scores recompute on their own. If
the owner's ordering check (§3.3) passed, nothing about the owner's generations changes.

## 11. What must never happen

- **A write to any Spotify playlist but a new one `create_loader` just made**, or that the round-trip guard
  verified (the latter as today).
- **A generation or score input changing without a recompute** (the backstop would catch it, but late).
- **One account's settings reaching another's**: every setting lives in the account's own file.
- **Someone else's playlist counted with the switch off** in any read path of §4.2's first list, or a playlist's
  own page losing its tracks because of the switch.
- **The production copy holding a usable secret**, being served, or anything flowing from it to the server.
- **A user's pattern text reaching `re` unescaped.**

## 12. Docs this step changes

`CLAUDE.md`'s Codebase Map (`generations.py`, `scoring.py`, `db.py`'s `counted_membership` rule and the
read-site classification, `backfill.py`, `roundtrip.py`'s second write, `app.py`'s routes, `templates/`);
`docs/specs/generations-B.md`, `scoring-H.md`, `grouping-fixes-backfill-M.md` and `api-Z1.md` get a one-line
pointer here where they are superseded; `docs/spotify_constraints.md` (§7); the roadmap (this spec's row, AE
split into AE1/AE2, AD's quiz notes, the backfill counts); `docs/Planning/feature_ideas.md` (D11).
`/srv/fe-pro/services/symr.md` only if the copy's location is worth a line there (it is agent-local, so
probably not).

## Tests

- **Pattern compilation:** `v#.#.#` matches exactly what `^v\d+\.\d+\.\d+$` matches (case-insensitively), and
  rejects `v37.0`, `xv37.0.0`, `v37.0.0 extra` and `v37.0.0.0`, the existing test's names. `?` is one
  character, not zero, `*` is zero or more, and regex metacharacters in the pattern (`.`, `(`, `[`, `+`) match
  literally. **Replaces** the hard-coded `_GENERATION_NAME_RE`: a test must fail if the account's pattern is
  ignored in favour of `v#.#.#`.
- **Ordering:** a generation added by hand lands at its start-date position and later ordinals shift. Remove
  closes the gap and sets `generation_declined`, and hand-adding clears it. Up/down swap exactly two. **Replaces**
  "ordinal = the name's major number": a fixture whose name numbers and start dates disagree must show the
  date winning.
- **Suggestion:** offered oldest start date first (**replaces** lowest major first), none while suggestion
  or generations are off, an unfollowed playlist offered and pickable.
- **Generations off:** every surface of §3.6 disappears (each page, the strip, the banner, the backfill buttons,
  each v1 status and error code), and switching back on restores the same rows and the same scores as before.
- **Ownership:** own = owner id matches, or collaborative, or Liked Songs, or owner unknown. With the switch
  off, someone else's playlist is absent from scoring's M, the entity pages' playlist lists, v1's
  `memberships` and `playlists`, and "in your library", yet present on its own page, in search and in
  visibility. With the switch on, everything is as today. The fixture must contain a track held **only** by
  someone else's playlist, or every assertion passes with the filter deleted.
- **Scoring:** whichever combination §5.4 picks, asserted against hand-computed values from
  `tuning_prototype.py` (H's existing method). The derived half-value's "no information" branch drops M and
  rescales, with a fixture where every version has M = 1. The test must fail if M is merely zeroed rather than
  dropped, since that lowers every score.
- **Backfill:** with generations off, the top-N buttons' albums are exactly those of the top N songs' tracks
  by score, and their previews equal what the job then queues (the existing `_derive` parity, extended).
- **Round-trip creation:** exactly one request, a create with `public: false`; the setting holds the new id;
  no other playlist request is made (the fake records every call). A failure leaves the old setting intact and
  shows an error. The fake's response is the one recorded in §7.3.
- **Navigation:** the four stub routes are gone (the route catalogue sweep), `/dev/generations*` are gone, the
  account pages render the navbar while the sign-in pages don't, and the account pages still carry the CSP.
- **Settings:** each setting is per account (two accounts, different values, neither leaks), and each write
  that changes a score input recomputes.
