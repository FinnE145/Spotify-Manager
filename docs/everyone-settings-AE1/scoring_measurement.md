# AE1 scoring measurement

Run 2026-12-11 03:55 UTC on the production copy (`measure_scoring.py`). Percentiles are over every version group's score; retention is how many of the owner's top 100 songs today (library 1, today's algorithm, fixed half-values) are in that candidate's top 100.

## Derived constants (from library 1)

- median live memberships over versions with at least one: 3.0 (all-time), 2 (recent) -> scale 1.333 / 0.500, so K_MEM = 1.333 x median.
- median interval tenure 1177.1 days vs median generations 2 -> K_TEN in days = 1177.1.
- versions with M >= 2: 17.6% (library 1).

## Production's materialized version scores (the copy's `score` table)

| horizon | p10 | p25 | p50 | p75 | p90 | p99 | max |
|---|---|---|---|---|---|---|---|
| all-time | 3.9 | 3.9 | 11.0 | 28.5 | 70.8 | 82.9 | 92.5 |
| recent | 1.5 | 1.5 | 4.3 | 12.4 | 35.2 | 79.4 | 91.8 |

## Library 1: the owner's library, as it is

14,171 version groups; generations on.

| tenure | half-value | M dropped | horizon | p10 | p25 | p50 | p75 | p90 | p99 | max | top-100 kept |
|---|---|---|---|---|---|---|---|---|---|---|---|
| today | fixed | - | all-time | 3.9 | 3.9 | 11.0 | 28.5 | 70.8 | 82.9 | 92.5 | 100 |
| today | fixed | - | recent | 1.5 | 1.5 | 4.3 | 12.4 | 35.2 | 79.4 | 91.8 |  |
| today | derived | - | all-time | 3.9 | 3.9 | 11.0 | 28.5 | 70.8 | 82.9 | 92.5 | 100 |
| today | derived | - | recent | 1.5 | 1.5 | 4.3 | 12.4 | 35.2 | 79.4 | 91.8 |  |
| a | fixed | T | all-time | 4.5 | 4.5 | 12.7 | 32.9 | 71.6 | 84.7 | 94.0 | 85 |
| a | fixed | T | recent | 1.8 | 1.8 | 4.9 | 14.3 | 39.4 | 79.9 | 93.4 |  |
| a | derived | T | all-time | 4.5 | 4.5 | 12.7 | 32.9 | 71.6 | 84.7 | 94.0 | 85 |
| a | derived | T | recent | 1.8 | 1.8 | 4.9 | 14.3 | 39.4 | 79.9 | 93.4 |  |
| b | fixed | - | all-time | 3.9 | 3.9 | 11.0 | 44.0 | 70.8 | 81.3 | 90.1 | 62 |
| b | fixed | - | recent | 1.5 | 1.5 | 4.3 | 44.7 | 50.1 | 77.2 | 90.2 |  |
| b | derived | - | all-time | 3.9 | 3.9 | 11.0 | 44.0 | 70.8 | 81.3 | 90.1 | 62 |
| b | derived | - | recent | 1.5 | 1.5 | 4.3 | 44.7 | 50.1 | 77.2 | 90.2 |  |
| c | fixed | - | all-time | 3.9 | 3.9 | 11.0 | 28.5 | 70.8 | 82.9 | 92.5 | 100 |
| c | fixed | - | recent | 1.5 | 1.5 | 4.3 | 12.4 | 35.2 | 79.4 | 91.8 |  |
| c | derived | - | all-time | 3.9 | 3.9 | 11.0 | 28.5 | 70.8 | 82.9 | 92.5 | 100 |
| c | derived | - | recent | 1.5 | 1.5 | 4.3 | 12.4 | 35.2 | 79.4 | 91.8 |  |

## Library 2: the owner's, generations off

14,171 version groups; generations off.

| tenure | half-value | M dropped | horizon | p10 | p25 | p50 | p75 | p90 | p99 | max | top-100 kept |
|---|---|---|---|---|---|---|---|---|---|---|---|
| a | fixed | T | all-time | 4.5 | 4.5 | 12.7 | 50.9 | 70.6 | 84.3 | 93.9 | 86 |
| a | fixed | T | recent | 1.7 | 1.7 | 4.9 | 20.5 | 39.3 | 79.8 | 93.4 |  |
| a | derived | T | all-time | 4.5 | 4.5 | 12.7 | 50.9 | 70.6 | 84.3 | 93.9 | 86 |
| a | derived | T | recent | 1.7 | 1.7 | 4.9 | 20.5 | 39.3 | 79.8 | 93.4 |  |
| b | fixed | - | all-time | 3.9 | 3.9 | 11.0 | 55.7 | 70.0 | 81.1 | 90.0 | 62 |
| b | fixed | - | recent | 1.5 | 1.5 | 4.3 | 46.6 | 49.9 | 77.0 | 90.2 |  |
| b | derived | - | all-time | 3.9 | 3.9 | 11.0 | 55.7 | 70.0 | 81.1 | 90.0 | 62 |
| b | derived | - | recent | 1.5 | 1.5 | 4.3 | 46.6 | 49.9 | 77.0 | 90.2 |  |
| c | fixed | - | all-time | 3.9 | 3.9 | 11.0 | 55.7 | 70.0 | 81.1 | 90.0 | 62 |
| c | fixed | - | recent | 1.5 | 1.5 | 4.3 | 46.6 | 49.9 | 77.0 | 90.2 |  |
| c | derived | - | all-time | 3.9 | 3.9 | 11.0 | 55.7 | 70.0 | 81.1 | 90.0 | 62 |
| c | derived | - | recent | 1.5 | 1.5 | 4.3 | 46.6 | 49.9 | 77.0 | 90.2 |  |

## Library 3: likes and unlikes (generations off; Liked Songs = the latest generation's tracks)

14,171 version groups; generations off.

| tenure | half-value | M dropped | horizon | p10 | p25 | p50 | p75 | p90 | p99 | max | top-100 kept |
|---|---|---|---|---|---|---|---|---|---|---|---|
| a | fixed | T | all-time | 9.2 | 9.2 | 13.1 | 28.3 | 49.3 | 66.0 | 78.6 | 31 |
| a | fixed | T | recent | 3.6 | 3.6 | 5.1 | 12.0 | 39.0 | 64.8 | 85.9 |  |
| a | derived | M,T | all-time | 12.6 | 12.6 | 18.0 | 38.8 | 67.4 | 90.3 | 99.2 | 32 |
| a | derived | M,T | recent | 4.9 | 4.9 | 7.0 | 16.5 | 53.3 | 88.7 | 99.3 |  |
| b | fixed | - | all-time | 8.0 | 8.0 | 11.4 | 24.5 | 42.7 | 57.2 | 68.3 | 31 |
| b | fixed | - | recent | 3.1 | 3.1 | 4.4 | 10.4 | 33.7 | 56.1 | 78.5 |  |
| b | derived | M | all-time | 9.9 | 9.9 | 14.1 | 30.4 | 52.9 | 70.9 | 78.0 | 32 |
| b | derived | M | recent | 3.8 | 3.8 | 5.5 | 12.9 | 41.8 | 69.6 | 83.9 |  |
| c | fixed | - | all-time | 8.0 | 8.0 | 11.4 | 24.5 | 42.7 | 57.2 | 68.3 | 31 |
| c | fixed | - | recent | 3.1 | 3.1 | 4.4 | 10.4 | 33.7 | 56.1 | 78.5 |  |
| c | derived | M | all-time | 9.9 | 9.9 | 14.1 | 30.4 | 52.9 | 70.9 | 78.0 | 32 |
| c | derived | M | recent | 3.8 | 3.8 | 5.5 | 12.9 | 41.8 | 69.6 | 83.9 |  |

## Library 4: always likes (generations off; Liked Songs = every track ever in a generation)

14,171 version groups; generations off.

| tenure | half-value | M dropped | horizon | p10 | p25 | p50 | p75 | p90 | p99 | max | top-100 kept |
|---|---|---|---|---|---|---|---|---|---|---|---|
| a | fixed | T | all-time | 4.5 | 4.5 | 10.4 | 28.1 | 60.8 | 74.3 | 77.6 | 33 |
| a | fixed | T | recent | 1.7 | 1.7 | 4.0 | 12.2 | 38.2 | 67.2 | 84.8 |  |
| a | derived | M,T | all-time | 6.2 | 6.2 | 14.2 | 38.5 | 72.2 | 92.8 | 97.7 | 30 |
| a | derived | M,T | recent | 2.4 | 2.4 | 5.5 | 16.7 | 50.3 | 88.5 | 97.9 |  |
| b | fixed | - | all-time | 3.9 | 3.9 | 9.0 | 24.3 | 63.1 | 70.2 | 76.9 | 63 |
| b | fixed | - | recent | 1.5 | 1.5 | 3.5 | 10.6 | 48.3 | 71.5 | 83.4 |  |
| b | derived | M | all-time | 4.8 | 4.8 | 11.1 | 30.2 | 71.0 | 80.6 | 88.1 | 64 |
| b | derived | M | recent | 1.9 | 1.9 | 4.3 | 13.1 | 58.5 | 82.9 | 92.5 |  |
| c | fixed | - | all-time | 3.9 | 3.9 | 9.0 | 24.3 | 63.1 | 70.2 | 76.9 | 63 |
| c | fixed | - | recent | 1.5 | 1.5 | 3.5 | 10.6 | 48.3 | 71.5 | 83.4 |  |
| c | derived | M | all-time | 4.8 | 4.8 | 11.1 | 30.2 | 71.0 | 80.6 | 88.1 | 64 |
| c | derived | M | recent | 1.9 | 1.9 | 4.3 | 13.1 | 58.5 | 82.9 | 92.5 |  |

## Library 5: the owner's, other people's playlists off (generations on)

14,171 version groups; generations on.

| tenure | half-value | M dropped | horizon | p10 | p25 | p50 | p75 | p90 | p99 | max | top-100 kept |
|---|---|---|---|---|---|---|---|---|---|---|---|
| today | fixed | - | all-time | 3.4 | 3.4 | 9.5 | 28.9 | 70.8 | 82.9 | 92.5 | 99 |
| today | fixed | - | recent | 1.3 | 1.3 | 3.7 | 12.6 | 35.2 | 79.4 | 91.8 |  |
| today | derived | - | all-time | 3.4 | 3.4 | 9.5 | 28.9 | 70.8 | 82.9 | 92.5 | 99 |
| today | derived | - | recent | 1.3 | 1.3 | 3.7 | 12.6 | 35.2 | 79.4 | 91.8 |  |
| a | fixed | T | all-time | 3.9 | 3.9 | 11.0 | 33.3 | 71.6 | 84.7 | 94.0 | 85 |
| a | fixed | T | recent | 1.5 | 1.5 | 4.3 | 14.6 | 39.4 | 79.9 | 93.4 |  |
| a | derived | T | all-time | 3.9 | 3.9 | 11.0 | 33.3 | 71.6 | 84.7 | 94.0 | 85 |
| a | derived | T | recent | 1.5 | 1.5 | 4.3 | 14.6 | 39.4 | 79.9 | 93.4 |  |
| b | fixed | - | all-time | 3.4 | 3.4 | 9.5 | 32.1 | 70.7 | 81.3 | 90.1 | 61 |
| b | fixed | - | recent | 1.3 | 1.3 | 3.7 | 35.2 | 50.1 | 77.2 | 90.2 |  |
| b | derived | - | all-time | 3.4 | 3.4 | 9.5 | 32.1 | 70.7 | 81.3 | 90.1 | 61 |
| b | derived | - | recent | 1.3 | 1.3 | 3.7 | 35.2 | 50.1 | 77.2 | 90.2 |  |
| c | fixed | - | all-time | 3.4 | 3.4 | 9.5 | 28.9 | 70.8 | 82.9 | 92.5 | 99 |
| c | fixed | - | recent | 1.3 | 1.3 | 3.7 | 12.6 | 35.2 | 79.4 | 91.8 |  |
| c | derived | - | all-time | 3.4 | 3.4 | 9.5 | 28.9 | 70.8 | 82.9 | 92.5 | 99 |
| c | derived | - | recent | 1.3 | 1.3 | 3.7 | 12.6 | 35.2 | 79.4 | 91.8 |  |

## Notes

- Library 5 reads each playlist's owner from its display name (the copy predates `owner_id`), and `collaborative` is not stored, so a collaborative playlist someone else made counts as theirs.
- `today` is the current algorithm; it exists only for libraries with generations on. (c) equals today's on those, and equals (b) on generations-off libraries.
- Subtier (recording/release/track) own-scores are not part of this measurement: they blend at 0.05 and only break ties between tracks of one version.
