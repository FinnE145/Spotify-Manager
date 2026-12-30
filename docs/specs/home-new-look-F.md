# F — The new look, the navbar and home's fixed cards

Step F of `docs/Planning/roadmap.md` (§ *F / G / G2*), redefined by the owner on 2026-12-22 while planning: F was
"the data", G "the pages and the site-wide UI". F is now the look, the navbar, home's fixed cards **and** the data
under them; G is the rotating cards, the spotlights, curiosity rotation and the daily layout. Planned on
`feat/home-new-look-F`.

**Estimate** (from the recorded steps: AF1, 77 files, took ~2h05m to implement; AD1 ~1h10m to implement and ~1h45m to
verify. This step is wider than either: a site-wide restyle, 18 cards at up to three sizes, colour code, a background
fetcher):
- **Implement:** ~3h–5h wall. Owner hands-on ~30m: the early look check (§14) and the hover samples.
- **Verify:** ~2h–3h wall. Owner hands-on ~1h30m: every page in light and dark (§14's list), every hover, a phone and
  a tablet width, the deploy.

**The design source is the handoff**, not this file: `~/symr-handoff` on fe-pro (mode 700, outside the repo, because
it holds personal data and album covers; the same folder is in the owner's Downloads on the Mac). Paths below that
start `handoff/` are in it. **It is a reference for how the result must look, never code to copy**: its pages were
made as standalone shareable pieces (owner, 2026-12-22), with everything inline and one file per theme. Nothing from
it is committed except what §3 and §6 name. Its precedence: the reference HTML wins on visuals, its markdown on rules
and data; **this spec wins over both**, and says so where it differs.

**Where planning departed from the roadmap entry and the handoff.**
- The charting library: none. Server-rendered SVG from Python geometry and Jinja templates.
- Period totals beyond the cards, rankings by score, tables, the country map, the adoption report and every card's
  subpage are not here: they are step AJ (subpages), added to the roadmap by this step.
- The handoff draws separate light and dark HTML. Symr's theme is chosen in the browser, so the server cannot know it:
  every colour is a CSS custom property with a value per theme (§4).
- Its `home_cache` table, account-side: not built, an in-process cache is enough (§9.3).
- Its catch-all heuristic: not used. Symr already asks for the playlist at setup.

**Where the implementation departed** (2026-12-24):
- §11: the two minute cards (2, 3) have no hover (the owner, at the hover check), though the handoff proposed one.
- §10/§11: no card links anywhere, the hero included.
- Hovers (the owner, at the check): a bar chart lights up only the bar, a year-wheel day changes colour without
  thickening, and a list row's shade is rounded and runs 8 px past its content each side.
- The canvas's rules moved from `style.css` to `static/css/canvas.css` (the owner's request).
- Card 24 needs at least twelve months of plays.
- Card 20 needs an import or 365 covered days, so that scrobbles alone don't make everything "new".
- The account menu's name is the Spotify display name, else the email.
- `scrobbling` "failing" is the last three polls having errored.
- A signed-out page follows the system through `data-theme-system`.
- The notices draw their three icons themselves rather than from `templates/_icons.html`: they live with the auth
  layer's templates, whose own tests render them with no `templates/` folder.

**Found and settled at Verify** (2026-12-28; the owner had every one fixed):
- Today, between midnight and its first poll, is not missing data (§9.4).
- The weekly card needs this week covered, as well as 70% of its window.
- The clock card starts at the first data, not the first of its month, and its gap dates carry their year.
- A day axis marks only days a gap covers whole.
- `/api/v1/contexts`' `last_track` is chosen from the plays its `last_played_at` counts.
- Widths (owner's screenshots, 2026-12-29): the hero is as wide as the cards under it at every layout (1,744, 1,304,
  864, then up to 480 px). It takes the phone's sizes below 1,340 px, keeps its
  tiles on the right until one across (below 920 px), and stacks the cover over the name below 504 px, both centred.
  One across, the column and the tab bar stop growing at 480 px and a tablet gets margins.
- Below 504 px, where the hero stacks, the bell and the account menu float across the screen in their own card, placed
  like the search (they were sheets joined to the top bar, whose material showed a seam); More is a sheet up from the
  bottom behind the tabs. All three and the search dim the page, and a tap outside closes them. Above it the menus float
  as before and nothing dims. Search is a floating bar below 1,200 px, with its results in a card under it, as wide as
  the bar; that card has the menus' look at every width.
- The hero's name sits in an invisible rounded box that lights up on hover and stays lit while its top five is open:
  without it the list seemed to appear by itself. Leaving the list closes it at once. After the
  name it stays open only while the mouse heads within 45 degrees of straight at the list: it closes when the
  mouse turns aside, stops for 150 ms or the page scrolls, and in any case after 600 ms at 1,440 px wide, 1 ms more per
  pixel up to a second (long enough for a slow hand).
- The current tab keeps its pill only over a blurred cover; on a flat page it is underlined. There, in light mode, the
  round buttons and the search also get a white fill, a darker edge and a small shadow. Both go by `.home-blur` being on
  the page, so a later page with a blurred top gets home's look by having one.
- At 3 across the album grid takes one row, not two (found on production, 2026-12-29): spanning two, it pushed the rank
  pair and everything after it out of place. A test packs the cards as the browser does, at each width.
- A hero top five takes exactly the three tiles' space and material, with its title and subtitle on one line; the clock's
  hover says `Avg 6.0 min`, not "min a day"; the search field has no focus ring (owner, on production, 2026-12-29).
  What is in use in the navbar's right end (the search typed in, a round button whose menu is open) gets a deeper shadow
  and its popup's fill. Below 1,200 px the open search bar keeps its own look.
- The light tab bar is plain glass with the menus' edge, set off by one soft shadow: not a tint, a lit rim or a darker outline. The lockup is 4 px higher from 920 px up.
- Fonts are preloaded, kept by the browser for a year (a changed font needs a new file name) and fall back to an Arial
  resized to match, since the text visibly changed size on every load.
- `history` (the Plays tab) and `triangle-alert` (a card's missing-data mark) were not in `_icons.html`, and Jinja
  drew an empty icon. A test compares every name used with the ones there.

---

## 1. What this step is

1. The new look on **every** page: colours, fonts, logo, favicon, page background. Other pages keep their layouts.
2. The navbar, with the banner slot, the bell and the account menu; the phone's top bar and tab bar.
3. Home: the hero and 18 cards, their hovers, and their partial states.
4. The 30-second play rule on the site's and the API's entity play counts.
5. A time zone per account, asked in setup.

Not here: spotlights, ridgelines, rotation, the card menu, drag, *Request a visual*, the weekly visual, curiosity
rotation (all G); any click from a card, the hero included (owner: unlinked until subpages are decided).

## 2. Dependencies

- `numpy` 2.5.5 and `Pillow` 13.0.0 (cp314 manylinux wheels exist for both, checked 2026-12-22), pinned in
  `requirements.txt`. For §6 only.
- Fonts and icons, vendored, no CDN: **Rethink Sans** (400–800), **Besley** (600), **Roboto Serif** (600, with its
  optical-size axis), as WOFF2 under `static/fonts/` with their OFL licence files; **Lucide** icons as inline SVG in
  one macro file (§3.4), with its ISC licence. JetBrains Mono is not added: the site's `code` text keeps the system
  monospace.
- Bootstrap and Bootstrap Icons stay. This step feeds Bootstrap's custom properties; leaving Bootstrap is G2's.

## 3. The look, site-wide

### 3.1 Tokens
`static/css/tokens.css`, loaded after Bootstrap and before `style.css`, in both page shells: every value of
`handoff/02-tokens/tokens.json` as custom properties under `:root` and `[data-bs-theme="dark"]`. Dark is **theme D**
(page #262523, cards #181716, no card border). It also feeds Bootstrap's variables from them: body background and
text, secondary text, borders, links, card background, border and radius, primary button (emerald #007D58 with white
text in both themes), dropdown and popover surfaces, form controls, focus ring, alerts, the body font. Fed through
custom properties, never by out-specifying a selector (CLAUDE.md).

`#canvas-app` stays a light-only surface with its pinned font metrics, and the review queue's chip palettes are
untouched: both were tuned by hand.

### 3.2 No inline styles
No `style="..."` attribute and no inline `<style>` in any template this step writes, with **one exception**: home's
per-user cover colours, set once in the page's `<head>` as custom properties (§6.4). SVG geometry and
`fill-opacity` are attributes and are fine; an SVG's colours come from classes. A test scans the new templates.

### 3.3 Type, page background
Families and scale as `handoff/03-site/style-guide.md` §5. Other pages take the families and colours at their current
sizes. The page background is the flat page colour; the blurred cover layer is home's alone.

### 3.4 Icons
`templates/_icons.html`, one macro `icon(name, size)` over inline Lucide paths, `aria-hidden`, `currentColor`. Used by
the navbar, the notices and home. Other pages keep Bootstrap Icons until G2. Not an external `<use>` sprite: the
account pages' policy would have to be widened for it.

### 3.5 Logo and favicon
From `handoff/01-brand/exports`: the lockup (mark beside *symr* in Besley) in the navbar, `favicon.svg`,
`favicon.ico`, the touch icon and the two app icons under `static/img/brand/`. A mark drawn on its own at 39 px or
less uses the favicon cut; the lockup always uses the standard mark.

## 4. Themes

Dark, Light and **Auto**, a three-way control in the account menu, replacing the navbar's toggle. Storage is
unchanged: `localStorage.symr_theme` is `light`, `dark` or absent, and absent is Auto. `theme_init.js` stays the
inline script the account pages' policy admits by hash; `theme.js` owns the control and follows a system change while
on Auto. A signed-out page follows the system.

**A server-rendered colour never depends on the theme.** Fixed colours are classes over tokens. Sequential scales use
the per-theme values in `handoff/04-colour/colour-system.md` §5.1. Per-user colours carry both values (§6.4). Cover
borders carry both decisions as two classes, each active in its own theme.

## 5. The navbar

One partial, `_navbar.html`, in both shells. **It must keep working under the account pages' policy**: nothing
inline, nothing from off the site.

### 5.1 Layout
- Left: lockup, then Home, Playlists, Plays, Grouping, Data Import, Canvas, Generations (only while on), from
  `_NAV_PAGES`. The current page has the pill.
- Middle: the banner slot (§5.2). Right: search, bell, account (the address's first letter).
- Seven links and a search box do not fit at 920 px: below 1,200 px the search box collapses to an icon that opens it.
- Look: floating text over home's blur with no stripe; once scrolled, frosted page colour with the card shadow and no
  hairline. Other pages have the same bar on the flat page colour. Immersive pages keep it unscrolled.
- Search keeps its behaviour (`search.js`) and takes the menu look. It stays off the account pages, whose policy does
  not admit the covers its dropdown draws.
- **Phone, below 920 px:** a top bar (lockup, search, bell, account) and a floating tab bar: Home, Playlists, Plays,
  Grouping, More. More holds Data Import, Canvas and Generations. The immersive pages have no tab bar.

### 5.2 Banners
Everything `_notices.html` says moves into the navbar's middle on pages that have a navbar: flashes, the scoring
failure, the failed refresh, the refresh waiting on a first pull. One pill, one line, an icon as well as a colour,
cut with an ellipsis and shown in full on hover or focus. Order when there are several: problem flashes, scoring
failure, failed refresh, other flashes, waiting refresh; the first shows, with a `+n` button opening the rest as a
menu. Flashes dismiss, conditions do not. Below 1,200 px, or whenever the middle is narrower than 240 px, the slot is
a row directly under the navbar. A page without a navbar (signed out) keeps the notices above its form.

### 5.3 The bell
- **Items:** the six kinds of `suggestions.KINDS` with the actions they have on home today (yes and no for a
  generation, the link, dismiss), plus a seventh kind, **`scrobbling`**, first in the list.
- **`scrobbling`** shows while the poller is paused or its last three polls failed, with the last good poll's date
  and a line per state. Its identity is the state plus that poll's id, so a dismissed one returns only for a new
  stop. *Signed out of Spotify* is not a state: without a token every page already redirects to the connection.
- **The dot** (owner): the accent colour while any item holds an identity not yet seen, **grey** once the bell has
  been opened, gone when nothing is left. Colour is not the only signal: the button's label says "New
  notifications", "Notifications" or "No notifications", and the grey dot is a ring, not a disc.
- **Seen** is `meta.bell_seen:<kind>`, the identities at the moment the bell was opened, computed by the server and
  never taken from the request, as dismissals are. A kind's row is deleted when it empties.
- **Loading:** `notifications.js` fetches `GET /api/notifications` (`{"dot", "html"}`) after the page has painted, so
  no page waits for it (the artists kind alone is ~23 ms). Opening the bell posts `/api/notifications/seen`. A
  failure leaves the bell without a dot and the menu saying it could not load.
- `POST /suggestions/dismiss` and `/generations/confirm` return to the page they came from, through
  `gate.safe_next`; `return_to` goes.
- Home's Suggestions section and *Jump to* are removed.

### 5.4 The account menu
Name and Spotify connection, Account, Settings, Advanced (while on, one link to `/advanced`, whose sidebar has the
rest; the hover menu goes), Admin (admins), the theme control, Sign out. The dev sign-in keeps its admin and dev links
there. Opens on click, closes on Escape or a click outside, keeps focus inside.

## 6. Cover colours

### 6.1 The code
`cover_colours.py`, ported from `handoff/04-colour/functions` (`palette`, `vivid`, `greys`, `sixth`, and `dark_pal`
and `lift` of `dark`, the ring test of `cover_border`), without the board tools or the sample week's constants. Pure:
an image in, values out, no database, no network, imports nothing project-level. It must reproduce the handoff's
palettes: its 175 vectors are run once against `~/symr-handoff` at Implement and the result written here; the suite
gets generated images instead, since the test covers are not ours to publish.
**Run 2026-12-23: all 175 vectors match.**

### 6.2 The fetcher
`covers.py`, the only module that downloads an image. A coalescing worker, like `scoring`'s and not a job (it never
takes the slot): asked for urls, it fetches those with no row, one at a time.
- `https` only, host in `i.scdn.co`, `mosaic.scdn.co` or `image-cdn-*.spotifycdn.com`, no redirects followed, 10 s
  timeout, 5 MB cap, and Pillow's pixel limit, since the bytes are decoded.
- Not a Web API call: no quota, no token, not in `api_request`.
- A 4xx or an undecodable image is final. Anything else may be retried after a day.
- A page never waits on it. A missing palette draws with the brand colours for that view.

### 6.3 Storage
Catalog schema 6, `cover_palette`: `image_url` (key), `fetched_at`, `error`, `retry_after`, `light_json`,
`edge_light`, `edge_dark`. Colours of a public image, so they are shared. The border test uses the theme D card.

### 6.4 Home's colours
From the hero item's top album cover: the five light colours of `palette_v`; dark by `dark_pal(light, 4.0, 24)`;
accent text darkened to 4.5:1 (light) or raised to it (dark); the sixth colour by `sixth.pick` per theme. Written once
in home's `<head>` as custom properties, each value checked against `#[0-9A-F]{6}` before it is written.

## 7. Time zone

- `meta.time_zone`, an IANA name; `db.time_zone(conn)` and `set_time_zone` are its one reader and writer. Absent or
  unknown is `America/Toronto`, so an account that has finished setup changes nothing.
- **Setup** gains a page, `time_zone`, straight after `how_long`: **Is this timezone right?** with, under it, *Click
  confirm or edit it below. Changeable anytime in settings.* (the owner's words), a select filled from the browser's
  zone, and **Confirm**. With no JavaScript the default is selected. An unknown zone is refused.
- `/settings` gets the same select in a card of its own.
- Used by home and as the default of v1's `tz`. The security emails keep `auth.settings.TIME_ZONE`.
- Never follows the browser afterwards: past days must not move when someone travels.

## 8. The 30-second rule

**A play counts from 30 seconds** (`MIN_COUNTED_MS = 30000`, one constant in `play_context.py`, the lowest module that
needs it). It applies to every count of an entity's plays, on the site and in v1, so the two always agree (owner):
- `entities.play_stats`, `context_stats`, `track_contexts`; `resources._Metrics` plays and context plays, and with
  them the `plays` / `context_plays` / `last_played` sorts, `min_plays` and `/contexts`.
- **v1:** with no `min_played_ms` these counts use 30,000; a value given is used as given, so `min_played_ms=0`
  counts every row. The param's text, the endpoint docs and the `/plays` docs say which is which.

**Unchanged:** the play log (`/plays`, `/api/v1/plays`), the timeline, library totals (`/status`, Symr Stats, import
coverage), every minute total, scoring (which already weights a play by how much of it was heard), the round-trip's
work list and visibility.

The rolling windows' None rule is untouched, and `data_through` still reads every row.

## 9. Home's data

### 9.1 Modules
- `listening.py`: loads plays for a window (resolved track, song group with track fallback, album, alias-resolved
  credits, context) and the shared arithmetic: splitting across hours and days, coverage and gaps, backfill, first
  plays.
- `home_data.py`: one `build_<card>` per card, plain data and never formatted text.
- `home_view.py`: geometry, formatting (`handoff/07-data/formatting.md`) and the page's assembly.
- `templates/home.html` and `templates/home/<card>.html`: the markup.

No Flask in the three modules, like `entities.py`; each builder is callable against a fixture database. Read-only: no
writes, no Spotify request. `snapshot`, `roundtrip` and the jobs never import them.

### 9.2 Definitions
`handoff/07-data/data-definitions.md` holds, with these settled:
- `play.ts` is when a play **stopped**. It started at `ts - ms_played`. Minutes are split across hour and day
  boundaries; counts, sessions and windows use the start.
- Minutes count every play. Plays count from 30 seconds.
- A song is the song group, else the track. The mockups matched by text, so some figures differ from them.
- Every credited artist gets a play's full minutes, **except the hero's artist**, which is the first credited.
- *Most played from* is 7 days, like the rest of the hero.
- Nothing is fixed to one account: axes start at the account's own first month with data, a generation shows its full
  playlist name, and no date, name or year from the mockups appears in code.

### 9.3 Cache
In process, per account (one process, Q §6.5). Key: the local hour, the time zone, `MAX(id)` and `COUNT(*)` of `play`,
the newest import, the generation list, the shared grouping version and the scoring run. **Not `data_version`**: the
request log writes to the account's file constantly and would empty it. A grouping or alias edit of the account's own
ends in a scoring run, which is what misses it. Palettes are read outside the cache, so one that lands shows on the
next load. The hour is the zone's own, with its offset: a half-hour zone's midnight falls inside a UTC hour. Budget:
under 150 ms warm, under 2 s for the first load after a restart. Measured at Verify on the dev checkout's library
(2026-12-28): 1.1 to 1.7 s first, 0.085 s warm, about 440 KB of HTML.

### 9.4 Coverage
As `handoff/05-home/partial-states.md`. Covered time is the union of successful imports' ranges and the stretch the
scrobbler read, less each `gap_warning`. A gap is 24 hours or more. A card shows when 70% of its window is covered. A
gap is marked by a triangle whose hover gives the dates; missing data is never drawn as zero, and a quiet stretch is
real zeros. The hero always shows, reaching back past a gap when it has under 4 current days, 30-day lists under 17.
*Through [date]* appears only from the poller's state.

Coverage ends at the last poll, up to 100 minutes ago. So today with no data yet counts as missing only once the
stretch since the last data is itself a gap (24 hours). On a day axis (the year wheel, the rank lines, new against
familiar) the mark covers only the days a gap covers whole, since a part-covered day is drawn from the data it has; a
card with no time axis lists every gap by its first and last date.

## 10. Home's layout

Desktop is drawn at 1,800 px with 424 px columns; the count of columns is the most that fit, up to 4, centred.

| # | Card | Size | Notes |
|---|---|---|---|
| 1 | Hero | full | artist, album or song by #1 over the mean of #2 to #5; three tiles; a cover cloud for an artist with no photo |
| 2, 3 | Minutes this year, in 7 days | 1 each | |
| 4 | Minutes per hour, 7 days | 2 (narrow variant at 1) | |
| 5 | Artist cloud, 30 days | 1 | top album when there is no photo |
| 6 | Top album each day, 4 weeks | 1 | |
| 7 | Year wheel, 365 days | 1 | |
| 8 | Plays per song in the current generation | 1 | absent with generations off |
| 9 | Weekly minutes, 17 weeks | 1 | |
| 10 | Curiosity: songs played exactly once | 1 | |
| 11, 12 | Rank lines, artists and songs, 30 days | 2 each (narrow variant) | |
| 13 | Listening sessions | 1 | |
| 15 | Relative listening | 1 | |
| 16 | Top artists' share | 1 | |
| 72 | Rising lately | 1 | |
| 20 | New vs familiar | 1 | |
| 24 | Clock over the years | 2 (tall variant at 1) | starts at the first month with data |
| 17 | Curiosity: the #1 song | 1 | |

Order: hero; 2, 3 over 4, then 5, 6; then 7, 8, 9, 10; the rank pair; then 13, 15, 16, 72 / 20, 24, 17. That is two
full rows at 4 across. At 3 across, 7 and 10 move below the rank pair and 17 is hidden, which fills three rows. At 2
across they stay on top. One across, every card shows in order, the column scaled evenly to the width up to 480 px.

**A card that cannot show** gives its place to the third curiosity (the biggest day ever); after that a last row may
be short. G replaces this with rotation (`home-rest-G1.md` §3: every row is full). The wide and narrow variants of 4, 11, 12 and 24 are both rendered and CSS
shows one.

The clock's year labels are clipped in the handoff's light reference (its border costs the chart 2 px): give the
chart its full height.

## 11. Hovers

The handoff's `08-interaction/hovers.md` for each card above, its proposals included (owner: build them, he comments
at Verify). One page-level tooltip in `static/js/home.js`, fed by `data-*` attributes, kept inside the viewport.
- The hero swaps its three tiles for a top-5 list.
- A tap shows a mark's tooltip and a tap elsewhere closes it.
- **Keyboard and screen readers** (not in the handoff): each chart is one tab stop with a text summary as its label;
  the arrow keys move between its marks showing the same tooltip, and Escape closes it.
- Nothing is built from a string of HTML: names come from Spotify, so text is set as text.

## 12. Where the code goes

New: `listening.py`, `home_data.py`, `home_view.py`, `cover_colours.py`, `covers.py`, `static/css/tokens.css`,
`static/css/home.css`, `static/js/home.js`, `static/js/notifications.js`, `static/js/navbar.js`,
`templates/_icons.html`, `templates/home/`, `templates/setup/time_zone.html`, the fonts, the brand images.
Changed: `app.py` (home, the notifications endpoints, the settings write), `suggestions.py`, `setup.py`, `db.py`,
`entities.py`, `play_context.py`, `resources.py`, `api.py`, both page shells, `_navbar.html`, `_notices.html`,
`settings.html`, `theme.js`, `style.css`, `requirements.txt`.

`suggestions.py` still writes only its own `meta` keys. The two `/api/notifications` endpoints are internal, not v1.

## 13. Docs

CLAUDE.md: the codebase map; *Frontend*, where Bootstrap stops being the design system and becomes what the tokens
feed, with `tokens.css` the source; the 30-second rule. The roadmap. A line in `for-harvest.md` for anything a new
repo should start with.

## 14. Checks with the owner

**At Implement, early**, before the look is applied everywhere, in light and dark:
1. After the tokens, fonts and navbar: `/playlists` (a table), `/settings` (forms), an album page, `/account` (the
   strict policy) and `/advanced/round-trip` (a dense page).
2. After the first few cards, three kinds of hover: a mark in a chart (the year wheel), a row in a list (rising
   lately), and the hero's list.

**At Verify**, the owner opens each of these and says what is off; fixes land there:

- **Everyday:** `/`, `/playlists`, `/plays`, `/grouping` (with its artists and aliases), `/grouping/review`,
  `/import`, `/canvas`, `/generations`, `/generations/tenure`, `/search`, `/settings`.
- **Entities:** a song, version, recording, release, track, album, artist and playlist page, and a playlist with its
  generation column.
- **Advanced:** `/advanced`, library, grouping, its review and cross-artist queues, import, round-trip, scoring,
  stats.
- **Admin:** accounts, one account, invites, auto-group, exceptions, errors, log.
- **Account:** `/account`, its keys page, each credential step, the confirm-it's-you page.
- **Signed out:** sign-in, the code page, the four sign-up slides, forgotten password.
- **Setup:** every page, the time zone one included.
- **Other:** a 404, a 500, each banner, the bell in its three states, all of it at tablet and phone width.

## 15. Tests

- **30 seconds.** Replaces "every row is a play" in `play_stats`, `context_stats`, `track_contexts` and v1's metrics.
  A 29,999 ms play and a 30,000 ms one on the same song: every one of those counts one, the log lists two, the
  timeline counts two, and `min_played_ms=0` counts two. An entity page and its v1 detail agree. A score is the same
  with and without the short play's threshold.
- **Splitting.** A play across midnight and one across an hour puts its minutes on both sides, and its count on the
  start's. Replaces nothing, but a fixture using `ts` as the start must fail. Both daylight-saving days.
- **Time zone.** The same plays land on different days for two accounts in different zones; an unknown stored name
  falls back; setup serves the page after `how_long`, refuses an unknown zone, and an account that has finished setup
  is not sent back; v1's default `tz` is the account's (it replaces the constant).
- **Coverage.** An import, a gap and a scrobbled stretch: covered share, the gap's dates, a gap under a day unmarked;
  69% hides a card and 70% shows it; a quiet day is a zero and a missing one is not; the hero's switch at 4 days.
- **Each builder,** on a small fixture worked by hand, asserting every returned key; the ranking ones with a tie; the
  generation card with generations off; song groups counted together across two track ids; the hero's three possible
  winners; no contexts at all.
- **The cache** misses when a play is added, the hour turns or a grouping changes, and **hits** after an
  `api_request` row is written.
- **Cover colours.** Generated images: one hue, two, black and white (the emerald set), near-white and near-black
  edges per theme. Every colour at least 3:1 on its card.
- **The fetcher** refuses `http`, another host, a look-alike host (`i.scdn.co.example.com`), a redirect, an oversized
  body and a non-image; a 404 is not asked for again and a timeout is, after a day; it never takes the job slot.
- **The bell.** Each kind's row and action; new, seen, new again when a member is added, gone when empty; a seen set
  comes from the server whatever the request says; `next` off the site is refused.
- **Banners.** The order, the `+n`, a flash dismissing and a condition not; a page with no navbar still shows them.
- **Markup.** No `style=` or `<style>` in the new templates bar home's one block; that block refuses a value that is
  not a hex colour; a song named `<img onerror=...>` renders as text in a card, a tooltip attribute and the bell; the
  account pages' policy is unchanged and `_navbar.html` renders under it with nothing inline.
- **Routes.** The catalog gains the new endpoints; every page still answers.
