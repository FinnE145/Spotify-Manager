# AE1 scoring: what the exploration found

Written 2026-12-11 from `scoring_measurement.md` (the spec's three candidates on the five libraries) and
`scoring_exploration.md` (about 60 further formulas, all on the whole production copy: 14,171 version groups,
39 generations). Both are produced by scripts in this folder and rerun in under a minute. The target in every
comparison is the owner's current version score. "Top 100 kept" is how many of the owner's current top 100
versions are in a candidate's top 100. Library numbers are the spec's (§5.4): 2 generations off, 3 likes and
unlikes, 4 always likes, 5 other people's playlists off.

## Facts about the owner's library that explain the rest

- The generation count T is almost exactly "distinct playlists ever held, minus one". Every version with T = k
  was held in k + 1 or more playlists (the master playlist plus its k generations).
- Only 2,281 of 14,171 versions were ever in a generation, and all of the owner's top 1,000 versions were.
  Every one of those has at least 2 live memberships.
- The owner's mid scores (20 to 50) are mostly decided by the **bucket baseline**, not by T. A version in a
  generation is shrunk toward the generation bucket's high baseline, a version only in the library toward a
  lower one. Without generations that bucket does not exist, so every candidate that keeps the old two-bucket
  rule (never in the library, in the library) is off by 5 to 13 points across the whole mid band.
- Ordering was already 0.995 or better on every candidate. The differences are in the top 100 and in scale.

## Results, owner's library with generations off (library 2)

| formula | top 100 kept | top 500 kept | error at target 50+ | error at 20 to 50 | moved more than 5 points |
|---|---|---|---|---|---|
| (a) drop T, rescale weights | 84 | 91 | 1.7 | 13.3 | 13.3 % |
| (a) with the new baseline bucket | 85 | 90 | 1.7 | 5.4 | 5.8 % |
| (b) union of membership intervals | 60 | 70 | 2.8 | 13.5 | 11.6 % |
| age since first added | 61 | 69 | 2.7 | 13.9 | 11.4 % |
| playlists beyond the first | 78 | 85 | 2.0 | 10.8 | 9.9 % |
| **T replaced by total weighted plays (K = 20), new bucket** | **83** | **87** | **1.9** | **2.8** | **3.8 %** |
| same, K = 30 | 80 | 87 | 2.2 | 2.2 | 2.7 % |
| fitted rate + memberships + plays (weights .42 / .33 / .26, plays K = 21) | 85 | 88 | 2.4 | 2.2 | 3.2 % |

- **(b), the spec's interval tenure, is the worst of the three candidates.** Time in the library does not
  predict being kept across generations: it keeps 60 of 100 and compresses the high band. The same is true of
  age and of play span. Distinguishing "loved for years" from "added long ago" needs the plays.
- **(a), dropping T, is better than (b) on every measure** and nearly as good as the best formula at the very
  top, but it leaves the mid band 6 points high.
- The **new baseline bucket** (below) closes that gap for any candidate. It costs nothing at the top.
- **Replacing T by total plays** keeps today's weights (.40 / .35 / .25), adds no fitted number except one
  half-value (20 plays), and reproduces the owner's scores within 2 points in every band at the top and 3 in
  the middle. A fit that frees all weights gains 2 points of top 100 and nothing else.
- Time-based and count-of-playlists terms added to it gain almost nothing (fitted weights under 0.1).

## The baseline bucket

Today: bucket C = ever in a generation, B = in the library, A = never. Proposed for accounts without
generations: **C = ever held in two or more playlists, B = ever held in one, A = none.** For an account whose
only playlist is Liked Songs this is B or A, which is correct. It takes the 20 to 50 band's error from
13 to 3 points with no other change. Its failure: a version in two ordinary playlists is treated like one in a
generation. The ten largest changes under the recommended formula are 5 versions the owner scores 55 to 61 for
having been in one generation but barely played (they fall by about 30) and 5 the owner scores 31 to 33 that
sit in two ordinary playlists with a few plays (they rise by about 25).

## Recent horizon

Easier than all-time. Rate and memberships alone, with fitted weights, give top 100 kept 96 and errors under
2 points. The recommended formula gives 92 to 94 and 1 to 3 points. (b) gives 78 and is 8 to 19 points high
in the middle: its recent share-of-window input is not comparable to the generation share.

## Accounts with only Liked Songs (libraries 3 and 4)

No formula that uses memberships can recover the owner's order here: the information is not there. The honest
comparison is how much a plays-based term recovers.

| formula | library 4 top 100 kept | library 3 top 100 kept |
|---|---|---|
| (a) drop T | 32 | 32 |
| (b) | 61 | 32 |
| total plays replacing T (K = 20), memberships dropped by the spec's no-information rule | 68 | 60 |
| same, K = 30 | 72 | 63 |
| fitted jointly across libraries 2, 4 and 5 | 61 to 65 | 55 to 57 |

Total plays is what carries a Liked-only account. Keeping the memberships term as a liked-or-not signal
(half-value derived from the median) instead of dropping it, as the spec's rule does, loses 5 points of top 100
and fixes the middle band. The spec's drop rule scored better on the top.

## Open points the numbers raise

1. A new account has generations **on** (D2) and no generation rows, so T is 0 for every version and every
   score is capped near 75 % of the scale. The no-information rule has to cover T as well as M: **drop T and
   rescale whenever fewer than 5 % of versions have T above 0**, which is the rule the spec gives for M. The
   owner is at 16 %.
2. Under (c) the owner's own scores do not move, and neither does `tuning_prototype.py`. Under (b), or any
   formula applied to the owner, both change.
3. Library 5 (other people's playlists off) already moves the owner's current scores only a little
   (99 of the top 100 kept, mid scores 1 to 2 points lower), which is the switch's whole effect on this owner.
4. Library 5's owner column was reconstructed from display names because the copy predates `owner_id`;
   `collaborative` was unknown. After the first pull on the deployed version the real columns exist.

## Recommendation, for the owner to accept or change

- **(c)**: generations on and in use (T above 0 for at least 5 % of versions): today's formula, untouched.
- Otherwise, the generation-free formula: today's weights with **T replaced by total weighted plays**
  (half-value 20 plays, same on both horizons), the **baseline bucket by playlists held**, the memberships
  half-value derived per account (median live count over versions that have one, divided by 0.75, which is 4.0 for
  the owner), and the spec's drop rule for memberships when fewer than 5 % of versions have M of 2 or more.
- Do not ship (b).
