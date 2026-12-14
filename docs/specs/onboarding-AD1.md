# AD1 — Onboarding: sign-up and setup

Step AD1 of `docs/Planning/roadmap.md` (§ *AD — Onboarding*). AD was split while planning AF1 (owner's call,
2026-12-12): **AD1** is this spec, the flow that takes a new person from an invite link to a configured account
with its library pulled; **AD2** (the walkthrough of the site) stays after G2 (the UI clean-up of what isn't
stats), since it documents pages F, G and G2 change. Planned 2026-12-14 on `feat/onboarding-AD`, which AD2 will
share.

**Estimate** (from the recorded steps: AF1, the widest diff so far at 77 files, took ~2h05m to implement; AE2 and
AF2 took ~25m and ~20m; this step is wider than AF1 — a new multi-page flow, sign-up reworked, four illustrations,
an admin page and two queue kinds):
- **Implement:** ~3h–5h wall. Owner hands-on ~5m (answers only).
- **Verify:** ~1h30m–2h30m wall. Owner hands-on ~1h: a fresh account walked through the whole flow on dev, timed
  for the estimate slide (§2, page 8), the pull wait included (~35m); the production round with a real invite and
  real mail (~20m); the deploy (~5m).

**Where planning departed from the roadmap entry.**
- **Account creation joins the flow** (owner's call): Premium comes before anything else, since there is no point
  making an account without it, then sign-up as one-decision slides, then a privacy page that must be agreed to
  before anything is stored (§3).
- **Setup is required**: every page sends an unfinished account to it. It is not assumed leakproof (§4.2).
- **The streaming-history export comes first**, right after sign-up, with the upload in the flow itself (§5).
- **The catch-all and to-listen questions are asked now**, though their features do not exist: the answers are
  stored where nothing shows them (§11).
- **The guides carry simplified illustrations** of Spotify's pages, drawn as SVGs from the owner's reference
  screenshots (§8).
- **The first pull runs in the background** while the quiz goes on, and the site cannot be entered until it has
  completed (§9).
- Added by the owner while planning: the quiz's raw answers kept (§6.3); a page explaining what no generations
  means (§7.1); an offer to restore deleted playlists (§7.2); a **Streaming history** card and a **second factor**
  card in the home queue, the former also carrying the scrobbler's gap warnings (§13); a re-request interval
  setting (§13.3); an **Errors** admin page and a **Report a problem** form (§14).
- Taken out of the flow: a second factor (left to `/account`, with a queue card instead, owner's call), and every
  setting not named in §6 and §10 (they keep their defaults: automatic refresh, shared grouping, automatic
  round-trip).
- "Create it for me" moves into onboarding **and stays on `/settings`**, greyed out while a playlist is set (§13.4).
- **Not built:** a "run setup again" link (owner's call): a command on the box reopens it instead (§4.4).
- **Wording.** Where the owner quoted a label or a sentence while planning, it is the meaning that is decided, not
  the words: Implement writes the copy, to CLAUDE.md's *Frontend* rules. The privacy points of §12 are the one
  place whose *content* is fixed line by line.

**Where the implementation departed (2026-12-14).**
- **The done rule (§4.1) is narrower than written.** An account with a `setup_step` is never done by its pull alone: read literally ("no `setup_done` and a completed pull"), the pull finishing at page 19 would have let the account into the site before pages 20 to 23. The rule is `setup_done`, or **no `setup_step` and** a completed pull. `setup_step` is written on the first `/setup` visit (`setup.start`), which the redirect forces for any new account, not at account creation (the auth layer knows nothing of account files).
- **The redirect hook (§4.2) sits after `set_api_context`**, not straight after the gate, because it needs the account the request is for. It is still ahead of `require_spotify`.
- **The upload, the polls and Report a problem have their own endpoints** (`POST /setup/import`, `GET /setup/status`, `POST /setup/report`): the account has no Spotify token during pages 8 to 13, so `/api/history/*` (which `require_spotify` answers 503) cannot serve them. Every `setup*` endpoint is skipped by `require_spotify` and `refresh_scores`, like `settings*`. The upload is a plain form post, not a fetch.
- **Page 8b is one page and page 12 is three** (`app_1` to `app_3`, one illustration each); page 8b's Continue returns to 8c when the export answer was yes.
- **A failed `/callback` mid-setup** comes back to page 14 whatever `oauth_return` said: an account whose setup is not done can only connect from page 14.
- **Page 20 is one POST with three actions** (`apply` ticks the pattern's matches, `edit` keeps a hand edit, `continue` adds the ticked ones); the draft is kept in `meta.setup_generation_draft` between them. Three presets are offered (`v#.#.#`, `v#`, `* #`; the third reads as both "Favourites 1" and "January 2026").
- **Quiz answers are stored in the page's order**, each once, not in the order the browser sent them.
- **`tick` commits what the caller has pending before it records an error.** The catalog is attached to an IMMEDIATE connection, so a connection that has written holds the catalog's write lock, and `problems.record` writes the catalog through its own connection; without the commit it waits out the busy timeout and loses the row.
- **Shared with `/settings`**: `spotify_client.app_problem` (the credential check) and `roundtrip.check_loader_candidate` (the pasted-playlist check) now serve both pages, and `snapshot`'s status carries `error_reason` (the exception's kind, never its text) for the Errors page.
- Page 6 has no Back (nothing precedes it) and neither does page 23.
- The sign-in a sign-up starts was already fresh (`accounts.start_sign_in` stamps it), so §3.3 needed no change there; a test pins it.

**Changed at Verify (2026-12-14, owner's calls after the dev round).** The table of §2 and the sections below are
written to match.
- **The quiz (pages 9 to 11) comes after the connection.** It felt out of place before the app guide, and it fills
  the first pull's time. The restore offer (§7.2) therefore comes while the pull runs, and asks for one refresh
  after it (**I restored some**).
- **The playlist pages (20 to 22) come before the wait**, as soon as the pull has listed the playlists (it commits
  every playlist's row before it reads any contents), and **the wait comes last**, skipped when nothing is left to
  wait for. Page 20's answer is applied when the pull completes, since a generation's place comes from its
  playlist's earliest added date. Liked Songs is always offered on 21 and 22: the pull lists it only near its end.
- **The fresh window is 15 minutes, everywhere** (`auth/gate.py`'s `FRESH_SECONDS`; CLAUDE.md's rule changed with
  it): the dev round took 12 minutes from the code to page 13.
- **Page 13 and `/settings`' app form ask for the second factor before the form**, so a secret is never typed twice.
- Page 9 has no Back (it follows the connection); page 15 has one now.
- Pages 21 and 22: **I don't have one** wins over a playlist left ticked; Continue with nothing picked asks for an
  answer.
- The privacy slide's first point lost a "More" that was not one of §12's points.
- **Found in the production round:** a sign-up form sent back with a problem kept the Premium answer nowhere, so
  the next Agree was refused for no Premium; it is kept now. A failed send comes back on the **password** slide,
  not the privacy one: the passwords are never sent back, and Agree alone would submit a form whose hidden
  password fields are empty, which the browser refuses without a word. Agree greys out and says "Sending the
  code" while the server hashes the password and sends the email.
- Page 20 starts from the account's own generations when it has any (a reopened account): it used to tick only
  what the pattern fit, so Continue removed every generation named otherwise.

## 1. What this step is

A person opens an invite link and ends, about a quarter of an hour later, on a home page with their library
pulled and every per-account setting chosen. **One decision per page**: a page asks one thing or shows one step,
never a form of everything. It should read as an unboxing, not a chore — the page after the email code says how
long it takes and that progress is saved — and G later restyles it (it is built in plain Bootstrap now).

Each page has **Back** (except where §4.3 says not) and **Continue**; a page with a choice continues by choosing.
Progress is saved on the account at every page, and a person who leaves comes back to the page they left.

## 2. The flow

| # | Page | Needs | Notes |
|---|---|---|---|
| 1 | Do you have Spotify Premium? | — | "Do you or your family pay for Spotify?" as its subtext. **No** ends here (§3.2). |
| 2 | Email | — | |
| 3 | Password and confirm | — | |
| 4 | Privacy | — | §12. **Agree** submits pages 2–4; nothing is stored before it (§3.1). |
| 5 | Email code | — | flow-auth's existing step. The account exists from here on. |
The pages keep their numbers; since Verify (above) they are met in this order:

| # | Page | Needs | Notes |
|---|---|---|---|
| 6 | How long this takes | account | Friendly: about N minutes (§2.1), well worth it, progress is saved, come back any time. |
| 7 | Do you have your streaming history export? | account | Yes → 8a. No → 8b. |
| 8a | Upload it | | §5.2. Then the nudge page 8c. |
| 8b | How to request it | | §5.3, one or more pages. |
| 8c | Request a new one now | | §5.4; has **Remind me how**, which shows 8b. |
| 12 | Create a Spotify app | | §8, a few pages, with illustrations. |
| 13 | Enter the client ID and secret | | §8.4. |
| 14 | Connect to Spotify | app | Spotify's own consent page and back. **The first pull starts here** (§9.1). |
| 9 | What do you do with songs you like right now? | token | §6, tick all that apply. No Back. |
| 10 | What do you do when you get tired of them? | | §6; skipped per §6.2. |
| 11 | Without generations / Restore deleted playlists | | §7: the first when generations end up off, the second when the answers to page 10 include deleting playlists. Neither otherwise. |
| 15 | Do other people's playlists count as yours? | | §10.1. |
| 16 | Advanced options | | §10.2. |
| 17 | The scrobbler | | §10.3. |
| 18 | The round-trip playlist | | §10.4, required. |
| 20 | Generations | list | §11.1, only when generations are on. |
| 21 | Catch-all playlist | list | §11.2. |
| 22 | To-listen playlist | list | §11.2. |
| 19 | Wait | | §9.2. Blocks until the pull (and any import from page 8a, and page 11's refresh) is done; skipped when it already is. |
| 23 | Done | | Marks setup finished and goes home. |

"list" is the pull's list of playlists, written in its first seconds, before it reads any contents: pages 20 to 22
need nothing more, and show the wait page in their place until it is in. The quiz and pages 15 to 22 fill the time
the pull runs. Page 11's restore offer comes after the pull started, so it asks for one refresh once it completes.

### 2.1 The time estimate

Page 6's figure is a constant, **15 minutes** until Verify's dev round measures the real flow (the owner times it;
Verify writes the measured figure in and records the measurement in the roadmap).

## 3. Sign-up (pages 1–5): a departure from flow-auth's standard code

The owner's decisions, departing from flow-auth's one-form sign-up (`auth/signup.py`, `auth/templates/auth/signup.html`):

### 3.1 Slides over one form

Pages 1–4 are **client-side slides of the one existing sign-up form**: one `POST /signup` carries the email, the
password, its confirmation, the invite and the agreement, sent by page 4's Agree. That is the point at which
anything is sent or stored — the existing pending sign-up and its emailed code — so **nothing a person types is
stored before they have agreed** (owner's call). The slides' script is an external file under `auth/static/`
(the auth shell's CSP admits nothing inline). Without JavaScript the form shows every field on one page, the
Premium question as a checkbox, which still has to be ticked.

A server-side problem (an invalid address, a weak password, a mismatch, a failed send) re-renders the form on the
slide that owns the field, with the problem shown there.

- `POST /signup` refuses without the agreement (400, the privacy slide shown with its problem), and without the
  Premium answer being yes.
- **The agreement is stored on the account** when the account is created: the time and a version string for the
  text of §12 (`PRIVACY_VERSION`, a constant), carried through the pending sign-up. AH (legal pages) will write
  the real policy and terms and can ask again when the version changes. Until AH, the privacy slide's links to the
  privacy policy and the terms are **dead links** (owner's call), pointing at `/privacy` and `/terms`.
- **Pages 1–5 carry no Report a problem form** (owner's call): they answer without a sign-in, and their errors
  are the person's own input.
- Invite mode and owner mode are unchanged in every other respect: an invalid invite is still refused before the
  first slide, an address that has an account still reads like a new one, and owner mode still serves nothing
  once an account exists.

### 3.2 No Premium

Page 1's **No** shows a stop page: Symr needs a Spotify developer app, and Spotify only runs one for someone with
Premium (`docs/spotify_constraints.md`, *Development mode since February 2026*). Nothing has been sent or
stored. The page has a Back to page 1. A sign-up POST without Premium is refused (§3.1).

### 3.3 After the code

Page 5's success **goes to `/setup`** (page 6), not `/account`. The sign-in it starts counts as **fresh** — the
emailed code is the same proof sign-in's second step takes — so page 13 can save the app credentials without a
second fresh check. If `flows.start_session` does not already mark a sign-up's sign-in fresh, it does now; that is
the only change to freshness.

## 4. Setup state

### 4.1 What is stored

In the account's `meta`: `setup_step` (the page the account is on, one of a closed set of names) and
`setup_done` (`"1"` once page 23 is reached). An account file with **no `setup_step` and at least one completed
library pull counts as done**: that is what keeps the owner's account, and any other account that predates AD1,
out of the flow with no migration. A new account's `setup_step` is written on its first `/setup` visit (page 6), so
the rule never mistakes a new account for an old one, and a pull that completes mid-flow never finishes setup by
itself.

`/setup` reads `setup_step` and renders that page; Continue and Back post to `/setup/<step>` and move it. A request
for a page the account has not reached, or a POST to any page but the current one, lands on the current page and
changes nothing.

### 4.2 The redirect

A new `before_request` hook, after the auth gate and before `require_spotify`: a signed-in account whose setup is
not done is redirected to `/setup` on **every page GET**, except `/setup…`, `/account…`, the auth Blueprint's
pages (sign-out included), `/static/`, `/health`, `/spotify/login` and `/callback` (page 14 uses both). It skips
`/api/*` entirely: internal endpoints keep their own guards and setup's pages use some of them, and v1 keeps
answering for keys and sign-ins as today.

**It is not leakproof and must not need to be** (owner's call): every page and endpoint must still answer an
account in any state of setup without a 5xx. The routes sweep runs once more with a fixture account mid-setup
(§18).

The `no_app` redirect to `/settings` stays, for an account that finished setup and later removed its app.

### 4.3 Back

Back is offered on every page from 7 to 22 except page 9 (it follows the connection, and going back into it would
only show page 14 already done) and page 19. A page whose step is already satisfied (an app saved, Spotify connected, a
playlist set, an export imported) shows that state with Continue, rather than asking again. Going back and
answering again overwrites the earlier answer and the settings it set.

### 4.4 Reopening setup

`python -m setup_reopen <email>`, run by the owner on the box exactly like `auth.reset`
(`docker compose -f /srv/stacks/symr/repo/deploy/docker-compose.yml exec symr python -m setup_reopen <email>`),
**never imported by the app and never reachable through the web**. It clears `setup_done` and sets `setup_step` to
page 7, so the account goes through everything after sign-up again; it deletes nothing (an export already imported
shows as done on page 8a). It prints what it did, and refuses an unknown address.

## 5. Streaming history (pages 7–8)

### 5.1 Page 7

"Do you have your Spotify streaming history export already?" Yes / No. The answer is stored with the quiz's raw
answers (§6.3).

### 5.2 Page 8a, upload

The zip upload, through the same import path `/import` uses (`history_import`), with its progress. Continue is
offered as soon as the upload is accepted: the import runs in the background, and the wait page (19) waits for it
too. A failed import shows what failed, with **Try again** and **Report a problem** (§14), and is recorded on the
Errors page; the person may also continue without it.

### 5.3 Page 8b, how to request it

At `https://www.spotify.com/account/privacy/`, under *Download your data*: tick **Extended streaming history**
only (the account data package is not what Symr reads), then **Request data**, then confirm the email Spotify
sends. Spotify says it can take up to 30 days; **in practice it takes a few days**. The email that follows has
the download link; the zip it gives is what page 8a takes, later, on `/import`. With the illustration of §8.5.
Continue goes to page 9.

### 5.4 Page 8c, request a new one now

After an upload: an export only covers up to the day Spotify made it, and the scrobbler only sees the last 50
plays when it starts, so plays in between are missing until a newer export fills them. Request a new one now, and
import it when it arrives. **Remind me how** shows page 8b's instructions (owner's call), then comes back.

## 6. The quiz (pages 9–10)

### 6.1 The questions

- **Page 9: "What do you do with the songs you like right now?"** Tick all that apply: add them to Liked Songs /
  add them to one particular playlist / add them to playlists by mood, genre and the like / just queue or play
  them.
- **Page 10: "What do you do when you get tired of them?"** Tick all that apply: they stay where they are / I make
  a new playlist of the ones I still like / I take them out of the playlist / I delete the playlist.

### 6.2 What the answers set

- Page 10 is **skipped** when page 9's only answer is *just queue or play them*; generations are then off.
- Otherwise **generations are on** when page 10's answers include *a new playlist of the ones I still like* or
  *I delete the playlist*, and **off** otherwise.
- Written through `generations.set_settings`, the writer `/settings` uses, with suggestions on and the pattern
  left at its default until page 20.
- Page 9's answers set nothing else today.

### 6.3 Raw answers

Every quiz answer (pages 7, 9, 10, 15, 16, 17, and the choices of 21 and 22) is stored as given, in the account's
`meta` under `quiz:<question>` as JSON, beside the settings it set (owner's call): a later change — tenure for
people who only add and remove songs, say — can then enrol the accounts whose answers fit, with a prompt. Nothing
reads them yet.

## 7. Page 11

### 7.1 Without generations

Shown when generations end up off. What that means for the scores, in plain words: how long a song stays in the
playlists you replace as your taste moves on is one of the strongest signals Symr has, and without it scores rest
on plays and which playlists hold a song. Then, without pushing: if keeping old playlists instead of deleting
them, or making a new one rather than emptying the old, would suit you, it can give better results — but a system
you do not really use is worse than none. Generations can be turned on any time in Settings.

### 7.2 Restore deleted playlists

Shown when page 10's answers include *I delete the playlist*, whatever else they include. Spotify keeps deleted
playlists for 90 days and can restore them at `https://www.spotify.com/account/recover-playlist/`; Symr cannot see
a deleted playlist any other way. **I restored some** asks for one refresh once the first pull completes, which reads
the restored playlists (the wait page waits for it); Continue alone asks for nothing. They can still keep
a tidy library by putting old playlists in a folder instead of deleting them (owner's call). Continue either way.

## 8. The Spotify app (pages 12–13)

### 8.1 What the pages say

1. Go to `https://developer.spotify.com/dashboard` and sign in with the Spotify account you listen on.
   **Create app** (illustration 1).
2. Fill in the form (illustration 2): an app name and a description — "Symr" and "Symr" suggested, anything else
   works — the website left blank, and the **redirect URI exactly as shown**, `https://` included, with a copy
   button (`config.SPOTIFY_REDIRECT_URI`, the value `/settings` shows). Add it, tick the terms, Save.
3. On the app's page (illustration 3): copy the **Client ID**, then **View client secret** and copy that.

### 8.2 The illustrations

Four simplified SVGs, **not screenshots**: roughly the look of Spotify's redesigned pages, showing only what the
step needs, blown up and plain (owner's call). Drawn by Implement from the owner's reference screenshots, kept
**outside the repo** at `/home/agent/onboarding-refs-AD1/` (`1-dashboard.png` … `6-privacy-download.png`): they
carry the owner's name, a client ID and a host name, and nothing of them may reach the repo. The SVGs carry no
real name, id, URI or account.

- The developer pages are drawn as the white content card alone: no black frame, top menu, footer or account
  badge (owner's call).
- **1 — Dashboard**, as someone with no apps sees it: "Dashboard", a grey line for the text under it, an empty
  grey pill for the other button, skeleton boxes or nothing in the middle, and a large blue **Create app** button
  clearly lettered.
- **2 — Create app**: the four fields (name, description, website, redirect URI with its Add button), the terms
  checkbox and Save, the redirect URI field highlighted.
- **3 — the app's Basic Information**: the Client ID field with its copy icon and the Client secret field with
  **View client secret**, highlighted; the rest of the page as grey skeleton. The two screenshots this comes from
  are one long page; the drawing ignores its length or shows a "scroll down" break.
- **4 — Spotify's privacy page, *Download your data*** (§8.5), kept **dark** as the real page is.
- Each is an `<img>` with alt text saying what it shows; they live in `static/img/setup/`.

### 8.3 Premium again

Page 12 repeats in one line that the app only works while its owner has Premium, and stops working if it lapses.

### 8.4 Page 13, the credentials

The client ID and secret, saved through `spotify_client.set_app` with the same checks as `/settings`'s form and the
same fresh-second-factor rule (page 5's sign-in is fresh for 15 minutes). **The check comes before the form**: a
sign-in that is not fresh sees **Confirm it's you** and the fields greyed out, so the secret is never typed twice;
`/settings` does the same. A saved app shows as done (§4.3).

### 8.5 The export illustration

**4**: the *Download your data* section, dark: the Account data card greyed back, the **Extended streaming
history** card with its dark checkbox shown ticked (green) and its grey clock line ("Preparation time 30 days"),
and the green **Request data** button.

## 9. Connecting and the first pull

### 9.1 Page 14

Connect goes through `/spotify/login` and `/callback` and comes back to `/setup` (a third member of
`oauth_return`'s closed set). A refusal or failure at Spotify (`/callback`'s 400s today) comes back to page 14
with what happened, **Try again** and **Report a problem**, and is recorded on the Errors page, instead of the
error page. On success **the first library pull starts** (`snapshot.start_full_pull`) if the account's job slot is
free; if an import from page 8a holds it, the pull starts as soon as the slot frees (§9.3).

### 9.2 Page 19, wait

- **A progress bar that starts at 0 on this page** (owner's call): it shows the share of what was *left when the
  page opened*, so a pull already 80% done fills from 0 to 100 at a steady pace rather than jumping to 80 and
  creeping. It covers the import from page 8a too, when one is running.
- **Continue appears only once a pull has completed.** There is no way into the site before that (owner's call):
  with no pull there are no playlists, tracks or scores, and the plays list would show only names.
- **A failure** retries **once by itself**; a second failure shows **Retry** and **Report a problem**. Each
  failure is recorded on the Errors page.
- **A rate limit** says exactly what happened and how long: Spotify will not take requests from this app for
  another 30 minutes, 24 hours, whatever its `Retry-After` says, shown as a clock time and a span. The page can be
  left; the pull starts again by itself when the wait is over (the stored back-off, `autorefresh_backoff_until`,
  is what is read), the next time the wait page or any page of the site is loaded. A rate limit does not use up
  the automatic retry. It is recorded on the Errors page.

### 9.3 Starting the pull

Setup owns one rule, checked on every setup page load and every wait-page poll: the account is past page 14, has
no completed pull, no job running, no back-off in the future, and has not used up its automatic retry → start the
pull. Once a pull has completed, the same rule starts page 11's refresh if it was asked for, once. That is the whole of "start after the import", "retry once" and "start again after a rate limit"; nothing is
chained onto a job's end. Whether the automatic retry was used is stored in `meta` beside the setup step.

## 10. After connecting (pages 15–18)

### 10.1 Page 15, other people's playlists

"Do other people's playlists count as yours?", subtext along the lines of "Should playlists you follow but did not
make shape your taste?" Yes / No, through `db.set_count_others`.

### 10.2 Page 16, Advanced options

Whether to show the advanced pages, said plainly (what they are: the raw library pulls, the review queues, the
round-trip and scoring controls), default No, through `db.set_advanced`.

### 10.3 Page 17, the scrobbler

Recommended, and why: it records every play from now on, which is what keeps stats current between exports. What
it records (each track you play, when, and what you played it from) and how (Spotify's recently-played list, read
every 100 minutes; it sees the last 50 plays). The privacy points of §12 apply, linked rather than repeated. On by
default; Keep it on / Turn it off, through the writer `/settings` uses.

### 10.4 Page 18, the round-trip playlist

Required (owner's call). Why it exists, in plain words: many plays in an export are of tracks Symr does not know
yet, and the only way to learn them is to load them into a playlist of yours and read them back, 100 at a time;
Symr empties and refills that one playlist and touches no other. Suggest putting it in a folder. **Create it for
me** is the primary action (`roundtrip.create_loader`); **I have one** opens the paste field with the same checks
as `/settings`. A failure shows what Spotify said, **Try again** and **Report a problem**, and is recorded. Once set,
the page shows it as done.

## 11. After the pull (pages 20–22)

### 11.1 Page 20, generations

Only when generations are on. One page, with the account's pulled playlists:

- **"What are your playlists named?"** A short list of presets, each shown with a real example and in words
  (e.g. "v1.0.0, v1.0.1, …"; "January 2026, February 2026, …"; "Favourites 1, Favourites 2, …"), and **My own
  pattern**. Implement picks the presets; each is a pattern `generations.matches` accepts.
- **Wherever a pattern is written, three lines of help are visible on the page, not in a popup** (owner's call):
  `*` any text, `#` a number, `?` any one character, with an example each. Plain language throughout: the syntax
  is the confusing part.
- **Choosing a pattern ticks every playlist that matches it**, in a list of all the account's playlists (matching
  done by the server through `generations.matches`, the one implementation). The person can tick or untick by hand.
- **Unticking a playlist the pattern matched** shows a warning beside it: new playlists named like it will still be
  offered as generations; edit the pattern? (owner's call).
- Continue saves the pattern with suggestions on and keeps the ticked playlists, which become generations
  (`generations.add_generation`, which places by start date) when the pull completes. Ticking none is allowed and says what it means.

### 11.2 Pages 21 and 22

- **21:** "Do you have a playlist you add to and never take anything out of?" Pick it from the account's playlists
  (Liked Songs included, always first), or **I don't have one**.
- **22:** "Do you have a playlist of songs you've been meaning to listen to?" Pick it, or **I don't have one**.
- Stored as `meta.catch_all_playlist_id` and `meta.to_listen_playlist_id` (and in the raw answers); **nothing reads
  or shows them** until their features land, which add their own settings for them (owner's call).

## 12. Privacy (page 4)

Short, plain points, each with an optional **More** that opens a sub-slide or popup explaining it further. Its
content is fixed; its wording is Implement's:

- Your data is used only to show you your own listening on this site. It is **never sold**, and never shared
  except as below.
- Only your account sees your plays.
- **The export is stored whole**, including the IP addresses and country it carries. Only rough location is kept:
  Symr never works out where you are beyond the country Spotify recorded, and uses it for nothing but your stats.
- The uploaded files are kept, so an import can be run again.
- The scrobbler records each track you play, when, and what you played it from.
- Track, album and artist details go into a catalog every account shares; never who played them.
- Any correction you make to how songs are grouped or artists are merged improves everyone's catalog. (No "you can
  turn this off": an account cannot, today; owner's call.)
- Links to the privacy policy and the terms, dead until AH. **Agree** is the page's action.

## 13. Home queue and settings

### 13.1 The Streaming history card

A fifth kind in `suggestions.py`, `history`, **one card whatever the reason** (owner's call: one remedy, one card),
naming the reason that applies, first that holds:

1. **No import yet** (any account with no completed import).
2. **Plays may be missing**: the newest import's range does not reach the first scrobble after it — the oldest
   play of the first poll after the import's `range_end` is later than `range_end`, so there is no overlap — or a
   poll after `range_end` carries `scrobble_poll.gap_warning`. Gives the dates.
3. **Your export is getting old**: the newest import's `range_end` is older than the account's re-request interval
   (§13.3).

Its members, for the dismissal rule (a dismissed kind comes back when a new member appears), are the reason plus
what identifies it: `none`, `gap:<range_end>`, `poll:<id>`, `age:<range_end>`. So a dismissed age reminder comes
back once per new import, and a new gap brings the card back.

It is the queue's **two-button** shape: the primary goes to `/import`, the secondary to `/settings` at the
re-request setting (owner's call). The scrobble gap warnings are shown here, not only on the Advanced import page.

### 13.2 The second factor card

A sixth kind, `second_factor`: shown while the account has no authenticator app and no passkey; one button to
`/account`. Its one member never changes, so a dismissal is permanent.

### 13.3 The re-request interval

On `/settings`, beside the import-related settings: **Remind me to request a new export every** 1 / 2 / 3 / 6 /
12 months, default 3 (owner's call). `meta.history_remind_months`; absent or unknown is 3. Not asked in the flow.

### 13.4 "Create it for me" on `/settings`

Stays, and is greyed out while a round-trip playlist is set, with a popover: it makes a new playlist, so it is
only for someone who deleted theirs.

## 14. Errors and Report a problem

### 14.1 What is recorded

A new catalog table (catalog schema 5): one row per error state, from page 6 on and on every page that records
one — the account, the setup step or page, the kind (`pull_failed`, `rate_limited`, `connect_failed`,
`import_failed`, `loader_failed`, `playlist_refused`, `app_refused`, `report`, …, a closed set), a short message
built from the exception's **kind** and Spotify's status (never response bodies, tokens, client secrets,
addresses or free text from a request, except the report's own text below), and the time. Kept forever, like the
admin log. Some are not site errors at all (a rate limit, a mistyped playlist); they are recorded anyway (owner's
call), so the admin sees where people get stuck. Recording never raises into the page that records.

### 14.2 The Errors page

`/admin/errors`, a sixth `_ADMIN_PAGES` entry, behind the portal's gate (§3 of AF2): newest first, paged like the
log, each row its time, account, step, kind and message, a report's text shown under its error.

### 14.3 Report a problem

On every setup page from 6 on and on `error.html` for a signed-in account: a link opening a small form, **What
happened?** (optional, up to 2,000 characters), Send. It stores a `report` row tied to the last error recorded for
that account in the last hour, if any, and says it was sent. Capped at 10 reports per account per day (an 11th is
refused with a message). Until AH builds a contact page this is the only channel, and it is enough (owner's call).

## 15. Where the code goes

- **`setup.py`** (new): the step list, the state (`meta.setup_step`, `setup_done`, the retry flag), the done rule of
  §4.1, the next/back rules, the quiz's mapping (§6.2) and raw answers, the pull rule of §9.3, and each page's read
  path. **No Flask**, like `entities.py` and `admin.py`. It writes settings only through their existing writers
  (`generations`, `db`, `spotify_client`, `roundtrip`, `scrobble`'s setting). Imports what it needs; only `app.py`
  and `setup_reopen.py` import it.
- **`setup_reopen.py`** (new): the command of §4.4, `auth.reset`'s shape.
- **`problems.py`** (new): the one writer and reader of §14's table; `record(...)` swallows its own failures.
- `app.py`: the `/setup` routes, the redirect hook (§4.2), `oauth_return`'s third value, `/admin/errors`, the report
  route.
- `auth/signup.py`, `auth/templates/auth/signup.html`, a new `auth/static/signup.js`: §3. `auth/store.py`: the
  agreement's columns on the pending sign-up and the account (an auth migration).
- `suggestions.py`: the two kinds (§13). `db.py`: catalog schema 5.
- `templates/setup/…` (one per page or a few shared), `static/js/setup.js`, `static/img/setup/*.svg`.
- `docs/spotify_constraints.md` already carries the Premium rule and the 2026 development-mode limits (added
  while planning, *Development mode since February 2026*).

## 16. Docs

The codebase map (three new modules, `app.py`'s hooks now six, `suggestions.py`'s kinds, `templates/`, `auth/`),
`deploy/bootstrap.md` or the service file for the `setup_reopen` command beside `auth.reset`, the roadmap's AD1
entry, and `/srv/fe-pro/services/symr.md` if it lists the box commands.

## 17. Verify's rounds

- **Dev**, with the owner, on a fresh account (a new address; the dev Spotify app's credentials can be reused, since
  its redirect `http://127.0.0.1:45661/callback` is registered): every page in order, each branch of pages 7, 9,
  10 and 11 at least once (going Back to try the other), the upload with a real export (optional), the wait page's
  bar starting at 0, leaving mid-flow and coming back, the redirect from a few site pages, the Errors page showing
  what was recorded, a report sent, the home cards. **Time the whole flow** for §2.1.
- **Production**, after the deploy: an invite made on the portal, sign-up with the real mail arriving, the privacy
  slide's agreement stored, the flow as far as the owner wants to take it on a test Spotify account, then the
  account suspended or left. `curl -sI` on `/signup`: the CSP still admits nothing inline.

## 18. Tests

- **Nothing is stored before Agree.** A sign-up POST without the agreement, or without Premium, stores no pending
  sign-up and sends no mail (replaces: the old form had no agreement, so a fixture without one would have passed).
  With both, the agreement's time and `PRIVACY_VERSION` end up on the created account.
- Sign-up's success lands on `/setup`, not `/account` (replaces the old redirect); its sign-in is fresh.
- **The done rule:** an account with no `setup_done` and a completed pull is done; one with no completed pull and a
  `setup_step` is not; a brand-new account is not (the case that would pass if the rule only looked at
  `setup_done`).
- **The redirect:** an unfinished account's page GET goes to `/setup`; `/account`, sign-out, `/static/`, `/health`,
  `/spotify/login`, `/callback` and every `/api/*` do not; a finished account is never redirected.
- **The routes sweep runs with a mid-setup account too**, every route non-5xx (§4.2).
- **The state machine:** a GET for a page not reached shows the current one; a POST to any page but the current one
  changes nothing; Back is refused where §4.3 says.
- **The quiz mapping, every row of §6.2**, including page 10 skipped only when *just queue* is page 9's **only**
  answer (a fixture with it plus another answer must still ask page 10), and generations on for either of the two
  answers alone. Raw answers stored as given.
- **Page 11:** the restore page whenever *delete* is among the answers; the no-generations page exactly when
  generations end up off.
- **The pull rule of §9.3:** starts once; not while a job runs (an import); not before a back-off ends, and then
  does without spending the retry; retries once by itself after a failure and not a second time.
- **The wait page's bar** is relative to what was left when the page opened (a fixture at 80% shows 0).
- **Page 20:** a pattern ticks exactly the matching playlists; unticking one of them yields the warning; Continue
  adds exactly the ticked ones as generations.
- **`setup_reopen`**: reopens at page 7, deletes nothing, refuses an unknown address; not imported by the app (a
  test reads the imports).
- **The history card:** each reason holds exactly when its condition does (the gap with and without overlap, a
  poll gap warning after `range_end` and not before), the reasons' order, the members' identities so a dismissed
  age reminder returns only after a new import; the interval read from the setting with 3 for absent and unknown.
- **The second factor card** shows only without an authenticator and a passkey.
- **"Create it for me" is greyed out** on `/settings` exactly while a playlist is set.
- **Errors:** each recorded kind writes a row with no secret in it (a fixture whose exception text carries a token
  must not see it stored); recording failing does not break the page; `/admin/errors` is behind the portal's gate
  (the routes catalog's `admin` flag); a report is tied to the last error within the hour, capped at 10 a day.
- **Copy:** none of the setup templates contains an em dash (`—`), per CLAUDE.md's *Frontend* rule.

## 19. Where the rest of AD went

- **The walkthrough of the site** is AD2, after G2.
- **The catch-all and to-listen features** are their own future steps; AD1 only stores the answers.
- **A second factor in the flow**: dropped by the owner, replaced by the queue card (§13.2).
- **A "run setup again" link**: dropped by the owner, replaced by the command (§4.4).
- **The privacy policy and terms themselves**: AH, which also decides whether a changed `PRIVACY_VERSION` asks
  existing accounts again.
- **A map of where you listened** (from the export's country and IP): an idea for F, recorded in the roadmap.
