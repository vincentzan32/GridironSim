"""Take points off passing-game projections, and kickers, in a windy forecast.

The size comes from 2018-22, comparing players with their own season averages: per mph of wind
above 8, quarterbacks scored about 0.18 fewer points, receivers 0.11, tight ends 0.12 and
kickers 0.06. Running backs and defenses showed nothing clear. Those numbers, rounded, were then
tried on 2023-26, on top of the average of all three projections and with the wind that had
been *forecast*: the average miss got smaller in every season (reports/benchmark.md).
"""

import pandas as pd

COST = {"QB": 0.2, "WR": 0.1, "TE": 0.1, "K": 0.08}  # points per mph
CALM = 8.0        # mph: below this nothing changes
STRONGEST = 20.0  # beyond this there are too few games to say more


def team_wind(games: pd.DataFrame) -> pd.Series:
    """Forecast wind for each (season, week, team); regular season, known forecasts only."""
    if "wind" not in games:
        return pd.Series(dtype=float)
    g = games[games["wind"].notna() & (games["game_type"] == "REG")]
    sides = [g[["season", "week", side, "wind"]].rename(columns={side: "team"})
             for side in ("home_team", "away_team")]
    return pd.concat(sides).set_index(["season", "week", "team"])["wind"].astype(float)


def points_lost(position: pd.Series, wind: pd.Series) -> pd.Series:
    """Points to take off each projection (0 without a forecast)."""
    over = wind.astype(float).clip(upper=STRONGEST).sub(CALM).clip(lower=0).fillna(0.0)
    return position.astype(str).map(COST).fillna(0.0) * over


def apply_wind(preds: pd.DataFrame, rows: pd.DataFrame, games: pd.DataFrame) -> pd.DataFrame:
    """`preds` (mean and quantiles) with the whole distribution moved down by points_lost.
    `rows` has the same index and says who plays: position, season, week, team."""
    wind = team_wind(games)
    if wind.empty or preds.empty:
        return preds
    who = rows.loc[preds.index]
    keys = pd.MultiIndex.from_frame(who[["season", "week", "team"]])
    lost = points_lost(who["position"], pd.Series(wind.reindex(keys).to_numpy(), who.index))
    return preds.astype(float).sub(lost, axis=0)
