# Symr — Roadmap

**Status: planning, not a spec.** This is the standing, ordered plan of what gets built next. Each lettered step becomes its own `/flow plan` session and its own `docs/specs/<feature>.md`. Nothing here is implementation-ready as written.

**How this doc works.** It's append-only in spirit: finished steps stay, marked ✅ DONE and pointing at the spec that is authoritative for what actually shipped. New work is added as a new lettered step (continue the letters — they're labels, not an order; the order is the diagram below). Anything measured goes under *Verified facts* with the date it was measured, so a later session can trust it or re-measure it deliberately.

**Origin.** It started as the *listening data* roadmap — steps A–J below are that plan, drawn from a July 2026 chat session that analysed the Spotify GDPR extended streaming history against `symr.db` and produced a feature inventory (`symr_analysis_features.md`, not committed). This doc supersedes that inventory: every claim was checked against the real codebase, the real DB, and the live API, and the contradictions resolved. Where the two disagree, **this doc is right**. It is no longer scoped to listening data — later steps can be anything.

---

## Spec index

What each of the indexed specs in `docs/specs/` actually covers, and the code it's
authoritative for — built during P1 (`docs/codebase-health/P1_spec_audit.md`) after tracing a
cross-module question (which spec introduced `jobs.py`'s single-lock design?) through four
files before landing on the answer. This table exists so that question, and ones like it, are
a lookup from now on rather than a re-derivation. `codebase-health-P.md` itself isn't in the
35 — it's the standing approach doc for this step, not an audited spec (see its own §0), which
is why `docs/specs/` holds 36 files against 35 rows.

**Every new spec gets a row here as it is written**, with `no` in the P1 column — that step
postdates the audit. `mutation-sweep-S.md` was missed when it landed and is added back below;
the two counts in this paragraph had also drifted apart (19 and 18) before T reconciled them.

Four predate the lettered steps entirely (Symr's original build-out, before this roadmap
existed); the rest map onto the lettered order above. **P1 audited** tracks
`docs/codebase-health/P1_findings.md` — update as each spec picks up its "Audited" header line.

| spec | scope | primary code | step | P1 audited |
|---|---|---|---|---|
| `snapshot.md` | Original playlist/track pull design — largely superseded, see P1-003 | (superseded — `track-metadata-A.md`, `partial-pulls-J.md`, `entity-pages-K.md` now own this territory) | pre-lettering | no |
| `org-canvas.md` | The drag-and-drop playlist canvas, Symr's first feature | `grouping.py`, `static/js/canvas.js`, `templates/canvas.html` | pre-lettering | no |
| `site-shell.md` | Shared base template + navbar; turned the single-page canvas into a multi-page site | `templates/base.html`, page routes' shell | pre-lettering | no |
| `error-pages.md` | Centralized HTTP error handling — styled page for browsers, JSON for `/api/*` | `app.py` error handlers, `templates/error.html` | pre-lettering | no |
| `canonical-tracks.md` | The four-tier (release→recording→version→song) canonical grouping engine | `canonical.py`, `db.py` (`canonical_group`/`track_group` schema) | pre-lettering | no |
| `canonical-fixes.md` | Two fixes: review-UI losing finer grouping work; `/dev/canonical` load time | `canonical_review.js`, `app.py` (`/dev/canonical`) | pre-lettering | no |
| `track-metadata-A.md` | Full track/album/artist metadata capture (raw JSON + normalized model); playlist exclude flag | `snapshot.py` (parsing/upsert), `db.py` schema | A | partial — see P1-001, P1-002 |
| `detection-artist-model.md` | Reworks `canonical_detect` onto artist ids instead of the comma-joined name string; artist alias model | `canonical_detect.py`, `artists.py`, `db.py` (`artist_alias`) | I | no |
| `play-history-C.md` | GDPR streaming-history export ingestion into `play`, row-hash dedup | `history_import.py` | C | partial — see P1-006 |
| `foreign-roundtrip-D.md` | Resolves played-but-unknown uris into real `track` rows via the scratch-playlist round-trip; introduces `jobs.py`'s single-lock design (§2) | `roundtrip.py`, `jobs.py` | D | partial — see P1-007 |
| `grouping-catch-up-E.md` | Closed the post-D review backlog (810 main + 541 cross-artist candidates) | `canonical_detect.py`, `canonical_autogroup.py` | E | no |
| `generations-B.md` | The `generation` table, tenure derivation, confirm-on-pull for new versions | `generations.py` | B | no |
| `entity-pages-K.md` | Unified song/version/recording/release/track/album/artist/playlist entity pages | `entities.py`, `app.py` entity routes, `templates/entity_*.html` | K | no |
| `scoring-H.md` | The one materialized score (version tier), query-time aggregation for everything else | `scoring.py` | H | no |
| `recent-horizon-scale.md` | Fix to H §7: the 90-day `recent` horizon's own half-values, and tenure as a share of the window's generations. **H stays authoritative** for everything else | `scoring.py` | H (fix) | no |
| `artist-best-k.md` | Change to H §5: an artist is scored on its best `ARTIST_BEST_K` versions, zero-padded to K. **H stays authoritative** for everything else | `scoring.py` | H (change) | no |
| `partial-pulls-J.md` | Resumable/partial playlist pulls (derived work list, no cursor); the API request log | `snapshot.py` (pull logic), `api_log.py` | J | partial — see P1-004, P1-005 |
| `grouping-fixes-backfill-M.md` | Three review-UI bugs (M1/M1b/M1c) + the album-tracklist backfill job | `canonical.py`, `backfill.py`, `entities.py` | M | no |
| `async-recompute-N.md` | Moves `scoring.recompute()` off the request path for queue-driven writes | `scoring.py` (worker/backstop) | N | no |
| `host-on-fe-pro-Q.md` | Symr on `fe-pro`: Docker + waitress behind a tailnet-only reverse proxy (`tailscale serve`; Caddy on `symr.fmje.dev` since 2026-09-15), graceful shutdown, nightly backups, bootstrap/deploy | `serve.py`, `deploy/`, `config.py`, `jobs.drain()` | Q | no |
| `scrobbling-R.md` | Polls recently-played into `play` as non-authoritative scrobbles, superseded by the export; ISRC upgrade path | `scrobble.py`, `roundtrip.py`, `history_import.py`, `serve.py` | R | no |
| `mutation-sweep-S.md` | Whole-codebase mutation sweep: the operator sets, the five-way classification, the delegated-triage gate. **`docs/codebase-health/S_sweep.md` is what actually happened** | `scripts/mutation/` | S | no |
| `small-fixes-T.md` | Four papercuts: the `localhost`/`127.0.0.1` OAuth state mismatch, combined request estimates on `/dev/roundtrip`, the review queue's chip palette, the done screen's exit | `app.py` (OAuth), `config.py`, `backfill.py`, `roundtrip.py`, `canonical_review.js` | T | no |
| `better-search-L.md` | Two-stage fuzzy matcher (trigram prefilter → token coverage), cross-type ranking, the navbar dropdown | `search.py`, `app.py` (`/search`, `/api/search*`), `templates/search.html`, `static/js/search.js` | L | no |
| `better-search-L2.md` | The matcher's relevance formula: the `FUZZY_FLOOR` gate, per-query-token coverage, and album search-result dedupe. **Supersedes L §4.4/§4.6/§10.1.** Its spec says "no template change"; Verify added three on request — the page's own search box removed, artist credits in Most Relevant, and `cover_cell` | `search.py`, `templates/_macros.html` + the five `_search_*` fragments, `templates/base.html`, `static/css/style.css` | L2 | no |
| `ui-framework-W.md` | Bootstrap 5.3.8 as the design system: vendoring, the three-state theme, the per-page conversion briefs (§9), and the site copy pass absorbed from **V**. Written page-by-page as the work lands, so §9 is a record rather than a plan | `templates/` (all of them), `static/css/style.css`, `static/js/theme.js`, `static/{css,js}/vendor/` | W | no |
| `cross-site-writes.md` | Refuses state-changing requests another site's page makes Finn's browser send (Go 1.25's `CrossOriginProtection`: `Sec-Fetch-Site`, then a scheme-blind `Origin`/`Host` match); the gap Q §12's reachability argument left open | `app.py` (`reject_cross_origin_writes`, the second `before_request` hook) | standalone | no |
| `api-Z1.md` | The v1 JSON API: entities, search, filterable/sortable lists for every type (Y's query engine), generations, plays + timeline, status; three DB-only writes; no Spotify spend unless `spotify_request=1` | `api.py` (the `api` Blueprint), `resources.py` | Z1 | no |
| `play-context-AC.md` | Records each scrobbled play's context (playlist/album/artist/Liked Songs it was played from), carries it onto the export row that supersedes the scrobble, fetches names for unknown contexts in the poll, and serves "plays from here" on pages and through v1 (`/api/v1/contexts`) | `play_context.py`, `scrobble.py`, `history_import.py`, `resources.py`, `api.py` | AC | no |
| `home-new-look-F.md` | The new look on every page (tokens, fonts, logo, icons, light/dark/auto), the navbar with banners and the bell, home's hero and 18 fixed cards with hovers and partial states, cover colours, a time zone per account, and the 30-second rule for play counts on the site and in v1 | `listening.py`, `home_data.py`, `home_view.py`, `cover_colours.py`, `covers.py`, `templates/home/`, `static/css/tokens.css`, `suggestions.py`, `setup.py`, `play_context.py`, `resources.py` | F | no |
| `home-rest-G1.md` | The rest of home: rotating cards and their daily swap at 5 am, the card menu, drag, hidden cards, both spotlights with ridgelines, the visual of the week (its files, queue and weeks), curiosity generators, *Request a visual* | `home_layout.py`, `curiosities.py`, `visuals.py`, `visuals/`, `home_data.py`, `home_view.py`, `static/js/home_cards.js` (G1a built; G1b and G1c planned) | G1 (a, b, c) | no |
| `everyone-settings-AE1.md` | Generations as a per-account choice (switch, hand-picked and reordered, suggested by a `*`/`#`/`?` name pattern, their own `/generations` page, gone everywhere when off), "all followed playlists contribute to my taste" (off by default; own = owned, collaborative or Liked Songs) applied to every read that says something about a track, the score without tenure and with an account-derived memberships half-value (measured on a production copy, owner's pick), score-scoped album backfill, creating the round-trip playlist, stub pages gone and the navbar on the account pages | `generations.py`, `scoring.py`, `db.py`, `backfill.py`, `roundtrip.py`, `snapshot.py`, `resources.py`, `api.py`, `entities.py`, `app.py`, `templates/` | AE1 | no |
| `everyone-settings-AE2.md` | Automatic library refresh per account (Default 12h with an adaptive skip over 150 requests a day, fixed intervals, Off; production-only; retries a busy slot; waits for the first pull), flash notices in both page shells replacing `/settings`' query strings plus standing refresh banners, auto-group as certain (today's rule, 5s tolerance, case-blind ISRC) and guessed (the queue's pre-fill plus three fixes, applied by default, still in the queue, beaten by any hand decision), and `migrate_ae2`, the owner's one-time account update (which keeps every decision that only keeps tracks apart) | `autorefresh.py`, `snapshot.py`, `serve.py`, `canonical_detect.py`, `canonical_autogroup.py`, `decisions.py`, `db.py`, `migrate_ae2.py`, `app.py`, `templates/` | AE2 | no |
| `admin-portal-AF2.md` | The admin portal at `/admin` for accounts with the admin flag, every page behind the fresh second factor: the accounts list and a page per account with Suspend and the contribute switch (off hides its shared decisions, on brings all back), invites moved off `/account`, auto-group's Run now and run log, the catalog exception lists moved off Round-trip, the admin log; the Advanced Symr Stats page | `admin.py`, `app.py`, `auth/` (`store.py`, `gate.py`, `flows.py`, `api_keys.py`), `db.py`, `decisions.py`, `artists.py`, `canonical_autogroup.py`, `scrobble.py`, `roundtrip.py`, `templates/` | AF2 | no |
| `onboarding-AD1.md` | Sign-up as one-decision slides (Premium first, nothing stored before the privacy page is agreed to) and the required setup flow after it: the streaming-history export and its upload, the Spotify app guide with simplified illustrations, then the quiz, the round-trip playlist and the playlists picked while the first pull runs, which is waited on last with a progress bar; the Streaming history and second factor home cards, the re-request interval, the Errors admin page and Report a problem | `setup.py`, `setup_reopen.py`, `problems.py`, `app.py`, `auth/` (`signup.py`, `store.py`), `suggestions.py`, `db.py`, `templates/setup/` | AD1 | no |
| `advanced-mode-AF1.md` | Advanced options: the seven `/dev` pages split into four normal pages (Playlists, Plays, Grouping and Aliases, Data Import) and five Advanced pages in a sidebar layout behind a per-account switch that 404s them; the home page's suggestions queue with dismissals; the round-trip started automatically in production after each completed pull and after an import; v1's playlist `last_changed` sort | `app.py`, `suggestions.py`, `roundtrip.py`, `autorefresh.py`, `jobs.py`, `db.py`, `resources.py`, `api.py`, `templates/` | AF1 | no |
| `accounts-AB3.md` | Per-account v1 API keys: v1 leaves the gate's allowlist and needs a key (`Authorization: Bearer symr_…`) or a signed-in cookie, a key reaches only v1 and acts as its own account, read-only or read-and-write plus a separate Spotify-requests switch, made on `/account/keys` behind the fresh second factor; AB2's "v1 acts as the admin" removed | `auth/` (`api_keys.py`, `gate.py`), `app.py` (`_request_account`), `api.py` | AB3 | no |
| `accounts-AB2.md` | Per-account data on a shared catalog: one catalog file plus one SQLite file per account, the owner's library migrated into the owner's account, per-account Spotify app/token/request log/round-trip playlist/scrobbler/job slot, `/settings`, admin-only invites, v1 acting as the admin until AB3, and each account seeing only the catalog its own data reaches. **AB2b**, same spec: grouping and artist aliases shared between accounts (own decisions win, then auto-group, then others' hand decisions oldest first) and auto-group run by the server | `db.py`, `visibility.py`, `decisions.py`, `migrate_accounts.py`, `spotify_client.py`, `jobs.py`, `scoring.py`, `search.py`, `scrobble.py`, `api_log.py`, `roundtrip.py`, `backfill.py`, `canonical.py`, `canonical_autogroup.py`, `artists.py`, `entities.py`, `app.py`, `auth/`, `deploy/` | AB2 | no |
| `accounts-AB1.md` | Accounts and sign-in: flow-auth's standard code ported (owner sign-up, password + TOTP/emailed codes, passkeys, recovery codes, 40-day sign-ins, the gate over every route), the Spotify sign-in moved behind it to `/spotify/login`, the gate's origin check replacing `cross-site-writes.md`'s hook, v1 left open until AB3 | `auth/`, `app.py` (hooks, `/health`, `/spotify/login`), `config.py`, `templates/base.html` (account menu), `deploy/` | AB1 | no |

---

## Verified facts

Everything in this section was measured for the listening-data steps (A–J). Later steps should add their own subsections rather than assume these still hold.

Measured in July 2026, **re-measured 2026-08-03** during C's planning session (after A and I landed, and against the real export rather than the earlier analysis). Don't re-derive it; don't trust a number that contradicts it without re-measuring.

### DB / library state

Re-measured 2026-08-03.

| | |
|---|---|
| Playlists | 151 (143 pullable, 7 excluded — permanently 403 on item reads) |
| Tracks | 3,611 |
| Memberships | 12,513 (5 with `removed_at`) |
| Tracks missing ISRC | **0** |
| Memberships missing `added_at` | **0** |
| Last full pull | 2026-08-03 |

> **Superseded for anything current — re-measured 2026-08-14 during H's planning.** The
> library has grown to **9,949 tracks / 6,214 albums / 4,108 artists / 153 playlists / 37
> generations**, plays run to 2026-08-06 and **100% of them now resolve** to a track (D's
> foreign-uri problem is closed). Only 3,633 tracks have a live membership — 6,297 were
> played and never added. The full current figures live in `docs/specs/scoring-H.md` §2;
> the 2026-08-03 table above is kept as the record of what was true then.

**Canonical grouping is complete for the current library.** 288 candidate groups have been produced and *all* reviewed (`candidate_groups()` and `cross_artist_groups()` both return 0). That yielded 106 multi-track version groups covering 221 tracks, and 461 reviewed pairs. The low coverage is not an unworked queue — it's the true answer for the tracks Symr can currently see.

**A full snapshot pull cost 232 requests** as measured in July: 3 for the playlist list (150/50), 222 for playlist items (`ceil(track_count/100)` summed over 143 playlists), 7 wasted on the playlists that 403. A's exclude flag has since landed and removes the wasted 7. Not re-measured in August — the item-page count drifts with the library.

### Streaming history export

**Thirteen** JSON files, 69 MB, **2020-02-12 → 2026-06-30** — nine `Streaming_History_Audio_*.json` **and four `Streaming_History_Video_*.json`**, the latter missed by the original count. The 23 keys are identical in every file, audio and video alike, across all seven years.

Re-measured 2026-08-03 over all 13 files, against the 3,611-track DB.

| | |
|---|---|
| Rows, all files | 90,662 |
| Rows with a track URI | 90,351 (89,858 audio + **493 video**) |
| Rows discarded | 311 — 310 podcast episodes, 1 with neither track nor episode URI |
| Rows stored after dedup | 90,338 (13 byte-identical duplicates collapsed) |
| Distinct track URIs | 8,908 — **all** `spotify:track:`, no local files |
| In library | 2,820 |
| Foreign (never in any playlist) | 6,088 |
| Plays on in-library URIs | 76,399 (**84.6%**) |
| Library tracks never played | 791 |
| Avg play-row JSON | 715 bytes |

**The video files hold real track plays, not podcasts.** 493 of their 501 rows carry a `spotify_track_uri` (music videos — Spotify autoplays video versions on mobile), 7 are podcast episodes, 1 is neither. **None of the 493 appear in the audio files**, so ignoring those files loses real plays. They contribute 128 URIs the audio files never mention.

**`offline_timestamp` has mixed units in the same column** — 73,656 values seconds-scale, 852 milliseconds-scale. Anything treating it as one unit is wrong by 1000× on part of the data.

**New foreign URIs arrive slowly** — this is what makes the round-trip cheap to keep:

| Window | New foreign URIs never seen before | Add-requests |
|---|---:|---:|
| 1 month | 91 | 1 |
| 3 months | 254 | 3 |
| 6 months | 566 | 6 |
| 12 months | 1,243 | 13 |

**Foreign URIs are mostly a genuine long tail, not rare editions of known songs.** Normalized title+artist matching against the library. Both this table and the arrival table above are the **July 2026 audio-only** measurements, not re-run in August — they exclude the 127 video-only foreign URIs, which is under 2% and moves no conclusion here.

| Foreign URI plays | URIs | Name-match a library song |
|---|---:|---:|
| exactly 1 | 3,871 | 282 (7.3%) |
| 2 | 949 | 106 (11.2%) |
| 3–4 | 640 | 111 (17.3%) |
| 5–9 | 344 | 104 (30.2%) |
| 10+ | 162 | 113 (**69.8%**) |
| **total** | **5,966** | **716 (12.0%)** — 31.1% of foreign plays |

So high-play foreign URIs really are alternate ids of owned songs; the 1-play tail really is radio and autoplay. Both get imported anyway (feature D), because the cost difference is 6 requests.

**Connection metadata is richer than expected.** `conn_country` alone supports location features with no IP geolocation:

| CA | US | CR | BS | IT | GT | MX |
|---:|---:|---:|---:|---:|---:|---:|
| 88,524 | 807 | 337 | 268 | 194 | 26 | 5 |

Also present: `incognito_mode` (7,801 plays true), `offline` (4,407), `offline_timestamp`, `platform` (messy — `ios`, `windows`, `not_applicable`, plus full OS strings), `shuffle`, `skipped`, `reason_start`, `reason_end`, `ip_addr` (2,133 distinct).

**Re-requesting the export:** no documented frequency cap; up to 30 days quoted, usually 5–14 in practice, one open request at a time. Community-sourced, not official.

### API capability — what Symr can and cannot ever have

Probed directly (see `docs/spotify_constraints.md` for the full record):

| Endpoint | Result |
|---|---|
| `GET /v1/tracks/{id}`, `GET /v1/playlists/{id}/items` | **work** |
| `GET /v1/tracks?ids=`, `/v1/artists?ids=`, `/v1/albums?ids=`, `/v1/audio-features`, `/v1/artists/{id}/related-artists` | **403** |

Consequences that shape everything below:

- **The track object is the complete and final universe of Spotify metadata.** There is no follow-up pull to plan for. Capture it whole.
- No artist genres, followers, or popularity. **Monthly listeners is not in the Web API at all**, quota irrelevant. ~~No artist images~~ — **corrected by K**: only the *bulk* `/v1/artists?ids=` 403s; `GET /v1/artists/{id}` works and returns images, which the artist page now fetches one-per-first-view. `GET /v1/albums/{id}` likewise works and carries the tracklist inline. See `docs/spotify_constraints.md`.
- No album label or genres. (Copyrights do come back on the singular album endpoint; nothing wants them yet.)
- **No audio features** — tempo, key, energy, valence, danceability are all gone (2024-11-27 deprecation).
- `popularity` and `preview_url` are dead (0/3,589 populated; `preview_url` isn't even a key in the response). **No audio access of any kind**, so no locally-computed features and no audio-trained classifier.

Track object is ~1,756 bytes and carries, beyond what `track` stores today: **artist ids** (on both `artists` and `album.artists`), `release_date` + precision, `album_type`, `track_number`, `disc_number`, `total_tracks`, `linked_from`, `is_playable`.

### The v1 API's whole-type list cost (measured 2026-10-23, Z1's Verify)

Every unfiltered `GET /api/v1/<type>` on every sort key runs **under 500ms** against the real
library (13.6k tracks, ~12k songs, 6.3k albums, 4.4k artists, 94k plays). The slowest is artists
sorted by plays (~390ms); tracks and the four group tiers take 30–160ms. The per-type table is in
`docs/specs/api-Z1.md` §7.5. It is the baseline for Y's page loads, and for anything that adds a
sort key or a metric.

---

## Order

```
A (capture) ──► I (detection on the artist model) ──► C (ingest) ──► D (round-trip)
   DONE              DONE                              DONE           DONE

  ──► E (grouping catch-up) ──► B (generations) ──► K (entity pages) ──► H (scoring)
      DONE                      DONE                DONE                DONE
  ──► M (grouping fix + album backfill) ──► N (async score recompute) ──► J (partial pulls)
      DONE                                  DONE                          DONE

  ──► P (codebase health — P1 spec audit ▸ P2 tests ▸ P3 refactor)
                           DONE            DONE       DONE
  ──► Q (host on fe-pro) ──► O (request budgets) ──► R (scrobbling) ──► S (mutation sweep) ──► T (small fixes)
      DONE                                           DONE               DONE                   DONE
  ──► L (search) ──► L2 (search ranking, round two) ──► F/G (now F, G and G2, below)
      DONE               DONE

  ──► W (UI clean-up: adopt a CSS framework — V's site writing clean-up folded in) ✅
  ──► Z1 (the v1 JSON API — entities, search, lists, generations, plays) ✅
  ──► AC (play context — what each scrobbled play was played from) ✅
  ──► AB1 (accounts + login — the Switchyard port) ✅
  ──► AB2 (per-account data, shared catalog; per-account Spotify app, usage, round-trip playlist) ✅
  ──► AB3 (per-account v1 API keys — Switchyard's machine tokens) ✅
  ──► AE1 (Symr for everyone — generations as a choice, whose playlists count, scoring without tenure) ✅
  ──► AE2 (Symr for everyone — automatic library refresh, a looser auto-group) ✅
  ──► AF1 (Advanced options — the everyday dev tools become real pages, the rest behind a per-account switch) ✅
  ──► AF2 (the admin portal — catalog-wide controls) ✅
  ──► AD1 (onboarding — setup guides, the setup quiz, the first pull; plain Bootstrap) ✅
  ──► F (the new look, the navbar, home's fixed cards and the data under them) ✅
  ──► G1 (home's rotating cards, spotlights, curiosities and daily layout: G1a ✅, then G1b and G1c, the other 39 cards)
  ──► AJ (subpages — what each home card opens, period totals, rankings, the country map)
  ──► G2 (the other pages' layouts, and leaving Bootstrap — setting the tone AD2's walkthrough follows; then motion,
          the whole site's animations)
  ──► AD2 (onboarding — the walkthrough of the site)
  ──► AH (legal pages — privacy policy, cookies, terms; written and linked)
  ──► AB4 (go public — invite-only, hardening; last of the AB chain by construction)
  ──► Y (entity browser — the browse UI over Z1's list endpoints)
  ──► Z2 (convert existing pages onto the API where incremental loading helps)
  ──► X (table standardisation — one way to render a table of entities)
  ──► AA (the MCP server, reachable from claude.ai — OAuth on AB1's accounts)
  ──► AG (emailed weekly/monthly listening reports, opt-in — some time after AB4)

  ──► U (extras: songdoku)
```

**P is three parts on one branch, not a normal step.** It is specced, but its entry point
(`docs/specs/codebase-health-P.md`) is a standing *approach* document rather than a contract —
read its §0 before treating it like any other spec. Each part merges into `main` on its own.

**A, I, C, D, E, B, K, H, M, N, J, P, Q, R, S, T, L, L2, W, Z1, AC, AB1, AB2, AB3, AE1, AE2, AF1, AF2, AD1, F and G1a (the first third of G1) have landed** — P in all three of
its parts, verified and merged 2026-08-22; Q verified and merged 2026-08-23; R verified and merged
2026-08-24; S verified and merged 2026-08-28; T verified and merged 2026-08-28; L verified and
merged 2026-08-29; L2 verified and merged 2026-08-30, closing the `L2_handoff.md` follow-up L
left; W (with V folded in) verified and merged 2026-09-15; Z1 verified and merged 2026-10-23; AC planned,
built, verified and merged in one session 2026-12-01; AB1 verified and merged 2026-12-09; AB2
(with AB2b) verified and merged 2026-12-10; AB3 verified and merged 2026-12-10; AE1 verified and merged
2026-12-11; AE2 verified and merged 2026-12-11 (local); AF1 verified and merged 2026-12-11 (local); AF2 verified and merged 2026-12-12 (local); AD1 verified and merged 2026-12-14 (local); F verified and merged 2026-12-29; G1a verified and merged 2027-01-02. Their
sections below are marked, and each points at the spec that is authoritative for what actually
shipped — read the spec, not the summary here, before touching any of them.

**`score` is now available to everything downstream** → `docs/specs/scoring-H.md`. Anything
below that wants a ranking should read it rather than inventing one, and anything that
would *consume* a stored score inherits H §10's discipline: the parameters are module
constants, and changing one means recomputing everything that depends on them.

**M sits after H** because H is correct without it and improves automatically as coverage
grows — M is not a prerequisite for scoring, it just raises the ceiling.

New steps that aren't part of the listening-data chain slot into this order
explicitly when they're added — don't leave them dangling off the end.

**N sat right after M by priority, not dependency.** Finn asked for it next while M was
still in flight; it had no technical dependency on M, J, or anything else here.

**Q is gated on nothing** — no step below depends on it and it depends on none of them. It sits
where it does because it is the gate for **R**, which needs a process that is always up, and
because it is actionable today where O is still waiting on evidence.

**R sits after O by decision, not dependency.** It would work fine before it. But R is the first
thing Symr would ever spend quota on *recurring*, on a schedule, with nobody watching — so it goes
behind the step whose whole job is making that spend visible. Finn's call, 2026-08-22, made after
doing the arithmetic in R's section below and finding it was affordable rather than assuming it
wasn't.

**S sits a few steps out on purpose, and the delay is the point.** A whole-codebase mutation
sweep run the week after P would only re-measure what P had just finished measuring. Run after Q,
O and R, it also covers three steps' worth of *new* code — and, more to the point, it is the only
instrument that would show later sessions quietly dropping the standard P set, which is the
failure mode a big testing investment actually has. Finn's call, 2026-08-23, when the bounded
version landed.

**O is gated on data, not code.** It follows J because J ships the `api_request` log, but the
wait is for that log to *catch a real lockout* — until it has, there is no measured ceiling to
budget against and O has nothing to display. Time spent on other steps is not time O is
blocked by; it is time the log is collecting.

**T sits after S — placed after whichever of R/S is later, per Finn's call 2026-08-24, made
when the first of its four items (the OAuth bug) surfaced during R's implementation.** No
technical dependency on either R or S; it's simply positioned past both rather than jumping the
queue.

**L was taken ahead of F/G and O, 2026-08-29 — Finn's call, made by invoking `/symr-plan L`.**
The block above had `F/G ──► L`. There is no dependency in either direction: F/G and O are not
prerequisites for search, and search is not one for them. O in particular is still gated on data
rather than work — it waits for the `api_request` log to catch a real lockout — so time spent on L
is not time O is blocked by. Recorded here rather than silently reordering the diagram.

**Z1 sits directly after W, ahead of Y — Finn's call, 2026-09-29, when he added it.** Y was next
and was about to be planned. The API goes first because Y's whole query engine (filters, multi-key
sort, pagination over every entity type) is exactly what the API's list endpoints are. Building it
once, as the API, lets Y shrink to the UI over it rather than build that engine as page code that Z2
would then have to move. **Z2 follows Y** because Y is built API-first from the start and needs no
conversion; Z2 converts the pages that predate the API. **X follows Z2**, since its tables will
render from API data. **AB and AA sit after X**, Finn's call: the desk dashboard project that will
use the API runs on `fe-pro` inside the tailnet, so nothing reachable from outside is needed yet.

**AC sits directly after Z1, ahead of Y — Finn's call, 2026-12-01, when he added it.** It came out
of planning a desk-dashboard button: the dashboard wants "my most recently played playlists", and
measuring the existing sorts on production showed no current metric means that. Every day it
waits is a day of context history that can never be recovered, since the export carries none.

**The AB chain, AE, AF and AD jump Y, Z2 and X — Finn's call, 2026-12-08, when AB was split.**
The goal changed: Symr is to be usable by a few close friends and family, publicly reachable but
invite-only, by end of December 2026 or end of January 2027. Nothing in Y, Z2 or X is needed for
that, and all of the AB chain is. **AB4 comes after AE and AF** because going public is the moment
someone else actually uses the site, and the site should be the generalised one by then; it must
in any case come after AB2. **AA keeps its place after X** — it was only ever placed after AB, and
no part of the new goal needs it; move it up if that changes.

**F/G and AD move ahead of AB4 — Finn's call, 2026-12-08, the same day.** The order is now
AF ──► F/G ──► AD ──► AB4. The site should be finished and usable at the moment it goes public,
and the stats pages are a large part of what someone else would actually come to Symr for, so
what they show should be settled before anyone sees it. AD moves with them because it documents
the pages F/G builds; written before F/G it would describe a site about to change. AB4 is now the
last step before release.

**F/G is three steps, F, G and G2 — Finn's call, 2026-12-09, during AB1's plan.** F/G had never
said which half was which. **F** is the data: the totals, top lists, rollups and measures (such as
"winning clearly") that the stats pages need. **G** is a blanket UI step: the stats pages and charts
over F's data, and the site-wide UI around them (the navbar, the page shell), which most of the site
will need redoing for anyway — AB1's account menu goes into today's navbar knowing G redoes it.
**G2** is the UI clean-up of what isn't stats (the canvas page, the dev pages, and the like), and is
where the site's tone for AD's walkthrough is set: G2 designs with that walkthrough in mind, and AD
still writes it. The order is AF ──► F ──► G ──► G2 ──► AD.

**F and G were redrawn, and AJ added — the owner's call, 2026-12-22, while planning F.** The home page was designed in
full outside the repo (the "handoff": `~/symr-handoff` on fe-pro, private), so "data first, pages second" stopped
being the useful cut: data is easiest to check with a card showing it. **F** is now the look, the navbar, home's fixed
cards and their data; **G** the rest of home; **AJ** (new) the subpages, which take everything F and G used to list
that home does not show; **G2** the other pages. AJ's place before G2 is provisional: neither is designed. (The label
AI is skipped because it reads as the word.)

**AH sits between AD and AB4 — Finn's call, 2026-12-08.** (Since AD's split, between AD2 and AB4.) Nobody outside Finn signs up before
AB4, and nobody should be able to sign up without a privacy policy and terms to agree to.

**AG sits after AA, some time after release — Finn's call, 2026-12-08.** Nothing about going public
needs it; it needs AB1's email sender and F's stats to exist first.

**AF and AD split, and AD1 jumps F, G and G2 — the owner's call, 2026-12-12, while planning AF1.** AF became
AF1 (the dev pages split into real pages and an Advanced switch) and AF2 (the admin portal), in that order. AD
became AD1 (the setup guides, the setup quiz, the first pull, the round-trip playlist button, the scrobbler choice)
and AD2 (the walkthrough of the site). **AD1 comes straight after AF2**, ahead of F: onboarding has grown enough to
be decided on its own, so it is built with plain Bootstrap and does not wait for G2's styling ("enough to decide with
that flow without also deciding UI styling"). **AD2 stays after G2**, since the walkthrough documents pages F, G and
G2 change. The order is now AF1 ──► AF2 ──► AD1 ──► F ──► G ──► G2 ──► AD2 ──► AH ──► AB4.

**Labels after Z are two letters: AA, AB, …** (Finn's call, 2026-09-29, when Z ran out). They are
labels, not an order, like every letter above: AB, authentication, sits **before** AA, the MCP
server, because the MCP must be reachable from claude.ai, which trips Q §12.

**Y sits directly after W, ahead of X — Finn's call, 2026-09-15, when he added it.** X had been
next; Y jumps it. The two are entangled either way: a browser whose whole point is sorting and
column control is the biggest customer the one table renderer X builds would have, and it needs two
things no current page does — a sort that survives pagination and a secondary sort key. Going first
means Y builds the first such table and X generalises from it rather than the reverse, so Y should
build it in the shape X will want to keep (see Y's section) and X's plan should read Y's spec
before deciding how header clicks work anywhere. It goes ahead of O (still gated on data) and F/G
(deferred) by the same logic L did.

**U sits at the very end, on its own branch, by decision, 2026-08-24.** No dependency on
anything above — it's a toy feature, not library management, and Finn asked for it to sit last
rather than be slotted in among the more load-bearing steps.

B is deliberately late **not** because it's low value — it's the cheapest high-value slice — but because it needs **zero Spotify requests**. It's the work to pick up on a day the API budget is already spent. **I** has the same property.

J sits after H for the same reason in reverse: **everything from E through H needs
zero Spotify requests**, so none of it is blocked by the quota problem J solves. J
becomes urgent when the next full pull is due, not before.

---

## A — Track metadata capture + re-pull ✅ DONE

**Specced → `docs/specs/track-metadata-A.md`.** That spec is authoritative; the summary below is the shape, not the detail.

Read-only. Prerequisite for everything. The one pass that has to be right, because there is no second source.

- **Store the raw track JSON** alongside parsed columns (~17 MB at full scale). This permanently retires "we'll need another pull for a field we didn't think of."
- Parse artist ids into a proper `artist` table, plus **`track_artist` and `album_artist` join tables**. Planning settled on a real `album` table rather than a credit flag on one join: album credits then live once per album, and a featured artist is "in `track_artist`, not in `album_artist`" — structural, not string-matched.
- Album-level fields (`release_date` + precision, `album_type`, `total_tracks`) land on `album`; `track_number`, `disc_number`, `linked_from`, `is_playable`, `uri` stay on `track`.
- **Playlist exclude flag** + snapshot-UI toggle, with a bulk "exclude what just failed" button in the post-pull error list. Exclusion means "don't re-read", never "forget existing rows". The same flag later covers the round-trip's temp playlist.
- Drop `popularity` / `preview_url` outright, and `album_name` / `album_image_url` in favour of an `album` join.
- Then **one full re-pull, ~225 requests.**

**Size:** contained. `_parse_track_item` and `_upsert_track` in `snapshot.py` gain fields; `db.py` gains four tables and a one-time `track` rebuild; the exclude flag is one column plus an endpoint and a bit of UI. Roughly one implement session, and the pull itself runs in minutes.

**Measured:** only **1** track in the library is unreachable by a full pull, so no mop-up pass is needed after it.

**Trap:** never edit a `.py` file while a pull is running — the Flask reloader truncates it silently.

## I — Detection on the artist model ✅ DONE

**Specced → `docs/specs/detection-artist-model.md`.** That spec is authoritative; the summary below is the shape, not the detail.

Rework `canonical_detect.py` to match on the **artist ids** A captures (`track_artist` / `album_artist`) instead of the comma-joined `track.artists` string. Needs **no play history and effectively no Spotify requests** — like B, it's work for a day the API budget is already spent.

**Why it sits here and not later.** Right now there is a fully-reviewed grouping baseline: 288 candidate groups all decided, yielding 106 version groups over 221 tracks and 461 reviewed pairs, across 3,589 tracks. That baseline is what makes the rework *checkable* — the new detection output can be diffed against known-good and the difference attributed. After D the library roughly triples with a foreign set skewed toward alternate editions, and there is no baseline left to diff against.

Also unlocks the featured-artist question structurally: an artist credited on the track but not on its album is a feature, readable as `track_artist` minus `album_artist` rather than string-matching "feat." out of a title.

**Scope.** Bigger than "swap the match key" — matching on ids drags in three things that turn out to be prerequisites, not extras:

- **An artist identity model.** Spotify issues more than one id for the same artist, so an id match splits pairs the name match correctly merged. Needs a sparse `artist_alias` table, a `reviewed_artist_pair` companion, and a small curation page to decide them. Without it the rework is a regression. Everything artist-level downstream — H's rollups above all — must resolve through it rather than grouping on the raw id.
- **`track.artists` becomes write-only.** Once matching is on ids, the comma-joined string is the only thing still splitting `Tyler, The Creator` into two artists, so display and search have to move onto the join too. That means a rendered-artist read path in SQL (primaries, then a `feat.` clause), which every later page inherits instead of re-deriving.
- **A metadata backfill.** A track that leaves every playlist between pulls freezes at whatever the last pull captured, because pulls only ever see tracks currently in a playlist — so it never gains its artist credits. One track today, but structural, and D's round-trip will make it routine. Needs a per-track re-fetch action; folding a live request counter into the snapshot UI while there is cheap.

Deciding what to do with the resulting diff over the existing 288 groups stays a separate call, made once the diff is visible.

**Expect the cost to land in the read path, not the rework.** Resolving aliases and deriving primary/featured per track is several joins deep over every credit; done naively it is slow enough to be unusable on the group-heavy pages, and the shape that fixes it is not the obvious one. Budget time for measuring rather than assuming.

> Not to be confused with the mechanical album-column swap inside A: A drops `track.album_name` / `track.album_image_url` in favour of an `album` join, which changes no detection logic. I is the part that changes what detection matches on.

## C — Play history ingestion ✅ DONE

**Specced → `docs/specs/play-history-C.md`.** That spec is authoritative; the summary below is the shape, not the detail. Planning measured the real export and **corrected three claims made here**: `(ts, spotify_track_uri)` is not unique (228 duplicated keys, all within a single file — it would drop 255 real plays, so dedup is on a row hash instead); the export also ships `Streaming_History_Video_*.json` holding 493 track plays that appear nowhere in the audio files; and the discarded non-track rows are 311, not 303.

- `play` table, `source` column (`export` | `listenbrainz`), unique `row_hash`, `INSERT OR IGNORE`.
- **No incremental logic.** Offline plays are backdated to when they happened, so a high-water-mark import silently drops rows. Narrowed in the spec: an import re-reads the newest upload folder whole, which is equivalent given exports are cumulative and `play` rows are never deleted.
- **Keep every uploaded export on disk**, one folder per upload — the export's file chunking is not stable between exports, so a flat folder can't say which files belonged to which upload. The files are the durable store; re-parsing costs zero API calls, so no parse decision is ever irreversible.
- **Parse generously**: every field the export offers, including `ip_addr` and the connection metadata. The exception is the seven `audiobook_*` / `episode_*` keys, permanently NULL once the non-track rows are filtered out.
- Filter the 311 non-track rows. Store `platform` raw, normalize at query time; normalize `offline_timestamp`'s mixed units **at import**.
- Upload UI from the start (file upload + progress), not a script — the backend is permanent either way and the UI is minutes of work.
- **Foreign URIs are not flagged** — "foreign" is the absence of a matching `track` row, resolved by a query-time join on `track.uri`. A stored flag would go stale the moment D lands. In-library plays (84.6%) become queryable immediately.

**ListenBrainz, later.** Not an alternative to the export — the export is the only source of 2020–2026 back history. LB becomes a second writer into the same table. Its listens carry **`spotify_id`** as a first-class field, so Spotify-sourced scrobbles land on the same `track_id` with no MBID resolution needed; the recording MBID is a bonus on top. Precedence rule: on export import, delete `listenbrainz` rows inside the export's covered range, then insert. Export wins where it overlaps.

**Caveat to carry:** LB only submits a listen after half the track or 4 minutes. The export logs every play including 3-second skips. Skip-rate and `ms_played` metrics will discontinue at the boundary — restrict them to export-covered ranges or flag it.

## D — Foreign-track round-trip ✅ DONE

**Specced → `docs/specs/foreign-roundtrip-D.md`.** That spec is authoritative; the summary below is the shape, not the detail, and planning corrected several of its numbers (6,085 foreign URIs at 3,620 tracks, 61 batches, ~125 requests including the guard's two reads) and its playlist-id handling (a hardcoded module constant with a `TODO`, not a `meta` lookup — the playlist can't be picked from a list until the next full pull makes it visible in `snapshot`).

The project's **first write to the Spotify library**. Turns the foreign URIs into real `track` rows with full metadata for ~125 requests instead of one per URI.

- Needs `playlist-modify-private`; delete `.spotipy_cache` and re-auth.
- **Finn creates the temp playlist manually** and sets its exclude flag. Code only looks up its id — a hardcoded module constant with a `TODO`, not a `meta` lookup (corrected above; this bullet previously said `meta`).
- Add 100 URIs/request, read back 100/page, clear afterwards so it never nears the 10,000-item cap.
- **Map on the requested URI, not the returned id.** Relinking can return a different id and can collapse two URIs onto one.
- Run on a **different day** from A's re-pull.

**Relinking** — Spotify serves market-specific catalogs, so one recording can exist under different ids per market. Request an unavailable id and Spotify substitutes the equivalent, returning the playable id with `linked_from` holding what was asked for. Unhandled this corrupts attribution silently — that part stands, and it's why the round-trip maps on the requested URI rather than the returned id.

It is **not**, however, a grouping signal, as this plan previously claimed. Checking the mechanics: the requested id comes back only as a stub carrying `id`/`uri`/`type`/`href`/`external_urls` — no name, artists, album or duration — so it can never become a `track` row of its own. There is therefore no *pair* of rows to group and nothing for E to inherit; `track_uri_alias` absorbs the relationship completely. What relinking actually buys is better than a grouping hint: when a foreign URI relinks onto a track already in the library, a "foreign" URI turns out to be an owned track, its plays join straight onto it, and the foreign count shrinks by an amount that can't be predicted in advance.

**Dead URIs** — a 20-URI sample resolved **20/20**, no failures, no unplayable. So this should be rare. When a batch does 400: probe all 100 uris against `https://open.spotify.com/track/<id>` — the **public web page, which is not the Web API and costs no quota** — rather than bisecting via the API, which would spend the very quota the round-trip exists to protect. Drop the confirmed-404s, retry the batch once with the survivors.

## E — Grouping catch-up ✅ DONE

**Specced → `docs/specs/grouping-catch-up-E.md`.** That spec is authoritative.

Measured after D, the volume was not "a few hundred": **810 unreviewed main candidates and 541 cross-artist ones**. So E closed 70% of the main queue deterministically (same ISRC + identical normalized full title + duration within 2s, scored 114/114 against the corrected reviewed-pair baseline), stopped the prefill splitting songs it shouldn't, and rebuilt the cross-artist queue — whose historical merge rate is **0 of 292** — around the one-keypress "none of these are related" answer.

## B — Generations & tenure ✅ DONE

**Specced → `docs/specs/generations-B.md`.** That spec is authoritative; the summary below is the shape, not the detail.

Needs **no play history and no Spotify requests**.

- `generation` table, seeded once by a `scripts/` one-off with the verified list of **exactly 36**, plus a confirm-on-pull rule for new `vXX.Y.Z` playlists going forward.
- Naming cannot be pattern-matched: `favourties 5` is a real generation with a typo, and `music im sick of` / `(no longer) current music` are real generations that were **renamed after the fact** when the next one was created. Posthumous name ≠ not a generation.
- Spans from earliest `added_at`, ending when the next generation starts. Verified: a clean chronological chain, no ties or inversions, `Songs I Wanna Listen To Rn` (2021-02-09) through `v36.4.2`. **From position 25 the ordinal equals the major number in the playlist name** — independent proof the chain is complete at the tail.
- **Tenure** is presence in the generations, and is not the same thing as membership (presence in any playlist). Counted in **generations first** because a generation is attention-weighted time: a playlist runs long when listening is sparse and short when it's dense, so counting generations weights a song equally either way.
- Yields: **tenure** (longest run of consecutive generations), total generations, and run count. Derived at query time, never materialized.

**Planning moved three things out of B.** *Intent score* goes to H, *adoption stagger* to F/G (see both), and the *right-censoring flag* is dropped from this layer entirely — tenure is a raw measurement, so a song appearing only in the newest generation has tenure 1 regardless of age. Censoring is the interpreting consumer's job, and H must not read a low tenure on recent material as failure.

## K — Entity viewing pages ✅ DONE

**✅ DONE → `docs/specs/entity-pages-K.md`.** That spec is authoritative for what actually
shipped; the summary below is the original shape, kept for the reasoning. Planning **corrected
two things here**: `GET /v1/artists/{id}` and `GET /v1/albums/{id}` both work (only the bulk
forms 403), so **artist images and full album tracklists are obtainable** — the *API capability*
section above is wrong on artist images; and the library has tripled since those measurements
(3,611 → 9,930 tracks, 63% with no playlist membership). It also settled nine tiers-and-URLs
questions the summary below doesn't cover.

**What shipped differs from the summary below in three ways.** Group pages are the *primary*
entity pages, one per tier at flat top-level URLs (`/version/<id>`, never `/song/<id>/version/<id>`)
— the track page is the narrow one, carrying only what can't be aggregated. The verification pass
decided **three surfaces keep their bare names on purpose** (both canonical review queues and the
round-trip's manual-alias table — spec §12.3), so the sweep below is complete without them; the
canvas stayed out of scope as planned. And the album/artist detail fetches are capped at **one
Spotify request per page load, first view only**, which is why an album past 50 tracks renders
the first page plus any owned track that fell beyond it rather than paging.

Proper pages for viewing a **song**, an **album**, an **artist** and a **playlist** — the canonical
place each entity is displayed, which every other page then links into instead of
re-deriving its own display. Right now there is no real track-viewing page:
`/dev/snapshot/track/<id>` exists as an inspection tool, not a destination, and nothing
links to an album or artist at all.

- **Absorbs B's per-generation view.** B's generation list links each generation to a stub;
  K replaces that stub with a **"generation view" toggle on the playlist page** for
  current-favs playlists, showing the extra per-generation detail (its tracks split into
  carried-forward vs. new, span, survival into the next generation). One page to maintain,
  not two.
- **This step is not done until every existing page links into these.** That back-pass is
  the point of the step, not a follow-up to it — a viewing page nothing links to changes
  nothing. Sweep `/dev/snapshot*`, `/dev/canonical*`, `/dev/artists`, `/dev/generations*`,
  `/dev/roundtrip` and the canvas for places currently rendering a bare name where an entity
  link belongs.
- The artist page must resolve through `artist_alias`, like everything else artist-level.
  The song page is the natural home for the canonical group's version/recording/release
  nesting that `canonical.song_tree` already builds.

Sits after B so the generation view has something to show, and before H so scoring has
somewhere to display its output.

## H — Scoring ✅ DONE

**✅ DONE → `docs/specs/scoring-H.md`.** That spec is authoritative for what actually
shipped; the summary below is the original shape, kept for the reasoning. Its §0 exists
specifically to list what planning reversed here, and is worth reading before trusting any
line of this section.

**Five terms proposed below were struck**, each for a recorded reason (spec §0.3): the
**intent score**, because aggregation is deliberately uniform and an artist-specific term
breaks that; **comeback / run-count**, because comebacks are granted arbitrarily — many old
greats Finn would re-add and deliberately doesn't — so absence of one is a snub rather than a
verdict, and only 22 of ~8,950 version groups have more than one run anyway;
**post-first-year play share**, as arbitrary and time-dependent; and `shuffle` / `reason_start`
/ `reason_end`, the last struck on measurement (skip plays carry 5.1% of total weight, and the
continuous listen fraction has already priced them).

**The two horizons are not two models.** `all_time` and `recent` are the *same* computation
over different time windows, not a long model and a short one with different terms — plus a
15% all-time blend, without which 86% of the library ties at exactly zero on `recent`.

**Right-censoring needed no special handling.** Rate-over-exposure plus shrinkage toward a
bucket baseline covers it: new material is measured per unit of exposure, and thin evidence is
pulled toward its bucket rather than to the floor. The load-bearing invariant is stronger and
more specific than "don't read new as failed" — **absence of plays is never negative evidence**
(§4.6), which forbids any membership-to-play ratio outright.

**`impact` is retired**, as this section asks — not just at the review queue but everywhere it
ordered anything, and in the three templates that rendered it.

**`entities.play_stats` was *not* absorbed**, deliberately (§11.5). It returns raw play counts
over total/30d/7d; H materializes *weighted* scores over all-time and 90 days. Those are
different quantities over different windows, so folding one into the other would couple two
unrelated things. What they share is the play-resolution path and the entity→track-ids
expansion — the only place they could genuinely disagree.

A general song ranking that feeds album and artist rankings by aggregation. Motivation: play count over-rewards pleasant background music, tenure under-rewards recent arrivals, and neither handles recency.

- **Two horizons — old and new.** Internally likely one model with a recency-weight parameter, but presented and used as two distinct scores (library-wide retrospective vs. current recommendation context), with the knowledge that the line can move.
- Short horizon leans on recency-weighted plays and current-version membership; long horizon on tenure, comeback behaviour, and post-year-one share.
- ~~**Calibrate against ATG** — it's the only real ground truth in the library.~~
  **Reversed during H's planning.** ATG is a **holdout, not a calibration target**: it's a
  personal favourites list, so an algorithm that reproduces it is either overfit or the
  playlist isn't genuine — agreement proves nothing either way. The algorithm was designed
  against no target and validated instead against an eleven-collection set whose tiers Finn
  stated in advance (spec §2.7). ATG is looked at once, afterwards, unbiased.

> ⚠️ ~~**ATG must be corrected before it is used as ground truth.**~~ **No longer a blocker.**
> ATG's uncleaned state does not gate H, because H never reads it. The cleanup is still
> worth doing on its own merits, but nothing waits on it. (The ATG *convention* is right;
> the contents aren't.)

**`impact` is a placeholder for the score.** It is currently the summed live-membership count (and before step E, a broken one — see that spec's §0.1), used as the review queue's ordering. When H lands, replace it there.

The score must be **aggregation-comparable across arbitrary group sizes** — a song, an album, an artist's discography and a playlist all need to be rankable against each other. Naive averaging of per-song scores fails: there are albums that are genuinely top-10 where only half the tracks get played, and averaging drags them to mid. Per-song inputs in play: plays, memberships, tenure, recency.

**Also consider — intent score.** Moved here from B during B's planning. An artist's mean track tenure minus the library baseline: *when I add this artist's songs, do they stick?* It separates preference from consumption, which matters because play count alone ranks pleasant background music top. It's a pure function of B's tenure, so it costs nothing but a query once B has landed — decide at scoring time whether it earns its place.

**Right-censoring lives here, not in B.** B's tenure is deliberately raw: a song present only in the newest generation has tenure 1, and B provides no flag saying it hasn't had its chance yet. Any scoring that skips that distinction reads new material as failed material.

**Two things K leaves for H.** K's entity pages (`docs/specs/entity-pages-K.md`) deliberately
apply **no ordering** to any track, album or artist list — they sort by name, because ranking is
this step's job. When the score lands, order those lists by it and **render the score on the
entity pages themselves**, which is the natural place to see it.

**Fold in `entities.play_stats`.** K added a small per-entity play read (total / past 30 days /
past 7 days for a set of track ids, resolved through `played_uri_track`). It is deliberately
simple. Whatever bulk play aggregation H — or F/G — builds should absorb it rather than leaving
two read paths that can disagree.

## J — Partial / resumable pulls ✅ DONE

**✅ DONE → `docs/specs/partial-pulls-J.md`.** That spec is authoritative for what actually
shipped; the summary below is the original shape, kept for the reasoning. Its §0 records
where planning contradicted this section, and two corrections matter enough to state here:

**J's stated premise below is not yet true.** Measured 2026-08-15, a full pull costs **232
requests** — the *same* 232 measured in July, even though the library went 3,611 → 11,418
tracks, because the round-trip's new tracks carry no playlist memberships. Live memberships
only moved 12,513 → 12,688. The growth this section anticipates has not arrived.

**The real reason J was worth doing now** was found during planning: an aborted pull was
worse than useless, it *poisoned the next refresh*. Every playlist's fresh `snapshot_id` was
committed before any item read, and nothing compared it against what the stored items
actually came from — so the playlists an aborted run never reached looked unchanged forever.
Resumability and that bug were the same missing fact, fixed by one new column.

**No request budget shipped** — there was no data to set one from. J ships the `api_request`
log instead, which is what makes a budget definable later; that is step **O**, gated on the
log catching a real lockout.

A full pull is one indivisible run of ~225 requests across 152 playlists. The app
is dev-mode with no extended-quota grant, and exhausting that quota returns a
`Retry-After` in the **tens of thousands of seconds** — a real ~24h lockout, hit
more than once now (see `docs/spotify_constraints.md`). The library only grows, so
eventually a full pull will not fit inside one day's budget at all, and the day it
doesn't there is no way to make progress: the run dies partway and the next attempt
starts over from the beginning.

**What already exists**, and is most of the machinery:

- `snapshot.py`'s **refresh** already skips playlists whose `snapshot_id` is
  unchanged, so incremental *change* detection is solved. The gap is a *first* or
  *forced* full pull that can't finish in one budget.
- `RateLimited` aborts a run immediately rather than sleeping through a multi-hour
  wait, and records `retry_at`.
- `jobs.py` gives cooperative stop at a safe point, and every run counts its own
  requests.
- The `excluded` flag already takes playlists out of the item-read pass.
- D established the pattern for a resumable run whose progress is **derived, not
  stored** — its work list recomputes what is left rather than checkpointing, so
  nothing can go stale.

**What the spec session had to decide, and did** (all five settled in the spec's §0.3–§0.4):
progress is **derived**, per D's precedent — one new column plus one `meta` key, no cursor;
**no request budget** (§0.3); ordering is never-captured first, then `all_time` score
descending; resume is manual and needs **no new button**, because under the derived rule
Refresh and Full pull *are* the resume; and the UI gets a stale count on the status line plus
an end-of-run line that says what the run captured rather than implying a total loss.

**Useful data:** `roundtrip_run.requests` is the first per-run request count Symr
has ever recorded, and it is deliberately kept for failed runs too — it is the only
evidence of where the ceiling actually sits.

## F / G / AJ / G2 — the new look, home, the stats subpages, and the UI clean-up

**F ✅ DONE → `docs/specs/home-new-look-F.md`. G is specced as G1 → `docs/specs/home-rest-G1.md` (one spec, three
implement sessions): G1a ✅ DONE, G1b and G1c not built. AJ and G2 are not specced.** Redrawn 2026-12-22 (the ordering notes above
say why); each is its own `/flow plan` session. The design is the private handoff at `~/symr-handoff` on fe-pro: a
reference for the look, never code to copy.

F's spec is authoritative for what shipped: its "Where the implementation departed" list, then "Found and settled at
Verify". Verified and merged 2026-12-29 on `feat/home-new-look-F`. **Took:** implement 2026-12-23 to 2026-12-24
(committed 12-28; its hours were not recorded) against ~3h–5h estimated; verify from 2026-12-28 19:40 UTC to the merge
on 12-29 at about 17:25 UTC, on and off with the owner away between, against ~2h–3h. Most of verify's second day was
the owner's look-over in rounds of screenshots, chiefly phone and tablet widths. Page load over a long connection was
found slow (nothing compressed, about 17 files re-checked per page) and left to a fix of its own.

- **F — the look, the navbar and home's fixed cards**, with the data under them: tokens, fonts, logo and icons on every
  page (other pages' layouts unchanged), banners and the bell in the navbar, the hero and 18 cards, the 30-second play
  rule on the site and in v1, a time zone per account.
- **G1 (was G) — the rest of home → `docs/specs/home-rest-G1.md`.** **G1a ✅ DONE**: the machinery, the first 13 cards
  and both spotlights, verified and merged by itself 2027-01-02; the spec's "Where the implementation departed" list says
  what shipped. **Took:** implement about 40 minutes by the commits (2026-12-29 23:36 to 12-30 00:16 UTC) against ~3h–4h
  estimated; verify about 4h20m of active time over four sittings from 2026-12-30 00:17 to 2027-01-02 10:30 UTC, against
  ~1h30m–2h30m, most of it three look-over rounds with the owner. Weekly visuals ship off. Next: G1b is 17 more cards; G1c the 22 that debut as a weekly visual. The spec is
  authoritative; the entry it was planned from: the rotating cards and their pool, both spotlights with their ridgelines, the visual of the
  week and its schedule, curiosity rotation, the card menu, drag, the daily layout, *Request a visual*. The handoff
  designs all of it. Decided already (owner, 2026-12-22): the ridgelines a little lighter than drawn in light mode; the
  skips card's hover lists what was played from, as drawn, since imports carry scrobbled contexts onto export rows;
  albums to finish are chosen by track count, and only the few shown have their tracklists fetched; an account without
  the data for the week's visual gets another that fits, or none; one card swaps per day. The curiosity wording beyond
  the examples already seen needs the owner's review.
- **AJ — subpages. Not designed.** What a home card opens. Takes what F and G used to carry that home does not show:
  totals per day, week, month and year with their rolling versions and lifetime; the top lists per period, with the top
  10 and *See more*; the four entities ranked by score; the filterable tables (or Y moved up, still open); the country
  map; the adoption report. Whether the hero and its tiles link to entity pages or to a subpage is decided here
  (owner, 2026-12-22: unlinked until then). A subpage about one clear entity with a cover gets home's blurred top
  (owner, 2026-12-29; see G2).
- **G2 — the other pages.** Their layouts in the new look, Bootstrap and Bootstrap Icons leaving, the canvas, the
  Advanced pages, the admin portal and AD1's setup pages. **G2 sets the tone AD2's walkthrough follows**: designed with
  that walkthrough in mind; AD2 still writes it. **Carry home's look over** (owner, 2026-12-29): a page with a clear
  primary entity that has a cover (album, artist, song, playlist) gets the blurred cover at its top, with the colours
  taken from it; the navbar follows by itself once the page has a `.home-blur`. The spotlights' ridgelines (G) could be
  used on these pages too: an idea to try, not decided.
  **G2 is two parts, each its own `/flow plan` session: the layouts above, then motion** (owner, 2026-12-29). Motion is
  every animation and transition on the site, done once: one small set of timings as tokens, for the menus and sheets
  opening, the page dimming, the hero's tiles swapping to a list, home's cards rotating, charts drawing in and pages
  changing, with all of it off under `prefers-reduced-motion`. It comes last because by then G's cards and AJ's pages
  exist, the layouts are final and Bootstrap's own animations are gone, and before AD2 so that the walkthrough shows the
  finished site. A small fade can still land with the thing it belongs to.

The brainstorm below is the original brief, kept because AJ still draws on it. Settled since: no charting library
(server-rendered SVG); cover colours come from a background fetch, never during a page render; "winning clearly" is #1
over the mean of #2 to #5.

**Finn's brainstorm, 2026-12-08** — what to show:

- **Wrapped-style totals:** listening minutes and plays for this day, week, month and year, and their
  rolling versions (24 hours, 7 days, 30 days, 365 days) plus lifetime.
- **Top playlists, artists, albums and songs** for each of those periods, with the minutes and plays
  each got.
- **The same four entities ranked by score** (H) instead of by plain stats.
- **Easy-to-filter, easy-to-sort tables of all the data** — e.g. every album by score, limited to the
  past 90 days. This is what Y (and X) build, so it **may mean moving Y up**; that is this step's
  call, not settled.
- **Generation info made more accessible and prettier**, for accounts with generations on (AE's flag).
- **Charts and graphs for all of it:** a radial graph of listening through the year, a bar chart of
  minutes per day through the month, a GitHub-style grid of squares with the day's top album or
  playlist in each square, and timelines, gauges, heatmaps and the like.
- **A map of where you listened** (owner, 2026-12-14, while planning AD1): the export carries each play's
  `conn_country` and `ip_addr`, both stored in `play`, and this was the reason they are kept. AD1's privacy page
  promises Symr never works out a location beyond the country Spotify recorded, so a map stays at country level.

**How it should look — presentation matters, and depth must not be lost, only hidden:**

- **Not lists.** Visuals, images and graphs up front; the less important things behind clicks,
  sub-pages / See more, popups and tooltips. Everything stays reachable for whoever wants it.
- **A big header** showing the period's top album, artist or song very large — **which one is
  decided by how clearly each is winning**: a close tie between two songs but a clear album winner
  shows the album; heavy listening to 25 songs by one artist spread over 4 albums shows the artist.
  The other three (playlists included) sit along the side, smaller.
- **Big numbers, big names, lots of covers** (album, artist, playlist). Spotify-style accent colour
  picked from the image, or Apple-style zoomed-and-blurred image as the background.
- **Prominent near the top:** the most frequently changing stats, e.g. minutes this week.
- **Below that, a pinned section** of 2–6 graphs, charts or numbers depending on device size; then
  the rest of the graphs, charts and features below.
- **Top 1 / top 5 / one figure at a glance, the rest on click or hover:** clicking the top artist in
  the header shows the top 10 with their minutes; its See more goes to a sub-page with the same stats
  over a choice of periods.

**Still open, for AJ:** whether Y moves ahead of it.

**Adoption stagger belongs here (AJ), not in scoring.** Moved out of B during B's planning. Distinct add-days ÷ tracks per artist — did an artist arrive gradually or as one discography dump? The original analysis found bulk-added artists survive slightly worse: real, but small. The reason it can't go anywhere near H is that it exists to **discover a mechanism** that drives liking and souring — so feeding it into a score would make the score predict itself. As a descriptive report about how listening actually works, it's interesting; as a scoring input, it's circular.

## M — Grouping-review fixes + album backfill ✅ DONE

**Shipped 2026-08-15 → `docs/specs/grouping-fixes-backfill-M.md`, which is authoritative for
what actually landed. Read the spec, not this section.** Four things, not the three below:
planning split the review-UI defects into M1 (the `mark_reviewed` over-reach), M1b (the
viewer selection) and M1c (the missing album links), then M2 for the backfill.

**What this section got wrong**, all corrected in the spec's §0:

- **M1's fix is narrower than "the pairs the queue asked about"** — it is exactly the
  **cross-component** pairs, the only ones `_cross_component_reviewed` checks, which makes it
  both the minimal fix and an exact match for what settles a bucket. Verified over all 741
  real multi-component buckets: components always agree with `_bucket_components`, every
  bucket settles, and no within-component pair ever leaks in.
- **No repair script, and none was safe.** Nine of the ten split ISRCs were already fixed by
  hand; the tenth (`QZ8GX1702008`) is the upstream distributor collision and *should* stay
  split. The 95 within-component reviewed-and-ungrouped pairs share no ISRC, so none would
  auto-group even if un-decided. `reset_misgrouped_pairs.py` was deliberately **not** followed
  as a precedent.
- **M1b took the second option** — `canonical_review.js` clears the key on a successful ad-hoc
  apply — because backing out of the review screen must not cost the selection.
- **The cost table below is superseded**: ~208 requests for the last 7 generations was really
  **~178**, because an album Symr already holds in full needs no request at all.
- **M2's shape changed completely.** No budget parameter, no resumability machinery, no
  chaining into the round-trip or auto-group. It is one thing — an extra way to put uris into
  the round-trip's existing queue — and everything is derived, so clearing the queue is a free
  and complete undo.

**Measured on the real run, 2026-08-15** (last 7 generations, ordinals 31–37): albums with a
stored tracklist went **9 → 186** and **1,465 uris were queued**, against the spec's
prediction of 176 albums and 1,465 missing tracks. The round-trip then resolved all 1,465 in
**33 requests**, taking the library from **9,953 to 11,418 tracks**. Generations 31–37 are now
handled, so the buttons have moved on to **24–30 (200 albums, ~199 requests)** and **29–30
(60 albums, ~60 requests)**.

### M1 — the `mark_reviewed` bug

`/api/canonical/cross/apply` (`app.py`) ends with `canonical.mark_reviewed(conn, track_ids)`
over the **whole bucket**, and `mark_reviewed` (`canonical.py`) inserts *every unordered
pair* in it. But the cross-artist queue only ever asks "does this newcomer belong to that
existing song group?" — never "are these two tracks the same recording?". So answering a
bucket (including with the one-keypress default) marks same-artist pairs inside it as
decided, permanently suppressing them from the main queue where the deterministic same-ISRC
rule would have grouped them.

Confirmed instance: Mother Mother's "Free" and "Family" each appear on both *No Culture
(Deluxe)* and *No Culture* with identical ISRC, title and duration. Both buckets also
contained a same-titled track by another artist, making them cross-artist; both same-artist
pairs were silently marked and left ungrouped, stranding the plays on one row and the
memberships on the other. "Love Stuck" survived only because no other artist shares that
title.

**Measured 2026-08-14:** 10 of 775 multi-track ISRCs split across version groups, 21 tracks
(0.2%). Seven `reviewed_pair` rows were cleared and re-reviewed by hand that day. Fix
direction: mark only the pairs the queue actually asked about (newcomer vs existing group
members), not pairs internal to the newcomers — and check every other `mark_reviewed`
caller for the same over-reach.

**Not every split ISRC is a defect — ISRC alone is not a safe merge key.** `QZ8GX1702008`
is held by *both* "Blanks" (Night Cap, 3:23) and "Secrets" (George Barnett, 3:36) — two
unrelated songs on different albums, an upstream distributor collision. E's auto-group rule
(same ISRC **and** identical normalized title **and** duration within 2s) correctly refused
it; any single one of those guards alone would have merged them. Measured collision rate
~1 in 775. So of the 10 splits, 9 were real and 1 was correct behaviour.

### M1b — the viewer's selection never clears

`/dev/canonical`'s search results carry checkboxes and a "Group selected" button, backed by
a `sessionStorage` key (`canonical_viewer_selection`, `static/js/canonical_viewer.js`). That
key is only ever read and written — **nothing clears it after the selection is used.**
`canonical_review.js` never touches it either.

So handing a selection to the ad-hoc review queue and applying it leaves those track ids
still selected for the life of the tab. The next search-and-select silently carries them
along, and "Group selected" merges the old tracks into the new group. Found 2026-08-14 while
cleaning up split ISRCs: three already-grouped tracks were dragged into an unrelated
two-track merge.

The persistence is deliberate and *is* wanted for gathering tracks across several searches —
it has no completion event, which is the actual defect. The count beside the button does
show the carried-over total on page load, but it sits below the search results and is easy
to miss. Manual "Clear selection" is the workaround.

Fix direction: clear the key when "Group selected" hands off (simplest; costs the selection
if you back out of the review screen), or have `canonical_review.js` clear it on a
successful ad-hoc apply (more correct, couples the two pages). Either is a couple of lines.

### M1c — album names not linked in the canonical listings

K's sweep (`docs/specs/entity-pages-K.md`) missed two spots. `templates/canonical.html`
renders the album as bare text while the track and artists on the same line are linked:

- **`:217`** — the search-results table (`<td>{{ t.album_name or "" }}</td>`)
- **`:28`** — the group listing's track line

One-line fix each: `track_display` already selects `album_id` (`canonical.py`) and
`entity_link` is already imported into that template, so it's
`entity_link('album', t.album_id, t.album_name)` with a guard for tracks whose album is
null. No read-path change needed.

**Latent, same area:** 11 sites build entity links with `url_for` directly rather than
through the `entity_link` macro — `canonical.html:24,215`, `snapshot.html:76,102,130,131`,
`generations.html:41`. They emit correct URLs today, so nothing is broken, but this is
precisely the page-to-page drift `entity_link` exists to prevent. **Four other bypasses are
legitimate and must stay** — `entity_playlist.html:27,42,44` and `generations.html:40` pass
`generation=1` / `tier=` query params, which `entity_link` has no way to express. Either
teach the macro to take extra params or leave those four alone deliberately; don't
"normalise" them by accident.

### M2 — album-tracklist backfill

Symr holds **9,949 of 55,852 tracks (17.8%)** of the full catalogue of every album it has
touched. Filling that in is what makes album scores fully truthful, because H pads an album
with its untouched tracks (`docs/specs/scoring-H.md` §5.4) and a backfilled track joins its
twin's version group by ISRC, inheriting that score.

**Measured 2026-08-14.** Cost is dominated by tracklist fetches (~1 request per album,
regardless of size), not the round-trip:

| scope | albums | missing tracks | requests |
|---|---:|---:|---:|
| everything | 6,214 | 45,903 | ~5,007 |
| any track in a generation | 1,403 | 7,342 | ~997 |
| **any track in the last 7 generations** | 312 | 1,465 | **~208** |
| top 10% of albums by plays | 621 | 3,420 | ~474 |

Ongoing upkeep: median **82 new albums and ~92 requests per month** over the last 12 months.
55 albums exceed 50 tracks and need tracklist paging.

**The binding constraint is grouping review, not quota.** A full backfill takes the library
from 9,949 to 55,852 tracks — 5.6× — and every one needs grouping. E's queue was painful at
810 candidates. The last-7-generations slice is a 15% increase and comfortable; the full one
is not, and wants J (resumable pulls) to exist first.

**M1 must land before M2 runs at any scale**, since every backfilled track with a common
title is exactly the shape that triggers the bug.

## N — Async score recompute ✅ DONE

**Shipped 2026-08-15 → `docs/specs/async-recompute-N.md` is authoritative for what actually
shipped.** Read it, not this summary. Surfaced 2026-08-15, mid-M-implement, when Finn noticed a
half-second-plus delay after every Enter/Next in the grouping review queue.

**Measurements.** `scoring.recompute()` was recorded at **1.35–1.50s** when N was scoped
(2026-08-15; H's spec recorded ~1.2s before that — the library has grown, and `scoring.py` was
untouched by M, confirmed by an empty diff, so none of the drift is a regression). Verify
re-measured it the same day at **1.75–1.80s** over four consecutive runs, ~2.5s cold; that is
the number the spec and code now carry. Verify also found two long-standing figures in H's
comments to be badly stale and corrected them: the backstop's fingerprint read is **~5ms**, not
the ~87ms claimed, and its `PRAGMA data_version` fast path **~0.002ms**, not 0.03ms.

**What shipped.** Recompute moved onto a single coalescing background worker in `scoring.py`
(`request_recompute()` + `_worker()`), not into `jobs.py` — the spec's §0 established that as a
hard impossibility rather than a preference, since jobs call `recompute()` *while holding the
slot* and would deadlock against their own closing call. Holding Enter through ten queue items
now costs two or three recomputes rather than ten, and `/api/canonical/apply` dropped from ~1.8s
to **95ms** (measured in verify).

**The two open questions were both settled, one of them against its premise:**
- *Background thread vs. dropping the explicit call and trusting `ensure_fresh()`* — the second
  is a **dead end**. `ensure_fresh()` runs in an app-wide `before_request` hook, so dropping the
  explicit call just moves the delay from the end of one request to the front of the next one in
  the same interaction. Same felt delay. A worker was the only option that helped.
- *Scope: the two queue endpoints, or `/dev/artists` too?* — settled **by a rule, not a list**:
  async where you are working a queue, synchronous where you clicked once and are waiting for the
  outcome anyway. Five of the nine request-path sites went async, four stayed synchronous.

**Why it stayed whole-library.** Unchanged and still true: shrinkage pulls every version's raw
score toward its bucket's **median** input (§4.5), and a median doesn't update incrementally the
way a sum or count does. A single grouping edit's blast radius is also bigger than the tracks in
the request — merges/splits shift membership/tenure/play counts for every version involved,
`apply_partition` can drag in tracks outside the edited item, and each affected version cascades
into its recording/release/track blend (§6). Incremental scoring remains a real redesign of
scoring's core, and is still not on this roadmap.

**Load-bearing finding, verified during planning and worth not re-deriving:** *nothing in the
codebase writes a durable decision derived from a score.* Scores are read only for rendering and
ordering (`app.py`, `artists.py`, `canonical_detect._order()`); `canonical_autogroup`'s rule is
ISRC + normalized title + duration and never touches one. That is what makes a briefly-stale
`score` table safe, and it is the assumption to re-check before anything downstream starts
*branching* on a score.

## P — Codebase health ✅ DONE

**Specced, and unusually shaped → `docs/specs/codebase-health-P.md`.** That file is the entry
point, but it is a standing **approach document, not a contract** — read its §0 first, because
every other file in `docs/specs/` is a complete fully-decided spec and this one deliberately is
not. The per-part instructions live in `docs/codebase-health/<part>.md` and are written one at a
time, as the previous part's findings come in.

**Findings record → `docs/Planning/codebase_health_P.md`.** A dated bird's-eye review from the end
of J's planning; everything measured in it should be trusted or re-measured deliberately, never
re-derived by accident. Its §8 listed six things a plan session had to decide — all six are
answered in `codebase-health-P.md` §9.

**Three parts, one branch (`feat/codebase-health-P`), each merged into `main` as it lands:**

- **P1 — spec audit. ✅ DONE.** All 17 specs (6,381 lines) cross-referenced against the code; every
  difference classified and ruled on by Finn. **This part was added during planning and is not in
  the pre-spec.** It exists because tests written from code encode *what it does* and freeze
  existing bugs into a permanently green suite — the audit is what makes P2's assertions
  trustworthy. Explicitly **not** behaviour-preserving: it will surface real bugs, some fixed
  inline. → `docs/codebase-health/P1_spec_audit.md`
- **P2 — tests. ✅ DONE** (six sessions, each merged on its own; verified 2026-08-22). pytest in
  `tests/`, all four tiers (pure functions, routes, DB-bound logic, Spotify-bound loops), **JS out
  of scope by decision**. `venv/bin/python -m pytest`, **770 tests**, a few seconds. All three
  permanent workflow changes landed and are live: Verify runs it before finish-up, Implement runs
  it before handing off, and every future spec carries a Tests section. **Authoritative for what
  shipped:** `docs/codebase-health/P2_tests.md` (the instructions, incl. §5's test floor and §7's
  coverage discipline) and `docs/codebase-health/P2_findings.md` (**10 findings**, all ruled; the
  `xfail` ledger is empty, so nothing is deferred). Two findings are carried forward deliberately
  as `unclear` and are **explicitly not P3 deletion candidates** — P2-004 and P2-009.
- **P3 — refactor. ✅ DONE** (three sessions, each merged on its own; verified 2026-08-22) →
  `docs/codebase-health/P3_refactor.md` is authoritative.** The pre-spec's four findings, verified against P2 by byte-exact HTML golden
  snapshots (the tooling is committed and inert in `tests/golden.py`; P3 captures before, diffs
  after, deletes). Strictly behaviour-preserving. **Three sessions**: golden harness + the small
  fixes, the six entity pages, the three dev pages + close-out. **Nine views extracted, ~583
  sloc** — `create_app` 1,620 → ~1,130, and `app.py`'s `conn.execute` **42 → 12**, which is the
  number to judge it by, since 69 routes at ~10 lines each is a ~700-line floor extraction cannot
  beat. Golden runs against a **plain copy** of `symr.db` under pytest (not a sampled DB, not the
  standalone CLI), captured **once**; §3.2 of that file names the four things that must be dead
  first, the async scoring worker above all. One deletion, already queued and evidenced:
  `canonical_detect.all_candidate_groups`, condemned by P1-009 on a full caller search — and a
  seven-category sweep re-run 2026-08-22 found **nothing else dead in the tree**, so there is no
  cleanup backlog beyond it. **Sessions 1 and 2 are done and merged**: harness built, gate proved, baseline
  captured once, and the three small changes (the deletion, the cycle, the `SELECT *` sites) landed
  at zero golden diffs; then the six entity pages plus `generation_view`, taking `conn.execute` in
  `app.py` **42 → 19** and `create_app` 1,620 → 1,161, again at zero golden diffs. **Session 3 closed
  it out**: `/dev/canonical` to `canonical_detect.index_data`, `/dev/snapshot` to
  `snapshot.index_data`, and `/dev/generations/tenure` to `entities.tenure_page` — `entities`, not
  the `generations.py` §4.1 named, because that page ranks by score before paginating and
  `scoring.py` imports `generations`, so the obvious home would have closed a cycle in the step
  whose §8 forbids one (**P3-006**, and its lesson is that ownership and the import graph are two
  constraints where only §4.1.1's one view had both checked). `conn.execute` in `app.py` finished at
  **13**, `app.py` at 1,077 lines, zero golden diffs throughout. **P3-007 is the session's real
  work**: P3-005's assignment, discharged as 38 mutations over the three payloads and their route
  wiring, each run against the suite and the compare *separately* — **16 of 38 were held by golden
  alone and 4 by nothing**, and two of that four turned out not to be missing tests at all but a
  dead payload key (`liked_playlist_id`, nothing in the tree reads it, ruled record-not-remove like
  P3-005's `track_scores`) and a rule no case in the catalog can express (a search lifting the
  listing cap, because every `?q=` case matches fewer rows than the cap). 26 tests later, 19 of the
  20 uncaught mutations die against the permanent suite and the twentieth is the dead key, so the
  golden suite was redundant before it was retired — which is the finish line P3-004 named. Seven
  findings ruled in `docs/codebase-health/P3_findings.md`. **P3's Verify pass closed it out**: it
  re-ran the golden compare (zero diffs) and 22 of P3-007's mutations (all 22 caught, so that
  finding's claim holds), then deleted the snapshots — the one irreversible step, deliberately held
  back from session 3 because both earlier Verify passes produced their findings by *re-running*
  the compare and the measurement rather than reading the session's account, and §3.4 forbids
  re-capturing. It found **P3-008** by changing the unit of mutation: P3-007 mutated every payload
  *key*, which answers "is this read?" and never "is this right?", and three rules living inside
  keys it had ticked off survived — `tenure_page`'s tier echo (every one of session 3's five new
  tenure tests passes `tier="version"`, so none could tell an echo from a constant) and both halves
  of `scoring-H.md` §11.1's rank-before-cap on `/dev/canonical?search=` and `/search`'s songs. The
  middle one was caught by nothing at all, for P3-007's own catalog reason. Three assertions fixed,
  suite at **861 tests**.

The four original findings, in the order they'd bite:

- **No automated tests at 15,400 lines**, against a `symr.db` that is not reconstructible.
  The specs cover acceptance; nothing covers regression. `snapshot._diff_playlist_tracks` is
  the obvious first target — pure, deterministic, 80 lines, and the one function whose bugs
  silently corrupt membership history.
- **`create_app` is 1,572 lines** — 10% of the codebase in one function, holding 71 view
  functions and 42 `conn.execute` calls. Its five largest views are all doing read-path work
  that `CLAUDE.md`'s own stated rule says belongs in `entities.py`.
- **`CLAUDE.md` is a hand-maintained second source of truth** whose accuracy is load-bearing
  and already drifting (it says two `before_request` hooks; J adds a third).
- **A circular import** between `artists.py` and `canonical_detect.py`. Fragile rather than
  broken, and the only cycle in an otherwise clean graph.

**`create_app` gets query extraction, not blueprints** (`codebase-health-P.md` §5) — the read-path
work moves into the modules that already own that data, leaving the routes where they are.
Blueprints would namespace 53 `url_for` call sites, which would make the golden snapshots
legitimately differ and destroy the one clean verification story P3 has. Deferred, not rejected:
easier after extraction than before, and decidable on evidence then.

**Lint and formatting are skipped** (pre-spec §8.5, answered on measurement): zero unused imports
and zero trailing whitespace across all 18 modules, so a linter would find nothing, and a formatter
would flatten `git blame` on a codebase whose why-comments are its most valuable asset.

**The pre-spec's §6 and §7 matter as much as the findings.** They record what is healthy and
must survive a cleanup — the 24% why-not-what comment density above all — and which
apparent problems are deliberate decisions not to "fix" (the `raw_json` capture, the spent
`scripts/` one-offs, the no-bundler frontend).

**Placed here because it is the next actionable step after J**, not because anything depends
on it: O is gated on the request log catching a real lockout, so it cannot start immediately
whatever the order says. P has no dependencies at all and gets more expensive the longer it
waits — `create_app` only grows. Easy to move if something else matters more.

## Q — Host on `fe-pro` ✅ DONE

**Specced and shipped: `docs/specs/host-on-fe-pro-Q.md`** — read that, not this section, before
touching any of it. Verified and merged 2026-08-23.

Three things below were confirmed by measurement rather than assumed, and two were corrected:

- **The redirect-URI warning was right, and stricter than guessed** (spec §3.2): HTTPS is mandatory
  for anything that isn't loopback, *and* `localhost` is not permitted at all — loopback must be the
  literal `127.0.0.1` or `[::1]`. The laptop's existing URI was already compliant; the server got a
  second one, `https://fe-pro.tail78f5ec.ts.net/callback`, behind `tailscale serve` (replaced by
  `https://symr.fmje.dev/callback` behind Caddy on 2026-09-15 — spec §3.1).
- **The shutdown gap was real** (spec §6) and is closed by `jobs.drain()` + `serve.py`'s SIGTERM
  handler. But it buys tidiness, not data safety: all four jobs were already interruption-safe by
  design, so an abrupt kill only ever cost re-work.
- **"Paths become absolute" overstated it** (spec §5.2): `DB_PATH` and the spotipy cache were
  already environment-sourced with relative *defaults*, so only `history_import.UPLOAD_ROOT` needed
  moving into `config.py`. One new setting, not three.
- **One thing this section doesn't mention turned out to be forced** (spec §3.3): the container must
  publish to `127.0.0.1` only, never `0.0.0.0` as the Minecraft container does. §12's
  unauthenticated design is justified *only* by Tailscale being the boundary, and a LAN-wide bind
  would remove that boundary in one line of YAML.

The original planning notes follow, unchanged.

**Gated on nothing.**

Symr runs today as `venv/bin/python app.py` on a laptop, on port 45660, against a `symr.db` sitting
in the repo directory. Moving it to the home server (`fe-pro`, reachable over Tailscale) is a
roadmap step rather than an afternoon of `git pull` **because several things in the code assume the
laptop**, and each is a small change that has to be made deliberately:

- **The OAuth redirect URI.** `CLAUDE.md`'s "port 45660 is not negotiable" is a *consequence* of the
  URI registered against `localhost:45660`, not a fact about the app — the server needs its own
  registered URI, and the rule then needs restating rather than deleting, since the laptop dev loop
  still depends on it. **Check the dashboard's current rules before designing this**: Spotify has
  been tightening what a non-loopback redirect URI may look like, and HTTPS may be mandatory for
  anything that isn't `127.0.0.1`. Tailscale can serve a real certificate for a `*.ts.net` name,
  which is the natural answer if so — but verify rather than assume, the same way
  `docs/spotify_constraints.md` was built.
- **`SECRET_KEY` must stop being random per process.** `config.py` generates one per start unless
  `SYMR_SECRET_KEY` is set, so today every restart silently invalidates the session. On a laptop
  that is a nuisance; on a service that restarts on its own it is the difference between working and
  not.
- **`SYMR_DEBUG` must stay off**, and the reason is specific rather than general: the reloader
  restarts on any `.py` write, which kills an in-flight pull mid-transaction.
- **The process has to survive logout and reboot** — a service manager, not a terminal. That drags
  in one real code gap: all four background jobs and `scoring.py`'s recompute worker are in-process
  threads, and **nothing calls `jobs.request_stop()` on shutdown**. The cooperative stop exists and
  every job polls it; no shutdown path uses it. Restarting the service today means killing whatever
  job was running, wherever it had got to.
- **Paths become absolute, and `symr.db` needs a backup story.** `DB_PATH`, the spotipy token cache
  and `data/streaming_history/` are all relative today. The backup half matters more than the
  paths: the database holds every merge, reviewed pair, alias, pin, generation and confirmed
  grouping decision — **human curation that no re-pull can reconstruct**. Losing it is not a
  re-download, it is losing the work.

**App-level auth is deliberately out of scope, and this is the one place that needs stating
explicitly.** `CLAUDE.md` makes security the exception to KISS, so leaving Symr unauthenticated
looks like exactly the shortcut that rule forbids. It is not, because **Tailscale is the boundary**:
the app is reachable only from devices already in the tailnet, which is a real authentication
decision made one layer down, not an absent one. A login form behind it would add a password to
protect against people who cannot reach the port.

**The tripwire, and it is a hard one:** the moment Symr is reachable from anything outside the
tailnet — a port forward, a public hostname, a reverse proxy, sharing it with anyone — **real
authentication becomes a prerequisite, not a follow-up**, and it becomes its own step. Symr's login
guard checks for a *Spotify token*, not for a *user*; there is no notion of who is asking. Anyone
who can reach the port is Finn, with a live authed Spotify client and the round-trip's write scope.

## O — Request-budget surfacing

**Not specced.** Own `/flow plan` session. **Gated on data, not code** — it cannot be
started until J's `api_request` log has caught a real lockout.

J (`docs/specs/partial-pulls-J.md`) deliberately ships **no budget**: Symr had never recorded
what it spent, when, or how the response came back, so any number would have been invented.
What J ships instead is the log that makes a budget definable, plus one bare line on `/dev`
reading `Requests: x in 24h · y in 7d`.

O is what turns that record into something that stops you spending the quota by accident:

- **The "remaining today" figure**, added to the row J already ships — deliberately left off
  there because there is nothing to subtract from yet.
- **Cost/budget estimates on the pages that spend requests** — `/dev/snapshot` (a pull's
  estimated cost against what is left), `/dev/roundtrip`, the album backfill. M established
  the pattern worth copying: server-render the number beside the button, because seeing it
  before clicking *is* the budget control, with no preview-then-confirm step.
- **Establish what the quota window actually is.** "24 hours" is an inference from a single
  observed `Retry-After` in the tens of thousands of seconds (`docs/spotify_constraints.md`),
  not a documented fact and not necessarily a rolling day. The log is the first evidence
  Symr will ever have had; read it rather than assuming.

**No viewing page for the log**, decided during J's planning — rolling counts in the places
you are about to spend requests are the whole of the wanted UI, and a page listing every
request would be read once and never again.

**Useful when this is picked up:** `roundtrip_run.requests` remains the only *per-run* request
count from before the log existed, kept deliberately for failed runs too.

## R — Scrobbling from recently-played ✅ DONE

**✅ DONE → `docs/specs/scrobbling-R.md`.** That spec is authoritative for what actually shipped;
read it, not this summary. Verified and merged 2026-08-24. Was gated on **Q** (it needs a process
that is always up) and placed after **O** by decision — see the Order notes.

**Two things below were disproved in verification, and the spec records both.** *"The import
backfills and corrects everything scrobbling recorded"* understates what shipped: supersession
**deletes** the scrobbles an export's range covers rather than correcting them — and deleting alone
proved insufficient, because it destroys the `row_hash` that would stop the next poll re-inserting
them from the still-live 50-deep window (measured: 26 double-counted plays on the real library, one
of them crediting a 3.6-second skip as a full 241-second play). §6.1 is the guard. Separately, the
budget arithmetic below **held** — 14.4 requests/day, unchanged by the probe.

**It is running on the laptop only by hand.** §8's scope change means the deployed server is logged
out until someone consents once at the server's callback (done 2026-09-15, at
`https://symr.fmje.dev/callback` — the poller has run on `fe-pro` since); the poller waits
rather than dying (§4.5), so nothing is lost, but scrobbling is not actually *always-on* until that
happens and `fe-pro` is back.

Poll `GET /v1/me/player/recently-played` on a schedule and record what comes back as plays, so the
library reflects listening without waiting on a GDPR export. **Explicitly non-authoritative**: the
extended-streaming-history import stays the source of truth, and it backfills and corrects
everything scrobbling recorded.

**The budget, worked out 2026-08-22 rather than assumed:** the endpoint returns at most **50 items**
per call, so the poll interval only has to be short enough that 50 tracks cannot elapse between
polls. Taking a deliberately pessimistic **2 minutes per track**, 50 tracks is 1h40m of unbroken
listening, so a poll every **100 minutes** cannot overflow the window — **14.4 requests per day**.
That is small, and it is worth recording that the first instinct was that scrobbling would drain the
quota; the arithmetic says otherwise. Real tracks average well over two minutes, so the true margin
is larger than this.

**What is affordable is still recurring**, which is the whole reason it sits behind O: every other
request Symr spends is attached to a button someone pressed. This is the first that spends forever,
unattended.

**Both pre-design checks were done — probed 2026-08-23 during R's planning session**, and the
results are in `docs/spotify_constraints.md` and `docs/specs/scrobbling-R.md` §1. Read those, not
this summary. In short: **the endpoint works** (no 403); the scope change needs **no cache
deletion**, just one browser consent per token cache; the item's `track` is the **simplified**
object with **no ISRC**; `played_at` is a **stop**-stamp like the export's `ts`; and the `next`
link is always present but returns nothing, so the endpoint serves **only the last 50 plays** and a
missed window is unrecoverable.

**Those design questions are settled in `docs/specs/scrobbling-R.md`; kept here for the reasoning:**

- **Provenance.** `play` rows dedupe on a SHA-1 `row_hash` over 16 named keys *from the export's
  shape*. A scrobbled row does not have that shape, so it needs its own identity — and the import
  needs a defined way to supersede it. That is what "non-authoritative" has to actually mean in the
  schema, and it is the substance of the step.
- **The two sources will disagree by construction.** Spotify counts a play at a different threshold
  than the export records one, so reconciliation is a rule to choose, not a bug to fix.
- **Missed windows are accepted.** More than 50 tracks inside one interval loses the excess until
  the next export corrects it. That is the design working, not failing — worth writing down so
  nobody later treats it as a defect.

## S — Whole-codebase mutation sweep ✅ DONE

**Specced 2026-08-23 → `docs/specs/mutation-sweep-S.md`. Landed 2026-08-28.** Read that spec for
what was contracted, and **`docs/codebase-health/S_sweep.md` for what actually happened** — not
this section, which planning wrote before measuring and which came back different in three
places. **Gated on nothing**; placed after R by decision (see the Order notes).

**The result, so it is not re-derived:** 1018 mutants over seventeen modules, **74.1% killed**
pre-fix (§2.4 — the first run's 89% was the tool measuring a red baseline, §1.1). All **252
survivors triaged**, each with a verdict and a reason: 200 `gap — fixed`, the rest equivalent,
cosmetic, recorded or harness-masked. The suite went **944 → 1116 passed, 3 skipped — 172 new
tests**. The end-of-step re-run (§4.1) confirms no `gap — fixed` mutant survives.

Triage ran as four delegated rounds over thirteen subagents, and **every one of the 212 returned
verdicts was re-run by the master session and reproduced**. The reusable pieces are committed:
`scripts/mutation/` (the tooling), `docs/codebase-health/S_agent_brief.md` (the agent brief) and
`S_handoff.md` (the operating recipe for a sweep #3). §5 is the answer to
`codebase-health-P.md` §8.5 — **the sessions after P did not keep the standard P set**, and
`scrobble.py` at 76% is the cleanest evidence.

**The precedent, with numbers: `docs/codebase-health/post_P_sweep.md`.** That is the bounded
version, run 2026-08-23 over the four highest-risk modules: **372 mutants, 364 killed**, with
`canonical.py`, `snapshot.py` and `roundtrip.py` all at **100%** and every survivor in
`scoring.py`. Read its §1 before building anything — the method, the operator list and the
`.pyc`-cache trap that silently served mutated bytecode from a clean source tree are all there,
and re-deriving them costs a session.

**What this step adds** is the other ~11 modules plus whatever Q, O and R ship: `app.py`,
`entities.py`, `canonical_detect.py`, `generations.py`, `backfill.py`, `artists.py`,
`history_import.py`, `db.py`, `api_log.py`, `jobs.py`, `normalize.py`, `canonical_autogroup.py`,
`grouping.py`, `spotify_client.py`.

**Three things the bounded run settled that this one should not re-litigate:**

- **A survivor is not automatically a gap.** Of eight, one was an equivalent mutant (no test can
  kill it), one was masked by the test harness rather than by the suite, and one was cosmetic.
  Budget triage time, and record the verdicts — an unexplained survivor list is worse than none,
  because the next sweep re-derives it.
- **Kill rates are per-module and worth publishing.** 100% on three modules is the useful half of
  the result; it says where *not* to spend the next pass.
- **Fix at the level below the one you found.** Every substantive survivor sat in the `recent`
  horizon — the same region as P2-007, which had already been "fixed" one level up by asserting
  the column rather than the computation filling it.

**Cost, measured:** 372 mutants took ~45 minutes wall-clock across six parallel worker copies on
an 8-core laptop, and **zero** Spotify requests. It is CPU and patience, not quota.

**The "3–4× that" this section used to estimate for the whole tree was wrong — it is 1.8×**
(measured 2026-08-23 by generating them). The remaining root modules come to **668** Python
mutants against the bounded run's 372, because mutant density tracks branching rather than line
count and nothing left is as dense as `scoring.py`. Adding the SQL pass below brings it to
**911**, or roughly two hours of laptop CPU.

**The three "consider at plan time" questions, answered 2026-08-23** (spec §0, §2, §4):

- **The operator set grows in one direction only — SQL.** The Python set stays byte-identical so
  the two sweeps' kill rates compare. What the bounded run could not reach is SQL inside string
  literals, which its generator masks wholesale: **759 lines** of it live in these modules, and
  `db.py`, `entities.py` and `history_import.py` keep most of their logic there. Note the
  `.pyc` trap above was itself found on SQL mutants, run by hand-written side scripts precisely
  because the sweep could not do it.
- **The tooling question was moot: the bounded run's scripts still existed**, in a session
  scratchpad under `/private/tmp`, and were recovered rather than replaced with `mutmut`. They
  now get committed to `scripts/mutation/` — which is the actual fix, since a method doc plus a
  vanished script is what made this planning session start with archaeology.
- **Nothing gets wired into `symr-verify`.** It already asks for mutation on a session's own new
  tests, and that stays the per-session instrument.

## T — Small fixes: OAuth host mismatch, round-trip request clarity, queue colours, review-queue exit ✅ DONE

**Specced 2026-08-28 → `docs/specs/small-fixes-T.md`. Landed 2026-08-28.** Read that spec, not
this section: planning contradicted it in two places, both corrected inline below. Placed after
**S** by decision — see the Order notes. A grab-bag on purpose: four unrelated papercuts, each cheap
enough not to deserve its own step, found or raised in the days around R's implementation
(2026-08-24).

**T1 — the `localhost`/`127.0.0.1` OAuth state mismatch.** `/callback` has been failing with
"Invalid OAuth state" on every re-auth for months, previously assumed each time to be a mistake
on Finn's part rather than the app's. It isn't, and it's fully mechanical: `/login` sets the
Flask session's `oauth_state` cookie scoped to whichever host served that request, but
`get_auth_manager()`'s `redirect_uri` is hardcoded from `config.SPOTIFY_REDIRECT_URI`
(`http://127.0.0.1:45660/callback` on the laptop) regardless of how `/login` was reached.
Browsers never share cookies between `localhost` and `127.0.0.1` — they're unrelated hostnames —
so reaching `/login` via `localhost:45660` guarantees the callback's session lookup comes back
empty, deterministically, every time. Confirmed by reproducing it (a preview tool defaulted to
`localhost`) and then succeeding by going through `127.0.0.1` consistently for both legs.
**The fix, roughly:** have `/login` (or a `before_request` check ahead of it) redirect onto the
canonical host — `127.0.0.1` on the laptop, matching `SPOTIFY_REDIRECT_URI` — before it sets the
session cookie, so the cookie's host can never mismatch the callback's regardless of how the app
was reached. Confirm the equivalent can't happen on `fe-pro` before assuming it's laptop-only —
its redirect URI is a single `*.ts.net` tailnet hostname, but check `docs/specs/
host-on-fe-pro-Q.md` §3 rather than assuming.

**T2 — `/dev/roundtrip`'s request estimates don't say what contributes what.** Raised by Finn
2026-08-24 while looking at the page R's fourth queue row landed on. Two separate estimates sit
on the same page with nothing tying them together: the round-trip's own Status panel shows
`requests_estimate` (`roundtrip.py` — `2 * batches + 3`, the load/read cost of resolving whatever
is currently queued), and each Album backfill **Add** button shows its own estimate
(`backfill._requests_estimate` — one request per album, to fetch its tracklist) that is spent
immediately on click, *before* any of those newly-queued uris show up in the round-trip's own
number above. A user has no way to read "clicking Add for 7 generations, then running the
round-trip, costs how many requests total" off the page as it stands — the two numbers are
adjacent but uncombined, and it's not obvious the backfill's spend and the round-trip's spend
happen at different times for different reasons. ~~Worth solving alongside **O**~~ — **corrected
in planning, 2026-08-28:** T2 needs nothing from O and does not wait for it. The combined figure
is derivable at **zero** request cost, because `backfill._settled_map` already computes, per
album, exactly the number of URIs an Add would queue (`total_tracks - owned - queued`) and
discards it after reducing it to a boolean. O still owns the "remaining today" figure and the
measured ceiling; T2 only combines two numbers the page already renders.

**T3 — the canonical queue's group colors are too close together.** Raised by Finn 2026-08-24.
`static/js/canonical_review.js`'s `COLORS` array (`["#2563eb", "#dc2626", "#059669", "#d97706",
"#7c3aed", "#db2777"]`, cycled per distinct group in the review queue's chip cells) has a
red/green pair too similar in perceived lightness to tell apart at a glance, and the whole set
degrades further once more than ~3-4 groups are visible together — six colors sounds like
enough headroom, but only a few of the six are reliably distinguishable before the cycle repeats
or the eye starts confusing adjacent chips. Wants a larger, deliberately-chosen palette (varying
lightness as well as hue, not just hue) rather than a bigger version of the same six.

**Corrected in planning, 2026-08-28:** "varying lightness" and the existing white chip text are
**mutually exclusive**, which this section assumed away. White text at 12px needs a 4.5:1
contrast ratio, which caps a chip's relative luminance at about 18% — so every white-text-safe
colour is dark, and a fourteen-colour white-text set built during planning put nine of the
fourteen between 13% and 18%, i.e. the reported bug again with more hues on it. Two of today's
six already fail that ratio outright (`#059669` at 3.77:1, `#d97706` at 3.19:1). The palette
therefore carries **per-colour text**, black or white, which is what buys the lightness range.

**T4 — the review queue's "done" screen has no keyboard/button way out.** Raised by Finn
2026-08-24. `canonical_review.js`'s `#save-btn` (labelled "Save >", title `Enter`) and the
`Enter` keydown handler both guard on `itemSection.hidden` and do nothing once the last item is
committed and `finishQueue()` reveals the `#review-done` screen — the only way off that screen
today is clicking its small "&larr; Canonical Tracks" link by hand. Wants: once the done screen
is showing, relabel the button (e.g. "Save & exit") and re-wire both it and `Enter` to navigate
to `dev_canonical` (what that link already points at) instead of no-op'ing, so finishing the
queue is still one press to commit-and-reveal-done exactly as today, and one more press of the
same control to leave — no reach for the mouse in between.

## L — Better search ✅ DONE

**Verified and merged 2026-08-29** → `docs/specs/better-search-L.md`, which is authoritative for
what actually shipped. Read that spec, not this section, before touching it — the summary below is
what the step was raised for, and planning settled several things it does not mention.

K ships the deliberately plain version: a navbar box posting to `/search?q=`, four
`LIKE '%q%'` groups (songs, albums, artists, playlists), each capped at 50 and ordered by name,
server-rendered with no JS. It is enough to reach any entity page and no more.

L is what makes it good: a **dropdown** that answers as you type, **fuzzy matching** so a typo
or a half-remembered title still finds the track, and **ranked results** — across types, so the
artist you have 358 tracks by outranks a one-play song whose title happens to contain their
name. Ranking is the part with real design in it, and it wants H's score to exist first, which
is why this sits at the end rather than next to K.

**What planning settled that this summary predates.** The matcher is a two-stage pure-Python one
— a trigram prefilter over the 18,461 distinct normalized names, then token-coverage scoring on
the survivors — with no new dependency and no FTS5. Ranking is
`max(score, SCORE_FLOOR) * relevance ** ALPHA`, and `relevance = own * (1 + BUMP * assoc)`, where
`own` is the match against the entity's **own** name. That multiplication **replaces K §10's rule
that a song matches on any credited artist's name**, which is the concrete complaint L was raised
over: a song by an artist named Willow no longer appears under `q=willow`.

**Measured 2026-08-29, read-only against the real `symr.db`** — don't re-derive, and see
`timings-contaminated-by-parallel-chats` before trusting a contradicting figure. The corpus is
**24,032 raw names / 18,461 distinct** (13,244 tracks, 6,291 albums, 4,344 artists, 154
playlists), which supersedes H §2's 9,949 tracks. The scorer without a prefilter costs
**270–840 ms** per query; with it, **6–44 ms**. A 0.35 relevance floor admits 4,395 names for
"willow" and 7,619 for "the", which is why the floor is 0.5 and why bounding a result list is a
cap's job rather than a threshold's. Full tables in the spec's §10.

Planning also found a **live bug** it folded in, now fixed (spec §8): `canonical_review.js`'s
`exitState` branch returned before its `input`/`textarea` guard, so Enter in the navbar search box
on the review queue's done screen navigated to `/dev/canonical` instead of searching. Verify
reproduced it and confirmed both halves — a focused field now wins in every state, and T4's
Enter-to-exit still works from outside a field.

**What Verify found, and what is left → `docs/better-search/L2_handoff.md`.** L is a faithful
build of its spec and everything in §1's three parts works, but using it on the real library
exposed three defects **in the formula, not the implementation**, and they are the input to a
planned **L2**:

1. **A name counts as its own `assoc`.** A track on a self-titled album has one string read twice
   and multiplied, so `q=test` ranks the song *Testarossa* at 88.1 and the album of the same name
   and same score at 66.4. One-line fix, measured, no regression in any spec-worked case.
2. **`SequenceMatcher` scores shared letters like real matches** — `test`/`greatest` = 0.667,
   `test`/`best` = 0.750, against `test`/`testing` = 0.936. **46% of `q=test`'s 97 rows (45) do
   not contain the string at all.** The obvious fix breaks the spec's own §4.4 worked example,
   because `own = 0.643` for *Creep* on `radiohead creep` is arithmetically `(1.000 + 0.286)/2` —
   carried by difflib's score for a deliberate non-match.
3. **`relevance` and `score` are not on comparable scales**, so an exact match can lose to a
   partial one (`q=beyonce` puts the artist 4th). **ALPHA cannot fix any of the three** — measured
   at 6.0 it widens defect 1's gap and leaves defect 3 untouched.

Verify also corrected two spec claims the build disproved (§4.2's cache-invalidation frequency and
§10's per-request cost, now §10.2) and fixed `/search` taking a write lock for a query below
`MIN_QUERY_LEN`. **Eight missing tests** are itemised in the handoff, found by a 40-mutant sweep
(23 killed); four of them assert behaviour L2 may change and should be written after it.

## L2 — Better search, round two ✅ DONE

**Verified and merged 2026-08-30 → `docs/specs/better-search-L2.md` is authoritative for what
shipped.** Read that spec, not this summary. Its brain-dump was `docs/better-search/L2_handoff.md`,
produced by L's Verify pass on 2026-08-29; both carry figures measured against the real `symr.db`
and exist so none get re-derived.

**What Verify found, and what the section below gets wrong.** Every one of L2 §7's normative
figures reproduced exactly against the real library — all six per-token similarities, all eight
relevance values, all four ordering claims, and §5's own 8→5 album collapse on `q=willow`. The
one correction is to §7.2's *row counts*, which came from the §4 reference implementation and
count a candidate track per song row rather than the version-group-deduped rows `rank()` returns
(their album halves are also pre-§5); the shipped code returns fewer, and §7.2 now carries a note
saying so. Mutation over the new code killed 21 of 24 targeted mutants; the three survivors were
all **test** gaps, not implementation ones, and all three are now closed — §4.3's own-must-
contribute rule (the fixture the spec named for it never reached the rule, being filtered at
stage 1), §5's name-equality condition, and `RELEVANCE_FLOOR` in the downward direction.

**Three UI changes landed at Verify, on Finn's ask, beyond the spec's "no template change":**
`/search` lost its own search box (the navbar's is the only one, and the one with the dropdown,
and it now carries the query on that endpoint); Most Relevant and the dropdown render each row's
artist credit; and the search listings got a shared `cover_cell` macro so rows are one height —
with a Bootstrap Icons `person-fill` glyph for artists, which is where **`.score-display` was
found to have had no CSS rule at all** since H, and got one.

**It stayed on `feat/better-search-L`** — a sub-letter continues its letter's branch rather than
opening a new one (Finn's call, 2026-08-30; the rule is now in the flow skill's Plan phase).

*What the handoff expected, kept for the record — the paragraph after it is what actually
happened.* Three pieces of work, plus the tests: the **self-titled `assoc` double-count** (one line, measured,
no regression in any spec-worked case, and it fixes the complaint that raised L2 — two entities
with the same name and the same score ranking 22 points apart); the **difflib fallback's noise
floor**, where the honest fix is entangled with `_name_score`'s mean over query tokens and so is
real design work; the **relevance-vs-score scale mismatch**, which lets an exact match lose to a
partial one; and **eight tests** L's suite is missing, four of which must wait for the first three.

**What planning decided, and the one measured claim it corrected.** The three defects turned out to
be one: `SequenceMatcher.ratio()` has a high noise floor on short strings, and L's formula was
tuned around that floor rather than against it. L2 gates the ratio at `FUZZY_FLOOR = 0.85` and
replaces `own`/`assoc`/`BUMP` with a per-query-token coverage measure — which makes the self-titled
double-count arithmetically impossible, so that "one-line fix" is not written at all. Measured:
`q=test` goes from 97 rows (45 containing no "test") to 13, all of them containing it.

The handoff's *"all noise ≤ 0.800, all genuine typos ≥ 0.933, the gap is empty"* is **corrected**:
real typos land as low as 0.857 (`beyonse`→Beyoncé, `cardigen`→cardigan), so the gap is narrower
than that sample suggested. 0.85 is the only defensible cut in it, and 0.90 was measured losing two
typo cases. The gate's accepted cost is `creap`→*creep*: one substitution in a five-letter word
scores 0.800, and so does `test`/`best` — no rule separates them, so short-word typo tolerance is
given up rather than guessed at.

Albums also gain a search-result dedupe (name + artists + overlapping release groups), after cover
equality was measured collapsing **0 of 294** duplicate name+artist groups — Spotify issues every
duplicate album id its own artwork URL.

## W — UI clean-up: adopt a CSS framework ✅ DONE

**Verified and merged 2026-09-15 → `docs/specs/ui-framework-W.md` is authoritative for what
shipped.** Read that spec, never this entry: its §9 is a per-page record written live at the
browser, and it is where every layout, copy and data decision of this step actually lives.
**Step V is folded into it** (see V below), so W was the copy pass too.

**Built live, not spec-then-implement.** Finn reviewed each page in the browser and signed it off
before the next one started, so §9 of the spec grew a per-page brief as the work landed rather than
predicting one up front — specced 2026-08-31, built across several sessions from then to
2026-09-15, all 21 pages plus the canvas's separate light-only review, the two immersive queues
last as planned.

**What the plan got wrong, corrected by the walkthrough:** it was planned as a templates-and-CSS
step with no tests (spec §10). It turned into a step that also ended deleted playlists' memberships
at the moment they vanish (§9.14b — 50 live rows on a deleted playlist were being scored),
reshaped the playlist page's generation view to per-track labels (§9.19), replaced the one-track
breadcrumb with a five-tier navigator (§9.15), and added ~40 tests as those landed. The verify pass
found seven values the branch produced that no test read (four cover joins, the dev-page list, the
Liked Songs flag, the song glyph) and pinned each.

Placed third-last by decision, 2026-08-24, immediately before **V**: re-laying the pages out
changes where copy sits and how much of it a page needs, so rewriting the words first would mean
revisiting them. Folding V in followed from that same reasoning once the walkthrough was already
visiting every page.

**Deliberately not a custom design.** Finn's ask, verbatim: *"i dont want a super fancy custom ui,
just maybe wrap it all with bootstrap or something."* This is the explicit request that `CLAUDE.md`'s
*Function over form — don't spend effort on visual polish unless I ask* defers to; it licenses
**adopting a framework's defaults**, not designing a look. A session that starts inventing
components has misread the step.

The surface, measured 2026-08-24: **25 templates**, one hand-rolled stylesheet at **961 lines /
16KB**, **54 class names**. Small enough to convert in one pass, big enough that the conversion is
the work.

**Constraints that are not up for grabs.** `CLAUDE.md`'s stack rules still hold: server-rendered
Jinja and vanilla JS, **no SPA framework and no bundler**. That points at a plain CSS file plus,
at most, the framework's own optional JS — nothing that needs a build step.

**Open for the planning session:**
- **Which framework**, and Bootstrap is a candidate rather than a decision — it carries a JS bundle
  (and Popper) that Symr may want none of. A CSS-only option, or Bootstrap's CSS without its JS, is
  worth pricing against it first.
- **Vendored file vs CDN.** Vendoring is the safer default here: the server sits behind
  a tailnet-only reverse proxy, and a vendored asset also keeps the page working with no outbound internet and
  pins the version the way `deploy/Dockerfile` pins its interpreter.
- **The three `immersive` pages are the risk** — `canvas.html`, `canonical_review.html` and
  `canonical_cross.html` opt out of the normal shell via `body_class`, and the canvas is
  absolutely-positioned geometry that a framework's global reset and `box-sizing` can quietly break.
  Convert these last, and check them against `grouping.py`'s coordinate maths rather than by eye.
- **What happens to `style.css`** — how much survives as genuinely Symr-specific (the canvas, the
  scoring banner, the review queue) versus dissolving into framework classes.
- **`docs/style_guide.md`** — *settled: it will never exist.* The framework is the design system,
  and this step's own spec is the record of the local rules on top of it. `CLAUDE.md`'s Frontend
  section now says so instead of promising a guide.

---

## Z1 — The v1 JSON API ✅ DONE

**Verified and merged 2026-10-23 → `docs/specs/api-Z1.md` is authoritative for what shipped.**
Planned 2026-09-29 – 10-21 on `feat/api-Z`, which also carries Z2. Read the spec, not this entry.
Verify amended it in four places to match what was built:
- missing scores are `null`, not the page's `0.0` (§5.1);
- name filters also remove spaces after `base_string` (§7.2);
- `/generations` is a `{items, total}` envelope with a `tier` param (§9.3);
- §7.5 now holds the timings.

Verify also added tests for the large-id path (`resources._IN_LIMIT`), which every real whole-type
list takes and no small fixture reached.

Finn's brain-dump: *"as we are just about to do step Y, entity pages, and are moving towards
implementing other main site pages, it would be good to have an API. that will also work well with a
future mcp server"*, and later, *"a desk dashboard project that may want to use this api in the
future as a way to search my songs and get info without wasting spotify requests."*

A Flask Blueprint at `/api/v1` (`api.py`) over Flask-free builders (`resources.py`) that Z2's
server-rendered pages will call in-process, so pages and API never compute the same thing twice.
It covers entities (one summary shape per type, reused everywhere), search, filterable and
multi-key-sortable lists for all eight types (Y's query engine, moved here), generations, plays and
a play timeline (with a per-request `tz`, default `America/Toronto`), and `/status`. It has exactly
three writes, all DB-only. **It spends no Spotify requests unless a caller passes
`spotify_request=1`**, and v1 is exempt from the Spotify-token login guard, so a lapsed token
doesn't take down the dashboard. **The round-trip is never exposed through v1**, as a rule. The
spec is authoritative; this paragraph is only a pointer.

Found while planning it, and fixed on its own branch, verified and merged 2026-10-21: **cross-site
writes** (`docs/specs/cross-site-writes.md`). Any page open in Finn's browser could make it POST to
Symr, including starting the round-trip, because the login guard checks for a Spotify token rather
than for anything about the request.

---

## AC — Play context ✅ DONE

**Done** → `docs/specs/play-context-AC.md` is authoritative for what shipped (read it, not this
summary, before touching it — its §6.1 is the verify record). Added 2026-12-01, its own step rather than part of
Z2 (Finn's call). The scrobbler's recently-played response carries each play's **context** — the
playlist, album, artist or Liked Songs it was played from — and R §9 had discarded it. AC stores it,
carries it onto the export row that later supersedes the scrobble, fetches names for contexts Symr
doesn't know (at most 5 per poll, once each), and serves "plays from here" on the playlist, album,
artist and track pages and through v1, including `GET /api/v1/contexts` for the desk dashboard.

**Measured 2026-12-01 on production, the reason it exists:** `/api/v1/playlists?sort=-plays` ranks by
size (Finn All 1,132 plays in 30d, then Home music, ATG, ✨Leafy✨), and `sort=-recent_score` gets the
last three generations right (v38.12.1, v37.23.2, v36.16.2) and then lists small playlists of
recurring favourites (Oceanside, Japanese Posters, My playlist #134 with 4 tracks) that stay high
almost permanently. Neither measures what was pressed play on.

History starts the day AC ships; there is no backfill.

**Measured at Verify, 2026-12-01, against a real poll:** a Spotify-owned playlist context
(`37i9dQZF1…`) 404s on the name fetch exactly as `docs/spotify_constraints.md` predicts, and costs
that one request ever. **Liked Songs' context uri form is still unverified** — no Liked Songs plays
were in the window; look at `/api/v1/contexts?kind=other` on production once one has been.

---

## Z2 — Convert existing pages onto the API

**Not specced.** Own `/flow plan` session, on `feat/api-Z` (a sub-step stays on its letter's
branch). Added 2026-09-29 at Finn's call: *"i dont wanna duplicate all this code … Some need it more
than others, as some its better to just load right away, while others are slow and could use the
incremental load from an api."*

What it inherits from Z1:

- **Two ways for a page to use the API, chosen per page.** A page better rendered at once keeps
  server-rendering, but from `resources.py`'s builders in-process (no HTTP hop). A slow page, or one
  whose filters and sorts shouldn't reload it, fetches the v1 endpoints from JS. Z2's plan session
  decides which page is which.
- **`CLAUDE.md`'s Tech Stack line** ("server-rendered Jinja templates + vanilla JS") becomes
  partly untrue with the first JS-rendered page, and Z2 updates it.
- **The album and artist pages keep first-view-only fetching** (`entity-pages-K.md`), while
  v1's `spotify_request=1` always fetches (Z1 §4.4). The converted page makes its own first-view
  check and passes the flag only then. The album page also passes `queue_unowned=1` on every view to
  keep M §4.4's behaviour, which v1 makes opt-in.
- **The internal `/api/*` endpoints** (Z1 §3.3) may move into v1 one by one as their pages convert.
  Nothing obliges it, and the round-trip never moves (Z1 §3.2).
- **Template-only structures** (the breadcrumb's dropdown labels, formatted durations, the
  generation strip's `spans`) are deliberately not in v1's representations. Z2 derives them from
  the facts v1 returns.

---

## X — Table standardisation

**Not specced.** Own `/flow plan` session. Placed immediately after **W**, at Finn's call on
2026-09-01, made while converting `/playlist/<id>`: *"we might need a library or macro or
something, but i want sorting, i want the same fields and displays used for places that use the
same data, etc, and we are getting closer but not quite there."*

**W gets tables consistent by hand; X is meant to make them consistent by construction.** Every
entity page now renders a track table, and they agree only because one session wrote them in a row
— nothing stops the next one diverging, and W repeatedly found exactly that kind of drift after
the fact.

What the step inherits, all of it measured during W:

- **Sorting was removed, deliberately, and is owed back.** `/playlist/<id>` had the site's only
  click-to-sort table (`table.sortable`, `th[data-sort]`, ~35 lines in `snapshot.js` plus two CSS
  rules). It was deleted in W rather than converted, on the grounds that one page's bespoke sort is
  what X exists to replace. Recover it from git rather than rewriting from scratch.
- **The same data is rendered differently in different places.** A track row is a cover, a name, a
  credit, an album and a duration on five pages, each with its own column order and its own choice
  about which columns are muted.
- **Every table is `.table` now, and the last `.data-table` rules were deleted at W's verify** —
  but the conversion was page-by-page, and each one risked orphaning a rule keyed on the old class
  (§9.12's strip, §9.14's dropdown highlight, §9.17's unowned rows — three near-misses, one of which
  shipped invisibly for a while). X should treat "which class does this rule key on" as a thing one
  shared renderer settles once.
- **Row states are a shared vocabulary already**: `removed`, `unfollowed`, `unowned`,
  `tracklist-divider`. They belong to whatever renders a table, not to individual pages.
- **Two tables deliberately off the defaults**, which X should inherit knowingly rather than
  discover: the review queue's `#item-table` and the cross queue's `#cross-item` are 13px with
  their own cell padding (spec §9.5 — cell padding is the one table property Bootstrap 5.3 does not
  expose as a variable, so it is a direct override on Bootstrap's own selector shape).
- **The tenure page's sort links were narrowed to the two columns it still shows** (`tenure`,
  `score`) at W's verify; `total generations` and `runs` sorted by columns §9.12 had removed.

Two traps worth carrying into the spec, both found the hard way in W:

1. A colour on a `<tr>` never reaches its cells inside a Bootstrap table — the framework
   *declares* one on every cell. Row styling goes through `--bs-table-color`.
2. **`text-decoration` does not propagate from a table-row box into its cells either.** The
   strikethrough on removed and unfollowed rows was declared on the `<tr>` and did nothing at all
   until 2026-09-01, on every page that used it, while the dimming beside it worked — so the rule
   looked live.

**Y lands before this and changes what "sorting" has to mean here** (added 2026-09-15). The
click-to-sort owed back from `/playlist/<id>` reordered the rows already on the page — right for a
table that is all there, wrong for Y's paginated lists, where reordering one page of a hundred is
not a sort. Z1 has settled that answer for the API (server-side, `sort=`, an ordered list of keys with a
unique-key tie-breaker, `api-Z1.md` §5.5/§7.4) and Y builds its table on it; X's job is to decide whether that is *the* answer for every table or whether a
fully-present table keeps a client-side sort as well, and to make the renderer carry a secondary
key either way rather than leaving it Y's private feature.

---

## Y — Entity browser: every entity type as one sortable, filterable list

**Not specced.** Own `/flow plan` session. Placed directly after **W**, ahead of X, on 2026-09-15,
when Finn asked for it: *"a simple browser that is just a paginated list of each entity type, with resizable
columns for all of the relevant data we store and sortable. this would be mainly relevant for
sorting things by score, plays, memberships, tenure, etc, across entity types. there should be a
minimal filter box included — like search but a simple exact spelling match on that entity type."*
And the use that motivates it: *"see all songs by half alive, over 2 mins, and then sort them by
memberships, tie broken by plays."*

**Reduced in scope on 2026-09-29: Z1 now owns the query engine, and Y is the UI over it.** Z1
(`docs/specs/api-Z1.md` §7) built `GET /api/v1/<type>` for all eight types, settling every question
this section used to leave open:
- the filter set;
- the three name filters (`q` prefix, `q_contains`, `q_full`, all on `normalize.base_string` with
  spaces removed, so *half alive* finds **half•alive**);
- multi-key server-side sort (`sort=-memberships,-plays`, with a unique-key tie-breaker);
- pagination (50 a page, 200 max);
- date-ranged plays (`from`/`to`, `tz`);
- each item's `metrics` (plays, memberships, generations, tenure), which are Y's columns.

The motivating example is
`/api/v1/songs?artist=<half•alive's id>&min_ms=120000&sort=-memberships,-plays`.
**Read Z1 §7 before planning Y; don't re-derive any of it.**

What is left for Y:

- **The page, built API-first:** it fetches the list endpoint from JS, so a filter or sort change
  doesn't reload the page, and keeps the view in the URL (`replaceState`, the way
  `canonical_viewer.js` syncs `?cross=`) so a view is still bookmarkable.
- **Column resize:** per-viewer state in `localStorage` (the theme toggle set the pattern), via a
  plain `mousedown` on a header edge. No grid library: W §2.2's rule stands, so a session that wants
  one measures the need first.
- **The filter controls and the sort UI** over Z1's params, including how a secondary sort key is
  chosen.
- **Rows still link through `entity_link` and covers through `cover_cell`**. A JS-rendered table
  has to reach the same markup, which is the first real instance of the question Z2 owns:
  server-rendered fragment or client-side rendering.
- **Y is the reference table X generalises from.** Build it with plain `.table`, the shared row-state
  vocabulary (`removed`, `unfollowed`, `unowned`), sort and resize kept in a small separate JS file
  with no page-specific assumptions, and column definitions as data rather than eight hand-written
  `<thead>`s.
- **Where it lives in the navbar** (a new top-level **Browse**, or under the Analytics stub), and
  whether the eight types are one page with a type switcher or eight.
- **Search and browser can point at each other cheaply:** a `/search` type section can link to
  "all *songs* matching this" in the browser with `q_contains`.

---

## V — Site writing clean-up · ABSORBED INTO W

**No longer its own step.** Folded into **W** on 2026-08-30, at Finn's call: W's walkthrough visits
every page and rewrites its layout, which is when the copy on that page is cheapest to fix and when
its faults are most visible. Splitting them would have meant two passes over the same twenty-one
pages, the second one re-reading what the first had just moved.

**The material below stays as reference** — it is the brief W's copy work is executed against, and
the three faults it names are still the three faults being fixed. What is settled from it so far
lives in `docs/specs/ui-framework-W.md`: counts in prose are rendered or dropped, em dashes get a
structural fix rather than a substitution, and a warning uses the warning colour while only a
failure is red.

Placed second-last by decision, 2026-08-24 — it depended on nothing, but it wanted the pages to
have stopped moving, and every step above it adds or reworks copy.

The site is full of small explanatory notes — 70 `class="meta"` paragraphs across the templates as
of 2026-08-24, plus button captions, empty states and list descriptions. They are genuinely load-
bearing: they are why the dev pages are usable without opening a spec. **This is a rewrite pass,
not a deletion pass.** Three distinct faults, and they want different fixes:

**Stale, or built to go stale.** Measured 2026-08-24, not hypothetical:
- `dev.html` says *"the 36 current-favs playlists"*. The `generation` table holds **37**. Already
  wrong, silently, and nothing could have caught it.
- `roundtrip.html`: *"it's the only way we learn where the app's quota ceiling actually is"* —
  true today, false the moment **O** lands.

The durable fix for the first kind is a rule, not an edit: **a count in prose is rendered from the
data or it isn't stated.** Worth landing in `CLAUDE.md`'s *Frontend* section, next to the
thousands-separators rule it sits beside naturally.

**Too specific — implementation vocabulary leaking into the UI.** `scoring.html` renders a literal
spec citation, *"the read-time backstop (docs/specs/scoring-H.md §9.3)"*; `scrobble.html` says
*"production-only by construction"*. These read as notes-to-self rather than as writing for the
person using the page, and the spec reference in particular will outlive the section number.

**Too conversational.** `canonical_cross.html`: *"Usually the answer is no — just hit Enter."*
Chatty, and it also asserts something about the data that nothing keeps true.

Open questions, carried into W: whether there's a house voice worth writing down (terse and
declarative is the obvious candidate; `docs/style_guide.md` is *not* its home, since that guide is
now settled as never being written); whether the fix is per-page or a pass over all of them at once
(**answered in practice: per-page, alongside the layout work**); and how much of the
detail currently in UI prose belongs in the specs instead, with the page saying only what someone
needs to act. Note `feedback-canonical-ui-terminology` — "membership(s)", not "Live#", and no
negative framing like "non-singleton" — is an existing decision this step should absorb rather than
re-litigate.

---

## U — Extras page: Songdoku

**Not specced.** Own `/flow plan` session. Placed last by decision, 2026-08-24 — it isn't part of
the listening-data chain and has no dependency on anything above it, and it's the one step here
that's a toy rather than a library-management tool.

A new **Extras** page (alongside Home/Canvas/Audit/Cover Library/Folder Structure/Analytics in
the navbar), holding at minimum one daily grid game, **Songdoku** — the same shape as
"Puckdoku"/Immaculate-Grid-style sports trivia grids, where rows and columns are each a
criterion and every cell is the intersection: name something that satisfies both. Here, a song
rather than a player.

**Candidate criteria, Finn's list to start from:**
- Two different songs, by two different artists, that happen to share the exact same title — a
  "title collision." Possibly cheap to source: `canonical_detect`'s candidate-grouping already
  surfaces title-matching pairs across artists as review candidates, and a `reviewed_pair` marked
  "not even the same song" *despite* a title match is close to this criterion already labelled by
  hand — worth checking before building a second detector.
- Release year (`album.release_date` / `release_year`).
- Stats from Symr's own data — score (H), play counts, generation/tenure membership, ATG status,
  anything already materialized rather than fetched fresh.
- Featured-artist credits (`track_artist_role = 'featured'`) — "a song featuring X."

Wide open at this stage: daily-vs-anytime, how a guess is checked (exact track match? any track
satisfying both criteria?), scoring/sharing, and how criteria get picked so the same grid isn't
trivially easy or impossible on a library this size. All Extras-page and game-design questions
for the eventual `/flow plan` session, not decided here.

---

## AB — Accounts and real authentication (split into AB1–AB4)

**AB1 done (`docs/specs/accounts-AB1.md`), AB2 done (`docs/specs/accounts-AB2.md`), AB3 done (`docs/specs/accounts-AB3.md`); AB4 not specced.** Added 2026-09-29, at Finn's call, as the prerequisite for **AA**: the MCP server
must be reachable from claude.ai, whose connectors call from Anthropic's servers. That means a URL
reachable from outside the tailnet, which is exactly Q §12's tripwire: *"real authentication becomes
a prerequisite, not a follow-up, and it becomes its own roadmap step."* This is that step.

**Rescoped and split 2026-12-08, Finn's call.** It is no longer only about letting a machine client
in from outside. Symr is to become usable by a few close friends and family — Finn's sister and
girlfriend first — each with **their own account and their own library**, publicly reachable but
invite-only, with a target of **end of December 2026, or end of January 2027** depending on Finn's
time. That is four pieces of work of very different sizes, so it is four steps, each its own
`/flow plan` session, in this order:

- **AB1** — accounts and login (a port of Switchyard's auth).
- **AB2** — per-account data, with a shared catalog. **The big one, and the risky one.**
- **AB3** — per-account v1 API keys (a port of Switchyard's machine tokens).
- **AB4** — go public: exposure, invite-only sign-up, hardening. **Last, by construction** — anything
  reachable from outside before AB2 has separated the data would show every account Finn's library.

Between AB3 and AB4 come **AE** (split into AE1 and AE2) and **AF** (generalising Symr's Finn-specific setup), **F**, **G**
and **G2** (the stats data, the stats pages and the site's UI) and **AD** (onboarding), which finish the "ready for someone who isn't Finn" work; see
their sections.

What all four inherit:

- **Today Symr has no notion of who is asking.** The login guard checks that a Spotify token exists
  on the server; v1 skips even that (Z1 §4.1); and every device on the tailnet has full access,
  including the internal job endpoints. The defences that exist are the tailnet, the loopback-only
  Docker publish, Caddy bound to the tailnet interface, the OAuth state check, the session secret
  with no fallback, and the cross-site write check (`docs/specs/cross-site-writes.md`).
- **401 is reserved for this step.** Z1 deliberately answers a lapsed *server-side* Spotify sign-in
  with 503, not 401 (`api-Z1.md` §4.4), so that 401 can mean "your credentials are wrong" here.
- **The flow skill's `flow-auth` module is the reference implementation** (`modules/flow-auth/` in
  `~/.claude/skills/flow`): its `files/` is switchyard's step O auth (passkeys, logins, email
  notifications, 2FA codes, machine tokens with permission rules, revoking, a fresh-auth gate)
  reshaped as a framework-free core plus a Flask layer, with its tests. AB1's plan session adds the
  module (Finn's call, 2026-12-08: not before, since its CLAUDE.md section states rules that aren't
  true of Symr until AB1 lands) and copies `files/` in once; from then on it is Symr's own code.
  **Done 2026-12-09** on `feat/accounts-AB`: `auth/` and `tests/auth/`, byte-identical to flow's
  `files/` at `6c75f4e`, in their own commit.
  **Use it as a reference, not a drop-in:** change it to fit Symr rather than writing translation
  layers around it. Lessons learned about it go in `.claude/flow/for-harvest.md` for flow's copy,
  and anything Symr adds that other projects could use (a permission model, API keys for AB3, an
  OAuth client kind for AA) goes back as a contributed example. Don't
  reinvent — but security is the exception to KISS (`CLAUDE.md`), so whatever is ported is read
  and understood, not copied blind.
- **Finn's existing library becomes Finn's account.** Nothing in `symr.db` may be lost or
  re-derived wrongly in the move, and production is the source of truth (`fe-pro`'s DB, not the
  laptop's). Back up first, per `SERVER.md`.

### AB1 — Accounts and login ✅ DONE

**✅ DONE → `docs/specs/accounts-AB1.md`**, which is authoritative for what shipped (its departures
list is the record of where it differs from flow-auth and from the plan). Verified and merged
2026-12-09 (local), deployed by the owner after; `feat/accounts-AB` stays open for AB2–AB4. **Took**, from
the session transcripts: plan ~2h35m, implement ~25m, verify ~1h50m to the merge, all wall time on
fe-pro; hands-on was the owner answering the plan's questions and the verify decisions, plus the
production round on phone and laptop after the deploy. Verify's mutation pass found seven
survivors in 50 (among them a `/callback` reconnect no test exercised without a live token) and
one real defect: `SYMR_AUTH_KEY_FILE` defaulted in production, which would have turned startup's
clean refusal into a permission error. The sign-in pages kept flow's bare markup instead of
Bootstrap's; converting them is its own small follow-up.

**Specced 2026-12-09** (on `feat/accounts-AB`). Settled there:
**a second account is impossible**, not merely empty — flow-auth's `owner` sign-up mode, which
closes sign-up once Finn's account exists, and startup refuses any other mode until AB2; v1 stays
open without a sign-in until AB3; sign-ins last 40 days; the auth tables live in their own
`auth.db`.

The Switchyard port: accounts, sign-up and sign-in, passkeys, email notifications, 2FA codes, and
the fresh-auth gate ("sign in again before something sensitive"). Browser sessions only — machine
access is AB3's.

- **Only login, no data split.** After AB1 there can be accounts, but Finn's is the only one with a
  library. Signing up a second account before AB2 must not be possible, or must see nothing; which
  of the two is this step's call.
- **Email needs a sender.** How Symr sends mail (whatever Switchyard uses, or its own) is decided
  here, and is a new outbound dependency for a service that has none today. **The sender is
  `symr@fmje.dev`** (Finn, 2026-12-08), flow-auth's shape (SMTP2GO, a send-only key of Symr's own).
  It moves to a `symr.ca` address at AB4, once that domain has a mailbox; keep the address one
  setting, not a string in templates.
- **The login guard changes meaning.** It currently means "a Spotify token exists"; it becomes "a
  signed-in account", and the Spotify sign-in becomes a property *of* that account (AB2). The
  `/login`/`/callback` Spotify OAuth round-trip keeps its canonical-host redirect and state check
  (T §1).

### AB2 — Per-account data, with a shared catalog ✅ DONE

**✅ DONE → `docs/specs/accounts-AB2.md`**, which is authoritative for what shipped: its two departures lists
(AB2, AB2b) and its *Fixed at Verify* list are the record of where it differs from what is written below and
in its own body. Verified and merged 2026-12-10 (local); the production migration follows by the spec's §12
script. **Took**, from commit times, all on fe-pro the same day: plan to 17:30 UTC (its start is not in the
history), implement ~55m for AB2 and ~30m for AB2b, verify ~1h55m to the merge (19:09 to ~21:05 UTC), against
an estimate of 3–4 h, 2–3 h and ~3 h. Hands-on before the merge was ~15m: the verify decisions and the dev
round (connecting Spotify on dev, the settings page). The estimate was high for implement and about right for
verify. Verify's first mutation pass killed only 32 of 58 and the review found four real bugs (the round-trip's
recheck silently emptied the ISRC arm; the settings switches could not be turned back on; inherited artist
merges showed other accounts' artists; the round-trip re-read its playlist id mid-run) plus three racing
workers; after the fixes, 70 of 76. The lesson for the next big step: its tests were written against helpers
and hand-built requests, never the real run path or what a browser posts, which is where every one of the
four bugs was.

**Specced 2026-12-10 → `docs/specs/accounts-AB2.md`**, which settles everything left open below (per-account
files, grouping and `wanted_uri`, the job slot, alias and grouping sharing — now no voting, auto-group on the
server) and splits the work into AB2 and AB2b: two implement sessions, one verify, one production migration.

Everything in Symr assumes one person today, and AB2 is what changes that. It is by far the biggest
of the four. Things that are one shared thing today and need an answer:

- **Every table** holds one library: playlists, memberships, plays, imports, generations, scores,
  groupings, contexts, the request log, the `meta` flags.
- **Process-wide singletons:** `jobs.py`'s one job slot, the scrobble thread, the scoring recompute
  worker and its `ensure_fresh` connection, search's cached universe. Whether the job slot is per
  account or still global (one person's full pull blocking everyone's) is this step's call; SQLite
  write contention is the constraint either way.
- **The Spotify sign-in:** one token cache file, one set of app credentials from the environment,
  and the round-trip's loader playlist id is a hardcoded constant.

**Per account, settable from the UI** (Finn's requirements):

- **Spotify developer app credentials** (client id and secret) and the account's own token — each
  person registers their own developer app, so their quota is their own. **Security, done fully:**
  a stored client secret and refresh token are credentials at rest; how they are protected (e.g.
  encrypted with a key from the environment), and that the UI never shows a secret back after it is
  entered, are this step's decisions, not afterthoughts.
- **Request usage** — `api_request` attributed to the account whose credentials made the request,
  so `/dev`'s counts are that account's quota.
- **The round-trip loader playlist** — today a hardcoded id; becomes an account setting, with the
  existing name + owner guard (D) still verified live before any write. This is the one place Symr
  writes to *anyone's* Spotify library, so the guard matters more, not less, with more libraries.
- **The scrobbler** runs once per account that has it on.

**What is shared — Finn's call, 2026-12-08.** Pure per-account files would waste everyone's Spotify
requests re-downloading the same catalog, and between people who know each other the overlap will
be large. So:

- **The catalog is shared:** `track` / `album` / `artist` and their joins and `raw_json`, album
  tracklists, artist images, ISRCs, and the facts about Spotify's ids (`track_uri_alias`,
  `track_isrc_absent`, probably `roundtrip_failed_uri`). A track one account fetched, another never
  fetches again. (Some catalog arrives free with a GDPR import anyway; the round-trip resolves it.)
- **Artist aliases are per account with sharing, both directions opt-in:** a setting for *allow
  aliases from others* and one for *let mine go to others*. How a shared alias is applied, and what
  happens when two accounts disagree, is this step's to work out.
- **Undecided, for this step's plan session:** whether canonical grouping (`canonical_group` /
  `track_group` / `reviewed_pair`) is per account or shared the way aliases are; and the same for
  `wanted_uri` and the backfill. A grouping is a judgment, which argues per account; it is also a
  great deal of repeated work, which argues sharing.

**How to split the storage — the lean, to be decided here, not settled.** Before the shared catalog
came up, the lean was **one SQLite file per account**: almost no query changes, Symr only picks the
right file per request. A shared catalog complicates that — it would become a catalog file plus one
file per account, joined with `ATTACH`, and `db.VIEWS` (`played_uri_track`, `resolved_*_artist`,
`track_artists`, …) join catalog tables to per-account ones, which a persistent view in one
attached file cannot do (it would have to become a `TEMP` view per connection). The alternative is
one file with an account id on every per-account table, which leaves the catalog untouched but
touches nearly every query in the codebase. Measure both against the real queries before choosing.

**Catalog-wide controls need a home from day one.** Once the catalog is shared, some controls
act on every account (catalog maintenance, invite codes, the accounts themselves). AB2 can leave
them behind an admin check on Finn's account; **AF** gives them a proper place.

### AB3 — Per-account v1 API keys ✅ DONE

**✅ DONE → `docs/specs/accounts-AB3.md`**, which is authoritative for what shipped (its departures list is the
record of where it differs from the plan). Verified and merged 2026-12-10 (local); the owner deploys and makes
desk-music's key after (the spec's §10). **Took**, from commit times, all on fe-pro the same day: plan to 21:35
UTC (its start is not in the history), implement ~10m to 21:44 UTC, verify ~25m to the merge (~21:55 to
~22:18 UTC), against an estimate of ~45m and ~1h30m. Hands-on before the merge was one decision. Verify's
mutation pass killed 56 of 60; the four survivors were all on the keys page, one of them real (nothing checked
that the Spotify checkbox's own value is one the server accepts, since every test posted `spend=1` by hand);
three tests later, 7 of 7. One thing accepted rather than changed: `GET /api/v1/status` may refresh the token
for a key without the Spotify switch (spec §8). desk-bridge's side shipped first as its step Y.

**Specced 2026-12-10 → `docs/specs/accounts-AB3.md`**, which settles everything below. In short: two
permissions per key (read-only or read-and-write, where `queue_unowned=1` counts as a write, plus a separate
switch for `spotify_request=1`); expiry never/30/90/365 days; keys made on `/account/keys`; a key reaches
only v1; a signed-in browser may use v1 with its cookie, but the two GET options that act (`spotify_request`,
`queue_unowned`) need `Sec-Fetch-Site` same-origin or none. **desk-music's change is its own session in the
desk-bridge repo** and deploys before this step's production round.

The Switchyard machine-token port, for v1: create a key from the UI, permission rules per key,
revoking, and the fresh-auth gate on creating one. A key acts as its account and sees only that
account's library.

- **v1 stops being exempt from login.** AB1 left `/api/v1/` on the gate's allowlist in
  `auth/gate.py` (AB1 D2, so desk-music kept working); removing it is this step. Z1 §4.1 exempts the whole Blueprint from the login guard
  (keyed on `request.blueprint == "api"`, before `get_spotify_client()` can spend a token refresh);
  that exemption becomes "requires a valid key", and the ordering reason still applies — an
  unauthenticated v1 request must be refused before anything can spend a Spotify request.
- **The desk dashboard needs a key when this lands** — it calls v1 today with no credentials.
- **Permissions worth having from the start:** read-only vs the three v1 writes, and whether a key
  may pass `spotify_request=1` at all (Z1 §4.4).

### AB4 — Go public

What becomes reachable from outside the tailnet, and how — read against Q §3.3 and §12.

- **The public domain is `symr.ca`** (Finn, 2026-12-08). Until AB4 Symr stays on `symr.fmje.dev`
  and mails from `symr@fmje.dev`; the move is part of this step. It needs a mailbox on `symr.ca`
  first: Finn's iCloud plan allows 5 custom email domains and all 5 are used, so separate
  mailboxes are an open problem of Finn's, not this step's to solve. `https://symr.ca/callback` is
  already registered in the Spotify app (2026-12-08). The move touches every place the origin
  lives: `SPOTIFY_REDIRECT_URI` (and with it `config.SPOTIFY_CANONICAL_HOST`), the auth origin and
  cookie settings, Caddy/Cloudflare, the mail sender, and the addresses in AH's legal pages.
  `symr.fmje.dev` redirects to it afterwards, or is retired; decided here.
- **Invite-only sign-up — Finn's call, 2026-12-08:** a simple code typed in at the bottom of the
  sign-in screen. No open registration. **Nothing is stored for anyone without a valid code**
  (Finn, same day): the code is checked before an account, an email address or anything else about
  the person is written, so an uninvited visitor leaves no account data at all. What the edge must
  still count (failed-attempt throttling) keeps the least it can and says so in AH's privacy policy.
- **Shape of the exposure:** Caddy on a public interface, Tailscale Funnel (which Q §3.1 rules out
  *today* precisely because nothing authenticates), or something else.
- **Passkeys are bound to their domain.** Any added on `symr.fmje.dev` (from AB1 on) stop working
  after the move to `symr.ca` and are added again; password plus a code keeps working through it.
- **Invite codes replace AB2's invite links.** AB2 switched on flow-auth's invite mode (a link, made by the
  admin, accounts for testing only); this step reshapes it into the typed code above. Since AF2 the links are made
  on the admin portal's Invites page (`/admin/invites`), not `/account`, so the codes land there.
- **Account deletion** (moved here by AB2's plan, owner's call 2026-12-10): the first data that isn't the
  owner's exists from this step on. AB2 keeps it possible: an account's data is one file
  (`accounts/<id>.db`) and its shared grouping/alias decisions carry its id, so deleting means removing the
  file and withdrawing those. AF2's admin portal gives an admin's side of it a candidate home, beside Suspend
  on an account's page; decided here. The sign-in half (security email, fresh second factor) goes back to flow-auth
  through `.claude/flow/for-harvest.md`. AH's privacy policy promises it.
- **Hardening that only matters once it's public:** limiting repeated login and 2FA attempts, and
  whatever else Switchyard does at its edge.
- **Q §12's tripwire sentence** still names "a public hostname, a reverse proxy" as triggers, wording
  that predates Caddy on `symr.fmje.dev` (tailnet-bound); reword it here, since this is the step that
  trips it.

---

## AE — Symr for everyone: settings, feature flags, automation

**Split into AE1 and AE2 while planning (owner's call, 2026-12-10)**, both on `feat/everyone-settings-AE`, each
with its own spec and three phases:

- **AE1 ✅ DONE → `docs/specs/everyone-settings-AE1.md`**, which is authoritative for what shipped (its
  departures list, 12 items, is the record of where it differs from the plan): the generations switch,
  hand-picked generations with a suggestion pattern, the score without tenure (total weighted plays in its
  place, the owner's pick from the measurement), the memberships half-value derived per account, "all followed
  playlists contribute to my taste" (renamed at Verify), the album backfill without generations, creating the
  round-trip playlist, and the navbar changes. Its §9 made a copy of the owner's production library for
  measurement (`data/prod-copy/`, agent-local), which AE2 reuses and AE2's Verify deletes. Verified and merged
  2026-12-11 (local); the owner deploys and runs one Refresh after (spec §10).
  **Took**, from commit times (UTC): plan to 02:42 on 12-11 (its start is not in the history); implement to
  17:32, about 15h elapsed, which spans the owner's night and the measurement decision in the middle of it, so
  it says little about working time against the ~1h30m–2h30m estimate; verify ~1h55m to the merge (~17:38 to
  ~19:35), against ~1h30m. Verify's hands-on was about 30m: permission for the one real playlist creation and
  deleting it, a password reset on the dev account, and the browser round.
  **Verify's measurements.** Mutation killed 106 of 126 mutants; the survivors were untested paths and no code
  bug (among them the deploy migration of the ownership columns and the upsert that fills a stored playlist's
  owner on the first Refresh), plus one test written wrong; after 15 new tests, 20 of 21, the last being an
  unspecified tie (two playlists starting at the same instant). On the owner's copy 16.1% of versions have been
  in a generation (the floor is 5%), so the owner keeps H's formula. **The score buttons' cost (D9)**, on the
  owner's copy: Top 50 songs reaches 20 albums, ~20 requests plus ~7 for the round-trip; Top 200 songs 63
  albums, ~63 plus ~15. The counts stay 50 and 200; there is no measured daily budget to weigh them against
  until O (request budgets). The one real create (`POST /v1/me/playlists`, 201) is recorded in
  `docs/spotify_constraints.md`. Found at Verify and fixed: this step's `auth/base.html` change had made the
  dev sign-in page always render signed out (a Jinja variable leak), so the dev label now links to that page,
  which links on to `/login`.
- **AE2 ✅ DONE → `docs/specs/everyone-settings-AE2.md`**, which is authoritative for what shipped (its
  departures list, plus two changes the owner made at Verify): automatic refresh per account (Default every 12h
  with an adaptive skip, a fixed interval, or Off; production-only; waits for the first pull), flash notices in
  both page shells with two standing refresh banners, and auto-group in two kinds, certain (today's rule at 5s,
  case-blind ISRC) and guessed (the review queue's pre-fill plus three fixes, applied by default and still in the
  queue), chosen from a measurement on AE1's production copy (`docs/everyone-settings-AE2/`); and `migrate_ae2`,
  the owner's one-time account update, run at deploy through `/srv/fe-pro/review/symr-AE2.sh`. Verified and
  merged 2026-12-11 (local); Verify deleted the production copy and `data/ae2-measure/`.
  **Took**, from commit times (UTC): plan from AE1's merge (~19:35 on 12-11) to the spec at 23:05, ~3h30m
  including the measurement; implement 23:05 to 23:30, ~25m between the spec commit and the implement commit,
  against ~2h–3h estimated (the same direction as every AB implement); verify ~23:55 to the merge at about 00:45
  on 12-12, ~50m, against ~2h. The owner's hands-on was about 15m: four answers, the browser round, and a laptop
  tunnel that had lost its port. Still to come: the owner's `deploy.sh` and the review script, ~10m.
  **Verify's measurements.** Mutation killed 79 of 99 mutants; the survivors were untested paths and no code bug,
  among them the catalog upgrade that adds `certain`, the scheduler catching one account's error, and four of
  the command's safety checks. After 26 new tests, 104 of 108, the rest equivalent or accepted. One older
  concurrency test (`test_two_accounts_and_two_connections_of_one_account_all_finish_writing`, AB2) fails with
  "database is locked" when several suites run at once, which made the first mutation round count two false
  kills. **On the owner's production copy** the new auto-group stores 1,075 certain groups (2,345 tracks); the
  command makes 22 same-ISRC joins and 3 voice-memo splits and deletes 472 own decisions, keeping 17 that
  override older ones; the review queue goes from 64 items to 63. **Changed at Verify** (owner's calls): step 3
  as built deleted 2,936 decisions, about 2,460 of them only keeping tracks apart, which a later guess could
  then have joined unseen, so those are kept; and the scheduler's hold after a run now ends once a pull
  completes, so a shortened interval applies from that pull.

Added 2026-12-08, Finn's call. Symr is built
around Finn's own conventions and habits, many of which will not be true for anyone else. This step
finds them and makes each one a setting, a feature flag, or automatic.

Finn's starting list:

- **(AE1) Feature flags for conventions not everyone has.** Generations first: not everyone keeps
  semver-named current-favs playlists. **Scoring depends on this** — tenure is a scoring input
  (H), so an account with generations off needs a score that is still on the same absolute scale
  without it; that is a scoring question, not a UI one.
- **(AE1) Customisable generation detection**, or simply letting an account pick its generations by hand
  from all its playlists, instead of `generations.py`'s `vXX.Y.Z` confirm-on-pull rule.
- **(AE2) Automatic library refresh**, on a schedule, in addition to the manual one — per account, and
  spending that account's own quota (R's reasoning about recurring unattended spend applies).
- ~~Running the auto-group automatically~~ — **moved to AB2b** (`docs/specs/accounts-AB2.md` §9.5, owner's
  call 2026-12-10): the server runs it over the whole catalog when new tracks appear, and its button and undo
  are gone.
- **(AE2) Loosening what has to be grouped by hand**, so more is auto-grouped. Detection's rules were
  tuned for Finn sitting at the review queue; someone who won't do that needs a better default.
  **Measure it against the owner's own groupings:** AB2b's migration compares auto-group with every hand
  grouping the owner made (§9.7); reuse that comparison to score a looser rule, then delete the owner's own
  decisions the new rule agrees with, so the owner inherits auto-group everywhere it is right.

Anything else of the same kind found while planning belongs here too. AE1's planning found that Finn All, ATG
and CI/CL appear nowhere in the running code (every feature built on them is still a feature idea), so they
need no flag yet; each such feature ships behind its own setting when built (`feature_ideas.md`).

---

## AF — Dev mode and the admin portal

**Split into AF1 and AF2 while planning (owner's call, 2026-12-12)**, both on `feat/dev-mode-AF`, each with its own
spec and three phases:

- **AF1 ✅ DONE → `docs/specs/advanced-mode-AF1.md`**, authoritative for what shipped (its "Where the implementation
  departed" list carries Verify's changes: the suggestion counting pairs, a returned suggestion staying until dismissed
  or empty, Recent changes collapsed, linked sample tracks). Verified and merged 2026-12-11 (local); `feat/dev-mode-AF`
  stays open for AF2. **Took**, from commit times (UTC, 12-12): plan from AE2's merge (00:31) to the spec at 01:43,
  ~1h10m; implement 01:43 to 03:47, ~2h05m against ~1h–2h estimated (the first implement since AB to run over, it
  being the widest diff yet: 77 files); verify 03:48 to the merge at about 04:45, ~1h against ~1h30m–2h. The owner's
  hands-on was about 35m: two browser rounds and the answers between. Still to come: the owner's `deploy.sh`, ~5m;
  no migration. **Verify's measurements:** mutation killed 46 of 54 targeted mutants, then all 57 with the added
  tests; the survivors were untested paths and no code bug. The one real gap was the permanent non-5xx route sweep
  running with Advanced off, where every Advanced endpoint was only the gate's 404; it now also runs with the switch
  on. Specced 2026-12-12: "Dev mode" is called **Advanced options** in the
  UI and `/advanced` in URLs. Today's seven `/dev` pages become four normal pages (Playlists, Plays, Grouping and
  Aliases, Data Import) and five Advanced pages in a sidebar layout (Library pulls, Grouping with the review queues,
  Data Import with the scrobbler, Round-trip, Scoring), with cross-links between each pair; a per-account switch, off
  by default, 404s the Advanced pages and their endpoints. Also a suggestions queue on the home page, and the
  round-trip running by itself in production after each completed pull and right after an import. Planning found
  nothing on the dev pages acts on the whole catalog, so AF1 needs no admin gate.
- **AF2 ✅ DONE → `docs/specs/admin-portal-AF2.md`**, authoritative for what shipped (its "Where the implementation
  departed" list carries Verify's one change: every portal response is `Cache-Control: no-store`). Verified and
  merged 2026-12-12 (local); `feat/dev-mode-AF` stays open. **Took**, from commit times (UTC, 12-13): plan's start
  is not in the history, the spec at 02:16; implement 02:16 to 02:34, ~20m against ~1h15m–2h estimated (the third
  implement in a row well under its estimate: AE2's took ~25m); verify about 02:55 to the merge at about 03:30,
  ~35m against ~1h–1h30m. Deployed 2026-12-13 (local) with no migration (both new tables migrate themselves at startup),
  and the spec's §13 production round passed with the owner, on the test account an earlier invite made (no new
  sign-up: that path is unchanged; the portal's invite was made and revoked instead). The owner's hands-on was
  about 20m: answers, the deploy and the two rounds. **Verify's measurements:** mutation killed 65 of 76 targeted mutants;
  all 11 survivors also survived the whole suite and none was a code bug (unread values: the Accounts page's dash
  and separators, both exception lists' order, the auto-group worker's state, the latest sign-in, a repeated off,
  an expired invite's revoke, a half-way sign-in on suspension); with the added tests 10 die, and the open-invite
  list's order, which the spec leaves open, is the one left. Specced 2026-12-12. A portal at `/admin` (not a
  separate admin account) for any account with the admin flag, today the owner's only; the flag is still granted
  only by a command on the box. Every page and action behind the fresh second factor. Five pages: Accounts (a page
  per account with **Suspend** and the **contribute switch**, which replaces AB2's D17 "contributing is always on"),
  Invites (moved off `/account`), Auto-group (Run now, the run log), Catalog exceptions (the failed-uri and no-ISRC
  lists, whose two clears leave the Advanced Round-trip page), and the admin Log. Also a sixth Advanced page, **Symr
  Stats**, which takes the requests line from the Advanced sidebar. Estimate: implement ~1h15m–2h, verify
  ~1h–1h30m, the owner's ~35m (a production round with an invited test account at a second email address).

The original entry, added 2026-12-08, Finn's call:

- **Move everyday tools out of `/dev` into the main site.** Several dev pages are things any account
  needs (pulling the library, importing history, the round-trip, the review queue, artist
  curation). They move into the site proper; what stays is shown only with a per-account
  **dev mode** setting.
- **An admin portal for what is catalog-wide.** With a shared catalog (AB2), some controls act on
  every account, and Finn wants his own account to become a normal one rather than the special
  case. Those controls move to either a **separate admin account** or an **admin portal reachable
  from Finn's account** — which of the two is this step's call. Either way it sits behind the
  fresh-auth gate (AB1).
- `_DEV_PAGES` (the one list both `/dev` and the navbar gear render from) is where this starts.

---

## AD — Onboarding

**Split into AD1 and AD2 (owner's call, 2026-12-12, while planning AF1).** Each is its own `/flow plan` session.
- **AD1 ✅ DONE → `docs/specs/onboarding-AD1.md`**, authoritative for what shipped: its "Where the implementation
  departed" list, then its "Changed at Verify" list, which reordered the flow after the dev round (owner's calls:
  the quiz after connecting, the playlist pages while the pull runs, the wait last and skipped when done, a
  refresh after restoring deleted playlists, the fresh second factor at 15 minutes everywhere and asked before the
  form). Verified and merged 2026-12-14 (local) on `feat/onboarding-AD`, which AD2 shares. **Took**, from commit
  times (UTC, 12-14): the spec at 05:38; implement to 06:47, ~1h10m against ~3h–5h estimated; verify 06:47 to
  07:07 and 16:12 to the merge at about 17:35 (the owner away between), ~1h45m against ~1h30m–2h30m. The owner's
  hands-on was about 1h20m, the dev round and its changes. Deployed 2026-12-14 (local) with no migration
  (auth migration 4 and the catalog's `problem_log` apply at startup). **The production round** passed with the
  owner, stopping before Connect so it spent no Spotify requests: an invite from the portal, real mail, pages 6 to
  13, a report shown on the Errors page, the CSP on `/signup` still admitting nothing inline. It found three
  sign-up bugs, fixed and redeployed the same evening (the spec's verify list): the Premium answer lost when the
  form came back with a problem, a failed send landing on a slide that could not submit, and no sign of progress
  after Agree. The one failed send was a network error reaching the mail provider, shown on the page as it should
  be. **Measured in the dev round** (the owner's own library, 157 playlists): the whole flow
  21m40s, about 14m without a 7-minute pause on page 7, so page 6's 15 minutes stands; the first pull 1m51s and
  265 requests, and the export import (100k plays) done before it; the wait page opened at 77% and waited 45s
  (before the reorder). **Verify's measurements:** mutation killed 100 of 120 targeted mutants on the implement's
  tests (the 19 real survivors were unobserved values, each given a test) and all 33 on Verify's own changes.
  Found by driving it: "I don't have one" lost to a playlist left ticked, and page 20 deleted a reopened
  account's generations that the name pattern did not fit.
- **AD2 — the walkthrough of the site. Not specced.** After **G2**, before AH and AB4: the walkthrough bullet below,
  since it documents the pages F, G and G2 change. AF1 renamed dev mode to **Advanced options**.

The original entry (moved ahead of AB4 2026-12-08, Finn's call), added 2026-12-08, Finn's call: the guides
that make Symr usable by someone who has never seen it.

- **Setup guides:** creating a Spotify developer app (with the redirect URI to register) and entering
  its credentials; signing in to Spotify through it; requesting the GDPR extended streaming history
  from Spotify and importing it when it arrives (it takes days); creating the round-trip loader
  playlist and entering it; and whatever else AB2/AE leave as a per-account setting.
- **The first library pull is part of onboarding** (AE2): automatic refresh waits for an account's first completed
  pull and shows a banner until then, so onboarding must run it.
- **A setup quiz sets every per-account setting** (owner, 2026-12-10, planning AE1): page by page, following a
  branching flow chart, so an account is configured one way or the other from the start and no default really
  matters. AE1 and AE2 build the settings; the quiz only sets them, through the same writers `/settings` uses.
  The owner's draft:
  - *"What do you do with the songs you like right now?"* Add them to Liked Songs / add them to a specific
    playlist / add them to playlists by mood, genre, etc. / just queue or play them, no playlist.
  - If one of the first three: *"What do you do when you get tired of them?"* They stay there forever anyway /
    I create a new playlist with all the songs I still like / I remove them from the playlist(s) / I delete the
    playlist(s). The second answer, and usually the fourth (a deleted playlist keeps its history in Symr, and
    unfollowed playlists can be picked as generations), turn **generations** on.
  - *"Do other people's playlists count as yours?"* with subtext like "Should we use followed playlists that
    aren't yours to determine your taste?" (AE1's switch).
  - *"Do you have Spotify Premium?"* first, with subtext like "Do you or your family pay for Spotify?", since a
    developer app needs it.
  - As features land they add their own questions: *"Do you have a catch-all playlist you never remove
    from?"* (then pick it) for the Finn All dedup and cross-checks; *"Do you have a playlist of songs you've
    been meaning to listen to?"* (then pick it) for CI/CL features.
  - The memberships half-value is **measured, not asked** (AE1 derives it per account); a quiz asks only what a
    user can answer about themselves.
- **The round-trip playlist's "Create it for me" button** (AE1, on `/settings`) moves into onboarding.
- **Offer to turn the scrobbler off.** AB2 starts it on for every account (owner's call, 2026-12-10);
  onboarding is where a new person chooses.
- **(AD2) A walkthrough of the site:** what each page does, what to click, and in what order on day one —
  including what Advanced options (AF1) shows.
- **Placed after AF, F, G and G2** because it documents the pages and settings AE, AF, F, G and G2
  settle (G2 sets the tone the walkthrough follows);
  written before them it would describe a site that is about to change. It comes before AB4 so the
  site is documented on the day it goes public. **Since the split this holds for AD2 only**; AD1 comes before F.

---

## AA — MCP server

**Not specced.** Own `/flow plan` session, after **AB**. Added 2026-09-29: the API in Z1 was planned
*"that will also work well with a future mcp server"*, and Finn wants it usable from claude.ai too.

What it inherits:

- **Its data source is Z1's v1 API.** The things Finn named as most important for it are
  generations, play history, top songs by score, plays or memberships (optionally within a date
  range), and quick lookup of specific entities. All are v1 endpoints already: lists with `sort` and
  `from`/`to`, `/plays`, `/plays/timeline`, `/generations`, search, details and `/status`.
- **Hand-designed tools, not one per endpoint.** Z1 deliberately has no OpenAPI document, on the
  reasoning that a model does better with a handful of task-shaped tools with written descriptions
  than with dozens shaped like endpoints. `GET /api/v1/` (the self-describing index) is the reference
  the tool descriptions are written from.
- **Spending Spotify requests is opt-in and loud** (`spotify_request=1`, Z1 §4.4). Whether the MCP
  ever passes it, and whether it may trigger anything on the internal endpoints (a refresh, never a
  full pull, never the round-trip, per Z1 §3.2/§3.3), is this step's decision.
- Where it runs (on `fe-pro` beside Symr is the obvious candidate) and which transport, decided here.
- **How it signs in — the expectation, recorded 2026-12-08 when AB was split, to be checked here
  rather than trusted.** claude.ai's custom connectors are expected to authenticate with OAuth
  (claude.ai sends the user to the server's own login and consent page) rather than take a pasted
  key, so AB3's API keys would not serve it directly. The plan is therefore **not** a second auth
  system: AA adds an OAuth authorization layer on top of AB1's accounts and login page, and an MCP
  session acts as one account and sees only that account's library (AB2). If claude.ai turns out to
  accept a static key after all, AB3's keys are the simpler answer.

---

## AG — Emailed listening reports

**Not specced.** Own `/flow plan` session, some time after **AB4** (release). Added 2026-12-08,
Finn's call: weekly or monthly listening reports emailed to each person who opts in.

- **Opt-in, per account** — off unless the account turns it on; weekly vs monthly is the account's
  choice (or both — decided here).
- **Builds on F's stats** — the report is a summary of what the stats pages already compute, not a
  second way of computing it.
- **Needs AB1's email sender**, and is the first thing Symr would send on a schedule with nobody
  watching.

---

## AH — Legal pages: privacy policy, cookies, terms

**Not specced.** Own `/flow plan` session, after **AD** and before **AB4**. Added 2026-12-08, Finn's
call: the legal documents a public Symr needs, linked where they have to be seen.

- **The admin portal (AF2) is something the privacy policy must cover:** an admin sees every account's email
  address, sign-in and pull times, scrobbler and refresh errors and request counts, can suspend an account and turn
  its contributing off, and every admin action is logged with its target, kept forever.

- **Start from satura's documents, don't write new ones.** Finn already has a privacy policy, a
  cookie policy and terms of use made through a policy-generator site for satura
  (`FinnE145/Satura`, `app/templates/privacy-policy.html`, `cookies.html`, `terms_of_use.html`, and
  `settings_about_legal.html` linking them). This step adapts those to Symr, changing only what has
  to change, rather than inventing legal text or going through the generator again. Which generator
  made them, and whether its terms allow reuse for a second site, is the first thing to ask Finn.
- **Spotify's Developer Terms set minimums** (Finn quoted them 2026-12-08; re-read the current terms
  at plan time). **§11:** an end-user agreement users must agree to, which at least (a) makes no
  warranties on Spotify's behalf and disclaims all implied warranties for the Spotify Platform,
  Service and Content (merchantability, fitness for a purpose, non-infringement); (b) prohibits
  modifying or making derivative works of them; (c) prohibits decompiling or reverse-engineering
  them, to the extent the law allows; (d) says Symr is responsible for its own product and disclaims
  liability on the part of third parties such as Spotify; (e) names Spotify as a third-party
  beneficiary entitled to enforce it. **§12:** a privacy policy shown *before* sign-up, a complete
  and accurate disclosure that tells users (a) their data is subject to it; (b) what is collected;
  (c) how it is collected, used and shared; (d) how to contact Finn about their information;
  (e) the use of cookies; (f) whether third parties may place cookies to track browsing; (g) their
  options for managing cookies. Satura's documents won't carry §11's Spotify clauses; adding them is
  this step's main change.
- **Invite-only is the main risk control** (Finn, 2026-12-08): nobody uses Symr without a valid invite
  code and Finn's permission, and **nothing is stored for anyone without a valid code** (AB4). The
  terms say so outright: use of the site is permitted only to people holding a valid invite code
  with Finn's express permission, and anyone else is not allowed to use it. That limits who may
  use the site; it does not remove what the documents owe the people who *are* invited, or
  disclosure of what is recorded about anyone who merely reaches the site (Caddy/Cloudflare
  request logs, failed-attempt throttling).
- **What they describe has to be true of the code.** The privacy policy lists what Symr actually
  stores per account: Spotify library and profile data, uploaded streaming-history exports,
  scrobbled plays, email address, credentials (in flow-auth's hashed forms), the API request log,
  backups and how long they are kept. Check each claim against the schema, not from memory, and name
  who data goes to (Spotify, the mail provider, Cloudflare at AB4).
- **Cookies:** Symr sets only what sign-in needs, and no third party sets any. Whether that needs a
  consent banner or only §12's disclosure is this step's call; an analytics cookie would change it.
- **Also check:** Canadian privacy law (PIPEDA, and Ontario's), and the mail provider's sender rules.
- **Linking:** a footer link on every page, including the public sign-in and sign-up pages; sign-up
  shows the privacy policy and requires agreeing to the terms before an account exists (§11, §12);
  the pages join flow-auth's short list of what answers without signing in, and the test that keeps
  that list short gains them. Each carries a last-updated date, and a material change is mailed to
  accounts (AB1's sender).
- **Addresses in them** (contact email, site URL) are written for `symr.ca`, which AB4 moves to.
- **Finn decides the content.** The step adapts and drafts, and lists anything Finn should have
  checked by someone qualified.

---

## Cross-cutting notes

- **Statistics from the source inventory are one-run findings, not features.** Its archetype shares, 9-week half-life, and quartile tables came from a single analysis pass, and its own record shows a 3-month comeback threshold classified 58% of the library as comebacks before being tightened to 6 months. Every threshold belongs in config; every published statistic must be recomputed, never hardcoded.
- **Grouping stays a query-time lens.** `docs/specs/canonical-tracks.md` guarantees nothing mutates `track` or `membership`. That makes two things the source inventory flagged as easy-to-get-wrong — "merges must keep the earliest `added_at`", "generation membership must be unioned" — structurally impossible to get wrong here; they fall out of `MIN(added_at) … GROUP BY version_id`.
- **Right-censoring must be explicit.** Anything first seen in the last two generations hasn't had a chance to survive yet. The inventory measured ATG tracks peaking at a mean of week 72 versus week 17 for non-ATG, so material under ~18 months old is genuinely unevaluable — worth surfacing in the UI, since the instinct is to judge far sooner.
- **The snapshot holds one pull's worth of state.** `membership.removed_at` has 4 rows. Frozen old generations are unaffected, but patch removals from the active version before the first pull are invisible. "Dropped from current-favs" is only observable going forward.
- **Genre is deferred, not impossible.** It needs a non-Spotify source. ISRC is populated for 100% of library tracks and MusicBrainz supports ISRC lookup, so ISRC → recording MBID → MusicBrainz/Last.fm tags is the route when it's wanted. **Artist imagery is no longer on this list** — K gets it from `GET /v1/artists/{id}`; only richer-than-Spotify imagery would need Wikidata → Wikimedia Commons.
