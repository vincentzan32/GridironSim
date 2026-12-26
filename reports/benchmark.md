# Our projections vs Sleeper and ESPN

Generated 2026-12-26 by `scripts/benchmark.py`. Full PPR.

**How it's scored.** For each season the model is trained only on the seasons before it.
Every source is scored on the same player-games (the ones all three projected), limited to
startable players: the top 16 QB, 36 RB, 48 WR and 16 TE each week by season average. The
sites' projected stat lines are scored with this league's rules. Lower MAE and RMSE are
better; higher rank correlation is better.

|   season | source                               |   MAE |   RMSE |   Rank corr. |   player-games |
|---------:|:-------------------------------------|------:|-------:|-------------:|---------------:|
|     2023 | Our model alone                      | 5.904 |  7.578 |        0.362 |           1976 |
|     2023 | Sleeper                              | 5.888 |  7.602 |        0.355 |           1976 |
|     2023 | ESPN                                 | 5.916 |  7.563 |        0.362 |           1976 |
|     2023 | **Ours (blend, what the app shows)** | 5.851 |  7.508 |        0.363 |           1976 |
|     2024 | Our model alone                      | 5.913 |  7.533 |        0.375 |           2075 |
|     2024 | Sleeper                              | 5.825 |  7.502 |        0.378 |           2075 |
|     2024 | ESPN                                 | 5.854 |  7.447 |        0.399 |           2075 |
|     2024 | **Ours (blend, what the app shows)** | 5.812 |  7.425 |        0.405 |           2075 |
|     2025 | Our model alone                      | 5.892 |  7.484 |        0.361 |           2068 |
|     2025 | Sleeper                              | 5.861 |  7.443 |        0.367 |           2068 |
|     2025 | ESPN                                 | 5.922 |  7.472 |        0.363 |           2068 |
|     2025 | **Ours (blend, what the app shows)** | 5.843 |  7.402 |        0.379 |           2068 |
|     2026 | Our model alone                      | 5.842 |  7.484 |        0.419 |           1791 |
|     2026 | Sleeper                              | 5.798 |  7.382 |        0.444 |           1791 |
|     2026 | ESPN                                 | 5.824 |  7.421 |        0.422 |           1791 |
|     2026 | **Ours (blend, what the app shows)** | 5.767 |  7.353 |        0.448 |           1791 |

## Is the difference real? (2025-2026, blend minus site; negative = we're better)
- vs Sleeper, RMSE: **-0.035** (95% interval -0.066 to -0.005): better
- vs Sleeper, MAE: **-0.024** (95% interval -0.051 to +0.003): within noise
- vs ESPN, RMSE: **-0.069** (95% interval -0.101 to -0.038): better
- vs ESPN, MAE: **-0.069** (95% interval -0.096 to -0.042): better

The 80% ranges contain the result 79.6% of the time.

## By position (2025-2026)
| position   | model                                |    n |   mae |   rmse |   spearman |
|:-----------|:-------------------------------------|-----:|------:|-------:|-----------:|
| ALL        | Our model alone                      | 3859 | 5.869 |  7.484 |      0.388 |
| ALL        | Sleeper                              | 3859 | 5.832 |  7.415 |      0.403 |
| ALL        | ESPN                                 | 3859 | 5.877 |  7.449 |      0.39  |
| ALL        | **Ours (blend, what the app shows)** | 3859 | 5.808 |  7.379 |      0.411 |
| QB         | Our model alone                      |  528 | 5.998 |  7.536 |      0.288 |
| QB         | Sleeper                              |  528 | 6.038 |  7.578 |      0.298 |
| QB         | ESPN                                 |  528 | 6.054 |  7.632 |      0.245 |
| QB         | **Ours (blend, what the app shows)** |  528 | 5.996 |  7.52  |      0.309 |
| RB         | Our model alone                      | 1195 | 6.005 |  7.752 |      0.48  |
| RB         | Sleeper                              | 1195 | 5.89  |  7.577 |      0.513 |
| RB         | ESPN                                 | 1195 | 5.971 |  7.634 |      0.502 |
| RB         | **Ours (blend, what the app shows)** | 1195 | 5.898 |  7.571 |      0.513 |
| WR         | Our model alone                      | 1595 | 5.968 |  7.53  |      0.416 |
| WR         | Sleeper                              | 1595 | 5.923 |  7.485 |      0.431 |
| WR         | ESPN                                 | 1595 | 5.992 |  7.527 |      0.426 |
| WR         | **Ours (blend, what the app shows)** | 1595 | 5.905 |  7.446 |      0.437 |
| TE         | Our model alone                      |  541 | 5.149 |  6.648 |      0.37  |
| TE         | Sleeper                              |  541 | 5.234 |  6.645 |      0.37  |
| TE         | ESPN                                 |  541 | 5.155 |  6.571 |      0.387 |
| TE         | **Ours (blend, what the app shows)** |  541 | 5.137 |  6.569 |      0.385 |

## What the blend is
The plain average of three numbers: our model's, Sleeper's and ESPN's
(`src/ffproj/models/blend.py`). On its own our model is about level with the sites. The
blend wins because the three make partly different mistakes. Weights fitted on past seasons,
and feeding the sites' numbers to the model as features, did no better, so it stays simple.

## Caveats
- The gains are small, because weekly fantasy scores are mostly luck: no source gets the
  typical error for a startable player much below 6 points.
- The sites' archived numbers are taken to be what they showed before kickoff. They can't be
  checked, and any late edits would favor them (and, through them, the blend).
- The method was chosen while looking at 2023-2025; 2026 was scored before the choice too.
  Equal weights leave little to overfit, but no season here is completely untouched.
- Tree counts and range calibration come from the production model, tuned on 2024.
