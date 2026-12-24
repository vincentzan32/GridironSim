# Backtest report

Generated 2026-12-24 by `scripts/train.py`.

## Setup
- **Target:** full-PPR fantasy points for one player in one regular-season game (half-PPR
  and standard models are summarized at the end).
- **Split (time-based):** train 2018-2023, validate 2024, test 2025.
  The model tested on 2025 is refit on 2018-2024 with the settings chosen on 2024.
- **Features:** 106, all computed from games strictly before the predicted week
  (enforced by `tests/test_features.py::test_no_leakage...`).
- **Rows:** every player-game where the player recorded a stat. The model predicts points
  *given that the player plays*. Injury reports are features, for him and his teammates.

## Model selection (seasons 2023 and 2024, each trained on the seasons before it)
|   season | model        |   MAE |   relevant MAE |   relevant Spearman |
|---------:|:-------------|------:|---------------:|--------------------:|
|     2023 | global       | 4.288 |          5.892 |               0.368 |
|     2023 | per-position | 4.299 |          5.901 |               0.362 |
|     2024 | global       | 4.352 |          5.91  |               0.388 |
|     2024 | per-position | 4.35  |          5.902 |               0.382 |

Chosen: **global** (position is a feature). Error is a tie; it ranks players better.

## Test season 2025: all player-games
- MAE (median model) **4.032** vs best baseline 4.441: **9.2%** better
- RMSE (mean model) **5.841** vs best baseline 6.379: **8.4%** better
- Weekly within-position Spearman **0.653** vs 0.566 (last-3) / 0.587 (season avg)

| position   | model           |    n |   mae |   rmse |   spearman |
|:-----------|:----------------|-----:|------:|-------:|-----------:|
| ALL        | LightGBM        | 6041 | 4.256 |  5.841 |      0.653 |
| ALL        | LightGBM median | 6041 | 4.032 |  5.921 |      0.655 |
| ALL        | Last-3 avg      | 6041 | 4.678 |  6.661 |      0.566 |
| ALL        | Season avg      | 6041 | 4.441 |  6.379 |      0.587 |
| QB         | LightGBM        |  664 | 6.087 |  7.591 |      0.533 |
| QB         | LightGBM median |  664 | 5.906 |  7.609 |      0.541 |
| QB         | Last-3 avg      |  664 | 6.862 |  8.823 |      0.427 |
| QB         | Season avg      |  664 | 6.629 |  8.646 |      0.437 |
| RB         | LightGBM        | 1584 | 4.279 |  5.986 |      0.753 |
| RB         | LightGBM median | 1584 | 4.037 |  6.104 |      0.749 |
| RB         | Last-3 avg      | 1584 | 4.662 |  6.805 |      0.676 |
| RB         | Season avg      | 1584 | 4.307 |  6.399 |      0.706 |
| WR         | LightGBM        | 2509 | 4.166 |  5.657 |      0.68  |
| WR         | LightGBM median | 2509 | 3.915 |  5.73  |      0.68  |
| WR         | Last-3 avg      | 2509 | 4.528 |  6.389 |      0.604 |
| WR         | Season avg      | 2509 | 4.377 |  6.18  |      0.615 |
| TE         | LightGBM        | 1284 | 3.458 |  4.897 |      0.646 |
| TE         | LightGBM median | 1284 | 3.286 |  4.986 |      0.652 |
| TE         | Last-3 avg      | 1284 | 3.863 |  5.621 |      0.559 |
| TE         | Season avg      | 1284 | 3.597 |  5.256 |      0.591 |

## Test season 2025: fantasy-relevant players
Top {'QB': 16, 'RB': 36, 'WR': 48, 'TE': 16} per position each week, ranked by the pre-game season-average
baseline (selection never looks at the outcome).

- MAE (median model) **5.791** vs best baseline 6.376: **9.2%** better
- RMSE (mean model) **7.490** vs best baseline 8.083: **7.3%** better
- Weekly within-position Spearman **0.377** vs 0.237 (last-3) / 0.233 (season avg)

| position   | model           |    n |   mae |   rmse |   spearman |
|:-----------|:----------------|-----:|------:|-------:|-----------:|
| ALL        | LightGBM        | 2088 | 5.897 |  7.49  |      0.377 |
| ALL        | LightGBM median | 2088 | 5.791 |  7.547 |      0.381 |
| ALL        | Last-3 avg      | 2088 | 6.728 |  8.571 |      0.237 |
| ALL        | Season avg      | 2088 | 6.376 |  8.083 |      0.233 |
| QB         | LightGBM        |  288 | 6.146 |  7.713 |      0.289 |
| QB         | LightGBM median |  288 | 6.113 |  7.661 |      0.322 |
| QB         | Last-3 avg      |  288 | 7.025 |  8.971 |      0.137 |
| QB         | Season avg      |  288 | 6.831 |  8.724 |      0.112 |
| RB         | LightGBM        |  648 | 5.975 |  7.698 |      0.481 |
| RB         | LightGBM median |  648 | 5.835 |  7.779 |      0.473 |
| RB         | Last-3 avg      |  648 | 6.749 |  8.769 |      0.361 |
| RB         | Season avg      |  648 | 6.213 |  8.067 |      0.413 |
| WR         | LightGBM        |  864 | 5.951 |  7.411 |      0.391 |
| WR         | LightGBM median |  864 | 5.83  |  7.475 |      0.377 |
| WR         | Last-3 avg      |  864 | 6.737 |  8.419 |      0.273 |
| WR         | Season avg      |  864 | 6.503 |  8.063 |      0.258 |
| TE         | LightGBM        |  288 | 5.314 |  7.015 |      0.348 |
| TE         | LightGBM median |  288 | 5.258 |  7.102 |      0.353 |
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
|       0.05 |                  0.053 |     0.352 |
|       0.1  |                  0.105 |     0.654 |
|       0.25 |                  0.26  |     1.37  |
|       0.5  |                  0.518 |     2.016 |
|       0.75 |                  0.771 |     1.882 |
|       0.9  |                  0.909 |     1.185 |
|       0.95 |                  0.955 |     0.744 |

- 80% interval (q10-q90) coverage: **80.4%** (target 80%)
- 50% interval (q25-q75) coverage: **51.1%** (target 50%)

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
| ALL        | LightGBM   | 1087 | 4.286 |  5.403 |      0.204 |
| ALL        | Last-3 avg | 1087 | 4.894 |  6.303 |      0.075 |
| ALL        | Season avg | 1087 | 4.631 |  5.928 |      0.103 |
| K          | LightGBM   |  543 | 3.859 |  4.811 |      0.134 |
| K          | Last-3 avg |  543 | 4.387 |  5.504 |      0.09  |
| K          | Season avg |  543 | 4.16  |  5.231 |      0.124 |
| DEF        | LightGBM   |  544 | 4.712 |  5.936 |      0.275 |
| DEF        | Last-3 avg |  544 | 5.4   |  7.01  |      0.06  |
| DEF        | Season avg |  544 | 5.1   |  6.551 |      0.082 |

- MAE **4.286** vs best baseline 4.631: **7.4%** better
- 80% interval coverage: **77.4%** (target 80%)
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
| full PPR |          5.791 |               6.376 | 9.2%       |      0.377 | 80.4%          |
| half PPR |          5.313 |               5.882 | 9.7%       |      0.371 | 80.0%          |
| standard |          4.902 |               5.499 | 10.9%      |      0.366 | 79.2%          |
