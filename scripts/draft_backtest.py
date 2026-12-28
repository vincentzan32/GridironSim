"""Backtest the draft advice on past seasons and write reports/draft.md.

Every seat of each past draft is replayed three ways: with the new advice, with the logic it
replaced, and by ADP while filling the roster. The other teams draft by ADP plus noise.
Projections use only earlier seasons and that year's ADP. Teams are scored by the best lineup
they could field each week (weeks 1-17). The engine is the site's own TypeScript, run by Node.

League settings (lineup, bench, scoring) come from the configured league, another one with
--league, or frontend/src/draftConfig.json when there is none.

Usage: python scripts/draft_backtest.py [--league KEY] [--teams 8 12] [--repeats 10]
       python scripts/draft_backtest.py --tune      # other weights, 2022-2024 only
"""

import argparse
import json
import os
import subprocess
import tempfile
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd

from ffproj.config import PROJECT_ROOT, REPORTS_DIR, SCORING_FORMATS
from ffproj.custom import split_format
from ffproj.db.session import get_engine
from ffproj.ingest.league import LeagueError, default_league_key, fetch_league
from ffproj.models.draft import ADP_HISTORY, RankCurve, draft_frame, season_totals

CONFIG = Path(__file__).resolve().parents[1] / "frontend" / "src" / "draftConfig.json"
TUNE = range(2022, 2025)  # weights are chosen on these
TEST = 2025  # held out
PARTIAL = 2026  # still being played when this was written: reported, never used to choose
SHARDS = min(8, os.cpu_count() or 1)
WEEKS = 17
MODES = {"new": "new logic", "old": "old logic", "adp": "ADP baseline"}
# --tune changes one weight at a time from the shipped ones. A few coarse values: three
# seasons can't tell finer ones apart.
GRID = {"wait": [0.8, 0.9, 1.0], "bust": [0.0, 0.2, 0.4], "upside": [0.0, 0.5, 1.0],
        "risk": [0.0, 1.0]}


def league_settings(key: str | None, players: pd.DataFrame) -> dict:
    """Lineup, bench and scoring from a league, or the config file's defaults."""
    defaults = json.loads(CONFIG.read_text(encoding="utf-8"))["league"]
    key = key or default_league_key()
    if key:
        try:
            lg, _ = fetch_league(players, key=key)
            return {"source": "the connected league", "slots": dict(Counter(lg.starter_slots)),
                    "bench": lg.bench_slots or defaults["bench"], "teams": len(lg.teams),
                    "scoring": split_format(lg.scoring_format)[0]}
        except (LeagueError, RuntimeError) as e:
            print(f"league {key} didn't load ({e}): using the config file's settings")
    return {"source": "draftConfig.json", **defaults}


def seasons_input(frame: pd.DataFrame, weeks: pd.DataFrame, seasons: list[int], fmt: str) -> dict:
    """Each season's draft pool, projected by a curve fit on the seasons before it, and what
    its players scored each week (null = didn't play)."""
    out = {}
    for season in seasons:
        past, now = frame[frame["season"] < season], frame[frame["season"] == season]
        p = pd.concat([now.drop(columns="points"),
                       RankCurve().fit(past.dropna(subset=["points"])).predict(now)], axis=1)
        pool = p[["player_id", "name", "position", "team", "adp", "points", "low", "high", "age",
                  "last_games"]].astype(object)
        real = weeks[(weeks["season"] == season) & weeks["player_id"].isin(p["player_id"])]
        pts = real["fantasy_points_ppr"] - (1 - SCORING_FORMATS[fmt]) * real["receptions"].fillna(0)
        table = real.assign(points=pts).pivot_table(index="player_id", columns="week",
                                                    values="points")
        table = table.reindex(columns=range(1, WEEKS + 1)).astype(object)
        table = table.where(table.notna(), None)
        out[str(season)] = {"pool": pool.where(pool.notna(), None).to_dict(orient="records"),
                            "weeks": {i: list(r) for i, r in zip(table.index, table.to_numpy(),
                                                                 strict=True)}}
    return out


def replay(data: dict) -> pd.DataFrame:
    """Run the drafts in parallel Node processes: one row per draft and mode."""
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "input.json"
        path.write_text(json.dumps(data), encoding="utf-8")

        def shard(i: int) -> list[dict]:
            out = subprocess.run(["node", "scripts/draft-backtest.ts", str(path), str(i),
                                  str(SHARDS)], check=True, text=True, capture_output=True,
                                 cwd=PROJECT_ROOT / "frontend").stdout
            return [json.loads(line) for line in out.splitlines()]

        with ThreadPoolExecutor(SHARDS) as pool:
            return pd.DataFrame([r for rows in pool.map(shard, range(SHARDS)) for r in rows])


def interval(x: pd.Series) -> str:
    """Mean and 95% confidence interval over simulated drafts."""
    half = 1.96 * x.std(ddof=1) / np.sqrt(len(x)) if len(x) > 1 else float("nan")
    return f"{x.mean():+.0f} ± {half:.0f}"


def compare(runs: pd.DataFrame, by: str) -> pd.DataFrame:
    """Per league size, period and mode: points, spread, and the same seat against ADP."""
    seat = ["season", "teams", "slot", "rep"]
    base = runs[runs["mode"] == "adp"].set_index(seat)[["strict", "streamed"]]
    r = runs.join(base, on=seat, rsuffix="_adp")
    r["gain"], r["gain2"] = r["strict"] - r["strict_adp"], r["streamed"] - r["streamed_adp"]
    rows = []
    for (teams, period, mode), g in r.groupby(["teams", by, "mode"], sort=False):
        win = (g["gain"] > 0).mean()
        half = 1.96 * np.sqrt(win * (1 - win) / len(g))
        own = mode == "adp"
        rows.append({"league": f"{teams} teams", "seasons": period, "logic": MODES[mode],
                     "drafts": len(g), "points": f"{g['strict'].mean():.0f}",
                     "spread (SD)": f"{g['strict'].std():.0f}",
                     "vs ADP": "" if own else interval(g["gain"]),
                     "beats ADP": "" if own else f"{win:.0%} ± {half:.0%}",
                     "vs ADP, with pickups": "" if own else interval(g["gain2"]),
                     "avg finish": f"{g['rank'].mean():.1f}",
                     "QB/RB/WR/TE": "/".join(f"{g[p].mean():.1f}" for p in
                                             ("QB", "RB", "WR", "TE"))})
    return pd.DataFrame(rows)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--league", help='e.g. "sleeper:<id>"; default: the configured league')
    parser.add_argument("--teams", type=int, nargs="+",
                        help="league sizes (default: the league's own, 8 and 12)")
    parser.add_argument("--repeats", type=int, default=10, help="drafts per seat and season")
    parser.add_argument("--tune", action="store_true", help="try other weights on 2022-2024")
    args = parser.parse_args()
    engine = get_engine()
    weeks = pd.read_sql("select player_id, season, week, season_type, receptions, "
                        "fantasy_points_ppr from player_weeks where season_type = 'REG'", engine)
    players = pd.read_sql("select * from players", engine)
    s = league_settings(args.league, players)
    fmt = s["scoring"]
    adp = pd.read_csv(ADP_HISTORY, dtype={"sleeper_id": str})
    frame = draft_frame(adp, season_totals(weeks, fmt), players, fmt)
    seasons = [y for y in ([*TUNE] if args.tune else [*TUNE, TEST, PARTIAL])
               if y in set(frame["season"]) and y in set(weeks["season"])]
    sizes = args.teams or sorted({8, 12, s["teams"]})  # the league's own size is always there
    data = {"slots": s["slots"], "bench": s["bench"], "teams": sizes,
            "repeats": args.repeats, "modes": list(MODES), "weights": {},
            "seasons": seasons_input(frame, weeks, seasons, fmt)}
    if args.tune:
        return tune(data)
    write_report(replay(data), s, data)


def tune(data: dict) -> None:
    """Average gain over ADP for each set of weights, on the tuning seasons."""
    seat = ["season", "teams", "slot", "rep"]
    base = replay({**data, "modes": ["adp"]}).set_index(seat)
    shipped = json.loads(CONFIG.read_text(encoding="utf-8"))["weights"]
    tries = [shipped] + [{**shipped, k: v} for k, vs in GRID.items() for v in vs
                         if v != shipped[k]]
    rows = []
    for w in tries:
        got = replay({**data, "modes": ["new"], "weights": w}).set_index(seat)
        gain, gain2 = got["strict"] - base["strict"], got["streamed"] - base["streamed"]
        by = gain2.groupby(["season", "teams"]).mean()
        rows.append({**w, "strict": gain.mean(), "with pickups": gain2.mean(),
                     "worst": by.min(), "QB": got["QB"].mean(), "RB": got["RB"].mean(),
                     "WR": got["WR"].mean(), "TE": got["TE"].mean()})
        print(json.dumps({k: round(float(v), 2) for k, v in rows[-1].items()}), flush=True)
    print(pd.DataFrame(rows).sort_values("with pickups", ascending=False).head(10).round(1))


def write_report(runs: pd.DataFrame, s: dict, data: dict) -> None:
    names = {TEST: f"{TEST} (held out)", PARTIAL: f"{PARTIAL} (unfinished)"}
    runs["period"] = runs["season"].map(names).fillna(f"{TUNE[0]}-{TUNE[-1]} (tuning)")
    runs["order"] = runs["mode"].map(list(MODES).index)
    runs = runs.sort_values(["teams", "season", "order"])
    lineup = ", ".join(f"{n} {k}" for k, n in s["slots"].items())
    (REPORTS_DIR / "draft.md").write_text(f"""# Does the draft advice work?

Generated by `python scripts/draft_backtest.py`. Settings from {s['source']}: {lineup},
{s['bench']} bench, {s['scoring']} scoring.

Every seat drafts {data['repeats']} times per season with fixed seeds, against teams that
draft by ADP with noise. A team's points are its best possible lineup each week, weeks 1-17.
"With pickups" also lets a slot nobody could fill use an undrafted player.

{compare(runs, "period").to_markdown(index=False)}

## Season by season
{compare(runs, "season")[["league", "seasons", "logic", "points", "vs ADP", "beats ADP"]]
 .to_markdown(index=False)}

## Read this before trusting it
- The ± only covers the luck of simulated drafts. Every draft in a season shares the same
  breakouts and injuries, so one season is closer to one data point than to hundreds.
- Weights were chosen on {TUNE[0]}-{TUNE[-1]} only. {TEST} was held out, but earlier versions of
  this app were checked on it, so it isn't a perfectly clean test.
- {PARTIAL} was still being played and played no part in choosing anything.
- Opponents are simulated. Best possible lineups are only known afterwards.
- Projections come from ADP alone: Sleeper's old season projections were edited after the
  seasons began, so using them would leak results. ADP itself carries no date.
""", encoding="utf-8")
    print((REPORTS_DIR / "draft.md").read_text(encoding="utf-8"))


if __name__ == "__main__":
    main()
