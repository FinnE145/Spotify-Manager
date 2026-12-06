# Artists are scored on their best K songs

**A change to `docs/specs/scoring-H.md` §5**, which stays the authoritative description of
the algorithm and now carries it (§2.8, §5, §5.6, §10.1). This file is the record of why:
what was measured, what was compared, and what Finn chose. Decided 2026-12-06. It reverses
§2.8's original decision that artists aggregate over their full catalogue; §2 below says why
that decision's two objections no longer apply.

---

## 1. The problem

After the recent horizon was rescaled (`recent-horizon-scale.md`), the top recent artists
were ones Finn barely recognised. Measured 2026-12-06 on the live library, through the v1
API:

| recent rank | artist | versions | recent score |
|---:|---|---:|---:|
| 1 | Arkayla | 1 | 88.6 |
| 2 | Zoe Manville | 1 (featured) | 88.2 |
| 3 | Mary Elizabeth Winstead | 1 (featured) | 88.2 |
| 4 | The Rions | 1 | 87.5 |
| 20 | The Royston Club | 21 | 68.2 |
| 46 | Dominic Fike | 82 | 55.9 |
| 54 | half•alive | 67 | 54.6 |
| 84 | Portugal. The Man | 64 | 47.2 |

- **The top four are one song each.** Arkayla and The Rions are songs added recently that
  Finn doesn't much like. Zoe Manville and Mary Elizabeth Winstead are features on
  Portugal. The Man's Noise Pollution.
- **Artists with a lot of current listening sat far down:** The Braymores #32, Arcade Fire
  #24, Schur #61. Portugal. The Man was Finn's top artist of the year on Spotify, and was #84.
- **All-time had the same shape:** Zoe Manville was #1 all-time.

## 2. Why

`combine()` over an artist's whole catalogue is a power mean, and a mean of one song is that
song. So a one-song artist inherited its song's score outright. `FEATURED_WEIGHT` did
nothing for them either: with one member, the weight cancels in the ratio. Meanwhile a deep
catalogue carries a long tail that drags its mean down. Portugal. The Man's median version
scored 6 recent, and Dominic Fike's 27.

§2.8 had decided against restricting artists to their best songs, for two reasons. Padding
answers both:

- **"An artist known for one song would score identically to one loved entirely."** With
  zero-padding to K, one song fills one of K slots. Arkayla's 88.6 song becomes a 60.0
  artist at K=7.
- **§5.5: a top-N mean "collapses toward top-1 on small collections."** That is the unpadded
  version, and it is exactly the failure above. Padding is what prevents it.

§2.8's own top-N ladder had already shown the other half: half•alive's best five measured as
strong as Finn's favourite playlist. §2.8 recorded "whose best songs do I love most" as
legitimate but unbuilt. This change builds it, because the full-catalogue answer produced
rankings Finn rejected.

**How this was measured.** As in `recent-horizon-scale.md`: artist scores were rebuilt from
the v1 API's stored version scores and each version's credits (primary or featured, from
the album artists). The rebuild matched the stored artist scores to 0.075 points on average.
29 of 9,046 artist scores missed by more than a point: artists whose credits are on a
version's other tracks, which the API's version listing doesn't show. None are artists named
here. Live numbers after deploy may therefore differ from the tables below by a little.

## 3. The change

- **An artist is scored on their best `ARTIST_BEST_K = 7` versions, padded with
  zero-scoring members up to K**, then combined as before. The best K are picked **per
  horizon**, since a version's all-time and recent ranks differ.
- **The pads weigh 1.0**, even for a featured-only artist. A featured version keeps
  `FEATURED_WEIGHT` against full-weight pads, so a one-feature artist lands below a
  one-song primary artist (61.9 against 67.8 for a song at 100).
- **Ties at the cut go to the heavier weight**, so a primary credit is kept over a featured
  one at the same score.
- **A group of artists** (`artist_group_score`, e.g. a candidate duplicate pair on
  `/dev/artists`) is scored the same way, on the best K of its union.
- **Unchanged:** `combine()` itself, and songs, albums and playlists. Albums keep §5.4's
  own padding. Playlists are Finn's own picks, so there is no tail to cut.

## 4. What was compared

Every artist was scored at K = 3, 4, 5, 7, 10, 15 and 25 (recent rank, then all-time rank):

| artist | versions | today | K=3 | K=5 | **K=7** | K=10 | K=25 |
|---|---:|---|---|---|---|---|---|
| Dominic Fike | 82 | #46 / #229 | #4 / #10 | #1 / #5 | **#1 / #4** | #1 / #4 | #1 / #3 |
| The Royston Club | 21 | #20 / #238 | #6 / #66 | #2 / #45 | **#2 / #42** | #2 / #39 | #2 / #46 |
| half•alive | 67 | #54 / #84 | #14 / #2 | #9 / #2 | **#6 / #2** | #5 / #2 | #3 / #2 |
| Cage The Elephant | 95 | #79 / #420 | #10 / #36 | #6 / #20 | **#8 / #18** | #7 / #17 | #6 / #7 |
| Schur | 52 | #61 / #273 | #7 / #3 | #5 / #7 | **#7 / #8** | #8 / #6 | #8 / #13 |
| Arcade Fire | 16 | #24 / #405 | #8 / #75 | #8 / #110 | **#9 / #114** | #9 / #114 | #9 / #108 |
| The Braymores | 21 | #32 / #450 | #3 / #53 | #11 / #99 | **#11 / #105** | #10 / #107 | #10 / #99 |
| Portugal. The Man | 64 | #84 / #359 | #9 / #11 | #12 / #11 | **#12 / #13** | #12 / #11 | #13 / #15 |
| Arkayla | 1 | #1 / #15 | #27 / #314 | #28 / #313 | **#30 / #310** | #33 / #310 | #33 / #307 |
| Zoe Manville | 1, featured | #2 / #1 | #70 / #269 | #79 / #291 | **#78 / #298** | #79 / #309 | #82 / #315 |

- **The one-song artists fall out at any K.** Each extra slot pulls them down further.
- **Small K favours a few great songs; large K favours depth.** The Braymores are #3 at K=3
  and #11 by K=7. half•alive and Cage The Elephant climb as K grows.
- **Ranks barely move past K=10.** The choice was between about 5 and 10.
- **Finn chose 7**, between K=5's shallow favourites and K=10's depth.

At K=7 the top ten are:

- **recent:** Dominic Fike, The Royston Club, Remi Wolf, Babes In Canyon, ROLE MODEL,
  half•alive, Schur, Cage The Elephant, Arcade Fire and Josie Edwards;
- **all-time:** Taylor Swift, half•alive, Lorde, Dominic Fike, Barns Courtney, Josie
  Edwards, Babes In Canyon, Schur, Gunna and Djo.

## 5. The validation set

§2.7's eleven collections are now eight. `My playlist #149`, `Indie Rock Mix` and
`1984 Playlist` are no longer in the library, and `v37.2.1` is now `v37.23.2`. On those
eight, with Finn's original tiers:

| | today | K=7 |
|---|---|---|
| all-time | 1 inversion of 25: half•alive (TOP) below v37.23.2 (HIGH) | 1 inversion of 25: Schur (MID) above v37.23.2 (HIGH) |
| recent | 2 inversions: #134 and half•alive (TOP) below v37.23.2 (HIGH) | 3 inversions: #134 (TOP) below v37.23.2 and Schur, and Schur (MID) above v37.23.2 (HIGH) |

Best-K lifts every artist, so artists now compete with curated playlists on their best songs,
and Schur crosses the current generation. A new set was considered. **Finn kept these eight,
with their original tiers, and accepted K=7's result on them**: 1 inversion of 25 all-time
and 3 of 25 recent. The all-time figure is the acceptance test (§12 of the spec).

## 6. Verification

- **Tests:** the best K and nothing else count; padding with zeros below K; the pads weigh
  1.0 for a featured-only artist; picked per horizon; a tie at the cut keeps the primary
  credit; a group is scored on its best K. Tests of other things that used one- or
  two-version artists (featured weight, the AND-merge, the union, the artist page payload,
  search's rank key) pin `ARTIST_BEST_K` to their fixture's size. The old "an unscored
  version drops out rather than counting zero" test could no longer tell the two apart at
  the artist tier, since a zero pad fills the slot either way. It now pins the padded value.
- **Mutation:** ten hand-made mutants (K = 6 and 8, no padding, pads at the featured
  weight, no tie rule, the tie to the lighter weight, ascending order, no cut, best-K
  unused, and recent picked by all-time order). All ten were killed.
- **The prototype agrees:** `docs/scoring/tuning_prototype.py` carries the same `best_k`.
  On 5,000 random artists it and `scoring.py` gave identical scores.
- **The prototype's collection list** is now the eight from §5 (`v37.23.2` looked up by its
  new name).
- **Not run:** the prototype's validation printout against the real database. It should
  print 1 inversion of 25.
