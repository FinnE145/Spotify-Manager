# AE1 scoring exploration

Run 2026-12-11 04:04 UTC on the production copy, `explore_scoring.py`. Target: the owner's current version scores (generations on, today's algorithm). Libraries: 2 = generations off, 3 = likes and unlikes, 4 = always likes, 5 = other people's playlists off (spec 5.4). Errors are display points (mean absolute difference from the target) within the target's score band; bias is the median signed difference; `top N kept` is overlap with the target's top N.

## All-time horizon

| candidate | lib | rank corr, all | rank corr, top 1,000 | error, target >= 50 | error, 20 to 50 | error, < 20 | bias, >= 50 | bias, 20 to 50 | top 100 kept (versions) | top 500 | top 100 (songs) | top 500 (songs) | moved > 5 points (%) |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| naive: T = 0, weights kept | 2 | 0.996 | 0.940 | 9.7 | 7.5 | 0.0 | -9.9 | -0.0 | 84 | 91 | 86 | 91 | 25.0 |
| naive: T = 0, weights kept | 5 | 0.938 | 0.997 | 0.7 | 10.4 | 0.4 | -0.4 | -0.1 | 100 | 99 | 98 | 99 | 9.2 |
| naive: T = 0, weights kept | 4 | 0.903 | 0.601 | 13.5 | 12.2 | 1.7 | -14.1 | +5.0 | 32 | 67 | 30 | 68 | 34.3 |
| naive: T = 0, weights kept | 3 | 0.901 | 0.653 | 17.9 | 11.0 | 5.7 | -17.6 | +6.4 | 32 | 71 | 32 | 72 | 99.1 |
| (a) drop T, weights rescaled | 2 | 0.996 | 0.940 | 1.7 | 13.3 | 1.1 | +0.1 | +6.3 | 84 | 91 | 86 | 91 | 13.3 |
| (a) drop T, weights rescaled | 5 | 0.938 | 0.938 | 1.7 | 13.0 | 0.7 | +0.4 | +4.5 | 85 | 91 | 86 | 91 | 13.0 |
| (a) drop T, weights rescaled | 4 | 0.903 | 0.601 | 4.9 | 16.2 | 4.2 | +2.0 | +12.1 | 32 | 67 | 30 | 68 | 44.6 |
| (a) drop T, weights rescaled | 3 | 0.901 | 0.653 | 7.3 | 14.8 | 9.3 | -1.9 | +13.9 | 32 | 71 | 32 | 72 | 90.7 |
| (a) drop T, baseline by playlists held | 2 | 0.999 | 0.934 | 1.7 | 5.4 | 1.1 | +0.9 | +4.1 | 85 | 90 | 85 | 90 | 5.8 |
| (a) drop T, baseline by playlists held | 5 | 0.939 | 0.933 | 1.7 | 9.1 | 0.7 | +0.9 | +4.5 | 86 | 90 | 85 | 90 | 13.0 |
| (a) drop T, baseline by playlists held | 4 | 0.903 | 0.601 | 4.9 | 16.2 | 4.2 | +2.0 | +12.1 | 32 | 67 | 30 | 68 | 44.6 |
| (a) drop T, baseline by playlists held | 3 | 0.901 | 0.653 | 7.3 | 14.8 | 9.3 | -1.9 | +13.9 | 32 | 71 | 32 | 72 | 90.7 |
| (b) union of membership intervals, K=1177 d | 2 | 0.995 | 0.617 | 2.8 | 13.5 | 0.0 | -1.0 | -0.0 | 60 | 70 | 62 | 71 | 11.6 |
| (b) union of membership intervals, K=1177 d | 5 | 0.937 | 0.624 | 2.7 | 12.2 | 0.4 | -0.8 | -0.1 | 61 | 70 | 61 | 71 | 11.4 |
| (b) union of membership intervals, K=1177 d | 4 | 0.904 | 0.740 | 2.5 | 12.2 | 1.7 | -0.6 | +5.0 | 61 | 78 | 64 | 80 | 19.9 |
| (b) union of membership intervals, K=1177 d | 3 | 0.901 | 0.653 | 17.9 | 11.0 | 5.7 | -17.6 | +6.4 | 32 | 71 | 32 | 72 | 99.1 |
| age since first added, K=1000 d | 2 | 0.995 | 0.596 | 2.7 | 13.9 | 0.0 | -0.4 | -0.0 | 61 | 69 | 62 | 70 | 11.4 |
| age since first added, K=1000 d | 5 | 0.937 | 0.601 | 2.6 | 12.4 | 0.4 | -0.1 | -0.1 | 61 | 69 | 61 | 70 | 11.2 |
| age since first added, K=1000 d | 4 | 0.904 | 0.715 | 2.5 | 12.2 | 1.7 | +0.4 | +5.0 | 61 | 75 | 63 | 78 | 20.1 |
| age since first added, K=1000 d | 3 | 0.901 | 0.653 | 17.9 | 11.0 | 5.7 | -17.6 | +6.4 | 32 | 71 | 32 | 72 | 99.1 |
| playlists beyond the first, K=2 | 2 | 0.996 | 0.868 | 2.0 | 10.8 | 0.0 | +0.9 | -0.0 | 78 | 85 | 78 | 86 | 9.9 |
| playlists beyond the first, K=2 | 5 | 0.938 | 0.875 | 2.0 | 10.7 | 0.4 | +1.1 | -0.1 | 79 | 85 | 76 | 87 | 9.9 |
| playlists beyond the first, K=2 | 4 | 0.903 | 0.601 | 13.5 | 12.2 | 1.7 | -14.1 | +5.0 | 32 | 67 | 30 | 68 | 34.3 |
| playlists beyond the first, K=2 | 3 | 0.901 | 0.653 | 17.9 | 11.0 | 5.7 | -17.6 | +6.4 | 32 | 71 | 32 | 72 | 99.1 |
| total weighted plays, K=20 | 2 | 0.995 | 0.869 | 2.3 | 11.5 | 1.7 | -0.4 | +6.9 | 82 | 87 | 81 | 87 | 12.1 |
| total weighted plays, K=20 | 5 | 0.937 | 0.877 | 2.1 | 11.5 | 1.2 | -0.0 | +1.4 | 83 | 86 | 81 | 88 | 11.3 |
| total weighted plays, K=20 | 4 | 0.905 | 0.808 | 3.6 | 12.3 | 3.8 | +1.9 | +7.1 | 68 | 80 | 70 | 80 | 43.2 |
| total weighted plays, K=20 | 3 | 0.903 | 0.774 | 6.6 | 11.0 | 9.0 | -2.2 | +9.2 | 60 | 79 | 61 | 81 | 89.2 |
| T replaced by total plays (K=20), baseline by playlists held | 2 | 0.998 | 0.885 | 1.9 | 2.8 | 1.6 | +0.5 | +1.2 | 83 | 87 | 82 | 88 | 3.8 |
| T replaced by total plays (K=20), baseline by playlists held | 5 | 0.939 | 0.886 | 1.9 | 7.3 | 1.1 | +0.5 | +1.4 | 83 | 87 | 82 | 88 | 7.8 |
| T replaced by total plays (K=20), baseline by playlists held | 4 | 0.905 | 0.808 | 3.6 | 12.3 | 3.8 | +1.9 | +7.1 | 68 | 80 | 70 | 80 | 43.2 |
| T replaced by total plays (K=20), baseline by playlists held | 3 | 0.903 | 0.774 | 6.6 | 11.0 | 9.0 | -2.2 | +9.2 | 60 | 79 | 61 | 81 | 89.2 |
| T replaced by total plays (K=30), baseline by playlists held | 2 | 0.999 | 0.882 | 2.2 | 2.2 | 1.1 | -1.2 | +0.8 | 80 | 87 | 81 | 88 | 2.7 |
| T replaced by total plays (K=30), baseline by playlists held | 5 | 0.939 | 0.883 | 2.2 | 6.8 | 0.7 | -1.2 | +0.9 | 80 | 87 | 81 | 88 | 6.7 |
| T replaced by total plays (K=30), baseline by playlists held | 4 | 0.905 | 0.812 | 3.5 | 12.2 | 3.2 | -0.6 | +6.5 | 72 | 80 | 72 | 80 | 36.5 |
| T replaced by total plays (K=30), baseline by playlists held | 3 | 0.903 | 0.778 | 7.6 | 10.9 | 8.0 | -4.6 | +8.3 | 63 | 80 | 64 | 81 | 90.7 |

## Recent horizon (library 2)

| candidate | lib | rank corr, all | rank corr, top 1,000 | error, target >= 50 | error, 20 to 50 | error, < 20 | bias, >= 50 | bias, 20 to 50 | top 100 kept (versions) | top 500 | top 100 (songs) | top 500 (songs) | moved > 5 points (%) |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| naive: T = 0, weights kept | 2 | 0.999 | 0.956 | 5.8 | 2.4 | 0.7 | -2.5 | -2.9 | 98 | 95 | 98 | 96 | 8.9 |
| (a) drop T, weights rescaled | 2 | 0.999 | 0.956 | 3.9 | 2.8 | 1.5 | +5.2 | +2.4 | 98 | 95 | 98 | 96 | 14.9 |
| (a) drop T, baseline by playlists held | 2 | 0.999 | 0.958 | 4.0 | 2.8 | 0.7 | +5.3 | +2.7 | 98 | 96 | 97 | 97 | 7.4 |
| (b) union of membership intervals, K=1177 d | 2 | 0.981 | 0.870 | 7.9 | 14.5 | 4.0 | +10.7 | +19.2 | 78 | 89 | 78 | 87 | 24.7 |
| playlists beyond the first, K=2 | 2 | 0.999 | 0.989 | 1.9 | 0.6 | 1.0 | -0.1 | -0.0 | 94 | 98 | 94 | 98 | 8.9 |
| total weighted plays, K=20 | 2 | 0.999 | 0.985 | 3.2 | 1.1 | 1.5 | +1.7 | +0.7 | 92 | 97 | 93 | 97 | 8.9 |
| T replaced by total plays (K=20), baseline by playlists held | 2 | 0.999 | 0.987 | 3.2 | 1.0 | 0.7 | +2.0 | +0.7 | 92 | 97 | 93 | 97 | 1.3 |
| T replaced by total plays (K=30), baseline by playlists held | 2 | 0.999 | 0.988 | 3.3 | 0.9 | 0.5 | +1.0 | +0.3 | 92 | 97 | 93 | 98 | 1.4 |

## Where it differs: T replaced by total plays (K=20), baseline by playlists held, library 2, all-time

| target score | versions | median change | mean abs change | 10th pct | 90th pct |
|---|---|---|---|---|---|
| 0 to 5 | 5,069 | +0.9 | 0.9 | +0.9 | +0.9 |
| 5 to 10 | 1,622 | +2.0 | 2.2 | +1.1 | +3.3 |
| 10 to 20 | 2,457 | +2.5 | 2.7 | +1.7 | +4.2 |
| 20 to 35 | 2,160 | +1.1 | 2.1 | -0.2 | +4.5 |
| 35 to 50 | 518 | +1.5 | 5.7 | +0.8 | +17.5 |
| 50 to 70 | 837 | -0.2 | 2.7 | -2.5 | +4.0 |
| 70 to 100 | 1,508 | +0.7 | 1.5 | -1.4 | +3.0 |

Versions the owner scores 50 or more, by how many generations they were in:

| generations | versions | median change | mean abs change |
|---|---|---|---|
| 0 | 64 | +13.7 | 13.0 |
| 1 | 672 | +0.6 | 2.1 |
| 2 | 1,024 | +0.4 | 1.5 |
| 3 | 430 | +0.1 | 1.3 |
| 4+ | 155 | +0.8 | 1.1 |

Ten largest changes (version ids only):

| version | target | candidate | generations | live memberships | weighted plays |
|---|---|---|---|---|---|
| 62909 | 55.2 | 18.7 | 1 | 0 | 0.0 |
| 9271 | 58.8 | 28.8 | 1 | 1 | 1.1 |
| 13799 | 59.1 | 29.7 | 1 | 1 | 1.6 |
| 13983 | 59.4 | 30.9 | 1 | 1 | 2.3 |
| 12091 | 60.9 | 33.2 | 1 | 1 | 1.5 |
| 2075 | 33.3 | 59.2 | 0 | 2 | 3.0 |
| 12919 | 31.7 | 57.6 | 0 | 2 | 1.1 |
| 13235 | 33.0 | 58.8 | 0 | 2 | 2.3 |
| 15 | 31.3 | 57.0 | 0 | 2 | 0.5 |
| 5127 | 31.5 | 57.2 | 0 | 2 | 0.7 |
