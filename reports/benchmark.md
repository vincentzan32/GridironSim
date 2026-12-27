# Our projections vs Sleeper and ESPN

Generated 2026-12-26 by `scripts/benchmark.py`. Full PPR.

**How it's scored.** For each season the model is trained only on the seasons before it.
Every source is scored on the same player-games (the ones all three projected), limited to
startable players: the top 16 QB, 36 RB, 48 WR and 16 TE each week by season average. The
sites' projected stat lines are scored with this league's rules. Lower MAE and RMSE are
better; higher rank correlation is better.

|   season | source                               |   MAE |   RMSE |   Rank corr. |   player-games |
|---------:|:-------------------------------------|------:|-------:|-------------:|---------------:|
|     2023 | Our model alone                      | 5.888 |  7.555 |        0.367 |           1976 |
|     2023 | Sleeper                              | 5.888 |  7.602 |        0.355 |           1976 |
|     2023 | ESPN                                 | 5.916 |  7.563 |        0.362 |           1976 |
|     2023 | **Ours (blend, what the app shows)** | 5.848 |  7.505 |        0.367 |           1976 |
|     2024 | Our model alone                      | 5.92  |  7.517 |        0.376 |           2075 |
|     2024 | Sleeper                              | 5.825 |  7.502 |        0.378 |           2075 |
|     2024 | ESPN                                 | 5.854 |  7.447 |        0.399 |           2075 |
|     2024 | **Ours (blend, what the app shows)** | 5.814 |  7.421 |        0.404 |           2075 |
|     2025 | Our model alone                      | 5.871 |  7.456 |        0.369 |           2068 |
|     2025 | Sleeper                              | 5.861 |  7.443 |        0.367 |           2068 |
|     2025 | ESPN                                 | 5.922 |  7.472 |        0.363 |           2068 |
|     2025 | **Ours (blend, what the app shows)** | 5.84  |  7.399 |        0.382 |           2068 |
|     2026 | Our model alone                      | 5.839 |  7.458 |        0.427 |           1791 |
|     2026 | Sleeper                              | 5.798 |  7.382 |        0.444 |           1791 |
|     2026 | ESPN                                 | 5.824 |  7.421 |        0.422 |           1791 |
|     2026 | **Ours (blend, what the app shows)** | 5.767 |  7.347 |        0.445 |           1791 |

## Is the difference real? (2025-2026, blend minus site; negative = we're better)
- vs Sleeper, RMSE: **-0.040** (95% interval -0.071 to -0.010): better
- vs Sleeper, MAE: **-0.025** (95% interval -0.052 to +0.002): within noise
- vs ESPN, RMSE: **-0.074** (95% interval -0.104 to -0.045): better
- vs ESPN, MAE: **-0.070** (95% interval -0.096 to -0.045): better

The 80% ranges contain the result 79.5% of the time.

## By position (2025-2026)
| position   | model                                |    n |   mae |   rmse |   spearman |
|:-----------|:-------------------------------------|-----:|------:|-------:|-----------:|
| ALL        | Our model alone                      | 3859 | 5.856 |  7.457 |      0.397 |
| ALL        | Sleeper                              | 3859 | 5.832 |  7.415 |      0.403 |
| ALL        | ESPN                                 | 3859 | 5.877 |  7.449 |      0.39  |
| ALL        | **Ours (blend, what the app shows)** | 3859 | 5.806 |  7.375 |      0.412 |
| QB         | Our model alone                      |  528 | 5.994 |  7.529 |      0.3   |
| QB         | Sleeper                              |  528 | 6.038 |  7.578 |      0.298 |
| QB         | ESPN                                 |  528 | 6.054 |  7.632 |      0.245 |
| QB         | **Ours (blend, what the app shows)** |  528 | 5.996 |  7.524 |      0.309 |
| RB         | Our model alone                      | 1195 | 5.98  |  7.706 |      0.492 |
| RB         | Sleeper                              | 1195 | 5.89  |  7.577 |      0.513 |
| RB         | ESPN                                 | 1195 | 5.971 |  7.634 |      0.502 |
| RB         | **Ours (blend, what the app shows)** | 1195 | 5.891 |  7.555 |      0.514 |
| WR         | Our model alone                      | 1595 | 5.961 |  7.508 |      0.42  |
| WR         | Sleeper                              | 1595 | 5.923 |  7.485 |      0.431 |
| WR         | ESPN                                 | 1595 | 5.992 |  7.527 |      0.426 |
| WR         | **Ours (blend, what the app shows)** | 1595 | 5.908 |  7.447 |      0.439 |
| TE         | Our model alone                      |  541 | 5.136 |  6.628 |      0.374 |
| TE         | Sleeper                              |  541 | 5.234 |  6.645 |      0.37  |
| TE         | ESPN                                 |  541 | 5.155 |  6.571 |      0.387 |
| TE         | **Ours (blend, what the app shows)** |  541 | 5.136 |  6.567 |      0.384 |

## What the blend is
The plain average of three numbers: our model's, Sleeper's and ESPN's, except that our number
counts as at most 4 points from the sites' average: gaps that big are mostly news we missed
(`src/ffproj/models/blend.py`). On its own our model is about level with the sites. The
blend wins because the three make partly different mistakes. Weights fitted on past seasons,
and feeding the sites' numbers to the model as features, did no better, so it stays simple.

## Caveats
- The gains are small, because weekly fantasy scores are mostly luck: no source gets the
  typical error for a startable player much below 6 points.
- The sites' archived numbers are taken to be what they showed before kickoff. They can't be
  checked, and any late edits would favor them (and, through them, the blend).
- The method and features were chosen while looking at these same seasons.
  Equal weights leave little to overfit, but no season here is completely untouched.
- Tree counts and range calibration come from the production model, tuned on 2024.
