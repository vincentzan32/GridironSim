"""Compare our projections with Sleeper's and ESPN's, week by week, on past seasons.

For each season the model is trained only on the seasons before it, then scored on exactly
the player-games all three sources projected, with the same scoring rules.

Writes reports/benchmark.md, model_artifacts/backtest.parquet (our blended projections for
the last two seasons, shown on the site for weeks before it was live) and
frontend/src/calibration.json (whether our start/sit percentages come true, for the Accuracy
page).

Usage (needs an ingested database and scripts/build_features.py):
    python scripts/benchmark.py            # ~3 min: fits run in parallel
"""

import argparse
import json
import os
from concurrent.futures import ProcessPoolExecutor
from datetime import date

import lightgbm as lgb
import numpy as np
import pandas as pd
from sqlalchemy import Engine

from ffproj.config import FORMAT_LABELS, POSITIONS, PROJECT_ROOT, REPORTS_DIR, features_path
from ffproj.db.session import get_engine
from ffproj.features.build import feature_columns, special_feature_columns
from ffproj.ingest.market import load_market, match_players
from ffproj.ingest.sleeper_players import load_directory
from ffproj.ingest.weather import past_wind
from ffproj.models import evaluate as ev
from ffproj.models.baselines import season_avg_baseline
from ffproj.models.blend import blend, market_wide
from ffproj.models.pairs import CLOSE, calibration, right_calls
from ffproj.models.train import BASE_PARAMS, OFFENSE_PARAMS, ModelSet, fit_model_set
from ffproj.models.wind import apply_wind

SEASONS = (2023, 2024, 2025, 2026)
SHOWN = SEASONS[-2:]  # seasons kept for the website
# Seasons nobody looked at while building the model or the blend. Tested once, afterwards.
# Don't tune on them, or there is no clean test left.
UNTOUCHED = (2020, 2021, 2022)
KEY = ["player_id", "season", "week"]
Y = "fantasy_points"
SOURCES = {"Our model alone": "own", "Sleeper": "sleeper", "ESPN": "espn",
           "**Ours (blend, what the app shows)**": "mean"}
WORKERS = 4


def walk_forward(job: tuple[str, int]) -> pd.DataFrame:
    """Predictions for one season and format from a model trained on earlier seasons, with
    the production model's settings and tree counts."""
    fmt, season = job
    df = pd.read_parquet(features_path(fmt))
    threads = max(1, (os.cpu_count() or 4) // WORKERS)
    # Kickers and defenses have a model of their own, as in production.
    offense, special = list(POSITIONS), ["K", "DEF"]
    parts = [
        replay(df, season, offense, feature_columns, fmt, blend=True,
               params={**OFFENSE_PARAMS, "num_threads": threads}),
        replay(df, season, special, special_feature_columns, "special",
               params={**BASE_PARAMS, "num_threads": threads})]
    return pd.concat([p for p in parts if not p.empty], ignore_index=True).assign(fmt=fmt)


def typed(df: pd.DataFrame, positions: list[str]) -> pd.DataFrame:
    df = df[df["position"].isin(positions)].copy()
    df["position"] = pd.Categorical(df["position"].astype(str), categories=positions)
    return df


def refit(df: pd.DataFrame, season: int, positions: list[str], columns, model: str,
          **fit) -> ModelSet | None:
    """One production model (`model_artifacts/current/<model>`) refit on the seasons before
    `season`. None if there is nothing to train on."""
    df = typed(df, positions)
    train = df[df["season"] < season]
    model_dir = PROJECT_ROOT / "model_artifacts" / "current" / model
    if train.empty or not (model_dir / "meta.json").exists():
        return None
    meta = json.loads((model_dir / "meta.json").read_text())
    rounds = {k: lgb.Booster(model_file=str(model_dir / f"{k}.txt")).current_iteration()
              for k in meta["keys"]}
    ms = fit_model_set(train, columns(df), False, rounds=rounds, **fit)
    ms.quantile_offsets = meta["quantile_offsets"]
    return ms


def replay(df: pd.DataFrame, season: int, positions: list[str], columns, model: str,
           **fit) -> pd.DataFrame:
    """refit() and its predictions for `season`."""
    df = typed(df, positions)
    test = df[df["season"] == season].copy()
    ms = None if test.empty else refit(df, season, positions, columns, model, **fit)
    if ms is None:
        return pd.DataFrame()
    test["season_avg"] = season_avg_baseline(test)
    test["position"] = test["position"].astype(str)
    return pd.concat([test[[*KEY, "team", "position", Y, "season_avg"]], ms.predict(
        df.loc[test.index])], axis=1)


def add_sources(pred: pd.DataFrame, market: pd.DataFrame, fmt: str, games: pd.DataFrame
                ) -> pd.DataFrame:
    """Blend the model's predictions (kept as `own`) with the sites', attach theirs, and allow
    for the wind that was forecast (`no_wind` keeps the blend without that)."""
    d = pred.merge(market_wide(market, fmt), on=KEY, how="left")
    qcols = ["mean", *[c for c in d if c.startswith("q")]]
    d["own"] = d["mean"]
    d[qcols] = blend(d[qcols], d[["sleeper", "espn"]])
    d["no_wind"] = d["mean"]
    d[qcols] = apply_wind(d[qcols], d, games)
    return d


def with_past_wind(games: pd.DataFrame, seasons) -> pd.DataFrame:
    """Games with the wind forecast from before each one (live forecasts aren't kept for
    seasons before this was added)."""
    wind = pd.concat([past_wind(games, s) for s in seasons])
    return games.assign(wind=games["game_id"].map(wind))


def bootstrap(d: pd.DataFrame, ours: str, theirs: str, n: int = 4000, seed: int = 0) -> dict:
    """95% intervals for (ours - theirs) in RMSE and MAE, resampling whole weeks: players in
    the same week share games, so their errors aren't independent."""
    w = d.assign(a2=(d[Y] - d[ours]) ** 2, b2=(d[Y] - d[theirs]) ** 2,
                 a1=(d[Y] - d[ours]).abs(), b1=(d[Y] - d[theirs]).abs(), n=1.0)
    s = w.groupby(["season", "week"])[["a2", "b2", "a1", "b1", "n"]].sum().to_numpy()
    pick = np.random.default_rng(seed).integers(0, len(s), (n, len(s)))
    t = s[pick].sum(axis=1)
    out = {"rmse": np.sqrt(t[:, 0] / t[:, 4]) - np.sqrt(t[:, 1] / t[:, 4]),
           "mae": (t[:, 2] - t[:, 3]) / t[:, 4]}
    return {k: (float(v.mean()), *np.percentile(v, [2.5, 97.5])) for k, v in out.items()}


def blended(engine: Engine, seasons: list[int] | tuple[int, ...], others: bool = False
            ) -> pd.DataFrame:
    """Walk-forward projections for `seasons`, ours and the blend, in full PPR (`fmt` = "ppr").
    `others` adds the other scoring formats for the seasons shown on the site."""
    players = pd.read_sql("select * from players", engine)
    raw = pd.concat([load_market(s, list(range(1, 19))) for s in seasons])
    market = match_players(raw, players, load_directory())
    jobs = [("ppr", s) for s in seasons]
    if others:
        jobs += [(f, s) for f in FORMAT_LABELS if f != "ppr" for s in seasons if s in SHOWN]
    with ProcessPoolExecutor(WORKERS) as pool:
        preds = pd.concat(pool.map(walk_forward, jobs), ignore_index=True)
    games = with_past_wind(pd.read_sql("select * from games", engine), seasons)
    return pd.concat([add_sources(g, market, f, games) for f, g in preds.groupby("fmt")])


def startable(d: pd.DataFrame) -> pd.DataFrame:
    """The player-games everything is scored on: startable, and projected by all three."""
    return d[ev.relevant_mask(d, "season_avg")].dropna(subset=["sleeper", "espn"])


def start_sit_table(top: pd.DataFrame) -> pd.DataFrame:
    """Share of close start/sit calls each source gets right, by season."""
    cols = {"mean": "**Ours (blend)**", "sleeper": "Sleeper", "espn": "ESPN"}
    rows = []
    for season, g in [*top.groupby("season"), ("All", top)]:
        r = right_calls(g, list(cols), points=Y)
        if r["calls"]:
            rows.append({"season": season, **{n: f"{r['right'][c]:.1%}" for c, n in cols.items()},
                         "close calls": r["calls"]})
    return pd.DataFrame(rows)


def error_table(top: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for season, g in top.groupby("season"):
        for name, col in SOURCES.items():
            rows.append({"season": season, "source": name, "MAE": ev.mae(g[Y], g[col]),
                         "RMSE": ev.rmse(g[Y], g[col]), "Rank corr.": ev.weekly_spearman(g, col),
                         "player-games": len(g)})
    return pd.DataFrame(rows).round({"MAE": 3, "RMSE": 3, "Rank corr.": 3})


def verdicts(top: pd.DataFrame) -> str:
    """Is the blend's lead over each site bigger than chance?"""
    lines = []
    for name, col in (("Sleeper", "sleeper"), ("ESPN", "espn")):
        b = bootstrap(top, "mean", col)
        for metric in ("rmse", "mae"):
            m, lo, hi = b[metric]
            verdict = "better" if hi < 0 else "worse" if lo > 0 else "within noise"
            lines.append(f"- vs {name}, {metric.upper()}: **{m:+.3f}** "
                         f"(95% interval {lo:+.3f} to {hi:+.3f}): {verdict}")
    return "\n".join(lines)


def report(d: pd.DataFrame, cal: pd.DataFrame, untouched: pd.DataFrame) -> str:
    top, clean = startable(d), startable(untouched)
    recent = top[top["season"].isin(SHOWN)]
    by_pos = ev.metrics_table(recent, SOURCES)[["position", "model", "n", "mae", "rmse",
                                                "spearman"]].round(3)
    wind = []
    for season, g in [*top.groupby("season"), ("All", top)]:
        windy = g[g["mean"] != g["no_wind"]]
        if len(windy):
            wind.append({"season": season, "player-games changed": len(windy), **{
                f"{m.__name__.upper()} {when}": round(m(windy[Y], windy[c]), 3)
                for m in (ev.mae, ev.rmse) for c, when in (("no_wind", "before"),
                                                           ("mean", "after"))}})
    cal_text = pd.DataFrame({"we said": cal["said"].map("{:.1%}".format),
                             "it happened": cal["did"].map("{:.1%}".format),
                             "pairs": cal["pairs"]})
    cov = ev.coverage(recent[Y], recent["q0.10"], recent["q0.90"])
    return f"""# Our projections vs Sleeper and ESPN

Generated {date.today():%Y-%m-%d} by `scripts/benchmark.py`. Full PPR.

**How it's scored.** For each season the model is trained only on the seasons before it.
Every source is scored on the same player-games (the ones all three projected), limited to
startable players: the top 16 QB, 36 RB, 48 WR and 16 TE each week by season average. The
sites' projected stat lines are scored with this league's rules. Lower MAE and RMSE are
better; higher rank correlation is better.

{error_table(top).to_markdown(index=False)}

## Is the difference real? ({SHOWN[0]}-{SHOWN[1]}, blend minus site; negative = we're better)
{verdicts(recent)}

The 80% ranges contain the result {cov:.1%} of the time.

## The clean test: {UNTOUCHED[0]}-{UNTOUCHED[-1]}
Features, settings and the blend were chosen while looking at {SEASONS[0]}-{SEASONS[-1]}. Nobody
looked at these three seasons until all of that was fixed, so this is the fairest comparison
here. ({UNTOUCHED[0]}'s model had only two seasons to learn from. The one exception is the wind
correction, whose size comes from 2018-22; without it the blend's RMSE is
{ev.rmse(clean[Y], clean["no_wind"]):.3f} instead of {ev.rmse(clean[Y], clean["mean"]):.3f}.)

{error_table(clean).to_markdown(index=False)}

{verdicts(clean)}

{start_sit_table(clean).to_markdown(index=False)}

Two more corrections looked good on {SEASONS[0]}-{SEASONS[-1]} and were tried here: more points for
teams with a high Vegas total, and fewer against a defense coming off its bye. Neither lowered
the error, so neither is used.

## Start/sit: picking the right player
Every pair of startable players at the same position in the same week whose projections are
within {CLOSE:.0f} points of each other: how often did the one projected higher score more?
(Always guessing would get 50%.)

{start_sit_table(top).to_markdown(index=False)}

**Do our percentages come true?** The same kind of pairs, close or not,
{UNTOUCHED[0]}-{SEASONS[-1]}.
Pairs share players, so these are far fewer independent tests than the last column suggests.

{cal_text.to_markdown(index=False)}

## By position ({SHOWN[0]}-{SHOWN[1]})
{by_pos.to_markdown(index=False)}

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

{pd.DataFrame(wind).to_markdown(index=False)}

## Caveats
- The gains are small, because weekly fantasy scores are mostly luck: no source gets the
  typical error for a startable player much below 6 points.
- The sites' archived numbers are taken to be what they showed before kickoff. They can't be
  checked, and any late edits would favor them (and, through them, the blend).
- The method and features were chosen while looking at {SEASONS[0]}-{SEASONS[-1]}. Only the clean
  test above is free of that.
- Tree counts and range calibration come from the production model, tuned on 2024.
"""


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seasons", type=int, nargs="+", default=list(SEASONS))
    parser.add_argument("--untouched", type=int, nargs="+", default=list(UNTOUCHED))
    args = parser.parse_args()
    d = blended(get_engine(), args.seasons, others=True)
    clean = blended(get_engine(), args.untouched)
    REPORTS_DIR.mkdir(exist_ok=True)
    ppr = d[d["fmt"] == "ppr"]
    every = pd.concat([clean, ppr], ignore_index=True)
    cal = calibration(startable(every), points=Y)
    (REPORTS_DIR / "benchmark.md").write_text(report(ppr, cal, clean), encoding="utf-8")
    seasons = sorted(int(s) for s in every["season"].unique())
    (PROJECT_ROOT / "frontend" / "src" / "calibration.json").write_text(json.dumps(
        {"seasons": seasons, "bands": cal.round(4).to_dict(orient="records")}, indent=1) + "\n",
        encoding="utf-8")
    shown = d[d["season"].isin(SHOWN)].rename(
        columns={"fmt": "scoring", "q0.10": "q10", "q0.90": "q90"})
    shown[[*KEY, "scoring", "mean", "q10", "q90"]].round(2).to_parquet(
        PROJECT_ROOT / "model_artifacts" / "backtest.parquet", index=False)
    print((REPORTS_DIR / "benchmark.md").read_text(encoding="utf-8"))


if __name__ == "__main__":
    main()
