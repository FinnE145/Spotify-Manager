# G1 — The rest of home: rotating cards, spotlights, the visual of the week, curiosities

Step G of `docs/Planning/roadmap.md` (§ *F / G / AJ / G2*). Planned on `feat/home-rest-G`, 2026-12-29. **One spec, three
implement sessions, G1a, G1b and G1c** (§2); G2 (the other pages) keeps its name.

**Estimate.** From AF1 (77 files, ~2h05m to implement) and F (18 cards and the whole look, estimated 3h–5h, its hours
not recorded; its verify spanned two days, most of it the owner's look-over).

| | Wall | Owner hands-on |
|---|---|---|
| Implement G1a | ~3h–4h | ~15m: the look check of §16 |
| Verify G1a, then merge and deploy | ~1h30m–2h30m | ~45m: hovers, menu, drag, the deploy |
| Implement G1b | ~2h–3h | ~5m |
| Implement G1c | ~3h–4h | ~5m |
| Verify G1b and G1c together, merge and deploy | ~2h–3h | ~1h: hovers on 39 cards |

**The design source is the handoff**, `~/symr-handoff` on fe-pro (mode 700, outside the repo, personal data). Paths that
start `handoff/` are in it. As for F: a reference for how the result must look, **never code to copy, and nothing in it
is committed**. The reference HTML (`handoff/06-cards/reference/card-<n>-{light,dark}.html`) wins on visuals, its
markdown on rules and data, and **this spec wins over both**. `docs/specs/home-new-look-F.md` (called F below) is
authoritative for what home already does; everything here is built on its modules, its marks, its tooltip and its
coverage rules.

**Where planning departed from the roadmap entry and the handoff**
- The layout is set at 5 am local, not midnight.
- A dragged card keeps its place until it rotates out; it does not slip down as cards arrive above it.
- Kept cards use up rotating places.
- Hidden cards come back from the bottom of home, not from Settings.
- The weekly visual's text is a file in the repo; the site holds the order and the switches.
- A week with no visual shows an ordinary spotlight.

**Where the implementation departed (G1a, 2026-12-30)**
- A card's place counts the cards in its segment, not the curiosities between them: B's clock is place 3 and is drawn fifth.
- A segment too short for whole rows is padded with up to three curiosities, spread over its default places.
- Asking whether a card can show builds it, so a free place also builds the candidates tried for it.
- Every curiosity generator runs, once a day for each account, not only the chosen category's.
- The clock's narrow drawing is used only at 1 across; at 3 and 2 across the wide one is scaled.
- Below 1,780 px a spotlight's text is above its chart.
- The scatter's y labels are the largest 1, 2 or 5 times a power of ten that goes into the maximum at least 9 times.
- `GET /api/home/hidden` returns JSON, the cards' HTML and their colour rules.
- The spotlight-only card has no menu, and an action on it is a 409.
- The admin's card page gives each card without data its requirement, not the account's own reason.
- The hourly limit on request mail counts stored requests.
- Shared formatting moved to a new `home_format.py`.
- A visual finished in a week that had none goes up on the next load, not the next morning (owner, at verify).
- A drop is stored as the place that puts the card ahead of the one it was dropped before. That is usually that card's
  index, but not when a card with a place of its own keeps it while the rest close up.
- The label over a spotlight's title is in sentence case, not capitals.
- Each curiosity category is a **generator of many facts** with a bar for being notable, not one fact (§10).
- Ridgelines are fainter than drawn, and one lightness in each theme whatever the cover.
- Nothing in the card menu, the drag or the bottom bar reloads the page; the cards are fetched and swapped in (§6).
- Dragging near the top or bottom edge scrolls the page (§6). Curiosities still can't be dragged (owner, at verify).
- The rotating count is the cards on the page now, and says how many more are missing data (§7.2).
- Every dot of *Every song you've loved* answers a hover (§8.4).
- The navbar sticks for the whole page, on every page: `body` was exactly one window tall, which ended it there.
- The handoff's `home_cache` and per-card endpoints are not built as listed; §12 and §13 are.

---

## 1. What this step is

1. Rotating cards between and after the spotlights, one swapped a day, with a menu on each.
2. Two spotlights with ridgelines. The upper one is the visual of the week once the owner turns that on.
3. Curiosities that change every eight hours, drawn from hundreds of facts.
4. Drag on desktop, hidden cards, *Reset layout*.
5. *Request a visual*.
6. Admin pages for the weekly queue, the requests, and every card on one page.

**Not here.** Card links and subpages, the list of curiosities already seen: AJ (subpages). Weekly recap mails: not
planned anywhere yet, and in the handoff only as later work. Motion (cards swapping, charts drawing in): G2's second
part.

## 2. The three sessions

Card numbers are the handoff's. "S" = also needs a chart at spotlight size (§8.3).

**G1a: the machinery and 13 cards.** Everything in §3 to §15, plus: 14, its early-morning sibling (5 to 9 am, in 14's
file), 19, 21 (three copies), 23, 25, 26, 27, 28, 29, 30, 31, 41 (S), and spotlight 33 (S). The admin pages and every
curiosity generator of §10. With only these cards in the pool for about 11 places, the same few come and go until G1b.

**G1b: 17 cards.** 43, 44, 45, 46, 47, 48, 49, 51, 52, 53, 54, 56, 57, 61, 65, 67, 69. The import boost (§5.4).

**G1c: 22 cards, all S.** 18, 34, 35, 36, 37, 38, 39, 40, 42, 50, 55, 58, 59, 60, 62, 63, 64, 66, 68, 70, 71, 73.
Also the clock (24) at spotlight size, and a visual file for each (§9.1) with its title filled in and its text empty.

Until the owner turns the weekly visual on, G1c's cards appear only on `/admin/home-cards` and in previews: that is
intended (owner: a card that debuts as a weekly visual stays out of rotation until its week has run).

**Each session checks its own cards against the design**, with the headless browser on the dev server: screenshot the
card and its reference at the same size, light and dark, side by side; compare layout, sizes, colours and wording. The
figures will differ (the design used other data), so numbers are checked by the fixture tests, not by eye.

## 3. The page

### 3.1 Pieces, top to bottom
Hero and band 1 as F drew them; **upper spotlight**; the rank pair; **grid A**; **lower spotlight**; **grid B**; the
**bottom bar** (§7.2).

All of it stays in F's one CSS grid (`.home-grid`): each spotlight is an item spanning every column, so a card can fall on
either side of a spotlight at different widths.

Band 1 keeps F's cards. Its curiosity place (`once` in F) becomes the first curiosity slot. F's `top_song` and its spare
`biggest` go: those three facts become ordinary facts in §10. **This replaces F §10's rule that a card which cannot
show gives its place to the third curiosity**: a fixed card that cannot show gives its place to a rotating card, or in
band 1 to a curiosity.

### 3.2 Places
A **place** is a segment (A or B) and an index in it.

| Card | Default place |
|---|---|
| 13 sessions | A 0 |
| 15 relative listening | A 2 |
| 16 top artists' share | A 3 |
| 20 new vs familiar | B 0 |
| 24 clock (two wide) | B 3 |
| 72 rising lately | B 6 |

**Pinned** cards have a place: the six above, every kept card, every dragged card. The rest of the day's rotating cards
are one ordered list, the **flow**, which fills the open places from the top. Two cards wanting one place: the one placed
last wins and the other takes the next open place.

### 3.3 Filling (4 across)
Count in cells: a card is one or two cells wide.
- **A** aims at 2 rows (8 cells). It takes cards until it holds 7 or 8. **B** aims at 3 rows (12) and takes them until it
  holds 10, 11 or 12.
- Curiosities fill what is left, so A has 0 or 1 and B 0 to 2.
- Pinned cards that don't fit make the segment longer by whole rows, filled the same way.
- Too few cards (a new account): the segment gets shorter by whole rows, and with none it is left out. A row is never
  padded with more than two curiosities.
- Default curiosity places: A 4, B 2. **After placing, the segment is packed as the browser packs it** (`row dense`); if
  a hole remains, one-wide cards that are not pinned move to the end, curiosities first, until none does.

### 3.4 Other widths
One function plans every width from the same places: `plan(segments, columns)` gives each card its order, whether it is
drawn narrow, and whether it is left out. Its rules:
- **3 across:** the year wheel and band 1's curiosity move below the rank pair (as F). A and B are then one sequence; the
  first 3 rows go above the lower spotlight and the rest below it. A two-wide card with no one-wide card left to sit
  beside it is drawn narrow. Curiosities are dropped until the count is a multiple of 3.
- **2 across:** the split is that of 4 across.
- **1 across:** every card in order, narrow or tall as its handoff file says for one column (18b, 40b, 41b and 24a are the
  tall ones). Same menu, no drag.
- No hole at any width, and only curiosities are ever left out.

The orders go in home's one `<style>` block, beside the palette, as `order:` rules per card key inside F's media queries.
Keys come from the closed list in code and orders are integers; both are checked before they are written, as the
palette's colours are.

## 4. The day

`home day` = the local date five hours ago, so a day runs 5 am to 5 am. The first visit in a home day makes that day's
layout and stores it (§12); every later load that day reads it. It takes the write lock before reading, so two tabs make
one layout.

Making a day:
1. **One rotating card leaves**: the unkept one that has been on the page longest. A dragged one leaves the same way.
2. **One comes in** (§5.2), at a random position in the flow. Position weights: top third 2, bottom half 1.5, the rest 1.
3. If the widths then don't work out (B outside 10 to 12), one more leaves or comes in.

**A person away for days gets one swap**, not one per day missed. The first layout ever is a weighted draw that fills the
page.

Checks at every rebuild of the page's data, not only at 5 am: a card on the page that can no longer show (its window fell
under 70%, generations turned off) is replaced at once by the next newcomer, in the same place. This, like a card hidden
from its menu, does not count as the day's swap.

## 5. Rotation

### 5.1 The pool
A card is in an account's pool when all hold: its session has shipped; its builder returns data (F's 70% rule, the
minimums in its handoff file, the features it needs); it isn't hidden, kept or in a spotlight; and, for the 23 that debut
as a weekly visual, its week has ended. 67 waits for 68's week. The builder decides whether a card can show; nothing
repeats its conditions elsewhere.

### 5.2 Picking a newcomer
Weight by speed: **fast 2, normal 1, slow 0.5** (FSR, SR, SSR in the handoff). Cards shown in the last 14 days are skipped
unless nothing else is left, and then the one gone longest comes. Candidates are drawn in weighted order and built until
one shows, so only a few builders run.

Never beside each other: two copies of 21. Any random choice takes its generator as an argument, so tests can fix it.

### 5.3 Speeds
- Fast: 14, early morning, 19, 21 (each copy), 23, 27, 30, 31, 45, 46, 56.
- Normal: 25, 26, 28, 29, 43, 44, 47, 48, 49, 69; 64 and 71 after their week.
- Slow: 57, 61, 65, 67; after their week 18, 34 to 42, 50, 55, 58, 59, 60, 62, 63, 66, 68, 70, 73.

### 5.4 Import boost (G1b)
51, 52, 53, 54, and 50 after its week: weight 2 from an import until shown once, then slow. The next import boosts again
only if at least 10 weeks after the one that last did (50: 21 weeks). Derived from `play_import` and the shown history,
nothing extra stored.

### 5.5 The card menu
Every rotating card has a pin badge at its top right (`handoff/03-site/style-guide.md` §2), on caption-only cards too. It
opens a menu on F's menu surface:

| Item | Effect |
|---|---|
| Always show | Kept: pinned where it is now. |
| Show more often | One speed faster for this account. Not offered on a fast card. |
| Show less often | One speed slower. Not offered on a slow card. |
| Don't show again | Hidden: leaves now, and the next newcomer takes its place. |

On an import-boosted card, more and less move the speed it drops back to. After *more* or *less* the menu says `Will show
more often` or `Will show less often` for a moment and closes; the page doesn't change.

A kept card shows a `Kept` pill with a filled pin instead of the badge. Its menu: `Put back in rotation`, `Don't show
again`. The six fixed cards have neither.

### 5.6 Kept cards
A kept card holds one of the rotating places. A kept card that cannot show lends its place to rotation until it can.

## 6. Drag

Only where the pointer is a mouse (`(hover: hover) and (pointer: fine)`) and at 2 across or more. Grids A and B only: the
six fixed cards, rotating cards and kept cards move, between A and B too; curiosities, spotlights, the rank pair and
band 1 don't.

A press on the card's body that moves 6 px starts it; Escape cancels. The card follows the pointer and a line marks where
it would land. Within 140 px of the top or bottom edge the page scrolls, faster the closer the pointer is (owner, at
verify: a spotlight can fill the window).

On the drop the page posts the card and the card it was dropped before, then fetches itself and puts the
server's cards in place of its own, so the server's packing is the only one. *Don't show again*, *Bring back* and
*Reset layout* do the same, and the card is dimmed until then; *Always show* and *Put back in rotation* move nothing, so
only that card's pin and menu change. None reloads the page (owner, at verify). The dropped card is pinned to that place until it rotates out.

**After dropping a rotating card**, a popover by it: `Always show this card?` / `It will rotate out eventually
otherwise.` Buttons `Always show` and `Not now`, and a `Don't ask again` checkbox, saved with either button. The same
switch is on `/settings`: `Ask to keep a card after moving it`, on by default. Kept and fixed cards never ask.

## 7. The bottom of home

### 7.1 Hidden cards
`Hidden cards` opens them below the buttons, fetched then (they are not built with the page), drawn as normal cards with
`Bring back` where the badge would be. One that has no data now shows its title and `Not enough data yet`. The button
carries the count and is disabled at none.

**Bring back** puts the card on the page at once, in the place of the rotating card that has been up longest. If it can't
show, it only returns to the pool.

### 7.2 The bar
`Hidden cards (n)`, `Reset layout`, and the line `x kept, y rotating cards remaining`. x is kept cards on the page, y the
rotating ones on it now (owner: the places left on the page, not the pool). After it, `(n missing data)` counts the cards
rotation could draw but for a window under 70% covered, and is left out at none (owner, at verify); hidden cards, and ones
whose own rule isn't met, don't count. `home_data.WINDOWS` is the one list of those windows.

**Reset layout** only undoes dragging: fixed cards go to their default places, dragged rotating cards join the flow, kept
cards stay kept and take the next open places. Hidden cards and speeds are untouched. It asks twice, as the site's other
confirms do.

## 8. Spotlights

### 8.1 The frame
As `handoff/06-cards/32-spotlight-visual-of-the-week.md` §7 and §8 (phone, tablet), 33 for the lower one. The upper has
its text on the left, the lower on the right. Differences:
- **The label** is sentence case with normal letter spacing: `Visual of the week · Dec 14 to 20` (across months `Dec 28 to
  Jan 3`), or `Spotlight`.
- Text that says "hover" says "tap" where there is no hover, by CSS.
- Numbered points whose rule fails drop out with their marker, and the rest renumber.

Buttons: `Request a visual` on both. `Keep this visual` on the upper one, opening `Always show`, `Keep in rotation`,
`Don't show again`, with the current choice ticked (`Keep in rotation` until something else is chosen). These act on the
card's life after its time in the spotlight: *Always show* puts it on the page once it leaves the spotlight, *Don't show
again* leaves this spotlight up but keeps the card out of the grids and out of later random spotlights. With 33 on top
there is no Keep button and Request takes the row.

A card in a spotlight is not also in a grid.

### 8.2 Ridgelines
`handoff/06-cards/32…` §7.2: 52 weeks, one line a week, minutes by local hour from 5 am, each scaled to its own peak,
ending at the current week's Monday. Weeks not covered are empty rows.
- **Drawn once** and used by both spotlights (`<symbol>`, `<use>`): one path per week, filled with the page colour and
  stroked, so it hides the lines behind it. It stretches to any width and height with strokes that don't scale.
- Upper colour: the most vivid of the stored palettes' colours (`cover_palette`) of the covers the chart leads with, by the
  handoff's vividness score; the home accent when there are none. Lower: `--brand`.
- Light: 40% of the colour over the page colour, dark: 20%, the colour first lifted as the handoff says; then always at OKLCH
  lightness 0.82 (light) or 0.33 (dark), so no cover makes the lines strong behind the text or too pale to see (owner, at
  verify). Worked out in Python (`cover_colours.ridge_line`), since a browser without `oklch(from ...)` drew none.
- Decoration: `aria-hidden`, no hover.

### 8.3 Spotlight-size charts
A card marked S draws at 1,158 px wide, height chosen per card (41: 470, 33: 540), at 808 **in the same shape** for 2 across
(41: 4 songs a part instead of 6; the song its text names is always among them), and at phone width in a shape of its own,
scaled evenly. The same view function takes width and height. Only 41, 33 and the clock were drawn at this size; the others keep
their two-wide design with the room used for more rows or longer labels, never for bigger type.

41's hover, in the spotlight and on its card, ends in the song's plays by hour: 24 bars from 5 am (where the first part of
the day starts, so each part is one run), the hovered part's in the brand colour and the rest pale, labelled where each
part starts. `home_view` puts the counts on the row's mark and `home.js` draws them in the tooltip.

### 8.4 33, *Every song you've loved*
Lower spotlight from G1a on, with the design's sample text, its numbers filled in from the account. Needs 50 songs with 10
or more plays and 70% coverage of the account's span. When it can't show, a random spotlight (§9.4) takes its place, or
none does.

Every dot answers a hover, not only songs with 25 or more plays; where dots overlap the most played one answers, and each
still answers where it shows on its own (owner, at verify). The pointer has to be on a dot: there is no radius.

## 9. The visual of the week

### 9.1 The files
`visuals/<NN>-<key>.toml`, one per visual that can debut: the 23 cards and the clock, 24 files. In the repo, so public; a
change goes live with a deploy.

```toml
# Songs out of their usual hours. Edit the text; {names} are filled in per person.
# Available here: {morning_share} {best_song} {best_plays} {best_total} {best_part} {best_lift}
card  = "odd_all"
title = "Songs out of their usual hours"
lede  = "…"
facts = "…"

[[points]]
marker = "normal"          # which numbered mark on the chart; it drops out when the mark does
head   = "The tick is your normal."
body   = "…"
```

`visuals.py` loads them at startup with `tomllib`. Each card declares the names and the markers it offers; the comment at
the top of its file lists them. A file is **drafted** when title, lede and at least one point are filled in, and every
`{name}` and marker exists. A bad file never stops the app: it is undrafted, with the reason on the admin page. Text is
plain text, escaped like everything else.

41's file is written in G1a from the design's sample text. The others get theirs, titles filled and text empty, in G1c.

### 9.2 The queue: `/admin/visuals`
In the admin portal, so behind its gate. One row per file, in order: position with up and down, title, the file's path,
`Drafted` or what is missing, a `Finished` switch, the week it ran, `Preview`.
- **Finished** is on when the file is drafted and the owner hasn't turned it off. While undrafted the switch is disabled.
- `Preview` draws the spotlight and the card at every size with the admin's own data and the file's text.
- **Weekly visuals: on or off**, off at first.

### 9.3 Weeks
A week is Monday 5 am to Monday 5 am, local to each account. The assignment is shared.
- **Never turned on:** 41 is in the upper spotlight for everyone, labelled `Spotlight`.
- **Turning it on** gives 41 the week starting the next Monday; until then nothing changes.
- **Each later week** takes the first finished visual in the queue that hasn't run, when the first account reaches that
  Monday. If none is finished the week has none, and is looked at again at each load, so one finished on Tuesday goes up
  the next time home is opened.
- A visual runs once. Its week over, the card joins rotation.
- **Turning it off** stops new weeks and removes one that hasn't started. The current one finishes, then the slot is an
  ordinary spotlight.

### 9.4 An ordinary spotlight
Used when the week has no visual, or the account has no data for it. A random visual, new each Monday, from those whose
week has ended (so nothing is spoiled), that this account has data for, hasn't hidden, and that isn't in the lower
spotlight. If none fits, the section is left out.

When it stands in for a week's visual the account can't see, an info icon beside `Spotlight` says on hover or tap: `The
current visual of the week needs data you don't have yet; replaced with a random spotlight`. With no visual that week
there is no icon.

## 10. Curiosities

### 10.1 Facts, not categories
**Each category is a generator that returns every fact worth showing for this account**, each one a curiosity of its own
(owner). "Most", "longest" and "first" facts give one, or one per year. The rest take the top of a list: the songs once
played heavily and then dropped, the artists who are really one song. On the dev data 17 of the generators gave 162 facts,
without *on this day*.

**A fact has to be notable for this account, by a bar in its generator**, and a generator with nothing over its bar
returns nothing. No fact is shown because a slot was empty: with none left, the count drops.

- "Most" needs a clear winner: a tie skips the fact.
- Only songs and artists with a real play (30 s) count; skips under 1 s are ignored.
- The number stands alone and the lines read as a sentence around it. Lines under about 70 characters; names cleaned with
  F's `clean()` and cut to fit.
- The superlative wording is only for the first of a list. The others are stated plainly.

### 10.2 Slots
The first slot changes at 5 am, the second at 1 pm, the third at 9 pm, local; each fact stays 24 hours. A fourth and fifth,
when the layout needs them, change at 5 am. When a slot is due:
1. Drop categories already on the page and facts shown in the last 60 days.
2. Choose a category, weighted by the square root of how many facts it has left and halved if it was shown in the last 3
   days. Then one of its facts, evenly.
3. Skip a fact about a song, artist, album or playlist another curiosity on the page is about.
4. Nothing left: the fact shown longest ago.

Only the chosen category's generator runs, plus a count of the others kept in the page's cache for the day. **A fact keeps
the text it was given**; it doesn't tick up. Every fact shown is stored with its lines and what it is about, for AJ's
list of curiosities seen.

*On this day* facts are only true today, so they enter only at 5 am, with three times the weight.

### 10.3 The generators
`n` = most facts returned. "#1:" is the wording for the first of the list. Data: E needs an export, G generations, L own
playlists, C play context with 70% of the window, S scores. The category numbers are `handoff/05-home/curiosities.md`'s.
Wording the owner approved on 2026-12-29 is used as it was; the rest follows it.

**Songs**

| Generator | Fact | Bar | n |
|---|---|---|---|
| once, cutoffs (3) | You've played / **N** songs / exactly once · 25+, 50+, 100+ times | 10 songs | 4 |
| top song (3) | X has / **N** plays / making it your #1 song | 25 plays, 3 ahead of #2 | 1 |
| top song of a year (3) | You played X / **N** times / in 2023, more than any other song | 20 plays that year | 1 a year |
| length (1) | The shortest (longest) song you've played is X by Y, at / **N** seconds (minutes) | played through once | 2 |
| length and finishing (2) E | The longest song you always finish is / **N** minutes / X by Y | 5+ plays | 2 |
| one day (4) | You played X / **N** times / on Mar 17, 2021 · #1: …, your most in one day | 10 in a day, once per song | 15 |
| in a row (5) | You once played X / **N** times / in a row · #1: Your longest back-to-back run is / **N** plays / of X | 8 | 15 |
| firsts (6) | The first song Symr has for you is / **2020** / X by Y, on Feb 11, 2020 · Your first song of 2024 was… | | 1 + 1 a year |
| gone quiet (7) | You once played X / **N** times / and haven't played it in 2 years | 50+ plays, none in a year; longest gone × plays first | 20 |
| came back (8) | You went / **N** days / without playing X, then came back to it · #1: Your longest wait before going back to a song is / **N** days / for X | a year away, 10+ plays, 3+ since | 20 |
| staying power (9) | The oldest song still in your rotation is X, first played / **2021** / and played N times in the past 90 days | 3+ plays in 90 days, first 2+ years ago | 5 |
| speed (10) | X went from first play to 25 plays in / **N** days · #1: X reached 25 plays in / **N** hours / faster than any other song | within 7 days | 10 |
| names (17) | Your longest song title has / **N** characters / title | 40 | 1 |
| most credited (16) | X credits / **N** artists / the most of any song you've played | 5 | 1 |

**Skips** (E)

| Generator | Fact | Bar | n |
|---|---|---|---|
| skipped (11) | You've skipped X / **N** times / out of M plays · #1: Your most skipped song is X / **N** skips / out of M plays | 15 skips | 10 |
| never skipped (12) | You've played X / **N** times / without skipping it once | 25+ plays | 10 |
| under 30 seconds (13) | You've started / **N** songs / and never got 30 seconds into them | 50 | 1 |

**Artists**

| Generator | Fact | Bar | n |
|---|---|---|---|
| one play (14) | Of the M artists you've played / **N** / got exactly one play | 50 artists | 1 |
| breadth (14) | You've played / **N** songs / by Y | 50 songs | 10 |
| one song (44) | X has / **N** plays / but you've barely played anything else by Y | 25+, all others under 5 together | 15 |
| concentration (15) | X is / **N** % / of everything you've played by Y | 70%, 50+ plays, 3+ songs, not already under *one song* | 15 |
| gone quiet (7) | You once played Y / **N** times / and haven't in 2 years | 100+ plays, none in a year | 15 |
| came back (8) | You went / **N** days / without playing Y, then came back | a year, 30+ plays | 15 |
| one day (4) | You played Y / **N** times / on Dec 12, 2021 | 25 in a day, best day only | 15 |
| top artist of a year | You played Y for / **N** hours / in 2023, more than any other artist | 10 hours | 1 a year |
| seasons (30) | Y is your summer artist / **N** % / of their plays land in May to August; also winter, November to February | 60%, 1.5× your own share, 50+ plays, in 2+ years | 10 |
| late night (26) | **N** % of your plays of Y / are between midnight and 5 am (number between the lines) | 40%, 50+ plays | 10 |

**Albums**

| Generator | Fact | Bar | n |
|---|---|---|---|
| top album of a year | You played X by Y for / **N** hours / in 2023, more than any other album | 5 hours | 1 a year |
| one day (4) | You played X by Y for / **N** minutes / on Mar 4, 2024 | 120 minutes, best day only | 10 |
| came back (8) | as artists | a year, 30+ plays | 10 |
| start to finish (19) | The longest album you've played start to finish runs / **N** minutes / X by Y | every track in order in one session, stored tracklist | 1 |
| to finish (18, 58) | X by Y has / **1** song / left to hear | card 29's rules, 1 to 3 left | 10 |
| release week (39) | You played / **N** songs / in their release week this year | 5; day-precise dates | 1 a year |

**Time**

| Generator | Fact | Bar | n |
|---|---|---|---|
| on this day (32) | On this day 2 years ago you played / **N** minutes / mostly Y | see below | up to 5 a year back |
| big days (28) | You listened for / **N** minutes / on Jul 5, 2023 · #1: Your biggest day ever / **N** minutes / on Feb 3, 2022, over 18 hours | top 10 and 3× your median day | 10 |
| months (28) | Your biggest month was / **N** hours / May 2023; also of each year | 3 full months | 1 + 1 a year |
| streaks (29) | You listened every day for / **N** days / in a row, from … to … | 14 days; one under way is written "You've listened…, and counting" | 5 |
| parts of the day (26) | You've listened for / **N** minutes / between midnight and 5 am; after 6 pm; before 9 am | 5% of all | 3 |
| weekdays (27) | Tuesday is your busiest day, with / **N** minutes / on average | 10% over the mean | 1 |
| sessions (31) | A session once ran / **N** hours / on … · #1: Your longest session ran / **N** hours / on … | 6 hours | 5 |
| totals (40) | You've listened for / **N** days / of nonstop music | 10 days | 1 |
| pace (41) | At this pace you'll pass / **N** minutes / on Apr 29, 2027 | within a year; past year's pace | 1 |
| new (43) | You found / **N** new artists / in the past 30 days | 10 | 1 |

*On this day*, for each earlier year, up to five of these, each its own fact: the day's minutes with its top artist
(120 minutes and 1.5× your median day); a song played 5+ times that day; an artist played 10+ times; the first play of a
song that went on to 50 plays; the first play of an artist who went on to 100. **An ordinary day gives none**: on the dev
data, dates checked 15 days apart gave 0 to 11.

**Habits** (E)

| Generator | Fact | Bar | n |
|---|---|---|---|
| shuffle (33) | You listen on shuffle / **N** % / of the time; an artist you almost never (always) shuffle | overall any; artist 50+ plays and 30 points from your own rate | 6 |
| devices (34) | You've listened / **N** % / on your phone | 10% | 2 |
| countries (37) | You've listened in / **N** countries | 2 | 1 |
| offline (35) | You've listened offline for / **N** minutes | 60 | 1 |

**Playlists and library** (L; the catch-all playlist and generations left out where the line says so)

| Generator | Fact | Bar | n |
|---|---|---|---|
| in many (21) | X is in / **N** playlists / of yours, not counting … | 5 | 10 |
| size (22) | Your biggest playlist, P, holds / **N** songs | 50 | 1 |
| never played (49) | Your own playlists hold / **N** songs / you have never played · In P, / **N** % / of the songs have never been played | 20 songs · 50% of 20+ | 1 + 5 |
| this year (23) | You've played / **N** % / of your library this year | 100 songs in it | 1 |
| never saved (23) | You've played X / **N** times / and it's in none of your playlists | 25+ plays | 10 |
| editing (45, 46) | Besides Z, you kept changing P for / **N** years / from … to …; most days changed; changed on a single day; on more than 10 days | 1 year · 10 days | 8 |
| made (47) | You made / **N** playlists / from April to June 2023, more than any other three months | 5 | 1 |
| added in a day (48) | You added / **N** songs / to your playlists on …, not counting copies of whole playlists | 40 | 5 |
| played from (25, 50) C | You played from P for / **N** minutes / this month, more than any other playlist | 60 | 1 |

**Generations and scores**

| Generator | Fact | Bar | n |
|---|---|---|---|
| runs (51) G | X stayed in your generations for / **N** generations / in a row, about M months; or … and it is still in | 5 | 10 |
| turnover (52) G | Generation N brought in / **N** new songs / the most of any; When P ended, you dropped / **N** % / of its M songs, the most | 5 generations | 2 |
| after leaving, still in (53) G | the handoff's two lines | 5 generations | 2 |
| count (54) G | Your generations so far / **N** generations / since Feb 2021 | 3 | 1 |
| scores (55, 56) S | Your highest-scored song, X, scores / **N** / the highest of any song; lately; songs scoring 80 or more; X has risen / **N** points / lately, more than any song you already liked | clear winner; 10 points | 4 |
| collections (57) S | the handoff's two lines | 3 playlists of 20+ | 2 |

Left out, by the owner's call for now: the handoff's oldest song and release decades (stored dates are edition dates).
Left out as not notable or not reliable: album runtimes and track counts, plays ended by closing the app, plays per library
song, the title shared by most songs.

## 11. *Request a visual*

A popover above the button: a text box (1,000 characters) and `Send`, then `Sent.` Stored with the account, the time and
the visual on show, then mailed to the first admin through `auth/mail.py`, naming who asked. **At most 3 per account in 24
hours**; the fourth is refused and says so. At most 10 mails an hour in all; past that a request is stored without one.
The answer never waits on the mail or fails with it; a failed send is logged by status only.

`/admin/requests`: newest first, who, when, the visual, the text, and a `Done` switch.

## 12. Storage

Account file (schema 4, new tables only):

| Table | Columns |
|---|---|
| `home_card` | `card_key` PK, `state` (`kept`, `hidden` or NULL), `speed_shift` INTEGER, `segment`, `place` (both NULL unless pinned), `set_at` |
| `home_day` | `day` PK, `layout_json`, `made_at`. Only the current row is read; older ones are deleted when a new one is made |
| `home_shown` | `card_key` PK, `since` (NULL when off the page), `last_day` |
| `curiosity_shown` | `id`, `slot`, `fact_key`, `category`, `top`, `big`, `unit`, `below`, `entity_kind`, `entity_id`, `shown_from`; kept forever |

`meta.home_ask_keep` is the drag question's switch, absent = on.

Catalog (schema 7, new tables only): `visual_queue` (`card_key` PK, `position`, `held`), `visual_week` (`week_start` PK,
`card_key`), `visual_request` (`id`, `account_id`, `at`, `card_key`, `text`, `done_at`; no foreign keys).
`catalog_meta.weekly_visuals` is the switch. `visual_week` is written with INSERT OR IGNORE, so two accounts reaching
Monday together agree.

A key no longer in the code is ignored everywhere, never an error.

## 13. Code

| Module | Owns |
|---|---|
| `home_layout.py` (new) | The registry of cards (key, number, title, widths, speed, what it debuts as, session), the day, rotation, places, `plan`. The one writer of `home_card`, `home_day`, `home_shown` |
| `curiosities.py` (new) | The generators and the slots. The one writer of `curiosity_shown` |
| `visuals.py` (new) | The files, the queue, weeks, requests. The one writer of the three catalog tables |
| `home_data.py`, `home_view.py` | One `build_` and one `view_` per card, as in F. If either passes about 2,500 lines, cards move to `home_cards/` by theme, with nothing else changed |
| `templates/home/` | One file per card; `_spotlight.html`, `_ridges.html`, `_menu.html`, `_bottom.html` |
| `static/js/home_cards.js` (new) | Menu, drag, popovers, hidden cards. `home.js` stays the tooltip and scaling |

None of the three new modules imports Flask. `home_data` and `home_view` stay read-only; **home's GET now writes** (the day
and the curiosities), through the two owners above, and nothing else.

**The cache.** F's per-account key stays; under it each card's data is cached by itself, so a changed layout builds only
what is new, and only the page's cards are ever built. Budget: 150 ms warm, 3 s for the first load of a day.

**Routes.** All internal, `POST`s with JSON:
`/api/home/card/<key>` (`action`: `keep`, `rotate`, `more`, `less`, `hide`, `back`), `/api/home/move` (`card`, `before` or
null, `segment`), `/api/home/reset`, `/api/home/request`, `/settings/home` (the switch, a form); `GET /api/home/hidden`. An
unknown key or action is a 400. An action that doesn't apply (`more` on a fast card, hiding a fixed card) is a 409 and
changes nothing.
Admin: `/admin/visuals` with `/move`, `/finished`, `/weekly` and `/<key>/preview`; `/admin/requests` with `/done`;
`/admin/home-cards`. Every change is in the admin log.

**`/admin/home-cards`** shows every shipped card at every size with the admin's own data, ignoring rotation, hidden and
weekly rules, the fixed cards and then the rotating ones, each named by its title and the spotlights also by their layout,
with what a card needs where the admin's own plays have too little. It is how hovers are checked.

## 14. Cards: what differs from the handoff

Each card's file in `handoff/06-cards/` is its definition, with its section 13 defaults taken, and its row in
`handoff/08-interaction/hovers.md` its hover, the proposals included. F §9.2's rules hold for every one (30 seconds,
start times, song groups, all credited artists, axes from the account's own first month, no date or name from the mockups).
Differences:

- **38, 39, 40, 42** start at the account's first month with data, not the January after it (as F's clock). 40 shows the
  latest 6 years.
- **34** needs 30 covered days of the year.
- **29, 43, 44:** albums are chosen by `total_tracks` against what was played. Only those about to be shown have a missing
  tracklist fetched: in the background after the page is sent, through `entities.fetch_album_tracklist`, at most 3 requests
  a day per account. Until it lands, the next album with a stored tracklist is shown. This is the page's only Spotify
  request, and it never delays or breaks a load.
- **45** is in the pool, fast.
- **49** is `Past 30 days`, and shows once 70% of them have recorded sources. **69** needs that of 91 days, **64** of 6
  months. On the owner's data, recorded since 2026-12-06, that is about 2027-02-08 for 69 and 2027-04-13 for 64.
- **51**'s hover lists the week's top three sources, as drawn. Imports carry them onto export rows; a week with none
  recorded leaves the rows out.
- **62** leaves out the to-listen playlist; **63** counts own playlists and generations, without Liked Songs or the
  catch-all.
- **65 to 70** use `catch_all_playlist_id`, and drop the clause naming it when the account has none.
- Charts use the brand's chart colours, and cover colours only where the card's file does.
- No card links anywhere (AJ).

## 15. Docs

CLAUDE.md: the map (three modules, `visuals/`, the script, the tables, the routes), and under *Frontend* that the
`<style>` block now carries orders too. The roadmap at each verify. `docs/specs/home-new-look-F.md` gets one line at §10
naming this spec for the rule it replaces. A line in `for-harvest.md` for anything a new repo should start with.

## 16. Checks with the owner

- **Early in G1a**, in both themes: the upper spotlight with its ridgelines (are they light enough), the card menu, a drag
  with its popover.
- **Verify G1a:** hovers on its cards and both spotlights at `/admin/home-cards`; keep, more, less, hide, bring back; drag
  across the lower spotlight; reset; a request arriving by mail; home at 3 across, 2 across and on a phone; a few days of
  curiosities stepped through.
- **Verify after G1c:** hovers on the other 39 cards; the queue; a preview; a visual's text edited in its file.

Verify and merge G1a on its own, so home goes live early; G1b and G1c are verified together after G1c.

## 17. Tests

- **Rows are full.** For many random pools, widths and pins: packing as the browser does leaves no hole at 4, 3 and 2
  across, every card but a curiosity is present at every width, and A and B hold whole rows. Replaces F §10's "a last row
  may be short", which a fixture with no two-wide card would still satisfy: include them.
- **The day.** 4:59 and 5:00 local differ, and midnight does not (replaces the date as the key). One card changes in a day;
  after ten days away, one. Two connections making the same day get one layout. Both daylight-saving nights.
- **Who leaves and who comes.** The longest-standing leaves, never a kept one; a dragged one does. 14 days, and the
  exhausted pool. Each speed's weight, and a shifted card's. A weekly-debut card is absent before its week ends and present
  after; 67 waits for 68.
- **The import boost:** weight before and after being shown, and an import 9 weeks and 11 weeks after the last.
- **A dragged card keeps its place** when a card arrives above it (replaces the handoff's slipping down). A drop at 3 across
  lands before the same card at 4.
- **Kept and hidden.** Keeping doesn't change the number of rotating cells but by one fewer to rotate; more kept than fit
  lengthens by whole rows; the bar's two numbers. Hiding fills the place at once and doesn't use the day's swap. Bring back.
  Reset leaves states and speeds.
- **A card that stops qualifying** mid-day is replaced in place.
- **Each builder,** as F §15: a fixture worked by hand, every returned key asserted, a tie, the missing feature.
- **Curiosities.** Each generator: one fixture that is over its bar and one just under, which must give nothing. A tie for
  "most" gives none. The slots at 5, 13 and 21 local; a fact unchanged for 24 hours while its number moves; 60 days; no
  two about one song; *on this day* never entering at 1 pm; an ordinary date giving none; the pool running dry.
- **Weeks.** Never on: 41 as `Spotlight`. On: next Monday, not now. Two zones share an assignment and change at their own 5
  am. None finished, then one on Tuesday. Off before the first Monday goes back to 41. No visual runs twice.
- **The stand-in** is one whose week ended, never the lower spotlight's, with the note only when replacing.
- **Files.** Every file in `visuals/` loads. An unknown `{name}`, an unknown marker, an empty lede and broken TOML each
  leave it undrafted with a reason and the app running. An undrafted visual can't be marked finished by a direct post.
- **Requests.** The fourth in a day is refused; the account comes from the sign-in whatever the body says; a failing mailer
  still stores it; markup in the text renders as text; no body in the log.
- **Gates.** The admin pages 404 for a user without the flag, and are in the route catalog. A key gets 403 on every
  `/api/home/` route.
- **Markup.** No `style=`. The `<style>` block refuses an order that isn't an integer and a key not in the registry.
- **Cost.** A warm load builds nothing; keeping a card builds nothing; only cards on the page are built; the ridgelines'
  paths are in the page once. No Spotify request is made during a page load.
