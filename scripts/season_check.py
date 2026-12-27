"""Do the playoff and title odds come true?

One real league gives one champion a year, far too few to check a percentage against. So we
replay made-up leagues through real seasons:

1. Stand at a past week, knowing only what was known then: the model is trained on earlier
   seasons, and rosters, injuries and betting lines stop at that week.
2. Draft leagues of random sizes from those projections, with some randomness so teams differ.
   Everyone starts 0-0. Ask the simulator for every team's odds.
3. Play the rest of the season with the points players really scored. Each week every manager
   starts the best lineup by that week's projections, after picking up free agents for slots
   he can't fill well.

Then: of the teams given a 30% chance, did 30% make it?

The leagues of one season share the same real players and games, so they aren't independent.
The intervals resample whole starting points (season and week), not teams.

Writes reports/season_odds.md and frontend/src/odds.json (for the Accuracy page).

Usage (needs an ingested database and scripts/build_features.py):
    python scripts/season_check.py            # ~15 min
"""

import argparse
import json
from concurrent.futures import ProcessPoolExecutor
from dataclasses import replace

import benchmark
import numpy as np
import pandas as pd

from ffproj.config import POSITIONS, PROJECT_ROOT, REPORTS_DIR, features_path
from ffproj.db.session import get_engine
from ffproj.features.build import feature_columns, special_feature_columns
from ffproj.features.load import Tables, load_tables
from ffproj.models.predict import ProductionModel, project_weeks
from ffproj.models.train import BASE_PARAMS, OFFENSE_PARAMS
from ffproj.simulate.engine import bracket, choose_lineup, playoff_odds
from ffproj.simulate.league import DEFAULT_SLOTS, League, Matchup, Team

SEASONS = (2020, 2021, 2022, 2023, 2024, 2025)
START_WEEKS = (2, 5, 8, 11)
LEAGUES = 30          # per starting point
SIMS = 1500
REG_END = 14
BENCH = {"QB": 1, "RB": 3, "WR": 3, "TE": 1}  # drafted beyond the starters
PICKUP_GAIN = 2.0     # a free agent must project this much better than your starter
TOTAL = {"playoff": "Made the playoffs", "champion": "Won the title"}


# ------------------------------------------------------------------ what was known then
def as_of(t: Tables, season: int, week: int) -> Tables:
    """The tables as they stood before `week`: later rosters, injuries, depth charts, betting
    lines and site projections didn't exist yet. (Later results are never looked at.)"""
    def known(d):
        return None if d is None else d[(d["season"] < season)
                                        | ((d["season"] == season) & (d["week"] <= week))]
    games = t.games.copy()
    later = (games["season"] > season) | ((games["season"] == season) & (games["week"] > week))
    games.loc[later, ["spread_line", "total_line"]] = np.nan
    return replace(t, games=games, roster_weeks=known(t.roster_weeks), charts=known(t.charts),
                   injuries=known(t.injuries), market=None)


def season_books(job: tuple[int, tuple[int, ...]]) -> dict[int, dict[int, pd.DataFrame]]:
    """{starting week: the projections for the rest of that season as we'd have made them}."""
    season, starts = job
    tables, df = load_tables(get_engine()), pd.read_parquet(features_path("ppr"))
    model = ProductionModel(
        benchmark.refit(df, season, list(POSITIONS), feature_columns, "ppr", blend=True,
                        params={**OFFENSE_PARAMS, "num_threads": 4}),
        benchmark.refit(df, season, ["K", "DEF"], special_feature_columns, "special",
                        params={**BASE_PARAMS, "num_threads": 4}))
    return {w: project_weeks(as_of(tables, season, w), season, list(range(w, REG_END + 4)), model)
            for w in starts}


# ------------------------------------------------------------------ made-up leagues
def draft(book: dict[int, pd.DataFrame], n_teams: int, rng: np.random.Generator
          ) -> list[list[str]]:
    """Snake draft by projected points over the rest of the season, compared with the last
    starter at the position. The noise is managers disagreeing."""
    total = pd.concat([d["mean"].astype(float) for d in book.values()], axis=1).sum(axis=1)
    pos = pd.concat([d["position"] for d in book.values()]).groupby(level=0).first()
    need = {p: DEFAULT_SLOTS[p] + BENCH.get(p, 0) for p in DEFAULT_SLOTS if p != "FLEX"}
    value = total * rng.lognormal(0, 0.12, len(total))
    for p in need:
        ranked = value[pos == p].sort_values(ascending=False)
        value[pos == p] -= ranked.iloc[min(len(ranked) - 1, n_teams * DEFAULT_SLOTS[p])]
    left = list(value.sort_values(ascending=False).index)
    rosters = [[] for _ in range(n_teams)]
    for rnd in range(sum(need.values())):
        for t in range(n_teams) if rnd % 2 == 0 else reversed(range(n_teams)):
            have = pd.Series([pos[p] for p in rosters[t]], dtype=object).value_counts()
            pick = next(p for p in left if have.get(pos[p], 0) < need[pos[p]])
            rosters[t].append(pick)
            left.remove(pick)
    return rosters


def make_league(book: dict[int, pd.DataFrame], season: int, rng: np.random.Generator) -> League:
    n = int(rng.choice([8, 10, 12]))
    k = int(rng.choice([4, 6]))
    start = min(book)
    ids = [str(i) for i in range(n)]
    schedule = []
    order = list(rng.permutation(ids))
    for w in range(start, REG_END + 1):  # round robin
        schedule += [Matchup(w, order[i], order[n - 1 - i]) for i in range(n // 2)]
        order = [order[0], order[-1], *order[1:-1]]
    rounds = len(bracket(k))
    return League("replay", season, start, REG_END, k,
                  [Team(i, i, r) for i, r in zip(ids, draft(book, n, rng), strict=True)],
                  schedule, playoff_weeks=list(range(REG_END + 1, REG_END + 1 + rounds)))


# ------------------------------------------------------------------ what really happened
def real_scores(league: League, weekly: dict[int, pd.DataFrame]) -> dict[str, dict[int, float]]:
    """{team: {week: points}} with real results. weekly[w] has that week's players: `position`,
    `mean` (projected before the games) and `fantasy_points`. Managers take turns picking up
    one free agent a week, if he makes their lineup PICKUP_GAIN better."""
    rosters = {t.team_id: list(t.player_ids) for t in league.teams}
    out: dict[str, dict[int, float]] = {t: {} for t in rosters}
    for w in range(league.current_week, max(league.playoff_weeks) + 1):
        proj = weekly[w]
        for t in rosters:
            pick_up(rosters, t, proj, league.slots)
            lineup = choose_lineup(rosters[t], proj, league.slots)
            out[t][w] = float(proj.loc[lineup, "fantasy_points"].sum())
    return out


def pick_up(rosters: dict[str, list[str]], team: str, proj: pd.DataFrame, slots: dict) -> None:
    taken = {p for r in rosters.values() for p in r}
    free = proj[~proj.index.isin(taken)]
    if free.empty:
        return
    best = free.sort_values("mean", ascending=False).groupby("position").head(1)
    mean = proj["mean"].astype(float)

    def points(roster):
        return mean[choose_lineup(roster, proj, slots)].sum()

    mine = rosters[team]
    now = points(mine)
    gain = {p: points([*mine, p]) - now for p in best.index}
    for p in sorted(gain, key=gain.get, reverse=True):
        if gain[p] < PICKUP_GAIN:
            return
        # He takes the place of the least useful player who isn't starting.
        starting = set(choose_lineup([*mine, p], proj, slots))
        bench = [q for q in mine if q not in starting]
        if bench:
            drop = min(bench, key=lambda q: mean.get(q, 0.0))
            rosters[team] = [q for q in mine if q != drop] + [p]
            return


def play_out(league: League, scores: dict[str, dict[int, float]]) -> tuple[set[str], str]:
    """(playoff teams, champion) by the real scores."""
    wins, pf = dict.fromkeys(scores, 0.0), {}
    for m in league.schedule:
        a, b = scores[m.team_a][m.week], scores[m.team_b][m.week]
        wins[m.team_a] += (a > b) + 0.5 * (a == b)
        wins[m.team_b] += (b > a) + 0.5 * (a == b)
    for t in scores:
        pf[t] = sum(v for w, v in scores[t].items() if w <= league.regular_season_weeks)
    seeds = sorted(scores, key=lambda t: (-wins[t], -pf[t]))[:league.playoff_teams]
    winners: list[str] = []
    for week, games in zip(league.playoff_weeks, bracket(league.playoff_teams), strict=True):
        sides = [[winners[int(x[1:])] if isinstance(x, str) else seeds[x - 1] for x in g]
                 for g in games]
        winners = [max(g, key=lambda t: (scores[t][week], -seeds.index(t))) for g in sides]
    return set(seeds), winners[0]


def replay_start(job) -> pd.DataFrame:
    """Every team of LEAGUES made-up leagues from one starting point: odds and results."""
    season, book, weekly, n_leagues, n_sims = job
    rng = np.random.default_rng([season, min(book)])
    rows = []
    for i in range(n_leagues):
        league = make_league(book, season, rng)
        odds = playoff_odds(league, book, n_sims=n_sims, seed=i).set_index("team_id")
        # The same with rosters frozen, to see what allowing for pickups (engine.drift) does.
        frozen = playoff_odds(replace(league, pickups_off=True), book, n_sims=n_sims,
                              seed=i).set_index("team_id")
        scores = real_scores(league, weekly)
        made, champion = play_out(league, scores)
        for t in odds.index:
            left = len(league.sim_weeks)
            rows.append({"season": season, "start": min(book), "league": i,
                         "teams": len(odds), "spots": league.playoff_teams,
                         "p_playoff": odds.at[t, "playoff_prob"], "playoff": t in made,
                         "p_champion": odds.at[t, "champion_prob"], "champion": t == champion,
                         "frozen_playoff": frozen.at[t, "playoff_prob"],
                         "frozen_champion": frozen.at[t, "champion_prob"],
                         "sim_points": odds.at[t, "ros_points_mean"] / left,
                         "points": sum(scores[t][w] for w in league.sim_weeks) / left})
    return pd.DataFrame(rows)


# ------------------------------------------------------------------ report
def bands(d: pd.DataFrame, what: str, edges=(0, .05, .1, .2, .35, .5, .65, .8, 1.001)
          ) -> pd.DataFrame:
    """Teams grouped by their simulated chance: how many, what we said, what happened."""
    b = pd.cut(d[f"p_{what}"], edges, right=False)
    g = d.groupby(b, observed=True)
    out = pd.DataFrame({"teams": g.size(), "we said": g[f"p_{what}"].mean(),
                        "happened": g[what].mean()})
    out.index = [f"{i.left:.0%}-{min(i.right, 1):.0%}" for i in out.index]
    return out.rename_axis("chance")


def slope(d: pd.DataFrame, what: str) -> float:
    """1 = the odds are as spread out as they should be; below 1 = overconfident. The least
    squares slope of what happened on what we said, both less an equal split of the league."""
    even = d["spots"] / d["teams"] if what == "playoff" else 1 / d["teams"]
    x, y = d[f"p_{what}"] - even, d[what] - even
    return float((x * y).sum() / (x * x).sum())


def skill(d: pd.DataFrame, what: str) -> float:
    """Share of the squared error removed, against giving every team the same chance."""
    even = d["spots"] / d["teams"] if what == "playoff" else 1 / d["teams"]
    return float(1 - ((d[f"p_{what}"] - d[what]) ** 2).sum() / ((even - d[what]) ** 2).sum())


def interval(d: pd.DataFrame, stat, n: int = 2000) -> tuple[float, float]:
    """95% interval, resampling starting points."""
    groups = [g for _, g in d.groupby(["season", "start"])]
    rng = np.random.default_rng(0)
    values = [stat(pd.concat([groups[i] for i in rng.integers(0, len(groups), len(groups))]))
              for _ in range(n)]
    return tuple(np.percentile(values, [2.5, 97.5]))


def report(d: pd.DataFrame, resamples: int = 500) -> str:
    leagues = d.groupby(["season", "start", "league"]).ngroups
    out = ["# Do the playoff and title odds come true?", "",
           "Generated by `scripts/season_check.py`.", "",
           f"{leagues} made-up leagues ({len(d)} teams) drafted from what we'd have projected "
           f"at the time, before weeks {', '.join(map(str, sorted(d['start'].unique())))} of "
           f"{', '.join(map(str, sorted(d['season'].unique())))}, then played out with real "
           "results. Managers start their best lineup by projection every week and pick up at "
           "most one free agent.", "",
           "Leagues from the same season share its players, so this is worth far fewer than "
           "that many independent leagues. The intervals allow for it.", "",
           "**How the correction was chosen.** With frozen rosters the odds were too sure of "
           "themselves. Keeping half of each team's edge was picked on 2023-25, then tested once "
           "on 2020-22, where it also beat frozen rosters. The final version, where the edge "
           "fades with time, was fitted on all six seasons, so this report isn't a clean test "
           "of it.", ""]
    for what, title in TOTAL.items():
        lo, hi = interval(d, lambda g, w=what: slope(g, w), resamples)
        t = bands(d, what)
        t[["we said", "happened"]] = t[["we said", "happened"]].map(lambda x: f"{x:.0%}")
        out += [f"## {title}", t.to_markdown(), "",
                f"Slope {slope(d, what):.2f} (95% interval {lo:.2f} to {hi:.2f}): 1 is right, "
                "below 1 means the odds are too sure of themselves. Error removed, compared with "
                f"giving every team the same chance: {skill(d, what):.1%}.", "",
                "If rosters are assumed to stay as they are: slope "
                f"{slope(old := d.assign(**{f'p_{what}': d[f'frozen_{what}']}), what):.2f}, "
                f"error removed {skill(old, what):.1%}.", ""]
    gap = (d["points"] - d["sim_points"]).groupby(d["start"]).mean()
    out += ["## Team scores", "Points a week, real minus simulated, by starting week: "
            + ", ".join(f"week {w}: {g:+.1f}" for w, g in gap.items()) + ".", ""]
    return "\n".join(out)


def for_site(d: pd.DataFrame) -> dict:
    """The playoff table, for the Accuracy page."""
    t = bands(d, "playoff").reset_index()
    return {"seasons": sorted(int(s) for s in d["season"].unique()),
            "leagues": int(d.groupby(["season", "start", "league"]).ngroups),
            "bands": [{"band": r["chance"], "said": round(r["we said"], 2),
                       "did": round(r["happened"], 2)}
                      for _, r in t.iterrows()]}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seasons", type=int, nargs="+", default=list(SEASONS))
    parser.add_argument("--leagues", type=int, default=LEAGUES)
    args = parser.parse_args()
    played = benchmark.blended(get_engine(), args.seasons)
    with ProcessPoolExecutor(3) as pool:
        books = list(pool.map(season_books, [(s, START_WEEKS) for s in args.seasons]))
        jobs = []
        for season, by_start in zip(args.seasons, books, strict=True):
            weekly = {int(w): g.set_index("player_id")[["position", "mean", "fantasy_points"]]
                      for w, g in played[played["season"] == season].groupby("week")}
            jobs += [(season, book, weekly, args.leagues, SIMS) for book in by_start.values()]
    with ProcessPoolExecutor(8) as pool:
        d = pd.concat(pool.map(replay_start, jobs), ignore_index=True)
    REPORTS_DIR.mkdir(exist_ok=True)
    text = report(d)
    (REPORTS_DIR / "season_odds.md").write_text(text, encoding="utf-8")
    (PROJECT_ROOT / "frontend" / "src" / "odds.json").write_text(
        json.dumps(for_site(d), indent=1) + "\n", encoding="utf-8")
    print(text)


if __name__ == "__main__":
    main()
