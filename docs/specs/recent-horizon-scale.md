# The recent horizon's scale

**A fix to `docs/specs/scoring-H.md` §7**, which stays the authoritative description of the
algorithm and now carries this change (§7.1, §7.1b, §10.1). This file is the record of why:
what was measured, what was compared, and what Finn chose. Decided 2026-12-06.

---

## 1. The problem

Recent scores sat far below all-time ones, for nearly everything and by a lot, including
for what Finn was listening to most. Measured 2026-12-06 on the live library, through the
v1 API:

| | mean all-time | mean recent | recent lower for |
|---|---:|---:|---:|
| versions (14,003) | 22.6 | 11.4 | 97.7% |
| artists | 24.2 | 12.4 | 97.0% |
| albums | 26.0 | 13.3 | 96.6% |
| playlists | 74.4 | 38.5 | 100% |

Most of that is honest: 13,148 versions had no play in the past 30 days, and `recent` is
meant to be low for those. But it held for the most active songs too:

- **Every one of the top 50 by recent score was lower on recent than on all-time**, by 6.6
  points on average. The 400 most active songs averaged 23 points lower.
- **The library's highest recent score was 80.0**, against 92.6 all-time.
- **The current generation scored 74 recent against 81 all-time** (v39).

## 2. Why

§7.1 reads the same formula through a 90-day window. Two of its three terms are **counts**,
and counts over a window can't approach what their half-values (§10.1) were sized for:

- **Tenure.** Only generations that began within the window count, and in December 2026
  that was two (v38, v39), so recent `T ≤ 2` and its term `≤ sat(2, 2) = 0.5`, while
  all-time `T` reaches 10 (`0.83`). The cap moved with the calendar: when v37 left the window
  on 2026-11-09 it fell from 3 to 2, stepping every recent score down that day, and v38 was
  due to leave on 2027-01-17.
- **Memberships.** Only adds within the window count: 0.74 on average for the active songs,
  against 5.93 all-time, under the same `K_MEM = 4`.
- **Shrinkage.** The window holds few plays (9 against 51 for the active songs), so the pull
  was large, and the recent baselines are 0 (§7.1b), so shrinkage was a flat discount of up
  to 2×.
- **Rate** was fine: it is already plays per 30 days on both horizons.

Splitting the gap for the 400 most active versions (normalized space, mean 0.300):
memberships ~49%, tenure ~32%, shrinkage ~33% (recent's pull less all-time's), rate ~4%,
and the 15% all-time blend −18% (it lifts recent). Together they put a ceiling of about 80
on a recent score, which is where the library's maximum sat.

A second problem turned up while fixing the first: **a window with no generation in it.**
Four generations ran past 90 days (gens 2, 4, 5 and 32, 110 to 152 days; about 167 days in
all). On each one's 90th day, "began within" became empty and every song's recent tenure
fell to 0.

**How this was measured.** Symr's data directory is readable only by `svc`, so the inputs
were rebuilt from the v1 API (90-day play counts, each version's playlists with their
`added_at`, generation ordinals). The rebuild matched the stored scores at r = 0.99 (mean
error about 1.5 points on recent). Comparisons of options start from each version's stored
scores and model only what an option changes, so the "today" figures are Symr's own; songs
and artists were then aggregated with Symr's `combine()` and checked against the stored ones
(mean error 0.2 and 0.1 points).

## 3. The change

All on the recent horizon only; `all_time` is untouched.

- **The recent horizon has its own half-values:** `K_MEM_RECENT = 1.0`,
  `K_TEN_RECENT = 0.25`, `K_SHRINK_RECENT = 1.0`. `K_RATE`, the weights, `SHRINK_MAX`,
  `RECENT_ALLTIME_BLEND` and `RECENT_WINDOW_DAYS` are shared and unchanged.
- **Recent tenure is the share of the window's generations the version is in, not their
  count.** A version in every one of them has `T = 1.0` however many began there, so recent
  scores no longer step when an old generation leaves the window. `K_TEN_RECENT = 0.25` on
  the share gives exactly what `K_TEN = 0.5` on the count did with two generations in the
  window (in both: 0.8; in one: 0.67), which is the value that was simulated and chosen.
- **When no generation began within the window, the live one stands in** (the last one with
  a start). A version in it keeps full recent tenure. With no generations at all, recent
  tenure is 0.
- **It applies wherever the recent horizon's raw score is computed**: the version tier, its
  bucket baselines, and the recording/release/track own-score (§6).

## 4. What was compared

Three adjustments were simulated over the whole library (2026-12-06), against "today":

| option | what it changes | gap, 400 most active | recent max | top-25 songs kept | top-25 artists kept |
|---|---|---:|---:|---:|---:|
| A | recent `K_MEM` 1, `K_TEN` 0.5 (on the count) | −19.8 | ~89 | 24 | 24 |
| C | recent `K_SHRINK` 1 | −18.3 | ~82 | 18 | 24 |
| B | shrink recent toward the version's own all-time score, in place of the 15% blend | −9.4 | ~83 | 11 | 18 |
| **A + C** (chosen) | both | **−15.1** | **90.6** | **20** | **24** |

(The first three gap figures are over the 983-version sample rebuilt first; A + C's over the
full library. Today's gap was −22.7 on the sample, −22.4 on the full library.)

- **A** lifts the whole recent scale by about 9 points and barely reorders it.
- **C** favours songs added in the latest generations with a moderate number of plays: they
  edge out older songs with more plays (in A + C: Want Out Of Life #27 → #16, The Ballad of
  Glen Campbell #28 → #17; out, PANGEA #17 → #30, Chemical Light #19 → #37).
- **B was rejected (Finn): it changes too much**, though it makes sense on paper. It drops the
  fixed 15% blend, so heavily played favourites lose their lift (High Tide #3 → #44, Cactus
  #7 → #31) while songs new in the last weeks take the top (Spinning #34 → #4), and songs
  untouched for 90 days climb a long way (the best of them #1335 → #291).

Under A + C the top of the recent list is the same songs, mostly in the same order:

- songs: Thought Control 90.6, Adeleine 89.8, Look Outside 89.5, High Tide 89.2, Swan Lake
  88.8 (today 80.3, 79.1, 77.9, 78.4, 77.1);
- artists: Arkayla 88.4, Zoe Manville 88.0, Mary Elizabeth Winstead 88.0, The Rions 87.4
  (today #3, #1, #2, #4);
- the library as a whole barely moves (mean recent 11.5 → 11.8), since most of it has no
  recent activity for the constants to act on.

**The half•alive / Schur check (§7.1b) is retired.** It held Schur, "the most current", above
half•alive on recent. By December half•alive was already above Schur under the old constants
(#55 against #59), and Finn: Schur isn't as current any more. Under A + C they are #53 and #62.

## 5. Verification

- **Tests:** the recent half-values in `_raw`, the recent `K_SHRINK` at a W where the two
  pulls part, the blend over the recent windowed score in `_version_horizons`, tenure as a
  share, the live generation standing in, no generations, and the subtier own-score on both
  points. The old §7.1b test ("the identical `K_SHRINK`") was replaced: its fixtures sat at the
  `SHRINK_MAX` cap under either constant, so it could not tell them apart.
- **Mutation:** twelve hand-made mutants of the new code (each constant, the share, the
  fallback, which constants each call site uses), all killed.
- **The prototype agrees:** `docs/scoring/tuning_prototype.py` carries the same change, and on
  a fixture library (two generations in the window, and none) it and `scoring.py` gave the same
  score for every version on both horizons, to 1e-12.
- **Not run:** the prototype against the real database. Its printout is how §12 compares them;
  the recent horizon's baselines should still print 0.
