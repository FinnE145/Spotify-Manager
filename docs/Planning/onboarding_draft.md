# Onboarding (roadmap step AD): draft for the planning session

Prepared 2026-12-11, overnight, while the owner slept, as input to the later `/flow plan AD` session. **Nothing here
is decided.** Recommendations are marked *Recommend*; open points are marked **OPEN** and collected in section 12.
Anything about Spotify's own behaviour that the repo's docs cannot confirm is marked **UNVERIFIED** and must be
checked against Spotify's current documentation (or by doing it on a fresh account) before the guide is written.

Sources, all in this repo: `docs/Planning/roadmap.md` (the AD entry, around line 1987; the step order, lines 195-330),
`docs/Planning/feature_ideas.md` (the conventions rule, top), `docs/specs/everyone-settings-AE1.md` (AE1),
`docs/specs/accounts-AB1.md`, `accounts-AB2.md`, `accounts-AB3.md`, `docs/spotify_constraints.md`,
`docs/specs/host-on-fe-pro-Q.md` §3.2, `templates/settings.html`, `app.py`'s settings routes, `CLAUDE.md`.
Commits `d357db8` (AE split, AD's setup quiz, "conventions behind a setting") and `ac51d4f` (the AE1 spec) are what
the last planning session added.

**State of the code when this was written.** AE1 is being implemented on this branch and the working tree is ahead of
`HEAD`: `/settings` already has the Generations card, the Library switch and "Create it for me", `generations.py` has
the three settings and `set_settings`, `db.py` has `count_others`/`set_count_others`, and `docs/everyone-settings-AE1/`
holds a scoring measurement whose decision is not recorded in what I read. So this draft treats AE1's settings as the
settings the quiz will drive, but any detail of AE1 may still move. AE2 (automatic refresh, looser auto-group) has only
the roadmap's text (`roadmap.md` §AE) and is not specced.

---

## 1. Ground rules this draft follows

From the roadmap's AD entry and `CLAUDE.md`:

1. **The quiz only sets settings, through the same writers `/settings` uses** (`roadmap.md`, AD entry). It adds no
   setting of its own except what onboarding itself needs (section 9).
2. **A quiz asks only what a user can answer about themselves.** The memberships half-value is measured, not asked
   (AE1 §5.3).
3. **No default should really matter**, because the quiz sets everything one way or the other (owner, 2026-12-10).
   But a skipped quiz must still leave a sane account (section 9.4).
4. **Features built on the owner's conventions ship behind a per-account setting and add their question to the quiz**
   (`feature_ideas.md`, top). The quiz is therefore a registry that later steps append to (section 9.5).
5. **UI copy** (`CLAUDE.md`, Frontend): terse and plain, no em dashes, no loose hint text. An explanation goes in an
   info popup beside its field or in a defined help slot. Write one only for what the user could not tell from the page.
   In this draft a popup text is written `[info: ...]`. The site's existing popup is the `help()` macro in
   `templates/settings.html` (a Bootstrap popover opened on click by `static/js/settings.js`); AD should move that macro
   to `_macros.html` and reuse it.
6. **Never red versus green alone** (the owner is red-green colourblind). Every step status in the checklist is an icon
   plus a word: "Done", "To do", "Waiting", "Blocked", never only a colour.
7. **Counts over 999** get thousands separators on both the server and the live-update path (`CLAUDE.md`).
8. **A count in prose is rendered from the data or not stated.** The cost lines in this draft ("about N requests") are
   all computed values, never constants in copy.
9. **The repo is public:** no person's name, no personal relation. The draft says "the owner".
10. **Commands for the owner go in chat.** Not relevant to AD's code, but any one-time server step AD needs (there
    should be none) follows the `run-reviewed` rule in `CLAUDE.md`.

---

## 2. Inventory: everything a new account needs or could want

"Ask?" is my recommendation: **Must** (nothing works without it), **Ask** (a real choice with a cost if wrong),
**Default** (a default does the job; keep it on `/settings` only), **Measure** (detect it, confirm if cheap), **Show**
(not a choice, but the user should be told).

### 2.1 Exists today (or is in AE1's working tree)

| # | Item | Lives in | Default | Ask? | Cost if wrong |
|---|---|---|---|---|---|
| 1 | Spotify app client id and secret | `spotify_app` table in the account file; `/settings` card; `POST /settings/spotify-app` (`app.py`), needs a fresh second factor and sends a security email; id must be alphanumeric, at most 64 characters, secret at most 128 | none | Must | Nothing works: every page redirects to `/settings?problem=no_app` (`require_spotify`, `app.py` ~line 170) |
| 2 | Redirect URI to register | `config.SPOTIFY_REDIRECT_URI`, shown read-only and copyable on `/settings` | the deployment's (`https://symr.fmje.dev/callback` today; AB4 moves it to `symr.ca`, `roadmap.md` §AB4) | Show | A mismatch makes Spotify refuse the connect. **It changes at AB4, so existing users' apps will need the new URI added** (section 11, item 4) |
| 3 | Spotify connection | `/spotify/login` then `/callback`; token sealed in the account's `spotify_app` row; scopes in `config.SPOTIFY_SCOPES`: `playlist-read-private playlist-read-collaborative user-library-read playlist-modify-private user-read-recently-played` | none | Must | No data. Connecting as the wrong Spotify user is silent until the loader guard refuses (section 11, item 7) |
| 4 | Round-trip loader playlist | `meta.roundtrip_playlist_id`; `POST /settings/playlist` (name and owner verified live, one request) and "Create it for me" (`roundtrip.create_loader`, AE1 §7) | none; the round-trip refuses to start without one (AB2 §6.4) | Ask only on the history path | Wrong id is refused by the guard, so the damage is a refused run, never a write to a real playlist (AB2 §6.4; `docs/spotify_constraints.md` "Playlist writes") |
| 5 | Generations on/off | `meta.generations_enabled`, `generations.set_settings`; absent means on (AE1 D2) | on | Ask | Scores include or drop tenure; navbar, strip and pages appear or vanish; **fully reversible, data kept** (AE1 D3). Recompute on change |
| 6 | Suggest new generations | `meta.generation_suggest` | on | Default | Banner noise, or a missed generation; low |
| 7 | Generation name pattern | `meta.generation_pattern`, default `v#.#.#`; `*` any text, `#` digits, `?` one character (AE1 §3.2) | `v#.#.#` | Ask, **but only after the first pull** (needs the user's playlist names) | No suggestions offered; low |
| 8 | Hand-picked generations | `generation` table; `/generations` Add, reorder, Remove (AE1 §3.3, §3.5) | none | Ask, after the pull | Wrong order or membership shifts scores until fixed; reversible |
| 9 | All followed playlists contribute to my taste | `meta.count_others_playlists`; `db.set_count_others` | off (AE1 D13) | Ask | Taste is skewed by every followed playlist, or a followed playlist the user loves is ignored; reversible; recompute. **Has no effect until a pull has filled `snapshot.owner_id`** (AE1 §4.1: unknown counts as own) |
| 10 | Scrobbler | `meta.scrobble_enabled`, absent means on; `scrobble.set_enabled`. One loop serves every account that has a token (`scrobble.serve_due`); about 100 minutes between polls, 14.4 requests a day (`roadmap.md` §R; `scrobbling-R.md` §4.2) | on (AB2, owner's call 2026-12-10) | Ask, **before Connect** | Off loses plays Spotify only serves for the last 50 (`docs/spotify_constraints.md`: "a missed window is unrecoverable"); on spends about 15 requests a day of the user's own quota |
| 11 | Inherit other accounts' hand grouping decisions | `meta.inherit_shared`, `decisions.set_inherit`; absent means on (AB2b D18) | on | Default | Others' hand decisions apply to the user's groups; the user's own always win. Jargon-heavy, so not a quiz question |
| 12 | Contributing own grouping decisions to the shared list | no switch (AB2b D17: "contributing is always on", the switch is AF's) | always on | Show | A privacy fact to disclose, not a choice (section 11, item 14) |
| 13 | History export upload | `/import` (Data Import), `POST /api/history/import`; zip up to 150 MB (`config.MAX_CONTENT_LENGTH`; the owner's was about 66 MB) | none | Ask (do you have it, or need to request it) | Without it, scores rest on memberships and the scrobbler's recent plays only |
| 14 | Round-trip run | automatic since AF1 (after each pull and each import; manual on `/advanced/round-trip`); cost `2 * ceil(n / 100) + 3` requests (`roundtrip.requests_estimate`); the owner's real runs were 125 requests for 6,085 uris and 33 for 1,465 (`roadmap.md` §D, §M) | not started | Offer after import, show the estimate | Spends quota; never writes anything but the loader playlist |
| 15 | First pull | Refresh on `/playlists`, Full pull on `/advanced/library`; the owner's cost 232 requests for 143 pullable playlists (`roadmap.md`, "A full snapshot pull cost 232 requests") | not started | Must | Dev-mode quota exhaustion gives a lockout of about 24 hours (`docs/spotify_constraints.md`, "Rate limits") |
| 16 | Per-playlist exclude | `snapshot.excluded`; a toggle on `/playlist/<id>` | none excluded | Ask once, as "skip playlists I follow but didn't make" (idea, section 11 item 8) | Excluded playlists are not read, so their tracks never enter the library |
| 17 | Album backfill | `/advanced/round-trip`, generation buttons (7 or 2 generations) or, with generations off, top 50 / top 200 songs (AE1 §6) | none | Default (tour only) | Spends requests; every button shows its estimate first |
| 18 | API keys | `/account/keys`, behind a fresh second factor (AB3) | none | Default (tour only) | None; only for the owner's other tools |
| 19 | Sign-in security | `/account`: password, authenticator, passkeys, recovery codes (AB1) | made at sign-up | Check, do not duplicate | See section 3.1 |
| 20 | Theme | `localStorage.symr_theme`, follows the system if absent (`CLAUDE.md`, templates) | system | Default | None |

### 2.2 Does not exist yet, but the roadmap implies it

| # | Item | From | Default | Ask? | Notes |
|---|---|---|---|---|---|
| 21 | Automatic library refresh cadence | AE2 (`roadmap.md` §AE: "on a schedule, per account, spending that account's own quota") | off | Ask when it lands | The scrobbler is the precedent: recurring unattended spend is the thing the roadmap treats carefully (§R). Suggested options: Off / Daily / Weekly. Needs AE2's real options |
| 22 | Auto-group looseness | AE2 ("loosening what has to be grouped by hand") | server decides | Do not ask | The point of AE2 is a better default. If it ever gets a knob, "how much do you want to review by hand" is the question |
| 23 | Catch-all playlist (the owner's append-only master playlist today, never removed from) | `roadmap.md` AD entry; `feature_ideas.md` | none | Ask, when its first feature lands | Question: "Do you have a catch-all playlist you never remove songs from?", then pick it. Feeds the dedup and subset cross-checks in `feature_ideas.md` |
| 24 | "Songs to listen to" playlist (CI/CL today) | same | none | Ask, when its first feature lands | "Do you have a playlist of songs you've been meaning to listen to?", then pick it |
| 25 | ATG playlist | `feature_ideas.md` (ATG scan pointer, ATG subset check) | none | Ask, when its first feature lands | The repo files I read never expand "ATG" in a way I can reuse in copy. Wording must be defined by that feature's spec, not guessed here |
| 26 | **Time zone** | not in the roadmap; found here | `resources.DEFAULT_TZ = "America/Toronto"`, the owner's (`resources.py` line 52); v1 takes a per-request `tz` (`api.py`) | Measure | The stats pages (F, G: "this day, week, month", `roadmap.md` §F/G) need the account's calendar. See section 11, item 5 |
| 27 | Display name / how the app addresses the user | `spotify_user_name` is stored at connect (`db.py`) | Spotify's display name | Default | Used in "Connected as X" |
| 28 | Notifications / emailed reports | AG, opt-in per account (`roadmap.md` §AG) | off | Ask when it lands | Out of scope for AD, listed so its question has a slot |
| 29 | Dev mode | AF, per-account setting (`roadmap.md` §AF) | off | Default | AD's tour says what it shows; the quiz need not ask |
| 30 | Privacy and legal acceptance | AH, shown before sign-up (`roadmap.md` §AH) | n/a | n/a | Happens before onboarding; AD only links it |

### 2.3 Deliberately not asked

Inherit switch (11), contributing (12), suggest (6, folded into the generations path), album backfill (17), API keys
(18), theme (20), auto-group (22), dev mode (29). Each has a home on `/settings` or the tour.

---

## 3. Structural findings that shape the flow

### 3.1 The questions split into "before data" and "after data"

Some answers need nothing from Spotify. Others cannot be asked well until the first pull has run, because they need the
user's playlist names:

- **Before the pull** (pure choices): Premium check, scrobbler, other people's playlists, the two generations habit
  questions, time zone, "do you have a history export".
- **After the pull** (need data): pick or confirm generations and the pattern (AE1 §3.5's Add control lists the
  account's playlists), the catch-all and "songs to listen to" playlist pickers (items 23-25), the optional
  "skip playlists I follow but didn't make", and the post-pull sanity summary ("143 playlists read, 7 could not be
  read").

The first pull is slow, rate-limited, and can fail partway (`docs/spotify_constraints.md`; `partial-pulls-J.md`). So the
flow must not block on it. **Recommend:** two phases, with the checklist (section 9.1) as the thread between them. The
user answers phase A, does the Spotify setup, starts the pull, and is free to leave; the phase B questions appear as
checklist items that unlock when the pull completes.

### 3.2 Several steps are waits measured in days

The history export is requested from Spotify and arrives later: "up to 30 days quoted, usually 5-14 in practice, one
open request at a time", **community-sourced, not official** (`roadmap.md`, "Re-requesting the export"). Onboarding
therefore cannot be a linear wizard the user finishes in one sitting. It has to be a **resumable checklist** with
"Waiting" as a first-class state, and a Home that keeps pointing at the next action.

### 3.3 State should be derived, not stored

Every project step that spends time (the pull, the round-trip, the backfill) already derives its progress from facts
rather than checkpointing (`partial-pulls-J.md`; `CLAUDE.md`'s `snapshot.py` and `backfill.py` entries). The same fits
here: a checklist item is "done" because a fact says so, never because a flag was set:

| Checklist item | Done when |
|---|---|
| Spotify app | `spotify_client.has_app` |
| Connected | `get_spotify_client` is not `None`, and `spotify_user_id` is set |
| First pull | `snapshot.summary_counts` shows playlists pulled and no run active |
| History | at least one `play_import` row with `files_parsed > 0` |
| Loader playlist | `meta.roundtrip_playlist_id` set |
| Round-trip | `roundtrip.counts()["remaining_uris"] == 0` |

What cannot be derived is **which questions the user has answered** and **whether they skipped or dismissed**. That is
the only stored state (section 9.2).

---

## 4. The question paths (decision tree)

`[A]` = before data, `[B]` = after the first pull. `=>` shows what is written. `(skip)` shows what is not asked.

```
SIGN UP (AB1/AB2; not onboarding)  -> land on onboarding start (replaces the no_app redirect)

[A0] Do you have Spotify Premium?                       (UNVERIFIED that it is required, section 6)
  Yes ------------------------------------------------> continue
  Not sure -------------------------------------------> continue, note "Check this before step A5"
  No -------------------------------------------------> stop: "Symr needs your own Spotify developer app.
                                                          Come back when you have Premium."  (resume later)

[A1] Record what you play from now on? (scrobbler)       => meta.scrobble_enabled   (asked BEFORE Connect)
  Yes / No

[A2] What do you do with the songs you like right now?   (owner's draft)
  Add them to Liked Songs
  Add them to one playlist
  Add them to playlists by mood, genre or similar
  I just queue or play them, no playlist ---------------> generations OFF; (skip A3)
        |
        v  (first three)
[A3] What do you do when you get tired of them?
  They stay there forever -----------------------------> generations OFF
  I make a new playlist with the songs I still like ---> generations ON
  I remove them from the playlist ---------------------> generations OFF
  I delete the playlist -------------------------------> generations ON  (owner: "usually")
        => generations.set_settings(on=...)   Shown on the summary with a switch to override.
        => if ON: pattern and suggestions keep their defaults until [B1]

[A4] Do other people's playlists count as yours?         => db.set_count_others
  No, only playlists I made or share                      (default)
  Yes, count every playlist I follow

[A5] Time zone: "Your time zone is <detected>. Correct?" => new account setting (item 26)  (Measure)

[A6] Do you have your Spotify history file?
  Yes, I have it ---------------------------------------> history step = "upload" (after pull)
  No, I need to request it -----------------------------> show request steps (section 7.1); step = "Waiting"
  Not now ----------------------------------------------> history step = "To do", never blocks
        (A6 only decides which checklist line appears; it writes nothing.)

SPOTIFY SETUP (section 6)
[S1] Create a Spotify app, register the redirect URI
[S2] Paste client id and secret          (fresh second factor first; sends a security email)
[S3] Connect; confirm "Connected as <name>. Is this you?"
        no -> Disconnect and retry (settings_spotify_disconnect)

FIRST PULL
[P1] Start the pull. Shows the playlist count first if the listing is known.
[P2] (optional, [B]) If A4 = No and the user follows playlists they did not make:
       "Skip the N playlists you follow but didn't make?"  => snapshot.excluded for those   (OPEN, item 8)
[P3] Pull runs; leave and return any time.

AFTER THE PULL  [B]
[B1] if generations ON:
       Do your generations match <pattern>?  Show the playlists that match.
         Yes -> accept the suggestions one by one (existing confirm banner, AE1 §3.4)
         No  -> pick them by hand from all playlists (AE1 §3.5 Add control), edit the pattern, or switch off
       (generations OFF: skip B1 entirely; the backfill later shows score buttons)
[B2] (future) catch-all playlist? pick one or "None"
[B3] (future) songs-to-listen-to playlist? pick one or "None"
[B4] Loader playlist (only on the history path):
       Create it for me  | I already have one (paste link)         => meta.roundtrip_playlist_id
[B5] History: if "have it": upload now. If "waiting": nothing to do. => /import
[B6] After an import: Resolve unknown tracks (round-trip) with its request estimate shown.

DONE  -> summary of every setting with a Change link to /settings; tour offer.
```

What each answer changes in the account, in one place:

| Answer | Writes | Side effects |
|---|---|---|
| A1 | `scrobble_enabled` | With a token present the poller starts on its next visit (`scrobble.serve_due`); hence before Connect |
| A2/A3 | `generations_enabled` via `generations.set_settings` | Returns whether the switch moved; if so, commit then `scoring.recompute` (the route pattern in `app.py` `settings_generations`). On a fresh account recompute is cheap |
| A4 | `count_others_playlists` via `db.set_count_others` | Recompute if changed; no visible effect until the pull fills `snapshot.owner_id` |
| A5 | new time-zone setting | None until stats pages use it |
| A6 | nothing stored | Controls which checklist lines show |
| S2 | `spotify_app` row via `spotify_client.set_app` | Drops any token (`set_app` does), security email goes out |
| B1 | `generation` rows, pattern | Recompute |
| B4 | `roundtrip_playlist_id` | The one write path to the user's Spotify, only to a playlist Symr just made or the guard verified |

---

## 5. Question wording, option labels and popups (draft)

Rules applied: terse, plain, no em dashes, no conversational notes, no loose hint text. Each popup is opened by the
existing `?` icon, never printed under the field. A question gets a popup only if the user could not tell the answer
from the page.

**Page title pattern:** a short noun phrase ("Scrobbling"), not a sentence. The question is the field label.

### A0. Spotify Premium
- Label: **Do you have Spotify Premium?**
- Options: **Yes** / **Not sure** / **No**
- `[info: Symr needs its own Spotify developer app for your account. Spotify may require Premium to create one. Do you or someone whose plan you share pay for Spotify?]` **UNVERIFIED** (section 6). Replace the "may" with the real rule once checked, or drop the question if Spotify no longer requires it. The owner's draft wording was "Do you have Spotify Premium?" with a subtext like "Do you or your family pay for Spotify?" (`roadmap.md`, AD entry).
- Stop screen for **No**: heading **Premium needed**, body **Come back when you have it. Your answers so far are saved.** with a **Check again** button.

### A1. Scrobbler
- Label: **Record what you play**
- Options: **On** / **Off** (a switch, as on `/settings`)
- `[info: Symr asks Spotify for your last 50 plays about every 100 minutes and saves them. That uses about 15 requests a day from your own Spotify app. Spotify only shows the last 50, so anything played while this is off is not recorded. Your history file fills in older plays later.]`
  (numbers must be rendered from `scrobble._POLL_INTERVAL_SECONDS`, not typed; section 1, rule 8)

### A2. What you do with songs you like
- Label: **What do you do with the songs you like right now?**
- Options: **Add them to Liked Songs** / **Add them to one playlist** / **Add them to playlists by mood, genre or similar** / **Just queue or play them, no playlist**
- `[info: This decides whether Symr uses generations, a series of playlists where each replaces the last. You can change it later in Settings.]`

### A3. When you tire of them
- Label: **What do you do when you get tired of them?**
- Options: **They stay there forever** / **I make a new playlist with the songs I still like** / **I remove them from the playlist** / **I delete the playlist**
- `[info: A generation is one playlist in a series you replace as your taste moves on. If you do that, how long a song survives the series counts toward its score. Deleted playlists keep their history in Symr, so they can still be generations.]`
- Result line under the question after submit (a status, not a hint): **Generations: On.** with a **Change** switch.

### A4. Other people's playlists
- Label: **Count other people's playlists as yours**
- Options: **No** / **Yes** (switch; default No)
- `[info: Should playlists you follow but didn't make be used to determine your taste? Off means only playlists you made, share, or Liked Songs count in scores and in "in your library". The playlists themselves still show.]` (the first sentence is the owner's draft; `/settings`' popup now reads "When this is on, song membership, scores, and other features will count playlists you follow, even if they weren't made by you.")

### A5. Time zone
- Label: **Time zone**
- Control: a select pre-filled from the browser (`Intl.DateTimeFormat().resolvedOptions().timeZone`); button **Save**
- `[info: Sets where a day starts in your stats.]`

### A6. History file
- Label: **Your Spotify history file**
- Options: **I have it** / **I need to request it** / **Not now**
- `[info: Spotify can send every play you have made, with dates. It takes days to arrive. Without it, Symr only knows plays from the time you connect.]` (the "days" claim: community-sourced, section 7.1)

### S1-S3. Spotify setup page
See section 6 for steps. Field labels reuse `/settings`: **Redirect URI**, **Client ID**, **Client secret**, with the existing `Set` / `Not set` badges and **Connect**. Status after connect: **Connected as <name>** with **Disconnect**. Add the confirmation question **Is this your Spotify account?** with **Yes** / **No, switch** because a person with two Spotify accounts is silently tied to whichever the browser was signed in to (section 11, item 7).

### P2. Skip playlists you do not own (OPEN)
- Label: **Skip playlists you follow but didn't make**
- Options: **Skip them** / **Read them**
- `[info: Reading them costs about <N> requests of your Spotify app's quota. Skipped playlists are not added to your library. You can include them later.]` where N is computed from their track counts in the listing.

### B1. Generations
- If suggestions match: **<n> playlists match <pattern>. Use them as generations?** **Use** / **Choose by hand** / **No generations**
- If none match: **No playlist matches <pattern>.** **Edit the pattern** / **Choose by hand** / **No generations**
- `[info: * matches any text, # a number, ? any one character. The case does not matter. v#.#.# matches v38.0.0.]` (reuse the existing `/settings` text)

### B2-B3 (future)
- **Catch-all playlist** with a playlist picker and **None**; `[info: A playlist you only add to and never remove songs from.]`
- **Songs to listen to** with a picker and **None**; `[info: A playlist of songs you have been meaning to hear.]`
- Exact wording belongs to the feature that needs each (the conventions rule, section 1).

### B4. Loader playlist
- Label: **History loader playlist**
- Buttons: **Create it for me** / **Use one I made**
- `[info: Symr turns the track ids in your history into full tracks by loading them through one private playlist named <Play History Loader>. It empties and refills that playlist, and never touches any other. Use one made only for this.]` (shortened from the existing `/settings` text)

### B6. Resolve unknown tracks
- Label: **Add tracks from your history**; button **Start**; line **About <N> requests** rendered from `roundtrip.requests_estimate`.
- `[info: Your history names tracks Symr has not seen. This looks them up in batches of 100.]`

### Done
- Heading **Setup**; table of every setting and its current value, each with a **Change** link; buttons **Take the tour** / **Skip**.

### Checklist labels (Home)
| Item | To do | Waiting | Done |
|---|---|---|---|
| Spotify app | **Add your Spotify app** | | **Spotify app added** |
| Connection | **Connect to Spotify** | | **Connected as <name>** |
| Library | **Pull your library** | **Pulling <n> of <total>** | **<n> playlists, <n> tracks** |
| History | **Add your history** | **Waiting for Spotify's file** | **<n> plays imported** |
| Loader | **Create the loader playlist** | | **Loader set** |
| Unknown tracks | **Add tracks from your history** | **Adding <n> of <total>** | **All added** |

Each status is an icon plus the word (section 1, rule 6): for example `bi-circle` To do, `bi-hourglass-split` Waiting,
`bi-check-circle-fill` Done.

---

## 6. The Spotify app guide

### 6.1 What the repo confirms

- Each account brings **its own Spotify developer app, so its quota is its own** (`roadmap.md` §AB2; `accounts-AB2.md` §6.1).
- `/settings` already states the steps in one sentence: **create an app in the Spotify developer dashboard and register
  the redirect URI shown in its settings; changing the client ID or secret asks for a second factor first**
  (`templates/settings.html`, the Spotify app popover).
- The redirect URI to register is `config.SPOTIFY_REDIRECT_URI`, **the same for every account's app**
  (`accounts-AB2.md` §3.4: "it is Symr's callback, shared by every account's app"), and is shown copyable on `/settings`.
- **Redirect URI rules** (`docs/spotify_constraints.md`, verified 2026-08-23): HTTPS is required unless the address is
  loopback; `localhost` is not allowed at all, only the literal `127.0.0.1` or `[::1]`; an app may register several. A
  hosted account never needs the loopback form. A dev checkout does (`http://127.0.0.1:<port>/callback`).
- **Scopes** requested at consent (`config.py`): read private playlists, read collaborative playlists, read Liked
  Songs, **modify private playlists**, read recently played. The write scope is used only for the round-trip's
  `<Play History Loader>` playlist (`docs/spotify_constraints.md`, "Auth / scopes"). The consent screen will therefore
  say Symr can create and edit playlists, which needs a sentence on the Connect step (section 11, item 12).
- **Validation Symr already applies** (`app.py` `settings_spotify_app`): client id must be letters and digits, 1 to 64
  characters; secret 1 to 128 characters; both trimmed; a failure message names which. Messages in
  `_SETTINGS_PROBLEMS`.
- **Credentials at rest** (`accounts-AB2.md` §6.1): the secret and token are sealed under the auth key, never shown back,
  never logged. The page shows only `Set` or `Not set` for the secret. The guide can say this; it is true.
- **Dev-mode behaviour, as measured on the owner's own dev-mode app** (not a rule for others' apps): no extended-quota
  grant; bulk endpoints 403; an app-level quota lockout of about 24 hours after repeated full pulls
  (`docs/spotify_constraints.md`, "Rate limits", "Enrichment endpoints"); algorithmic playlists are invisible
  ("Algorithmic / editorial playlists"); some followed playlists 403 on item reads (7 of the owner's 149).
  `POST /users/{id}/playlists` was removed for development-mode apps in Feb 2026, which is why creating the loader uses
  `POST /me/playlists` (`CLAUDE.md`, `roundtrip.py` entry).
- **A playlist's items are the only way** Symr reads a library; there is no export of Liked Songs beyond the saved-tracks
  endpoint (`docs/spotify_constraints.md`, "Liked Songs").

### 6.2 What the repo cannot confirm (UNVERIFIED, check before writing the guide)

1. **Premium required to create or run a developer app.** The roadmap quotes the owner: "since a developer app needs it"
   (AD entry). No repo file records Spotify's rule or when it applies. **UNVERIFIED.**
2. **The dashboard's address, the exact button and field names** (app name, description, "which API or SDK", terms
   checkbox), and whether any of them has a required answer. **UNVERIFIED.** The guide must not quote names from memory.
3. **A development-mode app's limits on users**, including whether the creating user must be added to an allowlist
   ("User management") and any cap on how many users a development-mode app may have. The repo only knows the owner's
   own app. Because every Symr account has its own app with one user, the cap may never bite, but **UNVERIFIED**, and
   the guide must tell the person what to do if Spotify answers "user not registered" at consent.
4. **Where the client secret is revealed in the dashboard** and whether it is shown once. **UNVERIFIED.**
5. **What Spotify's consent screen shows and what happens if the person is signed in to a different Spotify account in
   that browser.** The repo records no observation. **UNVERIFIED.**
6. **Whether Spotify changes the redirect URI rules again.** `docs/spotify_constraints.md` says "verify anything marked
   unverified against current docs"; the HTTPS rule was verified 2026-08-23 and the loopback rule is the one a dev
   checkout lives on.
7. **The Spotify steps to request the extended streaming history** (section 7.1). **UNVERIFIED.**

**Recommend:** AD's Implement or Verify does the guide **once on a fresh Spotify account with web access to Spotify's
current documentation**, and records the verified steps and the date in `docs/spotify_constraints.md` (its existing
convention, e.g. "verified 2026-08-23"). Until then the guide ships with the confirmed steps only and a link to
Spotify's own documentation for the rest.

### 6.3 Draft guide (confirmed steps plain, unverified steps in brackets)

Page title: **Spotify app**. Numbered, one action each:

1. **Open the Spotify developer dashboard and create an app.** [link and field names UNVERIFIED]
2. **Add this redirect URI to the app's settings.** (the value from `config`, with **Copy**; must be exact)
   `[info: Spotify only sends you back to Symr at an address you registered. It must match exactly, including https.]`
3. **Copy the app's client ID and client secret.** [where they are shown UNVERIFIED]
4. **Paste them below.** Fields **Client ID**, **Client secret**, button **Save**.
   `[info: The secret is stored encrypted and never shown again. You will be asked for your second factor first, and we email you that it was set.]`
5. **Connect.** Button **Connect to Spotify**. Then **Connected as <name>. Is this your Spotify account?**
   `[info: Symr asks to read your playlists, Liked Songs and recent plays, and to create one private playlist for history. It changes no other playlist.]`
   (the last clause is the round-trip's invariant, `roundtrip.py`; keep it true)
6. [If it fails] **Not connected.** A short list of the three likely causes: the redirect URI differs, the id or secret
   was mistyped, or Spotify asks for a user to be added to the app [UNVERIFIED]. Map to the Spotify error text only
   after it has been seen on a real failure.

The step labels must not hard-code a hostname; the redirect URI comes from config so AB4's move to `symr.ca` changes
one value (`accounts-AB1.md` D9).

---

## 7. Other setup guides

### 7.1 Requesting the history file

What the repo confirms: the file is Spotify's **Extended Streaming History** (GDPR export); Symr imports the zip as it is
(`play-history-C.md`); it has `Streaming_History_Audio_*.json` and `Streaming_History_Video_*.json` files, **both of
which hold real track plays** (video files hold music videos, 493 of 501 rows in the owner's); the zip is up to 150 MB
(`config.MAX_CONTENT_LENGTH`, owner's about 66 MB); a re-export is cumulative and an import is idempotent (a second
import reads about 90k rows and inserts about 0); wait is "up to 30 days quoted, usually 5-14", **community-sourced, one
open request at a time** (`roadmap.md`, "Re-requesting the export").

UNVERIFIED: where in Spotify's account pages the request is made, which export type to tick (the account-data export is
a different file), and the confirmation email flow. The copy must say **Extended streaming history** exactly and say that
the other export types do not work.

Draft copy:
- Heading **Spotify history**.
- Step list: **Request your extended streaming history from Spotify.** [steps UNVERIFIED] **Spotify emails a link when it
  is ready.** **Download the zip and upload it here without unpacking it.**
- `[info: Spotify says this takes up to 30 days. Most people wait a week or two. You can keep using Symr while you wait.]`
  (the "up to 30 days" and "most" are community-sourced; AD must either verify or word it as "can take days")
- Waiting state on the checklist: **Waiting for Spotify's file**. A **Mark as requested** button stores a date so Home can
  say **Requested <date>** (data-datetime span through `format.js`) and nudge after a long gap (OPEN, item 11).

### 7.2 Creating the loader playlist

Already built (AE1 §7): one request, `POST /me/playlists`, `public: false`, name `<Play History Loader>`, saved as the
account's setting; a failure shows Spotify's status. AD's work is only to **move the button into the history path** and
to wrap it in the popup in section 5 (B4). **Dependency:** AE1 §7.3 says the first real creation is measured once, with
the owner's permission, in AE1's Verify. AD should not plan around creation until that is recorded in
`docs/spotify_constraints.md`.

### 7.3 The first pull

Facts to show, all computed:
- The listing costs `ceil(playlists / 50)` requests; items cost `ceil(tracks / 100)` per playlist; the owner's whole pull was
  232 (3 listing + 222 items + 7 wasted on 403s) at 143 pullable playlists and about 12.5k memberships (`roadmap.md`,
  "A full snapshot pull cost 232 requests"; the 232 was unchanged at 11,418 tracks because the round-trip's tracks have no
  memberships).
- Playlists that 403 are skipped and listed, not fatal (`docs/spotify_constraints.md`); algorithmic mixes never appear.
- Order: never-captured first, then by all-time score (`snapshot._order_targets`); for a new account no scores exist, so
  the order is the listing's.
- A stopped or failed pull resumes by clicking Refresh or Full pull again; there is no Resume button (`CLAUDE.md`,
  `snapshot.py` entry).
- **Do not pull repeatedly.** The one recorded lockout came from "two full 149-playlist pulls plus several refreshes in
  quick succession" (`docs/spotify_constraints.md`). Onboarding should offer **Pull** once and then **Refresh**; the
  existing Full pull button stays on the dev page.

Draft status line: **Pulling <n> of <total> playlists.** On rate limit (existing `retry_at` rendering,
`partial-pulls-J.md`): **Spotify asked Symr to wait. It will resume when you press Refresh after <time>.**

---

## 8. The walkthrough of the site

### 8.1 What it is

Roadmap: "what each page does, what to click, and in what order on day one, including what dev mode (AF) shows", placed
after AF, F, G and G2 because it documents what they settle, with G2 "designed with that walkthrough in mind"
(`roadmap.md` lines 210-211, 319-320, 2019-2025). So **this section is provisional**: the page list below is today's
site, with marks where a later step will change it.

**Recommend:** the tour is a **short, skippable sequence of stops, each a real page** with one popover anchored to one
element, not a separate tutorial site. The stop copy lives in one data structure (id, route endpoint, anchor, text,
condition) so G2/F/G and AF can edit stops without touching the mechanism. Links use `url_for` endpoint names, never
paths, because AF moves the dev pages and the AE1 spec already deleted `/dev/generations*` (AE1 §3.5).

Tour conditions: a stop is shown only if the page exists for this account (generations off removes its stops, AE1 §3.6),
and only if the data it needs exists (before the first pull most pages are empty). Before data, run **only** the
"setup" stops; offer the rest from Home after the pull ("Take the tour" appears when data exists).

### 8.2 Stops, in order

Every stop's text is one or two plain sentences. Draft text follows; the `[info: ...]` popover form is used for the
popover body.

| # | Page (today) | Stop text (draft) | Needs first | Later steps that change it |
|---|---|---|---|---|
| 1 | Home `/` (today only a Canvas link and Generations) | **Start here. The checklist shows what is left.** | none | **G** redoes the shell and Home; **F/G** put the stats up front; the checklist goes in whatever G2 leaves as Home |
| 2 | Settings `/settings` | **Every choice from setup lives here.** | none | AE1's cards; AE2 adds the refresh card; AF adds the dev-mode switch |
| 3 | Library pull (Playlists `/playlists`, endpoint `playlists_page`; Full pull, Backfill and Stop on `/advanced/library`) | **Refresh reads only playlists that changed. Full pull reads all. Stop saves what it has.** | a connection | **AF** moves it into the main site |
| 4 | Search (navbar) | **One box finds songs, albums, artists and playlists.** | a pull | G redoes the navbar |
| 5 | A playlist page `/playlist/<id>` | **Exclude from pulls skips a playlist. With generations on, the generation view shows what carried over.** | a pull | Y (entity browser) and X (tables) restyle lists |
| 6 | A song page `/song/<id>` | **A song groups its versions, recordings and releases. The score is for the version.** `[info: Spotify gives one song many ids. Symr groups them in four levels: song, version, recording, release.]` | a pull | Y |
| 7 | A track page `/track/<id>` | **The breadcrumb moves up and down the four levels.** | a pull | |
| 8 | Album and artist pages | **An album's score counts its unplayed tracks. An artist's counts their best tracks.** (`scoring.py` map entry: albums padded with untouched tracks, artists cut to the best K) | a pull | G adds stats |
| 9 | Generations `/generations` (only if on) | **Your playlists in order. Add, reorder or remove them. Tenure shows how long songs survive.** | a pull and generations on | **G** says "generation info made more accessible and prettier" (AE1 §3.5) |
| 10 | Scores (`/advanced/scoring`, Advanced only) | **Scores rank everything on one scale, using plays, how many playlists hold a song, and how long it has stayed.** `[info: Plays count only in proportion to how much of the track you heard.]` (scoring-H, `_PLAY_WEIGHT_SQL`) | a pull; plays for the best result | AE1 changes the third input when generations are off |
| 11 | Grouping and artist merge (Grouping and Aliases `/grouping`, endpoint `grouping_page`; the review queues on `/advanced/grouping`, Advanced only) | **Review groups here. Your decisions always win in your library.** Show the inherit toggle (AB2b D20). | a pull | **AF** moves it |
| 12 | Play history (Data Import `/import`, endpoint `import_page`) | **Upload the Spotify zip as it is. Importing again is safe.** | a history file | AF |
| 13 | Round-trip (`advanced_roundtrip`, Advanced only; runs by itself since AF1) | **Adds tracks your history mentions. Each button shows its request cost first.** The backfill box: **Adds albums you only partly own.** | an import and a loader playlist | AF |
| 14 | Scrobbler (on `/advanced/import`, endpoint `advanced_import`, Advanced only) | **Shows the last 50 plays and when the next check is.** | scrobbler on | AF |
| 15 | Canvas `/canvas` | **Arrange cards and labels to plan how to organize playlists.** (org-canvas; I only know it from the map, check its spec before writing the line) | a pull | G2 cleans it up; the tone for the whole tour is set here |
| 16 | **Stats pages (F, G), not built** | placeholder, one stop per page | plays | **F then G** |
| 17 | Account `/account` and Keys `/account/keys` | **Password, authenticator, passkeys, recovery codes. Keys let other tools read your library.** | none | AB3's page; AF/G navbar |
| 18 | Advanced icon (navbar, only while Advanced options are on) | **Developer tools. They stay here unless dev mode is on.** | Advanced options on | AF1 left the review queues, library pulls, round-trip controls, scrobbler and scoring behind it; rewrite the text for that |

**Recommend** a tour of at most 8 stops by default (1, 2, 4, 6, 9 if on, 11, 13 if relevant, 17) and the rest reachable
as "More". A long tour is the thing people skip. Keep the exact stop list OPEN until G2 lands.

### 8.3 Dependencies on the steps that change the pages

- **AF (dev mode and admin portal):** AF1 landed 2026-12-12 (`docs/specs/advanced-mode-AF1.md`): `/dev` is gone,
  the everyday tools are normal pages and the rest is behind the per-account Advanced options switch. Stops 3 and 11-14
  above carry the new addresses; 10, 13 (manual), 14 and 18 exist only while Advanced is on. The tour's mechanism must not store paths.
- **F and G:** new pages and a new shell; stop 1 and a new set of stats stops. The checklist's host moves with Home.
- **G2:** designs "with that walkthrough in mind". Plan it so the tour's anchors (a stable `data-tour` attribute per
  stop) are part of G2's page contract, and tell G2 so.
- **AE1/AE2:** the generations branch and refresh card.
- **AH (legal pages):** a footer link; the tour and onboarding pages must carry it.
- **AB4:** the new redirect URI (section 11, item 4) and invite codes at sign-up.

---

## 9. Mechanics for the spec

### 9.1 Where it lives in the app

- **Routes:** `/setup` (the checklist and the question pages, one route per question group, GET shows, POST writes through
  the same writer as `/settings`). All routes live behind the gate as every route does (`CLAUDE.md`, auth rules); they are
  ordinary pages in `base.html`, so the navbar and theme are present. Nothing new answers without sign-in, so
  `tests/auth`'s allowlist test is unaffected.
- **Entry:** after a first sign-in, redirect to `/setup` while the account is not set up. The same redirect replaces
  `require_spotify`'s `settings?problem=no_app` for an account that has not finished setup (`app.py`, the redirect near
  line 170); a finished account keeps today's behaviour.
- **Writers:** reuse, do not re-implement. Today three of them live inside route functions and have to be extracted so the
  quiz and `/settings` share one body each: the loader playlist save (`settings_playlist`, `app.py` lines 278-306: parse,
  verify name and owner live, save) belongs in `roundtrip.py`; the Spotify app save with its fresh check and security email
  (`settings_spotify_app`, `_fresh_or_redirect`, `_notify`) needs a shared helper; the rest are already functions
  (`generations.set_settings`, `db.set_count_others`, `scrobble.set_enabled`, `roundtrip.create_loader`,
  `decisions.set_inherit`). A test that both entry points call the same function, as `tests/test_generations_off.py` style
  parity tests do, is cheap.
- **Fresh second factor.** Setting the Spotify app needs one in the last 10 minutes (`flask_layer.principal().fresh`;
  `_fresh_or_redirect` sends the browser to `/account/fresh?next=...` and drops the form on purpose: "a secret is never
  held across a redirect"). The guide takes longer than 10 minutes on a first try (section 11, item 1). **Recommend:** the
  credentials page checks freshness when it renders, and if stale shows only **Confirm it's you** first; the form (and the
  secret field) appears only once fresh. The check goes at render time, not submit time.

### 9.2 Where answers are stored

AE1's pattern: **account-file `meta` keys, absent means the default** (`generations.py` top comment; `db.COUNT_OTHERS_KEY`).
Reuse AE1's keys for everything that is a setting (section 4 table). New keys, all strings in `meta`:

| Key | Meaning | Notes |
|---|---|---|
| `onboarding_answered` | comma list of question ids already answered | lets a re-run and new questions fall out (9.5); an id is added on a successful POST of that question |
| `onboarding_dismissed` | `1` once the user skips or finishes | stops the redirect to `/setup` and hides the Home checklist's banner, not the checklist itself |
| `onboarding_history_requested` | ISO date the user pressed Mark as requested | UI only |
| `time_zone` | IANA name | item 26; its reader is shared with F/G |

**Not stored:** step progress, which step is current, whether the pull is done (all derived, section 3.3), and the raw
answers to A2/A3 (they only set the generations switch; a re-run reads the switch). **OPEN** (item 4): store A2/A3 raw if
future features want them.

No migration is needed: `meta` is key/value with absent-means-default, like AE1 (AE1 §10).

### 9.3 Resumability

- Leaving mid-way: each question POST writes immediately, so nothing is lost. Returning goes to `/setup`, which shows the
  checklist and the next unanswered question, in the order of section 4. There is no "current page" to remember.
- Background work (pull, import, round-trip) already survives leaving the page; its status comes from the existing
  endpoints (`/api/snapshot/status`, `/api/history/status`, `/api/roundtrip/status`) and the page re-polls, as the dev
  pages do.
- A user who signs out and in again later lands on `/setup` again until dismissed.

### 9.4 When the quiz is skipped

AD must define "skipped" so no state is wrong. With nothing answered the account has AE1/AB2's defaults: generations on,
suggest on, pattern `v#.#.#`, scrobbler on, others' playlists off, inherit on, no loader. Two checks for AD:

1. **Generations on with zero generation rows.** The default is on (AE1 D2). Whether scoring then treats tenure as absent
   or as 0 for every version is AE1's scoring decision; the measurement for it is in `docs/everyone-settings-AE1/`.
   I could not confirm from `scoring.py` as it stands (it still reads `generation_presence` without an enabled check).
   **If tenure counts as 0, a skipped quiz silently scores every non-owner down.** Recommend the skip path sets
   generations off unless a pull finds a matching playlist, or AE1's final scoring handles "on but empty". **OPEN** (item 10).
2. **`Skip` must still require the Spotify app**: skipping questions is allowed, skipping the setup is not, because
   nothing works without an app (section 2, item 1). The redirect to `/setup?step=spotify` stays until an app and a
   connection exist.

### 9.5 Re-running and new questions

- **Re-run:** `/settings` gets a **Setup** link (not a card of its own) that opens `/setup`. Pre-fill every control from the
  current setting, never from a stored answer. Submitting a question writes the setting again; it never resets other
  settings.
- **Registry:** each question is a record (id, version added, condition on current settings, writer, page) in one list, so
  the future conventions-behind-a-setting questions (items 23-25) and AE2's refresh cadence append to the list. A question
  not in `onboarding_answered` and whose condition holds is "new".
- **Existing accounts get new questions** (the owner's, and anyone already set up) as a single non-blocking line on Home,
  **New setup question (1)**, never a redirect.
- **The owner's account must not be onboarded.** It already has an app, token, loader and library. Derive "set up" for
  accounts that have an app, a connection and a pull, and write `onboarding_dismissed = 1` for them on first read
  (section 11, item 2).

### 9.6 Interaction with the first pull, rate limits, and the job slot

- The job slot is per account and one at a time (`jobs.py`; AB2 §4): a pull, an import and a round-trip are mutually
  exclusive. The checklist must show **Blocked, a job is running** for the others rather than letting a click return 409.
- Never start a spend automatically. Every spend (pull, round-trip, backfill) is a button the user presses, with the cost
  shown first (`backfill.previews`, `roundtrip.requests_estimate`). This is also R's reasoning about recurring spend.
- Recorded numbers worth rendering: the 232-request pull, the 24-hour lockout after repeated pulls, 14.4 scrobbler
  requests a day (section 7.3). The quiz does not add unattended spend; scrobbling already starts for every account with
  a token (AB2), which is why A1 comes before Connect.
- If the pull is rate limited, the checklist shows **Waiting for Spotify, resume after <time>** from the existing
  `retry_at` (`partial-pulls-J.md`) and the phase B questions stay locked.

### 9.7 Tests worth specifying (from the repo's own rules)

- Each question writes the same value `/settings` would, through the same function (parity).
- Skipping A2/A3 leaves generations at the default; answering them flips it and recomputes only when the switch moves.
- Absent key means default, not off, for every setting (an `!= "0"` reader like `generations.enabled`; the owner's
  switches have bitten before).
- Freshness: the credentials form is not shown when stale; a stale POST is refused without losing the account's old app.
- The owner's account never lands on `/setup`.
- Tour stops respect conditions (generations off removes stops 9, backfill's text; no data removes data stops).
- The popover macro is shared and its text is not duplicated between `/settings` and `/setup`.
- A fixture where a setting's page effect would pass with the check deleted is useless (`CLAUDE.md`, Tests); ensure a
  fixture that holds a track *only* in someone else's playlist for the count-others path, as AE1 does.

---

## 10. Estimates (from recorded numbers only)

Nothing is recorded for a wall time of a pull, so no wall time is given for it; **recommend AD's Verify times one on a
real new account and records it in `roadmap.md`** (the "slow commands carry a measured time" rule in `CLAUDE.md`).

Recorded figures this draft relies on:
- Full pull: 232 requests (143 pullable playlists), 2026-07/08; rolling limit "approximately 180 requests a minute,
  community testing, a guideline not a guarantee" (`docs/spotify_constraints.md`); lockout about 24 hours after repeated
  pulls.
- History import: "the whole import is a few seconds" (`play-history-C.md`, progress section); about 90k rows.
- Round-trip: 125 requests for 6,085 uris; 33 requests for 1,465 (`roadmap.md` §D, §M); formula `2 * ceil(n/100) + 3`.
- Backfill: about 178 requests for the last 7 generations (`roadmap.md` §M); upkeep about 92 requests a month.
- Scrobbler: 14.4 requests a day; first poll immediate (`scrobbling-R.md` §4.2).
- Scoring recompute: about 1.8 s on the owner's library (`CLAUDE.md`, `scoring.py` entry).
- History export wait: 5-14 days typical, up to 30 (community-sourced).

For the step's own time, the recorded history of comparable steps (`roadmap.md`): AB3 implement about 10 min and verify
about 25 min; AB1 implement about 25 min, verify about 1 h 50 min, plan about 2 h 35 min; AB2 implement about 55 min
plus about 30 min, verify about 1 h 55 min. AE1's own estimate was implement 1 h 30 min to 2 h 30 min, verify about
1 h 30 min (its actual is not yet recorded). Each of those came in below its estimate at implement. **My extrapolation,
not a measurement:**

| Phase | Wall | The owner's hands-on |
|---|---|---|
| Plan (with this draft) | about 1 h to 1 h 30 min (AB1's 2 h 35 min was a from-scratch spec with a port; this has a draft) | answering section 12 (about 20 questions) and the wording review |
| Implement | about 45 min to 1 h 30 min (one page family, no schema, extraction of three writers, a registry; between AB3 and AB1) | none |
| Verify | about 1 h to 1 h 30 min (a browser pass on every page and on `/account` for the CSP, plus the real round) | **about 45 min**: doing the Spotify guide once on a fresh Spotify account, which the owner (or a second person) must do, since the agent cannot; plus the tour read-through |

The history export itself cannot be waited for inside Verify (days), so Verify uses the owner's existing zip for the
upload path and checks the waiting state with a stored date.

---

## 11. Things a new user will trip on, ranked by how likely and how bad

1. **The fresh second factor expires while they create the Spotify app.** `_fresh_or_redirect` needs a second factor from
   the last 10 minutes and drops the typed secret on the redirect. Creating a developer app for the first time can easily
   take longer. Result: the secret field posts, bounces to the fresh page, and the user retypes everything or gives up.
   *Fix:* check freshness before rendering the field (section 9.1). **High.**
2. **The owner's own account gets onboarded.** If "needs setup" means "key absent", the one existing account lands on a
   quiz with a working library. *Fix:* derive set-up from facts and write dismissed for accounts that already have an app,
   a connection and a pull (section 9.5). **High, trivial to prevent, embarrassing otherwise.**
3. **The scrobbler is already running the moment they connect.** `scrobble.serve_due` visits every account that has a
   token; the setting defaults to on. If the question comes after Connect the poller may have polled already. *Fix:* ask
   A1 before Connect, and say so in the order (section 4). **High.**
4. **The redirect URI changes at AB4** (`symr.fmje.dev` to `symr.ca`, `roadmap.md` §AB4). Every user's app registered the
   old one. After the move their Connect fails with Spotify's redirect error. *Fix:* the setup page always shows the
   current value from config; Settings gets a banner while an account's connect fails; the AB4 plan adds "tell existing
   accounts to add the new URI" or keeps both hosts for a period; the guide says to register both if both are live. **High
   for AB4, nothing to do today.**
5. **Day boundaries use the owner's time zone.** `resources.DEFAULT_TZ = "America/Toronto"`, and F/G's "this day, week"
   stats will use it unless an account setting exists. *Fix:* a `time_zone` setting, detected from the browser in A5.
   **High for F/G**, and cheap here.
6. **They answer before data exists and the questions that need playlist names have nothing to show.** *Fix:* the
   before/after split (section 3.1). **Medium-high.**
7. **Wrong Spotify account connected.** A browser signed in to a different Spotify account (a shared household device,
   two accounts) connects that one. Symr stores whatever it got; the loader guard checks owner equals that user, so
   everything is self-consistent and wrong. *Fix:* "Connected as <name>, is this you?" with a one-click Disconnect.
   **Medium.**
8. **The first pull costs more than expected and then locks them out for a day.** Reading every followed playlist costs
   requests whether or not "other people's playlists count" is on (AE1 §4.2: "the pull still reads it"). A user who
   follows hundreds of playlists and answered No to A4 pays for playlists they have just said do not count. *Fix:* show the
   cost before the pull and offer **Skip playlists you follow but didn't make** (P2); this needs a decision in AD or AE2
   because it contradicts AE1's "the pull still reads it". Also say once: do not press Full pull again; use Refresh.
   **Medium-high.**
9. **Scores look flat or empty before plays exist.** The three inputs are plays, memberships and tenure
   (`scoring.py`); with no history only the second and third exist, so most songs share one value and the chip means
   little. *Fix:* the Done summary and the Scores stop say what a score needs, and the checklist links to the history step.
   **Medium.**
10. **Skipped quiz leaves generations on with none defined** (section 9.4). **Medium; needs a check against AE1's final
    scoring.**
11. **The wait for the export is days and nothing reminds them.** *Fix:* the Waiting state, a stored requested date, and
    a Home line after a long gap. Do not email (AG's email is later and opt-in). **Medium.**
12. **The consent screen asks to modify playlists.** Symr's scope list includes `playlist-modify-private`; a cautious user
    stops. *Fix:* the Connect popup says it is for one private playlist and that Symr never changes any other
    (`roundtrip.py`'s invariant; `docs/spotify_constraints.md`). **Medium.**
13. **Spotify's developer-mode rules are not in the repo** (Premium, user limits, allowlist). A user hits a Spotify error
    Symr cannot explain. *Fix:* verify once on a fresh account (section 6.2) and record it. **Medium, unknowable today.**
14. **Shared catalog and contributions are not disclosed.** Hand grouping decisions are always contributed to the shared
    list (AB2b D17) and the catalog is shared with one-step-out visibility (AB2 §8). That is a privacy fact a new user
    should be told, and AH's policy must say it. *Fix:* a line in the Done summary linking AH's page. **Medium (legal,
    not functional).**
15. **A history zip over 150 MB is refused with a 413.** The owner's was about 66 MB over six years, so a heavier or older
    listener may exceed it. The import page's message for a wrong zip (an account-data export instead of the extended
    history) should say which file to request. *Fix:* check the limit against a plausible largest export at AD plan time
    and raise it if needed; improve the failure message. **Medium-low.**
16. **The security email arrives mid-flow** ("Your Spotify app was set", `_notify`) and looks like an alarm. *Fix:* say in
    the S2 popup that it is sent. **Low, one line.**
17. **A status shown only by colour.** *Fix:* icon plus word everywhere (section 1). **Low effort; matters for the owner.**
18. **Followed playlists that cannot be read** (7 of the owner's 149 returned 403 on item reads, plus Spotify's
    algorithmic mixes are never listed) look like missing data. *Fix:* the post-pull summary says "N playlists could not
    be read" with the existing per-playlist errors. **Low-medium.**
19. **Re-running setup silently changes scoring.** Flipping generations or others' playlists recomputes every score.
    *Fix:* the Change control says so in a popup (AE1 already recomputes synchronously on those two writes). **Low.**
20. **Account deleted or abandoned mid-setup** leaves an account file and a half-set app. AB4's account deletion covers
    it (`roadmap.md` §AB4). **Low, nothing for AD to do.**

---

## 12. Questions for the owner

Brief first. Most of the flow follows your own draft in the roadmap, so the open items are about order, defaults and a
few things I found while reading. Three structural recommendations drive the rest and are worth answering first: split
the quiz into a **before-the-pull** part and an **after-the-pull** part (the generations and playlist-picking questions
need the user's playlist names), keep the progress as a **derived checklist** with a **Waiting** state for the history
file (days) instead of a one-sitting wizard, and ask the **scrobbler before Connect** (the poller starts as soon as a
token exists). Several answers depend on Spotify's own rules that the repo does not record (Premium, developer-mode user
limits); the guide step needs a real run on a fresh Spotify account to settle those. Questions are numbered
consecutively; each states the recommendation I would take if you do not say otherwise.

1. Do you accept the before/after-the-pull split and a derived checklist (not a linear wizard) as the shape? Recommend yes.
2. Should the quiz ask the scrobbler question before Connect, so no poll happens before the user chose? Recommend yes.
3. Does the Premium question stop the flow on "No", or only warn? It depends on a Spotify rule the repo does not confirm; recommend warn on "Not sure", stop on "No" only after the rule is verified.
4. Keep your A2/A3 habit questions as written and auto-set the generations switch from them, with the result shown and an override switch? Recommend yes.
5. Should "delete the playlist" always turn generations on (you wrote "usually")? Recommend yes, with the override switch.
6. Should the raw answers to A2/A3 be stored (for future features), or only the generations switch they set? Recommend store only the switch.
7. Should the history path (request, upload, loader playlist, round-trip) be part of the quiz, or a separate "Add history" checklist item after the quiz? Recommend the second: the quiz ends once settings are set, history stays a checklist item that can wait days.
8. Offer **Skip playlists you follow but didn't make** at the first pull to save requests? It contradicts AE1 §4.2 ("the pull still reads it"), so this needs your call and possibly AE2's.
9. Should AD add a per-account **time zone** setting, detected from the browser and confirmed in the quiz, because F and G's day boundaries otherwise use your Toronto default? Recommend yes.
10. For a skipped quiz, should generations default to off unless a pull finds playlists matching the pattern, rather than on with nothing defined? Depends on how AE1's scoring treats "on but empty"; I could not confirm it.
11. Should Home nudge after a long wait for the history file (a stored "requested" date and a gentle line), with no email? Recommend yes, no email.
12. How long is the default tour: at most 8 stops (recommended), or every page? And is it a Bootstrap popover over real pages (recommended), or a separate guide page?
13. Should the tour wait until G2 has settled the pages, as the roadmap says, with only the setup guides built earlier? Recommend: build setup and the checklist when AD is planned, leave the stop copy for last.
14. Do you want the redirect-URI change at AB4 handled in AD (a banner and a "register both" line) or left to the AB4 plan? Recommend AB4, with AD only showing the current value from config.
15. Should the guide be verified on a fresh Spotify account with someone who is not you (about 45 minutes of hands-on in Verify), or is your own second developer account enough?
16. Is it acceptable to extract the loader-playlist save and the Spotify-app save out of `app.py`'s routes into shared functions so the quiz and `/settings` cannot drift? Recommend yes; it is the only change to existing code AD needs.
17. Where does the checklist live before G redoes Home: on today's Home page, on `/setup` only, or in a top banner on every page until dismissed? Recommend `/setup` plus a one-line banner on Home.
18. Should new conventions-based questions (catch-all playlist, songs to listen to, ATG) wait for the features that need them, with AD only building the registry? Recommend yes.
19. Should the Done page link the privacy page (AH) and say that hand grouping decisions are always shared with the catalog (AB2b D17)? Recommend yes, once AH exists.
20. Should existing accounts see only a quiet "new setup question" line when a question is added later, never a redirect? Recommend yes.
21. What is the account's name for the user in copy: "your Spotify account", "your library", something else? I used both; pick one set of nouns so G2 and AD match.
