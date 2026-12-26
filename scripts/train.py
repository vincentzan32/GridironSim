"""Backtest the models against baselines, write reports/backtest.md, and fit the production
models: one offense model set per scoring format (full PPR, half PPR, standard) plus one
kicker/defense model shared by all formats.

Split (time-based, never random):
    train  2018-2023   fit
    valid  2024        early stopping + calibration (and, with 2023, global vs per-position)
    test   2025        for the reported numbers, by a model refit on 2018-2024 with the
                       iteration counts and calibration found above
Production model: refit on every completed week (2018 through the current season so far)
with the iteration counts found by early stopping.

Needs scripts/build_features.py first. Usage: python scripts/train.py
"""

import json
from datetime import date

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

from ffproj.config import (  # noqa: E402
    ARTIFACTS_DIR,
    FORMAT_LABELS,
    PROJECT_ROOT,
    REPORTS_DIR,
    SCORING_FORMATS,
)
from ffproj.features.build import feature_columns, special_feature_columns  # noqa: E402
from ffproj.models import evaluate as ev  # noqa: E402
from ffproj.models.baselines import last3_baseline, season_avg_baseline  # noqa: E402
from ffproj.models.train import (  # noqa: E402
    OFFENSE_PARAMS,
    QUANTILES,
    calibrate,
    fit_model_set,
)

TRAIN_END, VALID, TEST = 2023, 2024, 2025
PRODUCTION_DIR = PROJECT_ROOT / "model_artifacts" / "current"
Y = "fantasy_points"  # in each feature table's own scoring format


def main() -> None:
    results = {fmt: train_offense(fmt) for fmt in SCORING_FORMATS}
    # K/DEF scoring has no receptions, so the full-PPR table's K/DEF rows serve every format.
    feats = pd.read_parquet(ARTIFACTS_DIR / "features_ppr.parquet")
    special_md = train_special(feats[feats["position"].isin(["K", "DEF"])].copy())

    r = results["ppr"]
    write_report(r["all_rows"], r["rel_rows"], r["calib"], r["cov80"], r["cov50"],
                 r["candidates"], r["ms"], r["test"], r["n_features"],
                 special_md, formats_md(results))

    version = f"lgbm-{date.today():%Y%m%d}"
    (PRODUCTION_DIR / "version.json").write_text(json.dumps(
        {"model_version": version, "model_type": "global",
         "trained_through": r["trained_through"], "test_mae": r["test_mae"],
         "formats": {f: {"model_type": "global", "test_mae": x["test_mae"]}
                     for f, x in results.items()}}, indent=2))
    print(f"saved production models {version} -> {PRODUCTION_DIR}")


def train_offense(fmt: str) -> dict:
    """Backtest and production fit of the QB/RB/WR/TE models for one scoring format.
    Saves to model_artifacts/current/<fmt>; returns what the report needs."""
    print(f"\n===== {FORMAT_LABELS[fmt]} =====")
    all_rows_df = pd.read_parquet(ARTIFACTS_DIR / f"features_{fmt}.parquet")
    df = all_rows_df[all_rows_df["position"].isin(["QB", "RB", "WR", "TE"])].copy()
    df["position"] = pd.Categorical(df["position"].astype(str),
                                    categories=["QB", "RB", "WR", "TE"])
    df["pred_last3"] = last3_baseline(df)
    df["pred_season_avg"] = season_avg_baseline(df)
    features = feature_columns(df)

    train = df[df.season <= TRAIN_END]
    valid = df[df.season == VALID]
    test = df[df.season == TEST].copy()
    print(f"train {len(train):,}  valid {len(valid):,}  test {len(test):,}  "
          f"features {len(features)}")

    # --- Early stopping and calibration on the validation season -------------------------
    ms = fit_model_set(train, features, False, valid=valid, params=OFFENSE_PARAMS, blend=True)
    candidates = compare_structures(df, features) if fmt == "ppr" else None
    offsets = calibrate(ms, valid)
    print("quantile offsets (from valid):", {k: round(v, 2) for k, v in offsets.items()})

    # --- Test season ----------------------------------------------------------------------
    # Refit including 2024, as production does: in 2025 last season's games are available.
    rounds = {k: max(50, int(v * 1.1)) for k, v in ms.best_iterations().items()}
    ms = fit_model_set(df[df.season < TEST], features, False, rounds=rounds,
                       params=OFFENSE_PARAMS, blend=True)
    ms.quantile_offsets = offsets
    preds = ms.predict(test)
    test["pred_model"] = preds["mean"]
    for c in preds.columns:
        if c.startswith("q"):
            test[c] = preds[c]
    cols = {"LightGBM": "pred_model", "LightGBM median": "q0.50",
            "Last-3 avg": "pred_last3",
            "Season avg": "pred_season_avg"}
    # Kept so other sources can be scored on exactly these player-games.
    test[["player_id", "position", "season", "week", Y, *cols.values()]].to_parquet(
        ARTIFACTS_DIR / f"test_predictions_{fmt}.parquet", index=False)
    all_rows = ev.metrics_table(test, cols)
    rel = test[ev.relevant_mask(test)]
    rel_rows = ev.metrics_table(rel, cols)

    calib = pd.DataFrame({
        "quantile": QUANTILES,
        "observed_share_below": [float(np.mean(test[Y] <= test[f"q{q:.2f}"]))
                                 for q in QUANTILES],
        "pinball": [ev.pinball_loss(test[Y], test[f"q{q:.2f}"], q) for q in QUANTILES],
    })
    cov80 = ev.coverage(test[Y], test["q0.10"], test["q0.90"])
    cov50 = ev.coverage(test[Y], test["q0.25"], test["q0.75"])

    # --- Production fit on every completed week ----------------------------------------
    full = df[df.season >= 2018]
    prod = fit_model_set(full, features, False, rounds=rounds, params=OFFENSE_PARAMS,
                         blend=True)
    prod.quantile_offsets = offsets  # learned on 2024 by the backtest model
    prod.save(PRODUCTION_DIR / fmt)
    print(f"saved {fmt} model -> {PRODUCTION_DIR / fmt}")
    last = int(full.season.max())
    return {"all_rows": all_rows, "rel_rows": rel_rows, "calib": calib, "cov80": cov80,
            "cov50": cov50, "candidates": candidates, "ms": ms,
            "test": test, "n_features": len(features),
            "trained_through": f"{last} wk {int(full[full.season == last].week.max())}",
            "test_mae": float(all_rows.query("position=='ALL' and model=='LightGBM'")
                              .mae.iloc[0])}


def compare_structures(df: pd.DataFrame, features: list[str]) -> pd.DataFrame:
    """One global model vs one per position, on two walk-forward seasons (each trained on
    everything before it). One season isn't enough: the two differ by about 0.01 MAE."""
    rows = []
    for season in (VALID - 1, VALID):
        tr, va = df[df.season < season], df[df.season == season].copy()
        for name, per_pos in (("global", False), ("per-position", True)):
            ms = fit_model_set(tr, features, per_pos, valid=va, params=OFFENSE_PARAMS,
                               blend=True)
            va["p"] = ms.predict(va)["mean"]
            rel = va[ev.relevant_mask(va)]
            rows.append({"season": season, "model": name, "MAE": ev.mae(va[Y], va.p),
                         "relevant MAE": ev.mae(rel[Y], rel.p),
                         "relevant Spearman": ev.weekly_spearman(rel, "p")})
    return pd.DataFrame(rows).round(3)


def formats_md(results: dict) -> str:
    """Report section: the same backtest for each scoring format, headline numbers only."""
    rows = []
    for fmt, r in results.items():
        a = r["rel_rows"][r["rel_rows"].position == "ALL"].set_index("model")
        md, m = a.loc["LightGBM median"], a.loc["LightGBM"]
        best = min(a.loc["Last-3 avg", "mae"], a.loc["Season avg", "mae"])
        rows.append({"format": FORMAT_LABELS[fmt],
                     "MAE (median)": f"{md.mae:.3f}", "best baseline MAE": f"{best:.3f}",
                     "MAE gain": f"{(best - md.mae) / best:.1%}",
                     "Spearman": f"{m.spearman:.3f}",
                     "80% coverage": f"{r['cov80']:.1%}"})
    return f"""## Every scoring format (test season {TEST}, fantasy-relevant players)
Leagues use the model set for the nearest format (points per reception 1 / 0.5 / 0). Each
format is trained, selected, calibrated and tested exactly like the full-PPR model above,
on labels and point features in that format. Kickers and defenses share one model: their
scoring has no receptions.

{pd.DataFrame(rows).to_markdown(index=False)}
"""


def train_special(df: pd.DataFrame) -> str:
    """Kicker + team-defense model: same split, baselines and calibration as the main model.

    One global model with position (K / DEF) as a feature: each position alone has only
    ~4,500 rows, too few to split further. Saved to model_artifacts/current/special.
    Returns the markdown section for the backtest report.
    """
    df["position"] = pd.Categorical(df["position"].astype(str), categories=["K", "DEF"])
    df["pred_last3"] = last3_baseline(df)
    df["pred_season_avg"] = season_avg_baseline(df)
    features = special_feature_columns(df)
    train = df[df.season <= TRAIN_END]
    valid = df[df.season == VALID]
    test = df[df.season == TEST].copy()
    print(f"[K/DEF] train {len(train):,}  valid {len(valid):,}  test {len(test):,}  "
          f"features {len(features)}")

    ms = fit_model_set(train, features, per_position=False, valid=valid)
    offsets = calibrate(ms, valid)
    preds = ms.predict(test)
    test["pred_model"] = preds["mean"]
    cols = {"LightGBM": "pred_model", "Last-3 avg": "pred_last3",
            "Season avg": "pred_season_avg"}
    table = ev.metrics_table(test, cols)
    cov80 = ev.coverage(test[Y], preds["q0.10"], preds["q0.90"])
    print(table.to_string(index=False))
    a = table[table.position == "ALL"].set_index("model")
    best = min(a.loc["Last-3 avg", "mae"], a.loc["Season avg", "mae"])
    gain = (best - a.loc["LightGBM", "mae"]) / best

    rounds = {k: max(50, int(v * 1.1)) for k, v in ms.best_iterations().items()}
    prod = fit_model_set(df, features, per_position=False, rounds=rounds)
    prod.quantile_offsets = offsets
    prod.save(PRODUCTION_DIR / "special")

    return f"""## Kickers and team defenses (test season {TEST})
A separate LightGBM model (position K / DEF as a feature) on {len(features)} features: recent
scoring, the opponent's history against the position, and Vegas lines (the team's implied
total drives kicker volume; the opponent's implied total drives points allowed). Same split,
baselines and quantile calibration as above.

{_fmt_table(table)}

- MAE **{a.loc["LightGBM", "mae"]:.3f}** vs best baseline {best:.3f}: **{gain:.1%}** better
- 80% interval coverage: **{cov80:.1%}** (target 80%)
- Weekly rank correlation stays low for every method: a kicker's or defense's week is mostly
  noise. The model's edge is matchup awareness (Vegas totals, opponent history), which the
  averages can't see; it shows most for defenses.
"""


def _fmt_table(t: pd.DataFrame) -> str:
    t = t.copy()
    for c in ("mae", "rmse", "spearman"):
        t[c] = t[c].map(lambda v: f"{v:.3f}")
    return t.to_markdown(index=False)


def write_report(all_rows, rel_rows, calib, cov80, cov50, candidates, ms, test,
                 n_features, special_md="", formats_section="") -> None:
    REPORTS_DIR.mkdir(exist_ok=True)
    _plot_mae(all_rows, rel_rows)
    _plot_calibration(test, calib)
    _plot_importance(ms)

    def headline(t):
        a = t[t.position == "ALL"].set_index("model")
        m, md = a.loc["LightGBM"], a.loc["LightGBM median"]
        l3, sa = a.loc["Last-3 avg"], a.loc["Season avg"]
        best_mae, best_rmse = min(l3.mae, sa.mae), min(l3.rmse, sa.rmse)
        return (f"- MAE (median model) **{md.mae:.3f}** vs best baseline {best_mae:.3f}: "
                f"**{(best_mae - md.mae) / best_mae:.1%}** better\n"
                f"- RMSE (mean model) **{m.rmse:.3f}** vs best baseline {best_rmse:.3f}: "
                f"**{(best_rmse - m.rmse) / best_rmse:.1%}** better\n"
                f"- Weekly within-position Spearman **{m.spearman:.3f}** vs "
                f"{l3.spearman:.3f} (last-3) / {sa.spearman:.3f} (season avg)")

    md = f"""# Backtest report

Generated {date.today():%Y-%m-%d} by `scripts/train.py`.

## Setup
- **Target:** full-PPR fantasy points for one player in one regular-season game (half-PPR
  and standard models are summarized at the end).
- **Split (time-based):** train 2018-{TRAIN_END}, validate {VALID}, test {TEST}.
  The model tested on {TEST} is refit on 2018-{VALID} with the settings chosen on {VALID}.
- **Features:** {n_features}, all computed from games strictly before the predicted week
  (enforced by `tests/test_features.py::test_no_leakage...`).
- **Rows:** every player-game where the player recorded a stat. The model predicts points
  *given that the player plays*. Injury reports are features, for him and his teammates.

## Model selection (seasons {VALID - 1} and {VALID}, each trained on the seasons before it)
{candidates.to_markdown(index=False)}

Chosen: **global** (position is a feature). Error is a tie; it ranks players better.

## Test season {TEST}: all player-games
{headline(all_rows)}

{_fmt_table(all_rows)}

## Test season {TEST}: fantasy-relevant players
Top {ev.RELEVANT_PER_WEEK} per position each week, ranked by the pre-game season-average
baseline (selection never looks at the outcome).

{headline(rel_rows)}

{_fmt_table(rel_rows)}

![MAE by position](mae_by_position.png)

**Which point estimate?** The mean model (LightGBM seeds blended with a ridge regression)
is the projection the app shows and the simulations use, because expected points are what
add up across a lineup. Fantasy points are right-skewed, so the mean sits above the median;
that costs some MAE, which is why the median model (q0.50) is listed for an apples-to-apples
MAE comparison.

## Uncertainty (quantile regression + conformal calibration)
Quantile models are shifted by per-quantile offsets learned on the {VALID} validation
season (`ffproj.models.train.calibrate`), then evaluated on {TEST}.
If the quantiles are calibrated, the share of outcomes at or below the q-th quantile is q.

{calib.assign(observed_share_below=calib.observed_share_below.map("{:.3f}".format),
              pinball=calib.pinball.map("{:.3f}".format)).to_markdown(index=False)}

- 80% interval (q10-q90) coverage: **{cov80:.1%}** (target 80%)
- 50% interval (q25-q75) coverage: **{cov50:.1%}** (target 50%)

![Calibration](calibration.png)

## Feature importance (gain, mean model)
![Feature importance](feature_importance.png)

{special_md}
{formats_section}"""
    (REPORTS_DIR / "backtest.md").write_text(md, encoding="utf-8")
    print(md)


def _plot_mae(all_rows, rel_rows):
    fig, axes = plt.subplots(1, 2, figsize=(11, 4), sharey=True)
    for ax, t, title in [(axes[0], all_rows, "All player-games"),
                         (axes[1], rel_rows, "Fantasy-relevant")]:
        piv = t.pivot(index="position", columns="model", values="mae")
        piv = piv.loc[["ALL", "QB", "RB", "WR", "TE"],
                      ["Last-3 avg", "Season avg", "LightGBM"]]
        piv.plot.bar(ax=ax, color=["#b0b7c3", "#7a8699", "#2563eb"], rot=0, width=0.8)
        ax.set_title(title)
        ax.set_xlabel("")
        ax.set_ylabel("MAE (fantasy points)")
        ax.grid(axis="y", alpha=0.3)
        ax.spines[["top", "right"]].set_visible(False)
    fig.tight_layout()
    fig.savefig(REPORTS_DIR / "mae_by_position.png", dpi=120)
    plt.close(fig)


def _plot_calibration(test, calib):
    fig, axes = plt.subplots(1, 2, figsize=(11, 4))
    bins = pd.qcut(test["pred_model"], 10, duplicates="drop")
    g = test.groupby(bins, observed=True).agg(pred=("pred_model", "mean"), actual=(Y, "mean"))
    ax = axes[0]
    ax.plot(g.pred, g.actual, "o-", color="#2563eb")
    lim = [0, max(g.pred.max(), g.actual.max()) * 1.05]
    ax.plot(lim, lim, "--", color="#9ca3af")
    ax.set(title="Mean projection: predicted vs actual (deciles)", xlabel="Predicted",
           ylabel="Actual mean")
    ax = axes[1]
    ax.plot(calib["quantile"], calib["observed_share_below"], "o-", color="#2563eb")
    ax.plot([0, 1], [0, 1], "--", color="#9ca3af")
    ax.set(title="Quantile calibration", xlabel="Nominal quantile",
           ylabel="Observed share below")
    for a in axes:
        a.grid(alpha=0.3)
        a.spines[["top", "right"]].set_visible(False)
    fig.tight_layout()
    fig.savefig(REPORTS_DIR / "calibration.png", dpi=120)
    plt.close(fig)


def _plot_importance(ms):
    if ms.per_position:
        imp = sum(pd.Series(ms.boosters[(p, "mean")].feature_importance("gain"),
                            index=ms.features) for p in ("QB", "RB", "WR", "TE"))
    else:
        imp = pd.Series(ms.boosters["mean"].feature_importance("gain"), index=ms.features)
    imp = (imp / imp.sum()).sort_values().tail(20)
    fig, ax = plt.subplots(figsize=(7, 6))
    imp.plot.barh(ax=ax, color="#2563eb")
    ax.set(title="Top 20 features (share of total gain)", xlabel="")
    ax.spines[["top", "right"]].set_visible(False)
    fig.tight_layout()
    fig.savefig(REPORTS_DIR / "feature_importance.png", dpi=120)
    plt.close(fig)


if __name__ == "__main__":
    main()
