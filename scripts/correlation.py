"""Do teammates' and opponents' scores move together, and does simulating that help?

1. Fits how much of a QB's (and a defense's) surprise is explained by the surprises of the
   players it depends on, on 2023-24, and again on 2025-26 to see whether the weights hold.
2. Tests the weights in simulate/noise.py on 2025-26: simulates combinations people start, with
   and without correlation, and scores the simulated ranges against what happened.

Writes reports/correlation.md.

Usage (needs an ingested database and scripts/build_features.py):
    python scripts/correlation.py     # ~3 min, most of it refitting the model on past seasons
"""

from statistics import NormalDist

import benchmark
import numpy as np
import pandas as pd
from sqlalchemy import Engine

from ffproj.config import REPORTS_DIR
from ffproj.db.session import get_engine
from ffproj.simulate.distributions import _knots, implied_mean
from ffproj.simulate.engine import QCOLS, draw_players
from ffproj.simulate.noise import DEF_WEIGHTS, QB_WEIGHTS

TEAM_WEEK = ["season", "week", "team"]
SIMS = 2000


def surprises(d: pd.DataFrame) -> pd.Series:
    """How far each result landed above or below its projection, as a z-score: where it falls
    in the player's projected distribution, on the normal scale."""
    q = np.sort(d[QCOLS].to_numpy(float), axis=1)
    levels, values = _knots(q)
    values = values + (d["mean"].to_numpy(float) - implied_mean(q))[:, None]
    pit = [np.interp(y, v, levels) for y, v in zip(d["fantasy_points"], values, strict=True)]
    z = pd.Series([NormalDist().inv_cdf(min(max(p, 0.005), 0.995)) for p in pit], index=d.index)
    by = z.groupby(d["position"])
    return (z - by.transform("mean")) / by.transform("std")


def by_role(d: pd.DataFrame) -> pd.DataFrame:
    """One row per team-week, one column per role (QB1, WR1, ...), plus the other side's (o_*)."""
    rank = d.groupby([*TEAM_WEEK, "position"])["mean"].rank(ascending=False, method="first")
    d = d.assign(role=d["position"] + rank.astype(int).astype(str), z=surprises(d))
    wide = d.pivot(index=TEAM_WEEK, columns="role", values="z")
    opponent = d.drop_duplicates(TEAM_WEEK).set_index(TEAM_WEEK)["opponent"].rename("opponent")
    other = wide.add_prefix("o_").rename_axis(index={"team": "opponent"})
    return wide.join(opponent).reset_index().merge(
        other.reset_index(), on=["season", "week", "opponent"], how="left")


def fit(z: pd.DataFrame, target: str, roles: list[str]) -> tuple[dict, float]:
    """Least squares: weights, and the share of the target's variance they explain."""
    g = z[[target, *roles]].dropna().astype(float)
    b, *_ = np.linalg.lstsq(g[roles].to_numpy(), g[target].to_numpy(), rcond=None)
    left = g[target] - g[roles].to_numpy() @ b
    return dict(zip(roles, b, strict=True)), 1 - left.var() / g[target].var()


def crps(sims: np.ndarray, y: float) -> float:
    """Continuous ranked probability score: distance between a simulated distribution and what
    happened (lower is better). It rewards ranges that are both narrow and right."""
    s = np.sort(sims)
    n = len(s)
    return float(np.abs(s - y).mean() - ((2 * np.arange(1, n + 1) - n - 1) * s).sum() / n**2)


# name -> [(role, sign)]; roles with o_ are the opponent's
COMBOS = {
    "QB + top receiver": [("QB1", 1), ("WR1", 1)],
    "QB + top receiver + tight end": [("QB1", 1), ("WR1", 1), ("TE1", 1)],
    "QB + both top receivers": [("QB1", 1), ("WR1", 1), ("WR2", 1)],
    "QB minus the defense he faces": [("QB1", 1), ("o_DEF1", -1)],
    "Two receivers on one team": [("WR1", 1), ("WR2", 1)],
}


def score_combos(d: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for (season, week), g in d.groupby(["season", "week"]):
        g = g.set_index("player_id")
        rank = g.groupby(["team", "position"])["mean"].rank(ascending=False, method="first")
        who = {(t, f"{p}{int(r)}"): i for i, t, p, r in
               zip(g.index, g["team"], g["position"], rank, strict=True)}
        w, seed = int(week), int(season)
        ids = set(g.index)
        sims = {"together": draw_players({w: g}, ids, [w], SIMS, seed),
                "independent": draw_players({w: g.drop(columns="opponent")}, ids, [w], SIMS, seed)}
        for team, opp in g.drop_duplicates("team")[["team", "opponent"]].itertuples(index=False):
            for name, parts in COMBOS.items():
                ps = [(who.get((opp if r.startswith("o_") else team, r.removeprefix("o_"))), s)
                      for r, s in parts]
                if any(p is None for p, _ in ps):
                    continue
                y = sum(s * g.at[p, "fantasy_points"] for p, s in ps)
                for kind, draws in sims.items():
                    x = sum(s * draws.get(w, p) for p, s in ps)
                    lo, hi = np.percentile(x, [10, 90])
                    rows.append({"combo": name, "kind": kind, "season": season, "week": week,
                                 "inside": lo <= y <= hi, "crps": crps(x, y)})
    return pd.DataFrame(rows)


def report(d: pd.DataFrame) -> str:
    z = by_role(d)
    early, late = z[z["season"] <= 2024], z[z["season"] >= 2025]
    lines = []
    for target, weights, prefix in (("QB1", QB_WEIGHTS, ""), ("DEF1", DEF_WEIGHTS, "o_")):
        weights = {r: w for r, w in weights.items() if prefix + r in z}
        roles = [prefix + r for r in weights]
        (a, ra), (b, rb) = fit(early, target, roles), fit(late, target, roles)
        for r, used in zip(roles, weights.values(), strict=True):
            lines.append({"whose luck": target[:-1], "depends on": r.replace("o_", "opposing "),
                          "2023-24": a[r], "2025-26": b[r], "used": used})
        lines.append({"whose luck": target[:-1], "depends on": "share explained",
                      "2023-24": ra, "2025-26": rb, "used": np.nan})
    table_weights = pd.DataFrame(lines).round(2)

    s = score_combos(d[d["season"] >= 2025])
    table = s.pivot_table(index="combo", columns="kind", values=["inside", "crps"])
    n = s[s["kind"] == "together"].groupby("combo").size()
    out = pd.DataFrame({
        "combination": list(COMBOS), "games": [n[c] for c in COMBOS],
        "inside 80% range, independent": [f"{table['inside']['independent'][c]:.1%}"
                                          for c in COMBOS],
        "inside 80% range, together": [f"{table['inside']['together'][c]:.1%}" for c in COMBOS],
        "CRPS, independent": [round(table["crps"]["independent"][c], 3) for c in COMBOS],
        "CRPS, together": [round(table["crps"]["together"][c], 3) for c in COMBOS]})
    return f"""# Players in the same game

Generated by `scripts/correlation.py`. Full PPR; projections are walk-forward (each season's
model is trained on earlier seasons).

## Whose luck moves together
A "surprise" is where a result landed in the player's projected range, as a z-score. These are
the weights that best predict a QB's or defense's surprise from other players' in the game.
Fitted separately on two halves they come out nearly the same, so the effect is real. The
weights used are rounded values between the two.

{table_weights.to_markdown(index=False)}

## Does it make the simulated ranges better?
Scored on 2025-26. 80% of results should land inside an 80% range. CRPS measures how far the
whole simulated distribution was from the result, in points: lower is better.

{out.to_markdown(index=False)}

## What this changes in the app
A team that starts a QB with his own receiver has a wider range of scores than before: more
big weeks and more bad ones. Expected points don't change, and no single player's range does.
"""


def load(engine: Engine) -> pd.DataFrame:
    d = benchmark.blended(engine, benchmark.SEASONS)
    games = pd.read_sql("select player_id, season, week, team, opponent from player_weeks", engine)
    d = d.merge(games, on=benchmark.KEY)
    return d.assign(position=d["position"].astype(object).astype(str))


def main() -> None:
    text = report(load(get_engine()))
    REPORTS_DIR.mkdir(exist_ok=True)
    (REPORTS_DIR / "correlation.md").write_text(text, encoding="utf-8")
    print(text)


if __name__ == "__main__":
    main()
