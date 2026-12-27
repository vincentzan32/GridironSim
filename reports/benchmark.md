# Our projections vs Sleeper and ESPN

Generated 2026-12-27 by `scripts/benchmark.py`. Full PPR.

**How it's scored.** For each season the model is trained only on the seasons before it.
Every source is scored on the same player-games (the ones all three projected), limited to
startable players: the top 16 QB, 36 RB, 48 WR and 16 TE each week by season average. The
sites' projected stat lines are scored with this league's rules. Lower MAE and RMSE are
better; higher rank correlation is better.

|   season | source                               |   MAE |   RMSE |   Rank corr. |   player-games |
|---------:|:-------------------------------------|------:|-------:|-------------:|---------------:|
|     2023 | Our model alone                      | 5.89  |  7.557 |        0.366 |           1976 |
|     2023 | Sleeper                              | 5.888 |  7.602 |        0.355 |           1976 |
|     2023 | ESPN                                 | 5.916 |  7.563 |        0.362 |           1976 |
|     2023 | **Ours (blend, what the app shows)** | 5.842 |  7.506 |        0.37  |           1976 |
|     2024 | Our model alone                      | 5.92  |  7.517 |        0.374 |           2075 |
|     2024 | Sleeper                              | 5.825 |  7.502 |        0.378 |           2075 |
|     2024 | ESPN                                 | 5.854 |  7.447 |        0.399 |           2075 |
|     2024 | **Ours (blend, what the app shows)** | 5.812 |  7.427 |        0.402 |           2075 |
|     2025 | Our model alone                      | 5.873 |  7.457 |        0.371 |           2068 |
|     2025 | Sleeper                              | 5.861 |  7.443 |        0.367 |           2068 |
|     2025 | ESPN                                 | 5.922 |  7.472 |        0.363 |           2068 |
|     2025 | **Ours (blend, what the app shows)** | 5.827 |  7.388 |        0.388 |           2068 |
|     2026 | Our model alone                      | 5.83  |  7.451 |        0.428 |           1792 |
|     2026 | Sleeper                              | 5.795 |  7.38  |        0.444 |           1792 |
|     2026 | ESPN                                 | 5.823 |  7.42  |        0.422 |           1792 |
|     2026 | **Ours (blend, what the app shows)** | 5.74  |  7.325 |        0.451 |           1792 |

## Is the difference real? (2025-2026, blend minus site; negative = we're better)
- vs Sleeper, RMSE: **-0.055** (95% interval -0.085 to -0.025): better
- vs Sleeper, MAE: **-0.044** (95% interval -0.068 to -0.018): better
- vs ESPN, RMSE: **-0.089** (95% interval -0.124 to -0.056): better
- vs ESPN, MAE: **-0.089** (95% interval -0.120 to -0.058): better

The 80% ranges contain the result 79.7% of the time.

## The clean test: 2020-2022
Features, settings and the blend were chosen while looking at 2023-2026. Nobody
looked at these three seasons until all of that was fixed, so this is the fairest comparison
here. (2020's model had only two seasons to learn from. The one exception is the wind
correction, whose size comes from 2018-22; without it the blend's RMSE is
7.570 instead of 7.562.)

|   season | source                               |   MAE |   RMSE |   Rank corr. |   player-games |
|---------:|:-------------------------------------|------:|-------:|-------------:|---------------:|
|     2020 | Our model alone                      | 6.13  |  7.838 |        0.342 |           1939 |
|     2020 | Sleeper                              | 6.098 |  7.716 |        0.382 |           1939 |
|     2020 | ESPN                                 | 6.01  |  7.679 |        0.381 |           1939 |
|     2020 | **Ours (blend, what the app shows)** | 5.992 |  7.656 |        0.39  |           1939 |
|     2021 | Our model alone                      | 6.055 |  7.631 |        0.385 |           2040 |
|     2021 | Sleeper                              | 6.246 |  7.805 |        0.4   |           2040 |
|     2021 | ESPN                                 | 6.07  |  7.675 |        0.396 |           2040 |
|     2021 | **Ours (blend, what the app shows)** | 6.022 |  7.588 |        0.424 |           2040 |
|     2022 | Our model alone                      | 5.902 |  7.527 |        0.395 |           2067 |
|     2022 | Sleeper                              | 5.9   |  7.5   |        0.414 |           2067 |
|     2022 | ESPN                                 | 5.928 |  7.542 |        0.397 |           2067 |
|     2022 | **Ours (blend, what the app shows)** | 5.847 |  7.448 |        0.417 |           2067 |

- vs Sleeper, RMSE: **-0.111** (95% interval -0.148 to -0.078): better
- vs Sleeper, MAE: **-0.128** (95% interval -0.164 to -0.094): better
- vs ESPN, RMSE: **-0.069** (95% interval -0.102 to -0.036): better
- vs ESPN, MAE: **-0.049** (95% interval -0.077 to -0.022): better

| season   | **Ours (blend)**   | Sleeper   | ESPN   |   close calls |
|:---------|:-------------------|:----------|:-------|--------------:|
| 2020     | 55.8%              | 54.8%     | 55.4%  |         15440 |
| 2021     | 56.3%              | 54.3%     | 54.8%  |         15217 |
| 2022     | 55.9%              | 55.8%     | 54.3%  |         15807 |
| All      | 56.0%              | 55.0%     | 54.8%  |         46464 |

Two more corrections looked good on 2023-2026 and were tried here: more points for
teams with a high Vegas total, and fewer against a defense coming off its bye. Neither lowered
the error, so neither is used.

## Start/sit: picking the right player
Every pair of startable players at the same position in the same week whose projections are
within 3 points of each other: how often did the one projected higher score more?
(Always guessing would get 50%.)

| season   | **Ours (blend)**   | Sleeper   | ESPN   |   close calls |
|:---------|:-------------------|:----------|:-------|--------------:|
| 2023     | 55.8%              | 54.4%     | 54.3%  |         15795 |
| 2024     | 55.8%              | 55.0%     | 56.1%  |         16721 |
| 2025     | 56.1%              | 55.5%     | 54.7%  |         15562 |
| 2026     | 56.3%              | 55.2%     | 54.6%  |         11935 |
| All      | 56.0%              | 55.0%     | 55.0%  |         60013 |

**Do our percentages come true?** The same kind of pairs, close or not, 2020-2026.
Pairs share players, so these are far fewer independent tests than the last column suggests.

| we said   | it happened   |   pairs |
|:----------|:--------------|--------:|
| 52.5%     | 53.4%         |   48122 |
| 57.4%     | 57.3%         |   45477 |
| 62.4%     | 62.2%         |   40623 |
| 67.4%     | 67.8%         |   33600 |
| 72.4%     | 72.4%         |   26535 |
| 77.4%     | 77.3%         |   18760 |
| 82.3%     | 82.3%         |   13168 |
| 87.2%     | 86.9%         |    7583 |
| 92.7%     | 92.4%         |    3695 |

## By position (2025-2026)
| position   | model                                |    n |   mae |   rmse |   spearman |
|:-----------|:-------------------------------------|-----:|------:|-------:|-----------:|
| ALL        | Our model alone                      | 3860 | 5.853 |  7.454 |      0.397 |
| ALL        | Sleeper                              | 3860 | 5.831 |  7.414 |      0.403 |
| ALL        | ESPN                                 | 3860 | 5.876 |  7.448 |      0.39  |
| ALL        | **Ours (blend, what the app shows)** | 3860 | 5.787 |  7.359 |      0.417 |
| QB         | Our model alone                      |  528 | 5.978 |  7.517 |      0.309 |
| QB         | Sleeper                              |  528 | 6.038 |  7.578 |      0.298 |
| QB         | ESPN                                 |  528 | 6.054 |  7.632 |      0.245 |
| QB         | **Ours (blend, what the app shows)** |  528 | 5.949 |  7.472 |      0.325 |
| RB         | Our model alone                      | 1195 | 5.979 |  7.702 |      0.492 |
| RB         | Sleeper                              | 1195 | 5.89  |  7.577 |      0.513 |
| RB         | ESPN                                 | 1195 | 5.971 |  7.634 |      0.502 |
| RB         | **Ours (blend, what the app shows)** | 1195 | 5.89  |  7.553 |      0.514 |
| TE         | Our model alone                      |  541 | 5.147 |  6.639 |      0.37  |
| TE         | Sleeper                              |  541 | 5.234 |  6.645 |      0.37  |
| TE         | ESPN                                 |  541 | 5.155 |  6.571 |      0.387 |
| TE         | **Ours (blend, what the app shows)** |  541 | 5.12  |  6.562 |      0.387 |
| WR         | Our model alone                      | 1596 | 5.957 |  7.505 |      0.418 |
| WR         | Sleeper                              | 1596 | 5.92  |  7.483 |      0.431 |
| WR         | ESPN                                 | 1596 | 5.989 |  7.525 |      0.426 |
| WR         | **Ours (blend, what the app shows)** | 1596 | 5.882 |  7.428 |      0.444 |

## What the blend is
The plain average of three numbers: our model's, Sleeper's and ESPN's, except that our number
counts as at most 4 points from the sites' average: gaps that big are mostly news we missed
(`src/ffproj/models/blend.py`). On its own our model is about level with the sites. The
blend wins because the three make partly different mistakes. Weights fitted on past seasons,
and feeding the sites' numbers to the model as features, did no better, so it stays simple.

## Wind
Passing gets harder in wind, and the average of the three still misses some of that. In a
forecast above 8 mph, outdoors, quarterbacks lose 0.2 points per mph, receivers and tight ends
0.1 and kickers 0.08 (`src/ffproj/models/wind.py`). The sizes come from 2018-22; below is what
they did to the games they changed, using the forecast from the day before (2023: from just
before kickoff).

| season   |   player-games changed |   MAE before |   MAE after |   RMSE before |   RMSE after |
|:---------|-----------------------:|-------------:|------------:|--------------:|-------------:|
| 2023     |                    256 |        5.673 |       5.625 |         7.106 |        7.108 |
| 2024     |                    386 |        5.608 |       5.601 |         7.061 |        7.098 |
| 2025     |                    321 |        5.825 |       5.735 |         7.445 |        7.375 |
| 2026     |                    356 |        5.471 |       5.357 |         6.776 |        6.673 |
| All      |                   1319 |        5.637 |       5.572 |         7.09  |        7.057 |

## Caveats
- The gains are small, because weekly fantasy scores are mostly luck: no source gets the
  typical error for a startable player much below 6 points.
- The sites' archived numbers are taken to be what they showed before kickoff. They can't be
  checked, and any late edits would favor them (and, through them, the blend).
- The method and features were chosen while looking at 2023-2026. Only the clean
  test above is free of that.
- Tree counts and range calibration come from the production model, tuned on 2024.
