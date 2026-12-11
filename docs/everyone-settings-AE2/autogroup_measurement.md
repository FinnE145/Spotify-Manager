# AE2 auto-group measurement

Run 2026-12-11 21:27 UTC on the production copy (`measure_autogroup.py`). Counts only; the disagreements with track names are agent-local in `data/ae2-measure/`.

- Catalog tracks seen by the owner's account: 15,837
- Same-artist candidate groups (2+ tracks): 1,615, holding 3,715 tracks
- Own decisions: 2,991; pairs inside them: 1,256 same-artist, 2,449 cross-artist (set aside)
- Auto decisions today: 1,051; pairs inside them not also in an own decision: 1,471
- Candidate groups whose every pair the owner judged (own or auto): 1,548

## strict

Tracks grouped with at least one other: 2,288

Pairs from **own** decisions (1,256):

| tier | agree | wrong merge | missed merge |
|---|---:|---:|---:|
| song | 30 | 0 | 1,226 |
| version | 659 | 0 | 597 |
| recording | 973 | 0 | 283 |
| release | 1,195 | 0 | 61 |

Disagreements by kind:

- 256 — song missed merge: base/version; other ISRC; other length; same explicit; shared primary
- 177 — song missed merge: base/base; same ISRC; same length; same explicit; shared primary
- 177 — version missed merge: base/base; same ISRC; same length; same explicit; shared primary
- 174 — recording missed merge: base/base; same ISRC; same length; same explicit; shared primary
- 86 — song missed merge: base/recording; other ISRC; same length; same explicit; shared primary
- 84 — version missed merge: base/recording; other ISRC; same length; same explicit; shared primary
- 71 — song missed merge: base/base; other ISRC; same length; same explicit; shared primary
- 70 — song missed merge: base/neutral; other ISRC; other length; same explicit; shared primary
- 69 — version missed merge: base/base; other ISRC; same length; same explicit; shared primary
- 47 — song missed merge: version/version; other ISRC; other length; same explicit; shared primary
- 47 — song missed merge: neutral/version; other ISRC; other length; same explicit; shared primary
- 44 — song missed merge: base/recording; other ISRC; other length; same explicit; shared primary
- 41 — release missed merge: base/base; same ISRC; same length; same explicit; shared primary
- 40 — song missed merge: recording/version; other ISRC; other length; same explicit; shared primary
- 37 — song missed merge: neutral/neutral; other ISRC; other length; same explicit; shared primary
- 34 — version missed merge: base/recording; other ISRC; other length; same explicit; shared primary
- 33 — song missed merge: base/neutral; other ISRC; same length; same explicit; shared primary
- 31 — song missed merge: base/version; other ISRC; same length; same explicit; shared primary
- 28 — song missed merge: base/base; same ISRC; other length; same explicit; shared primary
- 28 — version missed merge: base/base; same ISRC; other length; same explicit; shared primary
- 26 — song missed merge: base/base; same ISRC; same length; explicit differs; shared primary
- 26 — version missed merge: base/base; same ISRC; same length; explicit differs; shared primary
- 26 — song missed merge: neutral/neutral; same ISRC; same length; same explicit; shared primary
- 26 — version missed merge: neutral/neutral; same ISRC; same length; same explicit; shared primary
- 26 — recording missed merge: neutral/neutral; same ISRC; same length; same explicit; shared primary
- 23 — song missed merge: base/base; other ISRC; same length; explicit differs; shared primary
- 23 — version missed merge: base/base; other ISRC; same length; explicit differs; shared primary
- 21 — song missed merge: recording/recording; same ISRC; same length; same explicit; shared primary
- 21 — version missed merge: recording/recording; same ISRC; same length; same explicit; shared primary
- 19 — song missed merge: base/base; other ISRC; other length; same explicit; shared primary
- 19 — recording missed merge: recording/recording; same ISRC; same length; same explicit; shared primary
- 18 — song missed merge: neutral/recording; other ISRC; other length; same explicit; shared primary
- 15 — version missed merge: base/base; other ISRC; other length; same explicit; shared primary
- 14 — song missed merge: base/neutral; same ISRC; same length; same explicit; shared primary
- 14 — version missed merge: base/neutral; same ISRC; same length; same explicit; shared primary
- 14 — recording missed merge: base/neutral; same ISRC; same length; same explicit; shared primary
- 14 — song missed merge: version/version; same ISRC; same length; same explicit; shared primary
- 14 — version missed merge: version/version; same ISRC; same length; same explicit; shared primary
- 14 — recording missed merge: version/version; same ISRC; same length; same explicit; shared primary
- 14 — song missed merge: recording/recording; other ISRC; other length; same explicit; shared primary
- 13 — version missed merge: recording/recording; other ISRC; other length; same explicit; shared primary
- 12 — song missed merge: neutral/version; other ISRC; same length; explicit differs; shared primary
- 10 — song missed merge: base/recording; same ISRC; same length; same explicit; shared primary
- 10 — version missed merge: base/recording; same ISRC; same length; same explicit; shared primary
- 10 — recording missed merge: base/recording; same ISRC; same length; same explicit; shared primary
- 8 — recording missed merge: base/base; same ISRC; other length; same explicit; shared primary
- 7 — release missed merge: base/neutral; same ISRC; same length; same explicit; shared primary
- 7 — song missed merge: base/version; other ISRC; other length; explicit differs; shared primary
- 6 — release missed merge: neutral/neutral; same ISRC; same length; same explicit; shared primary
- 5 — song missed merge: recording/recording; other ISRC; same length; same explicit; shared primary
- 5 — version missed merge: recording/recording; other ISRC; same length; same explicit; shared primary
- 4 — song missed merge: neutral/neutral; other ISRC; same length; explicit differs; shared primary
- 4 — version missed merge: neutral/neutral; other ISRC; same length; explicit differs; shared primary
- 4 — song missed merge: version/version; other ISRC; same length; same explicit; shared primary
- 4 — release missed merge: version/version; same ISRC; same length; same explicit; shared primary
- 4 — song missed merge: base/recording; same ISRC; other length; same explicit; shared primary
- 4 — version missed merge: base/recording; same ISRC; other length; same explicit; shared primary
- 4 — recording missed merge: base/recording; same ISRC; other length; same explicit; shared primary
- 4 — song missed merge: base/version; other ISRC; same length; explicit differs; shared primary
- 3 — song missed merge: neutral/recording; same ISRC; same length; same explicit; shared primary
- 3 — version missed merge: neutral/recording; same ISRC; same length; same explicit; shared primary
- 3 — recording missed merge: neutral/recording; same ISRC; same length; same explicit; shared primary
- 3 — song missed merge: recording/version; other ISRC; same length; same explicit; shared primary
- 3 — version missed merge: neutral/neutral; other ISRC; other length; same explicit; shared primary
- 3 — song missed merge: neutral/version; other ISRC; same length; same explicit; shared primary
- 3 — song missed merge: neutral/version; same ISRC; same length; same explicit; shared primary
- 3 — version missed merge: neutral/version; same ISRC; same length; same explicit; shared primary
- 3 — recording missed merge: neutral/version; same ISRC; same length; same explicit; shared primary
- 2 — recording missed merge: base/base; other ISRC; same length; same explicit; shared primary
- 2 — song missed merge: base/base; other ISRC; other length; explicit differs; shared primary
- 2 — version missed merge: base/base; other ISRC; other length; explicit differs; shared primary
- 2 — song missed merge: neutral/neutral; same ISRC; same length; explicit differs; shared primary
- 2 — version missed merge: neutral/neutral; same ISRC; same length; explicit differs; shared primary
- 2 — song missed merge: version/version; same ISRC; other length; same explicit; shared primary
- 2 — version missed merge: version/version; same ISRC; other length; same explicit; shared primary
- 2 — recording missed merge: version/version; same ISRC; other length; same explicit; shared primary
- 2 — song missed merge: neutral/neutral; other ISRC; same length; same explicit; shared primary
- 2 — song missed merge: base/neutral; other ISRC; other length; explicit differs; shared primary
- 2 — song missed merge: neutral/recording; other ISRC; same length; same explicit; shared primary
- 2 — version missed merge: neutral/recording; other ISRC; same length; same explicit; shared primary
- 2 — version missed merge: neutral/version; other ISRC; same length; same explicit; shared primary
- 2 — version missed merge: base/neutral; other ISRC; same length; same explicit; shared primary
- 2 — song missed merge: neutral/neutral; same ISRC; other length; same explicit; shared primary
- 2 — version missed merge: neutral/neutral; same ISRC; other length; same explicit; shared primary
- 2 — release missed merge: neutral/version; same ISRC; same length; same explicit; shared primary
- 1 — song missed merge: base/neutral; other ISRC; same length; explicit differs; shared primary
- 1 — song missed merge: base/version; same ISRC; same length; same explicit; shared primary
- 1 — version missed merge: base/version; same ISRC; same length; same explicit; shared primary
- 1 — recording missed merge: base/version; same ISRC; same length; same explicit; shared primary
- 1 — version missed merge: base/version; other ISRC; same length; same explicit; shared primary
- 1 — song missed merge: neutral/version; other ISRC; other length; explicit differs; shared primary
- 1 — song missed merge: recording/recording; other ISRC; other length; explicit differs; shared primary
- 1 — version missed merge: recording/recording; other ISRC; other length; explicit differs; shared primary
- 1 — release missed merge: recording/recording; same ISRC; same length; same explicit; shared primary
- 1 — song missed merge: recording/recording; same ISRC; other length; same explicit; shared primary
- 1 — version missed merge: recording/recording; same ISRC; other length; same explicit; shared primary
- 1 — recording missed merge: recording/recording; same ISRC; other length; same explicit; shared primary
- 1 — song missed merge: neutral/recording; other ISRC; same length; explicit differs; shared primary
- 1 — version missed merge: neutral/recording; other ISRC; same length; explicit differs; shared primary
- 1 — song missed merge: neutral/version; other ISRC; other length; same explicit; featured only
- 1 — song missed merge: base/neutral; same ISRC; same length; same explicit; featured only
- 1 — version missed merge: base/neutral; same ISRC; same length; same explicit; featured only
- 1 — recording missed merge: base/neutral; same ISRC; same length; same explicit; featured only
- 1 — recording missed merge: base/base; other ISRC; other length; same explicit; shared primary
- 1 — version missed merge: version/version; other ISRC; other length; same explicit; shared primary

Pairs from **auto** decisions (1,471):

| tier | agree | wrong merge | missed merge |
|---|---:|---:|---:|
| song | 1,470 | 1 | 0 |
| version | 1,470 | 1 | 0 |
| recording | 1,470 | 1 | 0 |
| release | 1,470 | 1 | 0 |

Disagreements by kind:

- 1 — song wrong merge: base/base; same ISRC; same length; same explicit; shared primary
- 1 — version wrong merge: base/base; same ISRC; same length; same explicit; shared primary
- 1 — recording wrong merge: base/base; same ISRC; same length; same explicit; shared primary
- 1 — release wrong merge: base/base; same ISRC; same length; same explicit; shared primary

Own decisions wholly inside one candidate group: 543; the rule agrees with 29 at every pair and tier, disagrees somewhere in 514.

Fully judged candidate groups reproduced exactly at all four tiers: 1,055 of 1,548.

## nosuffix

Tracks grouped with at least one other: 2,334

Pairs from **own** decisions (1,256):

| tier | agree | wrong merge | missed merge |
|---|---:|---:|---:|
| song | 60 | 0 | 1,196 |
| version | 689 | 0 | 567 |
| recording | 1,003 | 0 | 253 |
| release | 1,207 | 0 | 49 |

Disagreements by kind:

- 256 — song missed merge: base/version; other ISRC; other length; same explicit; shared primary
- 176 — song missed merge: base/base; same ISRC; same length; same explicit; shared primary
- 176 — version missed merge: base/base; same ISRC; same length; same explicit; shared primary
- 173 — recording missed merge: base/base; same ISRC; same length; same explicit; shared primary
- 86 — song missed merge: base/recording; other ISRC; same length; same explicit; shared primary
- 84 — version missed merge: base/recording; other ISRC; same length; same explicit; shared primary
- 71 — song missed merge: base/base; other ISRC; same length; same explicit; shared primary
- 70 — song missed merge: base/neutral; other ISRC; other length; same explicit; shared primary
- 69 — version missed merge: base/base; other ISRC; same length; same explicit; shared primary
- 47 — song missed merge: version/version; other ISRC; other length; same explicit; shared primary
- 47 — song missed merge: neutral/version; other ISRC; other length; same explicit; shared primary
- 44 — song missed merge: base/recording; other ISRC; other length; same explicit; shared primary
- 40 — release missed merge: base/base; same ISRC; same length; same explicit; shared primary
- 40 — song missed merge: recording/version; other ISRC; other length; same explicit; shared primary
- 37 — song missed merge: neutral/neutral; other ISRC; other length; same explicit; shared primary
- 34 — version missed merge: base/recording; other ISRC; other length; same explicit; shared primary
- 33 — song missed merge: base/neutral; other ISRC; same length; same explicit; shared primary
- 31 — song missed merge: base/version; other ISRC; same length; same explicit; shared primary
- 28 — song missed merge: base/base; same ISRC; other length; same explicit; shared primary
- 28 — version missed merge: base/base; same ISRC; other length; same explicit; shared primary
- 26 — song missed merge: base/base; same ISRC; same length; explicit differs; shared primary
- 26 — version missed merge: base/base; same ISRC; same length; explicit differs; shared primary
- 23 — song missed merge: base/base; other ISRC; same length; explicit differs; shared primary
- 23 — version missed merge: base/base; other ISRC; same length; explicit differs; shared primary
- 21 — song missed merge: neutral/neutral; same ISRC; same length; same explicit; shared primary
- 21 — version missed merge: neutral/neutral; same ISRC; same length; same explicit; shared primary
- 21 — recording missed merge: neutral/neutral; same ISRC; same length; same explicit; shared primary
- 21 — song missed merge: recording/recording; same ISRC; same length; same explicit; shared primary
- 21 — version missed merge: recording/recording; same ISRC; same length; same explicit; shared primary
- 19 — song missed merge: base/base; other ISRC; other length; same explicit; shared primary
- 19 — recording missed merge: recording/recording; same ISRC; same length; same explicit; shared primary
- 18 — song missed merge: neutral/recording; other ISRC; other length; same explicit; shared primary
- 15 — version missed merge: base/base; other ISRC; other length; same explicit; shared primary
- 14 — song missed merge: version/version; same ISRC; same length; same explicit; shared primary
- 14 — version missed merge: version/version; same ISRC; same length; same explicit; shared primary
- 14 — recording missed merge: version/version; same ISRC; same length; same explicit; shared primary
- 14 — song missed merge: recording/recording; other ISRC; other length; same explicit; shared primary
- 13 — version missed merge: recording/recording; other ISRC; other length; same explicit; shared primary
- 12 — song missed merge: neutral/version; other ISRC; same length; explicit differs; shared primary
- 8 — recording missed merge: base/base; same ISRC; other length; same explicit; shared primary
- 7 — song missed merge: base/recording; same ISRC; same length; same explicit; shared primary
- 7 — version missed merge: base/recording; same ISRC; same length; same explicit; shared primary
- 7 — recording missed merge: base/recording; same ISRC; same length; same explicit; shared primary
- 7 — song missed merge: base/version; other ISRC; other length; explicit differs; shared primary
- 5 — song missed merge: recording/recording; other ISRC; same length; same explicit; shared primary
- 5 — version missed merge: recording/recording; other ISRC; same length; same explicit; shared primary
- 4 — song missed merge: neutral/neutral; other ISRC; same length; explicit differs; shared primary
- 4 — version missed merge: neutral/neutral; other ISRC; same length; explicit differs; shared primary
- 4 — song missed merge: version/version; other ISRC; same length; same explicit; shared primary
- 4 — release missed merge: version/version; same ISRC; same length; same explicit; shared primary
- 4 — release missed merge: neutral/neutral; same ISRC; same length; same explicit; shared primary
- 4 — song missed merge: base/recording; same ISRC; other length; same explicit; shared primary
- 4 — version missed merge: base/recording; same ISRC; other length; same explicit; shared primary
- 4 — recording missed merge: base/recording; same ISRC; other length; same explicit; shared primary
- 4 — song missed merge: base/version; other ISRC; same length; explicit differs; shared primary
- 3 — song missed merge: recording/version; other ISRC; same length; same explicit; shared primary
- 3 — version missed merge: neutral/neutral; other ISRC; other length; same explicit; shared primary
- 3 — song missed merge: neutral/version; other ISRC; same length; same explicit; shared primary
- 2 — recording missed merge: base/base; other ISRC; same length; same explicit; shared primary
- 2 — song missed merge: base/base; other ISRC; other length; explicit differs; shared primary
- 2 — version missed merge: base/base; other ISRC; other length; explicit differs; shared primary
- 2 — song missed merge: neutral/neutral; same ISRC; same length; explicit differs; shared primary
- 2 — version missed merge: neutral/neutral; same ISRC; same length; explicit differs; shared primary
- 2 — song missed merge: version/version; same ISRC; other length; same explicit; shared primary
- 2 — version missed merge: version/version; same ISRC; other length; same explicit; shared primary
- 2 — recording missed merge: version/version; same ISRC; other length; same explicit; shared primary
- 2 — song missed merge: neutral/neutral; other ISRC; same length; same explicit; shared primary
- 2 — song missed merge: base/neutral; other ISRC; other length; explicit differs; shared primary
- 2 — song missed merge: neutral/recording; other ISRC; same length; same explicit; shared primary
- 2 — version missed merge: neutral/recording; other ISRC; same length; same explicit; shared primary
- 2 — version missed merge: neutral/version; other ISRC; same length; same explicit; shared primary
- 2 — version missed merge: base/neutral; other ISRC; same length; same explicit; shared primary
- 2 — song missed merge: neutral/neutral; same ISRC; other length; same explicit; shared primary
- 2 — version missed merge: neutral/neutral; same ISRC; other length; same explicit; shared primary
- 1 — song missed merge: neutral/recording; same ISRC; same length; same explicit; shared primary
- 1 — version missed merge: neutral/recording; same ISRC; same length; same explicit; shared primary
- 1 — recording missed merge: neutral/recording; same ISRC; same length; same explicit; shared primary
- 1 — song missed merge: base/neutral; other ISRC; same length; explicit differs; shared primary
- 1 — version missed merge: base/version; other ISRC; same length; same explicit; shared primary
- 1 — song missed merge: neutral/version; other ISRC; other length; explicit differs; shared primary
- 1 — song missed merge: recording/recording; other ISRC; other length; explicit differs; shared primary
- 1 — version missed merge: recording/recording; other ISRC; other length; explicit differs; shared primary
- 1 — release missed merge: recording/recording; same ISRC; same length; same explicit; shared primary
- 1 — song missed merge: recording/recording; same ISRC; other length; same explicit; shared primary
- 1 — version missed merge: recording/recording; same ISRC; other length; same explicit; shared primary
- 1 — recording missed merge: recording/recording; same ISRC; other length; same explicit; shared primary
- 1 — song missed merge: neutral/recording; other ISRC; same length; explicit differs; shared primary
- 1 — version missed merge: neutral/recording; other ISRC; same length; explicit differs; shared primary
- 1 — song missed merge: neutral/version; other ISRC; other length; same explicit; featured only
- 1 — recording missed merge: base/base; other ISRC; other length; same explicit; shared primary
- 1 — version missed merge: version/version; other ISRC; other length; same explicit; shared primary

Pairs from **auto** decisions (1,471):

| tier | agree | wrong merge | missed merge |
|---|---:|---:|---:|
| song | 1,470 | 1 | 0 |
| version | 1,470 | 1 | 0 |
| recording | 1,470 | 1 | 0 |
| release | 1,470 | 1 | 0 |

Disagreements by kind:

- 1 — song wrong merge: base/base; same ISRC; same length; same explicit; shared primary
- 1 — version wrong merge: base/base; same ISRC; same length; same explicit; shared primary
- 1 — recording wrong merge: base/base; same ISRC; same length; same explicit; shared primary
- 1 — release wrong merge: base/base; same ISRC; same length; same explicit; shared primary

Own decisions wholly inside one candidate group: 543; the rule agrees with 50 at every pair and tier, disagrees somewhere in 493.

Fully judged candidate groups reproduced exactly at all four tiers: 1,076 of 1,548.

## prefill

Tracks grouped with at least one other: 3,697

Pairs from **own** decisions (1,256):

| tier | agree | wrong merge | missed merge |
|---|---:|---:|---:|
| song | 1,230 | 24 | 2 |
| version | 1,205 | 35 | 16 |
| recording | 1,236 | 5 | 15 |
| release | 1,253 | 1 | 2 |

Disagreements by kind:

- 10 — version wrong merge: base/recording; other ISRC; other length; same explicit; shared primary
- 10 — version wrong merge: base/base; other ISRC; other length; same explicit; shared primary
- 6 — song wrong merge: base/base; other ISRC; other length; same explicit; shared primary
- 5 — song wrong merge: base/neutral; other ISRC; other length; same explicit; shared primary
- 5 — recording missed merge: base/base; same ISRC; other length; same explicit; shared primary
- 4 — version wrong merge: base/neutral; other ISRC; other length; same explicit; shared primary
- 4 — song wrong merge: base/base; other ISRC; other length; explicit differs; shared primary
- 4 — version wrong merge: base/base; other ISRC; other length; explicit differs; shared primary
- 4 — recording missed merge: base/recording; same ISRC; other length; same explicit; shared primary
- 3 — song wrong merge: base/version; other ISRC; other length; same explicit; shared primary
- 3 — version missed merge: neutral/neutral; other ISRC; other length; same explicit; shared primary
- 3 — recording wrong merge: base/base; same ISRC; same length; same explicit; shared primary
- 3 — song wrong merge: neutral/neutral; other ISRC; other length; same explicit; shared primary
- 2 — version wrong merge: base/base; other ISRC; same length; same explicit; shared primary
- 2 — version wrong merge: base/neutral; other ISRC; same length; explicit differs; shared primary
- 2 — recording missed merge: base/base; other ISRC; same length; same explicit; shared primary
- 2 — recording wrong merge: recording/recording; same ISRC; same length; same explicit; shared primary
- 2 — song wrong merge: recording/version; other ISRC; other length; same explicit; shared primary
- 2 — version missed merge: version/version; same ISRC; other length; same explicit; shared primary
- 2 — recording missed merge: version/version; same ISRC; other length; same explicit; shared primary
- 2 — version wrong merge: base/recording; other ISRC; same length; same explicit; shared primary
- 2 — release missed merge: base/base; same ISRC; same length; same explicit; shared primary
- 2 — version missed merge: neutral/recording; other ISRC; same length; same explicit; shared primary
- 2 — version missed merge: neutral/version; other ISRC; same length; same explicit; shared primary
- 2 — version missed merge: base/neutral; other ISRC; same length; same explicit; shared primary
- 2 — version missed merge: neutral/neutral; same ISRC; other length; same explicit; shared primary
- 1 — version wrong merge: recording/recording; other ISRC; other length; same explicit; shared primary
- 1 — version missed merge: base/version; other ISRC; same length; same explicit; shared primary
- 1 — song wrong merge: base/neutral; other ISRC; same length; explicit differs; shared primary
- 1 — song missed merge: neutral/version; other ISRC; other length; same explicit; featured only
- 1 — song missed merge: base/neutral; same ISRC; same length; same explicit; featured only
- 1 — version missed merge: base/neutral; same ISRC; same length; same explicit; featured only
- 1 — recording missed merge: base/neutral; same ISRC; same length; same explicit; featured only
- 1 — recording missed merge: base/base; other ISRC; other length; same explicit; shared primary
- 1 — version missed merge: version/version; other ISRC; other length; same explicit; shared primary
- 1 — release wrong merge: base/base; same ISRC; same length; same explicit; shared primary

Pairs from **auto** decisions (1,471):

| tier | agree | wrong merge | missed merge |
|---|---:|---:|---:|
| song | 1,464 | 1 | 6 |
| version | 1,464 | 1 | 6 |
| recording | 1,464 | 1 | 6 |
| release | 1,470 | 1 | 0 |

Disagreements by kind:

- 4 — song missed merge: base/base; same ISRC; same length; same explicit; featured only
- 4 — version missed merge: base/base; same ISRC; same length; same explicit; featured only
- 4 — recording missed merge: base/base; same ISRC; same length; same explicit; featured only
- 1 — song wrong merge: base/base; same ISRC; same length; same explicit; shared primary
- 1 — version wrong merge: base/base; same ISRC; same length; same explicit; shared primary
- 1 — recording wrong merge: base/base; same ISRC; same length; same explicit; shared primary
- 1 — release wrong merge: base/base; same ISRC; same length; same explicit; shared primary
- 1 — song missed merge: version/version; same ISRC; same length; same explicit; featured only
- 1 — version missed merge: version/version; same ISRC; same length; same explicit; featured only
- 1 — recording missed merge: version/version; same ISRC; same length; same explicit; featured only
- 1 — song missed merge: neutral/neutral; same ISRC; same length; same explicit; featured only
- 1 — version missed merge: neutral/neutral; same ISRC; same length; same explicit; featured only
- 1 — recording missed merge: neutral/neutral; same ISRC; same length; same explicit; featured only

Own decisions wholly inside one candidate group: 543; the rule agrees with 486 at every pair and tier, disagrees somewhere in 57.

Fully judged candidate groups reproduced exactly at all four tiers: 1,505 of 1,548.

## prefill_known

Tracks grouped with at least one other: 2,580

Pairs from **own** decisions (1,256):

| tier | agree | wrong merge | missed merge |
|---|---:|---:|---:|
| song | 409 | 1 | 846 |
| version | 1,004 | 18 | 234 |
| recording | 1,063 | 2 | 191 |
| release | 1,210 | 0 | 46 |

Disagreements by kind:

- 256 — song missed merge: base/version; other ISRC; other length; same explicit; shared primary
- 114 — song missed merge: base/base; same ISRC; same length; same explicit; shared primary
- 114 — version missed merge: base/base; same ISRC; same length; same explicit; shared primary
- 112 — recording missed merge: base/base; same ISRC; same length; same explicit; shared primary
- 70 — song missed merge: base/neutral; other ISRC; other length; same explicit; shared primary
- 47 — song missed merge: version/version; other ISRC; other length; same explicit; shared primary
- 47 — song missed merge: neutral/version; other ISRC; other length; same explicit; shared primary
- 40 — song missed merge: recording/version; other ISRC; other length; same explicit; shared primary
- 37 — song missed merge: neutral/neutral; other ISRC; other length; same explicit; shared primary
- 33 — song missed merge: base/neutral; other ISRC; same length; same explicit; shared primary
- 31 — song missed merge: base/version; other ISRC; same length; same explicit; shared primary
- 26 — release missed merge: base/base; same ISRC; same length; same explicit; shared primary
- 26 — song missed merge: neutral/neutral; same ISRC; same length; same explicit; shared primary
- 26 — version missed merge: neutral/neutral; same ISRC; same length; same explicit; shared primary
- 26 — recording missed merge: neutral/neutral; same ISRC; same length; same explicit; shared primary
- 18 — song missed merge: neutral/recording; other ISRC; other length; same explicit; shared primary
- 14 — song missed merge: base/neutral; same ISRC; same length; same explicit; shared primary
- 14 — version missed merge: base/neutral; same ISRC; same length; same explicit; shared primary
- 14 — recording missed merge: base/neutral; same ISRC; same length; same explicit; shared primary
- 14 — song missed merge: version/version; same ISRC; same length; same explicit; shared primary
- 14 — version missed merge: version/version; same ISRC; same length; same explicit; shared primary
- 14 — recording missed merge: version/version; same ISRC; same length; same explicit; shared primary
- 12 — song missed merge: neutral/version; other ISRC; same length; explicit differs; shared primary
- 10 — song missed merge: base/recording; other ISRC; same length; same explicit; shared primary
- 10 — version missed merge: base/recording; other ISRC; same length; same explicit; shared primary
- 8 — song missed merge: base/recording; other ISRC; other length; same explicit; shared primary
- 8 — version wrong merge: base/recording; other ISRC; other length; same explicit; shared primary
- 7 — release missed merge: base/neutral; same ISRC; same length; same explicit; shared primary
- 7 — song missed merge: base/version; other ISRC; other length; explicit differs; shared primary
- 6 — version missed merge: base/recording; other ISRC; other length; same explicit; shared primary
- 6 — release missed merge: neutral/neutral; same ISRC; same length; same explicit; shared primary
- 5 — song missed merge: base/base; other ISRC; same length; explicit differs; shared primary
- 5 — version missed merge: base/base; other ISRC; same length; explicit differs; shared primary
- 5 — recording missed merge: base/base; same ISRC; other length; same explicit; shared primary
- 5 — version wrong merge: base/base; other ISRC; other length; same explicit; shared primary
- 4 — song missed merge: neutral/neutral; other ISRC; same length; explicit differs; shared primary
- 4 — version missed merge: neutral/neutral; other ISRC; same length; explicit differs; shared primary
- 4 — song missed merge: version/version; other ISRC; same length; same explicit; shared primary
- 4 — song missed merge: recording/recording; other ISRC; other length; same explicit; shared primary
- 4 — version missed merge: recording/recording; other ISRC; other length; same explicit; shared primary
- 4 — release missed merge: version/version; same ISRC; same length; same explicit; shared primary
- 4 — recording missed merge: base/recording; same ISRC; other length; same explicit; shared primary
- 4 — song missed merge: base/version; other ISRC; same length; explicit differs; shared primary
- 3 — song missed merge: neutral/recording; same ISRC; same length; same explicit; shared primary
- 3 — version missed merge: neutral/recording; same ISRC; same length; same explicit; shared primary
- 3 — recording missed merge: neutral/recording; same ISRC; same length; same explicit; shared primary
- 3 — song missed merge: base/base; other ISRC; same length; same explicit; shared primary
- 3 — version missed merge: base/base; other ISRC; same length; same explicit; shared primary
- 3 — song missed merge: recording/version; other ISRC; same length; same explicit; shared primary
- 3 — version missed merge: neutral/neutral; other ISRC; other length; same explicit; shared primary
- 3 — song missed merge: neutral/version; other ISRC; same length; same explicit; shared primary
- 3 — song missed merge: neutral/version; same ISRC; same length; same explicit; shared primary
- 3 — version missed merge: neutral/version; same ISRC; same length; same explicit; shared primary
- 3 — recording missed merge: neutral/version; same ISRC; same length; same explicit; shared primary
- 3 — song missed merge: recording/recording; same ISRC; same length; same explicit; shared primary
- 3 — version missed merge: recording/recording; same ISRC; same length; same explicit; shared primary
- 2 — version wrong merge: base/base; other ISRC; same length; same explicit; shared primary
- 2 — recording missed merge: base/base; other ISRC; same length; same explicit; shared primary
- 2 — song missed merge: neutral/neutral; same ISRC; same length; explicit differs; shared primary
- 2 — version missed merge: neutral/neutral; same ISRC; same length; explicit differs; shared primary
- 2 — song missed merge: version/version; same ISRC; other length; same explicit; shared primary
- 2 — version missed merge: version/version; same ISRC; other length; same explicit; shared primary
- 2 — recording missed merge: version/version; same ISRC; other length; same explicit; shared primary
- 2 — version wrong merge: base/recording; other ISRC; same length; same explicit; shared primary
- 2 — song missed merge: neutral/neutral; other ISRC; same length; same explicit; shared primary
- 2 — song missed merge: base/neutral; other ISRC; other length; explicit differs; shared primary
- 2 — song missed merge: neutral/recording; other ISRC; same length; same explicit; shared primary
- 2 — version missed merge: neutral/recording; other ISRC; same length; same explicit; shared primary
- 2 — version missed merge: neutral/version; other ISRC; same length; same explicit; shared primary
- 2 — version missed merge: base/neutral; other ISRC; same length; same explicit; shared primary
- 2 — recording missed merge: recording/recording; same ISRC; same length; same explicit; shared primary
- 2 — song missed merge: neutral/neutral; same ISRC; other length; same explicit; shared primary
- 2 — version missed merge: neutral/neutral; same ISRC; other length; same explicit; shared primary
- 2 — song missed merge: recording/recording; other ISRC; same length; same explicit; shared primary
- 2 — version missed merge: recording/recording; other ISRC; same length; same explicit; shared primary
- 2 — release missed merge: neutral/version; same ISRC; same length; same explicit; shared primary
- 1 — song missed merge: base/neutral; other ISRC; same length; explicit differs; shared primary
- 1 — recording wrong merge: recording/recording; same ISRC; same length; same explicit; shared primary
- 1 — song missed merge: base/base; other ISRC; other length; same explicit; shared primary
- 1 — version missed merge: base/base; other ISRC; other length; same explicit; shared primary
- 1 — version wrong merge: recording/recording; other ISRC; other length; same explicit; shared primary
- 1 — song missed merge: base/version; same ISRC; same length; same explicit; shared primary
- 1 — version missed merge: base/version; same ISRC; same length; same explicit; shared primary
- 1 — recording missed merge: base/version; same ISRC; same length; same explicit; shared primary
- 1 — version missed merge: base/version; other ISRC; same length; same explicit; shared primary
- 1 — song missed merge: neutral/version; other ISRC; other length; explicit differs; shared primary
- 1 — release missed merge: recording/recording; same ISRC; same length; same explicit; shared primary
- 1 — song missed merge: neutral/recording; other ISRC; same length; explicit differs; shared primary
- 1 — version missed merge: neutral/recording; other ISRC; same length; explicit differs; shared primary
- 1 — song missed merge: neutral/version; other ISRC; other length; same explicit; featured only
- 1 — song missed merge: base/neutral; same ISRC; same length; same explicit; featured only
- 1 — version missed merge: base/neutral; same ISRC; same length; same explicit; featured only
- 1 — recording missed merge: base/neutral; same ISRC; same length; same explicit; featured only
- 1 — recording missed merge: base/base; other ISRC; other length; same explicit; shared primary
- 1 — version missed merge: version/version; other ISRC; other length; same explicit; shared primary
- 1 — song missed merge: base/recording; same ISRC; same length; same explicit; shared primary
- 1 — version missed merge: base/recording; same ISRC; same length; same explicit; shared primary
- 1 — recording missed merge: base/recording; same ISRC; same length; same explicit; shared primary
- 1 — song missed merge: base/base; same ISRC; other length; same explicit; shared primary
- 1 — version missed merge: base/base; same ISRC; other length; same explicit; shared primary
- 1 — recording wrong merge: base/base; same ISRC; same length; same explicit; shared primary
- 1 — song wrong merge: base/base; other ISRC; other length; same explicit; shared primary

Pairs from **auto** decisions (1,471):

| tier | agree | wrong merge | missed merge |
|---|---:|---:|---:|
| song | 1,327 | 1 | 143 |
| version | 1,327 | 1 | 143 |
| recording | 1,327 | 1 | 143 |
| release | 1,451 | 1 | 19 |

Disagreements by kind:

- 136 — song missed merge: neutral/neutral; same ISRC; same length; same explicit; shared primary
- 136 — version missed merge: neutral/neutral; same ISRC; same length; same explicit; shared primary
- 136 — recording missed merge: neutral/neutral; same ISRC; same length; same explicit; shared primary
- 18 — release missed merge: neutral/neutral; same ISRC; same length; same explicit; shared primary
- 4 — song missed merge: base/base; same ISRC; same length; same explicit; featured only
- 4 — version missed merge: base/base; same ISRC; same length; same explicit; featured only
- 4 — recording missed merge: base/base; same ISRC; same length; same explicit; featured only
- 1 — song missed merge: version/version; same ISRC; same length; same explicit; shared primary
- 1 — version missed merge: version/version; same ISRC; same length; same explicit; shared primary
- 1 — recording missed merge: version/version; same ISRC; same length; same explicit; shared primary
- 1 — release missed merge: version/version; same ISRC; same length; same explicit; shared primary
- 1 — song wrong merge: base/base; same ISRC; same length; same explicit; shared primary
- 1 — version wrong merge: base/base; same ISRC; same length; same explicit; shared primary
- 1 — recording wrong merge: base/base; same ISRC; same length; same explicit; shared primary
- 1 — release wrong merge: base/base; same ISRC; same length; same explicit; shared primary
- 1 — song missed merge: version/version; same ISRC; same length; same explicit; featured only
- 1 — version missed merge: version/version; same ISRC; same length; same explicit; featured only
- 1 — recording missed merge: version/version; same ISRC; same length; same explicit; featured only
- 1 — song missed merge: neutral/neutral; same ISRC; same length; same explicit; featured only
- 1 — version missed merge: neutral/neutral; same ISRC; same length; same explicit; featured only
- 1 — recording missed merge: neutral/neutral; same ISRC; same length; same explicit; featured only

Own decisions wholly inside one candidate group: 543; the rule agrees with 200 at every pair and tier, disagrees somewhere in 343.

Fully judged candidate groups reproduced exactly at all four tiers: 1,109 of 1,548.

## tuned_none

Tracks grouped with at least one other: 3,697

Pairs from **own** decisions (1,256):

| tier | agree | wrong merge | missed merge |
|---|---:|---:|---:|
| song | 1,230 | 24 | 2 |
| version | 1,205 | 35 | 16 |
| recording | 1,236 | 5 | 15 |
| release | 1,253 | 1 | 2 |

Disagreements by kind:

- 10 — version wrong merge: base/recording; other ISRC; other length; same explicit; shared primary
- 10 — version wrong merge: base/base; other ISRC; other length; same explicit; shared primary
- 6 — song wrong merge: base/base; other ISRC; other length; same explicit; shared primary
- 5 — song wrong merge: base/neutral; other ISRC; other length; same explicit; shared primary
- 5 — recording missed merge: base/base; same ISRC; other length; same explicit; shared primary
- 4 — version wrong merge: base/neutral; other ISRC; other length; same explicit; shared primary
- 4 — song wrong merge: base/base; other ISRC; other length; explicit differs; shared primary
- 4 — version wrong merge: base/base; other ISRC; other length; explicit differs; shared primary
- 4 — recording missed merge: base/recording; same ISRC; other length; same explicit; shared primary
- 3 — song wrong merge: base/version; other ISRC; other length; same explicit; shared primary
- 3 — version missed merge: neutral/neutral; other ISRC; other length; same explicit; shared primary
- 3 — recording wrong merge: base/base; same ISRC; same length; same explicit; shared primary
- 3 — song wrong merge: neutral/neutral; other ISRC; other length; same explicit; shared primary
- 2 — version wrong merge: base/base; other ISRC; same length; same explicit; shared primary
- 2 — version wrong merge: base/neutral; other ISRC; same length; explicit differs; shared primary
- 2 — recording missed merge: base/base; other ISRC; same length; same explicit; shared primary
- 2 — recording wrong merge: recording/recording; same ISRC; same length; same explicit; shared primary
- 2 — song wrong merge: recording/version; other ISRC; other length; same explicit; shared primary
- 2 — version missed merge: version/version; same ISRC; other length; same explicit; shared primary
- 2 — recording missed merge: version/version; same ISRC; other length; same explicit; shared primary
- 2 — version wrong merge: base/recording; other ISRC; same length; same explicit; shared primary
- 2 — release missed merge: base/base; same ISRC; same length; same explicit; shared primary
- 2 — version missed merge: neutral/recording; other ISRC; same length; same explicit; shared primary
- 2 — version missed merge: neutral/version; other ISRC; same length; same explicit; shared primary
- 2 — version missed merge: base/neutral; other ISRC; same length; same explicit; shared primary
- 2 — version missed merge: neutral/neutral; same ISRC; other length; same explicit; shared primary
- 1 — version wrong merge: recording/recording; other ISRC; other length; same explicit; shared primary
- 1 — version missed merge: base/version; other ISRC; same length; same explicit; shared primary
- 1 — song wrong merge: base/neutral; other ISRC; same length; explicit differs; shared primary
- 1 — song missed merge: neutral/version; other ISRC; other length; same explicit; featured only
- 1 — song missed merge: base/neutral; same ISRC; same length; same explicit; featured only
- 1 — version missed merge: base/neutral; same ISRC; same length; same explicit; featured only
- 1 — recording missed merge: base/neutral; same ISRC; same length; same explicit; featured only
- 1 — recording missed merge: base/base; other ISRC; other length; same explicit; shared primary
- 1 — version missed merge: version/version; other ISRC; other length; same explicit; shared primary
- 1 — release wrong merge: base/base; same ISRC; same length; same explicit; shared primary

Pairs from **auto** decisions (1,471):

| tier | agree | wrong merge | missed merge |
|---|---:|---:|---:|
| song | 1,464 | 1 | 6 |
| version | 1,464 | 1 | 6 |
| recording | 1,464 | 1 | 6 |
| release | 1,470 | 1 | 0 |

Disagreements by kind:

- 4 — song missed merge: base/base; same ISRC; same length; same explicit; featured only
- 4 — version missed merge: base/base; same ISRC; same length; same explicit; featured only
- 4 — recording missed merge: base/base; same ISRC; same length; same explicit; featured only
- 1 — song wrong merge: base/base; same ISRC; same length; same explicit; shared primary
- 1 — version wrong merge: base/base; same ISRC; same length; same explicit; shared primary
- 1 — recording wrong merge: base/base; same ISRC; same length; same explicit; shared primary
- 1 — release wrong merge: base/base; same ISRC; same length; same explicit; shared primary
- 1 — song missed merge: version/version; same ISRC; same length; same explicit; featured only
- 1 — version missed merge: version/version; same ISRC; same length; same explicit; featured only
- 1 — recording missed merge: version/version; same ISRC; same length; same explicit; featured only
- 1 — song missed merge: neutral/neutral; same ISRC; same length; same explicit; featured only
- 1 — version missed merge: neutral/neutral; same ISRC; same length; same explicit; featured only
- 1 — recording missed merge: neutral/neutral; same ISRC; same length; same explicit; featured only

Own decisions wholly inside one candidate group: 543; the rule agrees with 486 at every pair and tier, disagrees somewhere in 57.

Fully judged candidate groups reproduced exactly at all four tiers: 1,505 of 1,548.

## tuned_isrc_song

Tracks grouped with at least one other: 3,711

Pairs from **own** decisions (1,256):

| tier | agree | wrong merge | missed merge |
|---|---:|---:|---:|
| song | 1,231 | 24 | 1 |
| version | 1,206 | 35 | 15 |
| recording | 1,237 | 5 | 14 |
| release | 1,253 | 1 | 2 |

Disagreements by kind:

- 10 — version wrong merge: base/recording; other ISRC; other length; same explicit; shared primary
- 10 — version wrong merge: base/base; other ISRC; other length; same explicit; shared primary
- 6 — song wrong merge: base/base; other ISRC; other length; same explicit; shared primary
- 5 — song wrong merge: base/neutral; other ISRC; other length; same explicit; shared primary
- 5 — recording missed merge: base/base; same ISRC; other length; same explicit; shared primary
- 4 — version wrong merge: base/neutral; other ISRC; other length; same explicit; shared primary
- 4 — song wrong merge: base/base; other ISRC; other length; explicit differs; shared primary
- 4 — version wrong merge: base/base; other ISRC; other length; explicit differs; shared primary
- 4 — recording missed merge: base/recording; same ISRC; other length; same explicit; shared primary
- 3 — song wrong merge: base/version; other ISRC; other length; same explicit; shared primary
- 3 — version missed merge: neutral/neutral; other ISRC; other length; same explicit; shared primary
- 3 — recording wrong merge: base/base; same ISRC; same length; same explicit; shared primary
- 3 — song wrong merge: neutral/neutral; other ISRC; other length; same explicit; shared primary
- 2 — version wrong merge: base/base; other ISRC; same length; same explicit; shared primary
- 2 — version wrong merge: base/neutral; other ISRC; same length; explicit differs; shared primary
- 2 — recording missed merge: base/base; other ISRC; same length; same explicit; shared primary
- 2 — recording wrong merge: recording/recording; same ISRC; same length; same explicit; shared primary
- 2 — song wrong merge: recording/version; other ISRC; other length; same explicit; shared primary
- 2 — version missed merge: version/version; same ISRC; other length; same explicit; shared primary
- 2 — recording missed merge: version/version; same ISRC; other length; same explicit; shared primary
- 2 — version wrong merge: base/recording; other ISRC; same length; same explicit; shared primary
- 2 — release missed merge: base/base; same ISRC; same length; same explicit; shared primary
- 2 — version missed merge: neutral/recording; other ISRC; same length; same explicit; shared primary
- 2 — version missed merge: neutral/version; other ISRC; same length; same explicit; shared primary
- 2 — version missed merge: base/neutral; other ISRC; same length; same explicit; shared primary
- 2 — version missed merge: neutral/neutral; same ISRC; other length; same explicit; shared primary
- 1 — version wrong merge: recording/recording; other ISRC; other length; same explicit; shared primary
- 1 — version missed merge: base/version; other ISRC; same length; same explicit; shared primary
- 1 — song wrong merge: base/neutral; other ISRC; same length; explicit differs; shared primary
- 1 — song missed merge: neutral/version; other ISRC; other length; same explicit; featured only
- 1 — recording missed merge: base/base; other ISRC; other length; same explicit; shared primary
- 1 — version missed merge: version/version; other ISRC; other length; same explicit; shared primary
- 1 — release wrong merge: base/base; same ISRC; same length; same explicit; shared primary

Pairs from **auto** decisions (1,471):

| tier | agree | wrong merge | missed merge |
|---|---:|---:|---:|
| song | 1,470 | 1 | 0 |
| version | 1,470 | 1 | 0 |
| recording | 1,470 | 1 | 0 |
| release | 1,470 | 1 | 0 |

Disagreements by kind:

- 1 — song wrong merge: base/base; same ISRC; same length; same explicit; shared primary
- 1 — version wrong merge: base/base; same ISRC; same length; same explicit; shared primary
- 1 — recording wrong merge: base/base; same ISRC; same length; same explicit; shared primary
- 1 — release wrong merge: base/base; same ISRC; same length; same explicit; shared primary

Own decisions wholly inside one candidate group: 543; the rule agrees with 487 at every pair and tier, disagrees somewhere in 56.

Fully judged candidate groups reproduced exactly at all four tiers: 1,512 of 1,548.

## tuned_tolerance

Tracks grouped with at least one other: 3,697

Pairs from **own** decisions (1,256):

| tier | agree | wrong merge | missed merge |
|---|---:|---:|---:|
| song | 1,230 | 24 | 2 |
| version | 1,203 | 39 | 14 |
| recording | 1,225 | 25 | 6 |
| release | 1,251 | 3 | 2 |

Disagreements by kind:

- 18 — recording wrong merge: base/base; same ISRC; other length; same explicit; shared primary
- 10 — version wrong merge: base/recording; other ISRC; other length; same explicit; shared primary
- 10 — version wrong merge: base/base; other ISRC; other length; same explicit; shared primary
- 7 — version wrong merge: base/neutral; other ISRC; other length; same explicit; shared primary
- 6 — song wrong merge: base/base; other ISRC; other length; same explicit; shared primary
- 5 — song wrong merge: base/neutral; other ISRC; other length; same explicit; shared primary
- 4 — song wrong merge: base/base; other ISRC; other length; explicit differs; shared primary
- 4 — version wrong merge: base/base; other ISRC; other length; explicit differs; shared primary
- 3 — song wrong merge: base/version; other ISRC; other length; same explicit; shared primary
- 3 — version missed merge: neutral/neutral; other ISRC; other length; same explicit; shared primary
- 3 — recording wrong merge: base/base; same ISRC; same length; same explicit; shared primary
- 3 — song wrong merge: neutral/neutral; other ISRC; other length; same explicit; shared primary
- 2 — version wrong merge: base/base; other ISRC; same length; same explicit; shared primary
- 2 — release wrong merge: base/base; same ISRC; other length; same explicit; shared primary
- 2 — version wrong merge: base/neutral; other ISRC; same length; explicit differs; shared primary
- 2 — recording missed merge: base/base; other ISRC; same length; same explicit; shared primary
- 2 — recording wrong merge: recording/recording; same ISRC; same length; same explicit; shared primary
- 2 — song wrong merge: recording/version; other ISRC; other length; same explicit; shared primary
- 2 — version missed merge: version/version; same ISRC; other length; same explicit; shared primary
- 2 — recording missed merge: version/version; same ISRC; other length; same explicit; shared primary
- 2 — version wrong merge: base/recording; other ISRC; same length; same explicit; shared primary
- 2 — release missed merge: base/base; same ISRC; same length; same explicit; shared primary
- 2 — version missed merge: neutral/recording; other ISRC; same length; same explicit; shared primary
- 2 — version missed merge: neutral/version; other ISRC; same length; same explicit; shared primary
- 2 — version missed merge: base/neutral; other ISRC; same length; same explicit; shared primary
- 2 — recording wrong merge: neutral/neutral; same ISRC; other length; same explicit; shared primary
- 1 — version wrong merge: recording/recording; other ISRC; other length; same explicit; shared primary
- 1 — version missed merge: base/version; other ISRC; same length; same explicit; shared primary
- 1 — song wrong merge: base/neutral; other ISRC; same length; explicit differs; shared primary
- 1 — song missed merge: neutral/version; other ISRC; other length; same explicit; featured only
- 1 — version wrong merge: base/neutral; other ISRC; other length; explicit differs; shared primary
- 1 — song missed merge: base/neutral; same ISRC; same length; same explicit; featured only
- 1 — version missed merge: base/neutral; same ISRC; same length; same explicit; featured only
- 1 — recording missed merge: base/neutral; same ISRC; same length; same explicit; featured only
- 1 — recording missed merge: base/base; other ISRC; other length; same explicit; shared primary
- 1 — version missed merge: version/version; other ISRC; other length; same explicit; shared primary
- 1 — release wrong merge: base/base; same ISRC; same length; same explicit; shared primary

Pairs from **auto** decisions (1,471):

| tier | agree | wrong merge | missed merge |
|---|---:|---:|---:|
| song | 1,464 | 1 | 6 |
| version | 1,464 | 1 | 6 |
| recording | 1,464 | 1 | 6 |
| release | 1,470 | 1 | 0 |

Disagreements by kind:

- 4 — song missed merge: base/base; same ISRC; same length; same explicit; featured only
- 4 — version missed merge: base/base; same ISRC; same length; same explicit; featured only
- 4 — recording missed merge: base/base; same ISRC; same length; same explicit; featured only
- 1 — song wrong merge: base/base; same ISRC; same length; same explicit; shared primary
- 1 — version wrong merge: base/base; same ISRC; same length; same explicit; shared primary
- 1 — recording wrong merge: base/base; same ISRC; same length; same explicit; shared primary
- 1 — release wrong merge: base/base; same ISRC; same length; same explicit; shared primary
- 1 — song missed merge: version/version; same ISRC; same length; same explicit; featured only
- 1 — version missed merge: version/version; same ISRC; same length; same explicit; featured only
- 1 — recording missed merge: version/version; same ISRC; same length; same explicit; featured only
- 1 — song missed merge: neutral/neutral; same ISRC; same length; same explicit; featured only
- 1 — version missed merge: neutral/neutral; same ISRC; same length; same explicit; featured only
- 1 — recording missed merge: neutral/neutral; same ISRC; same length; same explicit; featured only

Own decisions wholly inside one candidate group: 543; the rule agrees with 479 at every pair and tier, disagrees somewhere in 64.

Fully judged candidate groups reproduced exactly at all four tiers: 1,498 of 1,548.

## tuned_same_suffix

Tracks grouped with at least one other: 3,697

Pairs from **own** decisions (1,256):

| tier | agree | wrong merge | missed merge |
|---|---:|---:|---:|
| song | 1,230 | 24 | 2 |
| version | 1,209 | 36 | 11 |
| recording | 1,236 | 5 | 15 |
| release | 1,253 | 1 | 2 |

Disagreements by kind:

- 10 — version wrong merge: base/recording; other ISRC; other length; same explicit; shared primary
- 10 — version wrong merge: base/base; other ISRC; other length; same explicit; shared primary
- 6 — song wrong merge: base/base; other ISRC; other length; same explicit; shared primary
- 5 — song wrong merge: base/neutral; other ISRC; other length; same explicit; shared primary
- 5 — recording missed merge: base/base; same ISRC; other length; same explicit; shared primary
- 4 — version wrong merge: base/neutral; other ISRC; other length; same explicit; shared primary
- 4 — song wrong merge: base/base; other ISRC; other length; explicit differs; shared primary
- 4 — version wrong merge: base/base; other ISRC; other length; explicit differs; shared primary
- 4 — recording missed merge: base/recording; same ISRC; other length; same explicit; shared primary
- 3 — song wrong merge: base/version; other ISRC; other length; same explicit; shared primary
- 3 — version missed merge: neutral/neutral; other ISRC; other length; same explicit; shared primary
- 3 — recording wrong merge: base/base; same ISRC; same length; same explicit; shared primary
- 3 — song wrong merge: neutral/neutral; other ISRC; other length; same explicit; shared primary
- 2 — version wrong merge: base/base; other ISRC; same length; same explicit; shared primary
- 2 — version wrong merge: base/neutral; other ISRC; same length; explicit differs; shared primary
- 2 — recording missed merge: base/base; other ISRC; same length; same explicit; shared primary
- 2 — recording wrong merge: recording/recording; same ISRC; same length; same explicit; shared primary
- 2 — song wrong merge: recording/version; other ISRC; other length; same explicit; shared primary
- 2 — recording missed merge: version/version; same ISRC; other length; same explicit; shared primary
- 2 — version wrong merge: base/recording; other ISRC; same length; same explicit; shared primary
- 2 — release missed merge: base/base; same ISRC; same length; same explicit; shared primary
- 2 — version missed merge: neutral/recording; other ISRC; same length; same explicit; shared primary
- 2 — version missed merge: neutral/version; other ISRC; same length; same explicit; shared primary
- 2 — version missed merge: base/neutral; other ISRC; same length; same explicit; shared primary
- 1 — version wrong merge: neutral/neutral; other ISRC; same length; same explicit; shared primary
- 1 — version wrong merge: recording/recording; other ISRC; other length; same explicit; shared primary
- 1 — version missed merge: base/version; other ISRC; same length; same explicit; shared primary
- 1 — song wrong merge: base/neutral; other ISRC; same length; explicit differs; shared primary
- 1 — song missed merge: neutral/version; other ISRC; other length; same explicit; featured only
- 1 — song missed merge: base/neutral; same ISRC; same length; same explicit; featured only
- 1 — version missed merge: base/neutral; same ISRC; same length; same explicit; featured only
- 1 — recording missed merge: base/neutral; same ISRC; same length; same explicit; featured only
- 1 — recording missed merge: base/base; other ISRC; other length; same explicit; shared primary
- 1 — release wrong merge: base/base; same ISRC; same length; same explicit; shared primary

Pairs from **auto** decisions (1,471):

| tier | agree | wrong merge | missed merge |
|---|---:|---:|---:|
| song | 1,464 | 1 | 6 |
| version | 1,464 | 1 | 6 |
| recording | 1,464 | 1 | 6 |
| release | 1,470 | 1 | 0 |

Disagreements by kind:

- 4 — song missed merge: base/base; same ISRC; same length; same explicit; featured only
- 4 — version missed merge: base/base; same ISRC; same length; same explicit; featured only
- 4 — recording missed merge: base/base; same ISRC; same length; same explicit; featured only
- 1 — song wrong merge: base/base; same ISRC; same length; same explicit; shared primary
- 1 — version wrong merge: base/base; same ISRC; same length; same explicit; shared primary
- 1 — recording wrong merge: base/base; same ISRC; same length; same explicit; shared primary
- 1 — release wrong merge: base/base; same ISRC; same length; same explicit; shared primary
- 1 — song missed merge: version/version; same ISRC; same length; same explicit; featured only
- 1 — version missed merge: version/version; same ISRC; same length; same explicit; featured only
- 1 — recording missed merge: version/version; same ISRC; same length; same explicit; featured only
- 1 — song missed merge: neutral/neutral; same ISRC; same length; same explicit; featured only
- 1 — version missed merge: neutral/neutral; same ISRC; same length; same explicit; featured only
- 1 — recording missed merge: neutral/neutral; same ISRC; same length; same explicit; featured only

Own decisions wholly inside one candidate group: 543; the rule agrees with 488 at every pair and tier, disagrees somewhere in 55.

Fully judged candidate groups reproduced exactly at all four tiers: 1,507 of 1,548.

## tuned_long_gap

Tracks grouped with at least one other: 3,697

Pairs from **own** decisions (1,256):

| tier | agree | wrong merge | missed merge |
|---|---:|---:|---:|
| song | 1,230 | 24 | 2 |
| version | 1,200 | 14 | 42 |
| recording | 1,236 | 5 | 15 |
| release | 1,253 | 1 | 2 |

Disagreements by kind:

- 9 — version missed merge: base/base; other ISRC; other length; same explicit; shared primary
- 8 — version missed merge: base/recording; other ISRC; other length; same explicit; shared primary
- 7 — version missed merge: recording/recording; other ISRC; other length; same explicit; shared primary
- 6 — song wrong merge: base/base; other ISRC; other length; same explicit; shared primary
- 5 — song wrong merge: base/neutral; other ISRC; other length; same explicit; shared primary
- 5 — recording missed merge: base/base; same ISRC; other length; same explicit; shared primary
- 5 — version wrong merge: base/recording; other ISRC; other length; same explicit; shared primary
- 4 — song wrong merge: base/base; other ISRC; other length; explicit differs; shared primary
- 4 — recording missed merge: base/recording; same ISRC; other length; same explicit; shared primary
- 3 — song wrong merge: base/version; other ISRC; other length; same explicit; shared primary
- 3 — version missed merge: neutral/neutral; other ISRC; other length; same explicit; shared primary
- 3 — recording wrong merge: base/base; same ISRC; same length; same explicit; shared primary
- 3 — song wrong merge: neutral/neutral; other ISRC; other length; same explicit; shared primary
- 2 — version wrong merge: base/base; other ISRC; same length; same explicit; shared primary
- 2 — version wrong merge: base/neutral; other ISRC; same length; explicit differs; shared primary
- 2 — recording missed merge: base/base; other ISRC; same length; same explicit; shared primary
- 2 — recording wrong merge: recording/recording; same ISRC; same length; same explicit; shared primary
- 2 — song wrong merge: recording/version; other ISRC; other length; same explicit; shared primary
- 2 — version missed merge: version/version; same ISRC; other length; same explicit; shared primary
- 2 — recording missed merge: version/version; same ISRC; other length; same explicit; shared primary
- 2 — version wrong merge: base/recording; other ISRC; same length; same explicit; shared primary
- 2 — release missed merge: base/base; same ISRC; same length; same explicit; shared primary
- 2 — version missed merge: neutral/recording; other ISRC; same length; same explicit; shared primary
- 2 — version missed merge: neutral/version; other ISRC; same length; same explicit; shared primary
- 2 — version wrong merge: base/base; other ISRC; other length; same explicit; shared primary
- 2 — version missed merge: base/neutral; other ISRC; same length; same explicit; shared primary
- 2 — version missed merge: neutral/neutral; same ISRC; other length; same explicit; shared primary
- 1 — version wrong merge: recording/recording; other ISRC; other length; same explicit; shared primary
- 1 — version missed merge: base/version; other ISRC; same length; same explicit; shared primary
- 1 — version missed merge: recording/recording; other ISRC; other length; explicit differs; shared primary
- 1 — version missed merge: base/base; same ISRC; other length; same explicit; shared primary
- 1 — song wrong merge: base/neutral; other ISRC; same length; explicit differs; shared primary
- 1 — song missed merge: neutral/version; other ISRC; other length; same explicit; featured only
- 1 — song missed merge: base/neutral; same ISRC; same length; same explicit; featured only
- 1 — version missed merge: base/neutral; same ISRC; same length; same explicit; featured only
- 1 — recording missed merge: base/neutral; same ISRC; same length; same explicit; featured only
- 1 — recording missed merge: base/base; other ISRC; other length; same explicit; shared primary
- 1 — version missed merge: version/version; other ISRC; other length; same explicit; shared primary
- 1 — release wrong merge: base/base; same ISRC; same length; same explicit; shared primary

Pairs from **auto** decisions (1,471):

| tier | agree | wrong merge | missed merge |
|---|---:|---:|---:|
| song | 1,464 | 1 | 6 |
| version | 1,464 | 1 | 6 |
| recording | 1,464 | 1 | 6 |
| release | 1,470 | 1 | 0 |

Disagreements by kind:

- 4 — song missed merge: base/base; same ISRC; same length; same explicit; featured only
- 4 — version missed merge: base/base; same ISRC; same length; same explicit; featured only
- 4 — recording missed merge: base/base; same ISRC; same length; same explicit; featured only
- 1 — song wrong merge: base/base; same ISRC; same length; same explicit; shared primary
- 1 — version wrong merge: base/base; same ISRC; same length; same explicit; shared primary
- 1 — recording wrong merge: base/base; same ISRC; same length; same explicit; shared primary
- 1 — release wrong merge: base/base; same ISRC; same length; same explicit; shared primary
- 1 — song missed merge: version/version; same ISRC; same length; same explicit; featured only
- 1 — version missed merge: version/version; same ISRC; same length; same explicit; featured only
- 1 — recording missed merge: version/version; same ISRC; same length; same explicit; featured only
- 1 — song missed merge: neutral/neutral; same ISRC; same length; same explicit; featured only
- 1 — version missed merge: neutral/neutral; same ISRC; same length; same explicit; featured only
- 1 — recording missed merge: neutral/neutral; same ISRC; same length; same explicit; featured only

Own decisions wholly inside one candidate group: 543; the rule agrees with 472 at every pair and tier, disagrees somewhere in 71.

Fully judged candidate groups reproduced exactly at all four tiers: 1,491 of 1,548.

## tuned_generic

Tracks grouped with at least one other: 3,693

Pairs from **own** decisions (1,256):

| tier | agree | wrong merge | missed merge |
|---|---:|---:|---:|
| song | 1,244 | 10 | 2 |
| version | 1,219 | 21 | 16 |
| recording | 1,236 | 5 | 15 |
| release | 1,253 | 1 | 2 |

Disagreements by kind:

- 10 — version wrong merge: base/recording; other ISRC; other length; same explicit; shared primary
- 5 — recording missed merge: base/base; same ISRC; other length; same explicit; shared primary
- 5 — version wrong merge: base/base; other ISRC; other length; same explicit; shared primary
- 4 — recording missed merge: base/recording; same ISRC; other length; same explicit; shared primary
- 3 — song wrong merge: base/version; other ISRC; other length; same explicit; shared primary
- 3 — version missed merge: neutral/neutral; other ISRC; other length; same explicit; shared primary
- 3 — recording wrong merge: base/base; same ISRC; same length; same explicit; shared primary
- 3 — song wrong merge: neutral/neutral; other ISRC; other length; same explicit; shared primary
- 2 — version wrong merge: base/base; other ISRC; same length; same explicit; shared primary
- 2 — recording missed merge: base/base; other ISRC; same length; same explicit; shared primary
- 2 — recording wrong merge: recording/recording; same ISRC; same length; same explicit; shared primary
- 2 — song wrong merge: recording/version; other ISRC; other length; same explicit; shared primary
- 2 — version missed merge: version/version; same ISRC; other length; same explicit; shared primary
- 2 — recording missed merge: version/version; same ISRC; other length; same explicit; shared primary
- 2 — version wrong merge: base/recording; other ISRC; same length; same explicit; shared primary
- 2 — release missed merge: base/base; same ISRC; same length; same explicit; shared primary
- 2 — version missed merge: neutral/recording; other ISRC; same length; same explicit; shared primary
- 2 — version missed merge: neutral/version; other ISRC; same length; same explicit; shared primary
- 2 — version missed merge: base/neutral; other ISRC; same length; same explicit; shared primary
- 2 — version missed merge: neutral/neutral; same ISRC; other length; same explicit; shared primary
- 1 — version wrong merge: base/neutral; other ISRC; same length; explicit differs; shared primary
- 1 — version wrong merge: recording/recording; other ISRC; other length; same explicit; shared primary
- 1 — song wrong merge: base/neutral; other ISRC; other length; same explicit; shared primary
- 1 — version missed merge: base/version; other ISRC; same length; same explicit; shared primary
- 1 — song missed merge: neutral/version; other ISRC; other length; same explicit; featured only
- 1 — song missed merge: base/neutral; same ISRC; same length; same explicit; featured only
- 1 — version missed merge: base/neutral; same ISRC; same length; same explicit; featured only
- 1 — recording missed merge: base/neutral; same ISRC; same length; same explicit; featured only
- 1 — recording missed merge: base/base; other ISRC; other length; same explicit; shared primary
- 1 — version missed merge: version/version; other ISRC; other length; same explicit; shared primary
- 1 — song wrong merge: base/base; other ISRC; other length; same explicit; shared primary
- 1 — release wrong merge: base/base; same ISRC; same length; same explicit; shared primary

Pairs from **auto** decisions (1,471):

| tier | agree | wrong merge | missed merge |
|---|---:|---:|---:|
| song | 1,464 | 1 | 6 |
| version | 1,464 | 1 | 6 |
| recording | 1,464 | 1 | 6 |
| release | 1,470 | 1 | 0 |

Disagreements by kind:

- 4 — song missed merge: base/base; same ISRC; same length; same explicit; featured only
- 4 — version missed merge: base/base; same ISRC; same length; same explicit; featured only
- 4 — recording missed merge: base/base; same ISRC; same length; same explicit; featured only
- 1 — song wrong merge: base/base; same ISRC; same length; same explicit; shared primary
- 1 — version wrong merge: base/base; same ISRC; same length; same explicit; shared primary
- 1 — recording wrong merge: base/base; same ISRC; same length; same explicit; shared primary
- 1 — release wrong merge: base/base; same ISRC; same length; same explicit; shared primary
- 1 — song missed merge: version/version; same ISRC; same length; same explicit; featured only
- 1 — version missed merge: version/version; same ISRC; same length; same explicit; featured only
- 1 — recording missed merge: version/version; same ISRC; same length; same explicit; featured only
- 1 — song missed merge: neutral/neutral; same ISRC; same length; same explicit; featured only
- 1 — version missed merge: neutral/neutral; same ISRC; same length; same explicit; featured only
- 1 — recording missed merge: neutral/neutral; same ISRC; same length; same explicit; featured only

Own decisions wholly inside one candidate group: 543; the rule agrees with 500 at every pair and tier, disagrees somewhere in 43.

Fully judged candidate groups reproduced exactly at all four tiers: 1,505 of 1,548.

## tuned_all

Tracks grouped with at least one other: 3,707

Pairs from **own** decisions (1,256):

| tier | agree | wrong merge | missed merge |
|---|---:|---:|---:|
| song | 1,245 | 10 | 1 |
| version | 1,202 | 18 | 36 |
| recording | 1,226 | 25 | 5 |
| release | 1,251 | 3 | 2 |

Disagreements by kind:

- 18 — recording wrong merge: base/base; same ISRC; other length; same explicit; shared primary
- 9 — version missed merge: base/base; other ISRC; other length; same explicit; shared primary
- 8 — version missed merge: base/recording; other ISRC; other length; same explicit; shared primary
- 7 — version missed merge: recording/recording; other ISRC; other length; same explicit; shared primary
- 5 — version wrong merge: base/recording; other ISRC; other length; same explicit; shared primary
- 3 — song wrong merge: base/version; other ISRC; other length; same explicit; shared primary
- 3 — version missed merge: neutral/neutral; other ISRC; other length; same explicit; shared primary
- 3 — version wrong merge: base/neutral; other ISRC; other length; same explicit; shared primary
- 3 — recording wrong merge: base/base; same ISRC; same length; same explicit; shared primary
- 3 — song wrong merge: neutral/neutral; other ISRC; other length; same explicit; shared primary
- 2 — version wrong merge: base/base; other ISRC; same length; same explicit; shared primary
- 2 — release wrong merge: base/base; same ISRC; other length; same explicit; shared primary
- 2 — recording missed merge: base/base; other ISRC; same length; same explicit; shared primary
- 2 — recording wrong merge: recording/recording; same ISRC; same length; same explicit; shared primary
- 2 — song wrong merge: recording/version; other ISRC; other length; same explicit; shared primary
- 2 — recording missed merge: version/version; same ISRC; other length; same explicit; shared primary
- 2 — version wrong merge: base/recording; other ISRC; same length; same explicit; shared primary
- 2 — release missed merge: base/base; same ISRC; same length; same explicit; shared primary
- 2 — version missed merge: neutral/recording; other ISRC; same length; same explicit; shared primary
- 2 — version missed merge: neutral/version; other ISRC; same length; same explicit; shared primary
- 2 — version wrong merge: base/base; other ISRC; other length; same explicit; shared primary
- 2 — version missed merge: base/neutral; other ISRC; same length; same explicit; shared primary
- 2 — recording wrong merge: neutral/neutral; same ISRC; other length; same explicit; shared primary
- 1 — version wrong merge: base/neutral; other ISRC; same length; explicit differs; shared primary
- 1 — version wrong merge: neutral/neutral; other ISRC; same length; same explicit; shared primary
- 1 — version wrong merge: recording/recording; other ISRC; other length; same explicit; shared primary
- 1 — song wrong merge: base/neutral; other ISRC; other length; same explicit; shared primary
- 1 — version missed merge: base/version; other ISRC; same length; same explicit; shared primary
- 1 — version missed merge: recording/recording; other ISRC; other length; explicit differs; shared primary
- 1 — version missed merge: base/base; same ISRC; other length; same explicit; shared primary
- 1 — song missed merge: neutral/version; other ISRC; other length; same explicit; featured only
- 1 — version wrong merge: base/neutral; other ISRC; other length; explicit differs; shared primary
- 1 — recording missed merge: base/base; other ISRC; other length; same explicit; shared primary
- 1 — song wrong merge: base/base; other ISRC; other length; same explicit; shared primary
- 1 — release wrong merge: base/base; same ISRC; same length; same explicit; shared primary

Pairs from **auto** decisions (1,471):

| tier | agree | wrong merge | missed merge |
|---|---:|---:|---:|
| song | 1,470 | 1 | 0 |
| version | 1,470 | 1 | 0 |
| recording | 1,470 | 1 | 0 |
| release | 1,470 | 1 | 0 |

Disagreements by kind:

- 1 — song wrong merge: base/base; same ISRC; same length; same explicit; shared primary
- 1 — version wrong merge: base/base; same ISRC; same length; same explicit; shared primary
- 1 — recording wrong merge: base/base; same ISRC; same length; same explicit; shared primary
- 1 — release wrong merge: base/base; same ISRC; same length; same explicit; shared primary

Own decisions wholly inside one candidate group: 543; the rule agrees with 480 at every pair and tier, disagrees somewhere in 63.

Fully judged candidate groups reproduced exactly at all four tiers: 1,491 of 1,548.

## tuned_helpful

Tracks grouped with at least one other: 3,707

Pairs from **own** decisions (1,256):

| tier | agree | wrong merge | missed merge |
|---|---:|---:|---:|
| song | 1,245 | 10 | 1 |
| version | 1,224 | 22 | 10 |
| recording | 1,237 | 5 | 14 |
| release | 1,253 | 1 | 2 |

Disagreements by kind:

- 10 — version wrong merge: base/recording; other ISRC; other length; same explicit; shared primary
- 5 — recording missed merge: base/base; same ISRC; other length; same explicit; shared primary
- 5 — version wrong merge: base/base; other ISRC; other length; same explicit; shared primary
- 4 — recording missed merge: base/recording; same ISRC; other length; same explicit; shared primary
- 3 — song wrong merge: base/version; other ISRC; other length; same explicit; shared primary
- 3 — version missed merge: neutral/neutral; other ISRC; other length; same explicit; shared primary
- 3 — recording wrong merge: base/base; same ISRC; same length; same explicit; shared primary
- 3 — song wrong merge: neutral/neutral; other ISRC; other length; same explicit; shared primary
- 2 — version wrong merge: base/base; other ISRC; same length; same explicit; shared primary
- 2 — recording missed merge: base/base; other ISRC; same length; same explicit; shared primary
- 2 — recording wrong merge: recording/recording; same ISRC; same length; same explicit; shared primary
- 2 — song wrong merge: recording/version; other ISRC; other length; same explicit; shared primary
- 2 — recording missed merge: version/version; same ISRC; other length; same explicit; shared primary
- 2 — version wrong merge: base/recording; other ISRC; same length; same explicit; shared primary
- 2 — release missed merge: base/base; same ISRC; same length; same explicit; shared primary
- 2 — version missed merge: neutral/recording; other ISRC; same length; same explicit; shared primary
- 2 — version missed merge: neutral/version; other ISRC; same length; same explicit; shared primary
- 2 — version missed merge: base/neutral; other ISRC; same length; same explicit; shared primary
- 1 — version wrong merge: base/neutral; other ISRC; same length; explicit differs; shared primary
- 1 — version wrong merge: neutral/neutral; other ISRC; same length; same explicit; shared primary
- 1 — version wrong merge: recording/recording; other ISRC; other length; same explicit; shared primary
- 1 — song wrong merge: base/neutral; other ISRC; other length; same explicit; shared primary
- 1 — version missed merge: base/version; other ISRC; same length; same explicit; shared primary
- 1 — song missed merge: neutral/version; other ISRC; other length; same explicit; featured only
- 1 — recording missed merge: base/base; other ISRC; other length; same explicit; shared primary
- 1 — song wrong merge: base/base; other ISRC; other length; same explicit; shared primary
- 1 — release wrong merge: base/base; same ISRC; same length; same explicit; shared primary

Pairs from **auto** decisions (1,471):

| tier | agree | wrong merge | missed merge |
|---|---:|---:|---:|
| song | 1,470 | 1 | 0 |
| version | 1,470 | 1 | 0 |
| recording | 1,470 | 1 | 0 |
| release | 1,470 | 1 | 0 |

Disagreements by kind:

- 1 — song wrong merge: base/base; same ISRC; same length; same explicit; shared primary
- 1 — version wrong merge: base/base; same ISRC; same length; same explicit; shared primary
- 1 — recording wrong merge: base/base; same ISRC; same length; same explicit; shared primary
- 1 — release wrong merge: base/base; same ISRC; same length; same explicit; shared primary

Own decisions wholly inside one candidate group: 543; the rule agrees with 503 at every pair and tier, disagrees somewhere in 40.

Fully judged candidate groups reproduced exactly at all four tiers: 1,514 of 1,548.

## tuned_chosen

Tracks grouped with at least one other: 3,707

Pairs from **own** decisions (1,256):

| tier | agree | wrong merge | missed merge |
|---|---:|---:|---:|
| song | 1,245 | 10 | 1 |
| version | 1,220 | 26 | 10 |
| recording | 1,226 | 25 | 5 |
| release | 1,251 | 3 | 2 |

Disagreements by kind:

- 18 — recording wrong merge: base/base; same ISRC; other length; same explicit; shared primary
- 10 — version wrong merge: base/recording; other ISRC; other length; same explicit; shared primary
- 5 — version wrong merge: base/base; other ISRC; other length; same explicit; shared primary
- 3 — song wrong merge: base/version; other ISRC; other length; same explicit; shared primary
- 3 — version missed merge: neutral/neutral; other ISRC; other length; same explicit; shared primary
- 3 — version wrong merge: base/neutral; other ISRC; other length; same explicit; shared primary
- 3 — recording wrong merge: base/base; same ISRC; same length; same explicit; shared primary
- 3 — song wrong merge: neutral/neutral; other ISRC; other length; same explicit; shared primary
- 2 — version wrong merge: base/base; other ISRC; same length; same explicit; shared primary
- 2 — release wrong merge: base/base; same ISRC; other length; same explicit; shared primary
- 2 — recording missed merge: base/base; other ISRC; same length; same explicit; shared primary
- 2 — recording wrong merge: recording/recording; same ISRC; same length; same explicit; shared primary
- 2 — song wrong merge: recording/version; other ISRC; other length; same explicit; shared primary
- 2 — recording missed merge: version/version; same ISRC; other length; same explicit; shared primary
- 2 — version wrong merge: base/recording; other ISRC; same length; same explicit; shared primary
- 2 — release missed merge: base/base; same ISRC; same length; same explicit; shared primary
- 2 — version missed merge: neutral/recording; other ISRC; same length; same explicit; shared primary
- 2 — version missed merge: neutral/version; other ISRC; same length; same explicit; shared primary
- 2 — version missed merge: base/neutral; other ISRC; same length; same explicit; shared primary
- 2 — recording wrong merge: neutral/neutral; same ISRC; other length; same explicit; shared primary
- 1 — version wrong merge: base/neutral; other ISRC; same length; explicit differs; shared primary
- 1 — version wrong merge: neutral/neutral; other ISRC; same length; same explicit; shared primary
- 1 — version wrong merge: recording/recording; other ISRC; other length; same explicit; shared primary
- 1 — song wrong merge: base/neutral; other ISRC; other length; same explicit; shared primary
- 1 — version missed merge: base/version; other ISRC; same length; same explicit; shared primary
- 1 — song missed merge: neutral/version; other ISRC; other length; same explicit; featured only
- 1 — version wrong merge: base/neutral; other ISRC; other length; explicit differs; shared primary
- 1 — recording missed merge: base/base; other ISRC; other length; same explicit; shared primary
- 1 — song wrong merge: base/base; other ISRC; other length; same explicit; shared primary
- 1 — release wrong merge: base/base; same ISRC; same length; same explicit; shared primary

Pairs from **auto** decisions (1,471):

| tier | agree | wrong merge | missed merge |
|---|---:|---:|---:|
| song | 1,470 | 1 | 0 |
| version | 1,470 | 1 | 0 |
| recording | 1,470 | 1 | 0 |
| release | 1,470 | 1 | 0 |

Disagreements by kind:

- 1 — song wrong merge: base/base; same ISRC; same length; same explicit; shared primary
- 1 — version wrong merge: base/base; same ISRC; same length; same explicit; shared primary
- 1 — recording wrong merge: base/base; same ISRC; same length; same explicit; shared primary
- 1 — release wrong merge: base/base; same ISRC; same length; same explicit; shared primary

Own decisions wholly inside one candidate group: 543; the rule agrees with 494 at every pair and tier, disagrees somewhere in 49.

Fully judged candidate groups reproduced exactly at all four tiers: 1,505 of 1,548.

