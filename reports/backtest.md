# Backtest report

Generated 2026-12-26 by `scripts/train.py`.

## Setup
- **Target:** full-PPR fantasy points for one player in one regular-season game (half-PPR
  and standard models are summarized at the end).
- **Split (time-based):** train 2018-2023, validate 2024, test 2025.
  The model tested on 2025 is refit on 2018-2024 with the settings chosen on 2024.
- **Features:** 109, all computed from games strictly before the predicted week
  (enforced by `tests/test_features.py::test_no_leakage...`).
- **Rows:** every player-game where the player recorded a stat. The model predicts points
  *given that the player plays*. Injury reports are features, for him and his teammates.

## Model selection (seasons 2023 and 2024, each trained on the seasons before it)
|   season | model        |   MAE |   relevant MAE |   relevant Spearman |
|---------:|:-------------|------:|---------------:|--------------------:|
|     2023 | global       | 4.265 |          5.875 |               0.371 |
|     2023 | per-position | 4.28  |          5.888 |               0.368 |
|     2024 | global       | 4.342 |          5.915 |               0.388 |
|     2024 | per-position | 4.344 |          5.907 |               0.385 |

Chosen: **global** (position is a feature). Error is a tie; it ranks players better.

## Test season 2025: all player-games
- MAE (median model) **4.001** vs best baseline 4.441: **9.9%** better
- RMSE (mean model) **5.790** vs best baseline 6.379: **9.2%** better
- Weekly within-position Spearman **0.660** vs 0.567 (last-3) / 0.587 (season avg)

| position   | model           |    n |   mae |   rmse |   spearman |
|:-----------|:----------------|-----:|------:|-------:|-----------:|
| ALL        | LightGBM        | 6041 | 4.209 |  5.79  |      0.66  |
| ALL        | LightGBM median | 6041 | 4.001 |  5.868 |      0.66  |
| ALL        | Last-3 avg      | 6041 | 4.678 |  6.661 |      0.567 |
| ALL        | Season avg      | 6041 | 4.441 |  6.379 |      0.587 |
| QB         | LightGBM        |  664 | 5.911 |  7.404 |      0.549 |
| QB         | LightGBM median |  664 | 5.792 |  7.458 |      0.543 |
| QB         | Last-3 avg      |  664 | 6.862 |  8.823 |      0.427 |
| QB         | Season avg      |  664 | 6.629 |  8.646 |      0.437 |
| RB         | LightGBM        | 1584 | 4.232 |  5.932 |      0.76  |
| RB         | LightGBM median | 1584 | 3.981 |  6.03  |      0.761 |
| RB         | Last-3 avg      | 1584 | 4.662 |  6.805 |      0.676 |
| RB         | Season avg      | 1584 | 4.307 |  6.399 |      0.706 |
| WR         | LightGBM        | 2506 | 4.144 |  5.643 |      0.681 |
| WR         | LightGBM median | 2506 | 3.911 |  5.71  |      0.682 |
| WR         | Last-3 avg      | 2506 | 4.534 |  6.393 |      0.603 |
| WR         | Season avg      | 2506 | 4.382 |  6.184 |      0.614 |
| TE         | LightGBM        | 1287 | 3.431 |  4.876 |      0.65  |
| TE         | LightGBM median | 1287 | 3.276 |  4.967 |      0.655 |
| TE         | Last-3 avg      | 1287 | 3.854 |  5.614 |      0.561 |
| TE         | Season avg      | 1287 | 3.588 |  5.25  |      0.593 |

## Test season 2025: fantasy-relevant players
Top {'QB': 16, 'RB': 36, 'WR': 48, 'TE': 16} per position each week, ranked by the pre-game season-average
baseline (selection never looks at the outcome).

- MAE (median model) **5.762** vs best baseline 6.376: **9.6%** better
- RMSE (mean model) **7.452** vs best baseline 8.083: **7.8%** better
- Weekly within-position Spearman **0.386** vs 0.237 (last-3) / 0.233 (season avg)

| position   | model           |    n |   mae |   rmse |   spearman |
|:-----------|:----------------|-----:|------:|-------:|-----------:|
| ALL        | LightGBM        | 2088 | 5.87  |  7.452 |      0.386 |
| ALL        | LightGBM median | 2088 | 5.762 |  7.497 |      0.381 |
| ALL        | Last-3 avg      | 2088 | 6.728 |  8.571 |      0.237 |
| ALL        | Season avg      | 2088 | 6.376 |  8.083 |      0.233 |
| QB         | LightGBM        |  288 | 6.053 |  7.607 |      0.311 |
| QB         | LightGBM median |  288 | 6.078 |  7.617 |      0.296 |
| QB         | Last-3 avg      |  288 | 7.025 |  8.971 |      0.137 |
| QB         | Season avg      |  288 | 6.831 |  8.724 |      0.112 |
| RB         | LightGBM        |  648 | 5.932 |  7.634 |      0.496 |
| RB         | LightGBM median |  648 | 5.753 |  7.676 |      0.491 |
| RB         | Last-3 avg      |  648 | 6.749 |  8.769 |      0.361 |
| RB         | Season avg      |  648 | 6.213 |  8.067 |      0.413 |
| WR         | LightGBM        |  864 | 5.95  |  7.407 |      0.385 |
| WR         | LightGBM median |  864 | 5.829 |  7.458 |      0.376 |
| WR         | Last-3 avg      |  864 | 6.737 |  8.419 |      0.273 |
| WR         | Season avg      |  864 | 6.503 |  8.063 |      0.258 |
| TE         | LightGBM        |  288 | 5.31  |  7.005 |      0.354 |
| TE         | LightGBM median |  288 | 5.262 |  7.077 |      0.363 |
| TE         | Last-3 avg      |  288 | 6.353 |  8.153 |      0.177 |
| TE         | Season avg      |  288 | 5.908 |  7.49  |      0.149 |

![MAE by position](mae_by_position.png)

**Which point estimate?** The mean model (LightGBM seeds blended with a ridge regression)
is the projection the app shows and the simulations use, because expected points are what
add up across a lineup. Fantasy points are right-skewed, so the mean sits above the median;
that costs some MAE, which is why the median model (q0.50) is listed for an apples-to-apples
MAE comparison.

## Uncertainty (quantile regression + conformal calibration)
Quantile models are shifted by per-quantile offsets learned on the 2024 validation
season (`ffproj.models.train.calibrate`), then evaluated on 2025.
If the quantiles are calibrated, the share of outcomes at or below the q-th quantile is q.

|   quantile |   observed_share_below |   pinball |
|-----------:|-----------------------:|----------:|
|       0.05 |                  0.046 |     0.35  |
|       0.1  |                  0.097 |     0.65  |
|       0.25 |                  0.255 |     1.359 |
|       0.5  |                  0.515 |     2     |
|       0.75 |                  0.77  |     1.866 |
|       0.9  |                  0.906 |     1.175 |
|       0.95 |                  0.953 |     0.735 |

- 80% interval (q10-q90) coverage: **81.0%** (target 80%)
- 50% interval (q25-q75) coverage: **51.5%** (target 50%)

![Calibration](calibration.png)

## Feature importance (gain, mean model)
![Feature importance](feature_importance.png)

## Kickers and team defenses (test season 2025)
A separate LightGBM model (position K / DEF as a feature) on 23 features: recent
scoring, the opponent's history against the position, and Vegas lines (the team's implied
total drives kicker volume; the opponent's implied total drives points allowed). Same split,
baselines and quantile calibration as above.

| position   | model      |    n |   mae |   rmse |   spearman |
|:-----------|:-----------|-----:|------:|-------:|-----------:|
| ALL        | LightGBM   | 1087 | 4.286 |  5.399 |      0.212 |
| ALL        | Last-3 avg | 1087 | 4.892 |  6.302 |      0.075 |
| ALL        | Season avg | 1087 | 4.63  |  5.927 |      0.103 |
| K          | LightGBM   |  543 | 3.848 |  4.798 |      0.143 |
| K          | Last-3 avg |  543 | 4.387 |  5.504 |      0.09  |
| K          | Season avg |  543 | 4.16  |  5.231 |      0.124 |
| DEF        | LightGBM   |  544 | 4.722 |  5.939 |      0.281 |
| DEF        | Last-3 avg |  544 | 5.397 |  7.009 |      0.061 |
| DEF        | Season avg |  544 | 5.098 |  6.549 |      0.083 |

- MAE **4.286** vs best baseline 4.630: **7.4%** better
- 80% interval coverage: **78.4%** (target 80%)
- Weekly rank correlation stays low for every method: a kicker's or defense's week is mostly
  noise. The model's edge is matchup awareness (Vegas totals, opponent history), which the
  averages can't see; it shows most for defenses.

## Every scoring format (test season 2025, fantasy-relevant players)
Leagues use the model set for the nearest format (points per reception 1 / 0.5 / 0). Each
format is trained, selected, calibrated and tested exactly like the full-PPR model above,
on labels and point features in that format. Kickers and defenses share one model: their
scoring has no receptions.

| format   |   MAE (median) |   best baseline MAE | MAE gain   |   Spearman | 80% coverage   |
|:---------|---------------:|--------------------:|:-----------|-----------:|:---------------|
| full PPR |          5.762 |               6.376 | 9.6%       |      0.386 | 81.0%          |
| half PPR |          5.278 |               5.882 | 10.3%      |      0.384 | 80.1%          |
| standard |          4.865 |               5.498 | 11.5%      |      0.375 | 79.1%          |
