"""Test the in-game rule of simulate/live.py on real play-by-play. Writes reports/live.md.

At several points in every game: points so far + projection x time left, against what the
player really finished with. The power of the time left that the range shrinks with
(live.SPREAD_POWER) was chosen on 2025 and checked on 2026.

Usage: python scripts/live_check.py
"""

import nflreadpy as nfl
import numpy as np
import pandas as pd

from ffproj.config import PROJECT_ROOT
from ffproj.simulate.live import SPREAD_POWER

SEASONS = (2025, 2026)
LEFT = (0.75, 0.5, 0.25, 0.125)  # shares of the game still to play
MIN_PROJ = 6.0                   # players somebody might start
LINEUP = 8                       # players per made-up lineup
Z80 = 2.563                      # width of a normal 80% range, in standard deviations
COLUMNS = ["season", "week", "season_type", "qtr", "game_seconds_remaining", "passer_player_id",
           "receiver_player_id", "rusher_player_id", "passing_yards", "receiving_yards",
           "rushing_yards", "complete_pass", "interception", "fumble_lost",
           "fumbled_1_player_id", "td_player_id", "pass_touchdown", "two_point_conv_result"]


def scoring_plays(pbp: pd.DataFrame) -> pd.DataFrame:
    """One row per player and play: season, week, player_id, seconds left, full-PPR points."""
    p = pbp[pbp["season_type"] == "REG"]
    n = p[["passing_yards", "receiving_yards", "rushing_yards", "complete_pass", "interception",
           "fumble_lost", "pass_touchdown"]].fillna(0)
    two = p["two_point_conv_result"].eq("success")

    def scored(role):
        return 6.0 * (p["td_player_id"].notna() & (p["td_player_id"] == p[role]))

    parts = [
        ("passer_player_id", ~two, 0.04 * n["passing_yards"] + 4 * n["pass_touchdown"]
         - n["interception"]),
        ("receiver_player_id", ~two & (n["complete_pass"] == 1),
         1 + 0.1 * n["receiving_yards"] + scored("receiver_player_id")),
        ("rusher_player_id", ~two, 0.1 * n["rushing_yards"] + scored("rusher_player_id")),
        ("fumbled_1_player_id", n["fumble_lost"] == 1, -2.0 * n["fumble_lost"]),
        *((role, two, 2.0 * two) for role in
          ("passer_player_id", "receiver_player_id", "rusher_player_id"))]
    out = []
    for role, when, points in parts:
        keep = when & p[role].notna()
        out.append(pd.DataFrame({
            "season": p.loc[keep, "season"], "week": p.loc[keep, "week"],
            "player_id": p.loc[keep, role], "points": points[keep],
            "seconds": p["game_seconds_remaining"].where(p["qtr"] <= 4, 0)[keep]}))
    return pd.concat(out, ignore_index=True)


def snapshots(plays: pd.DataFrame, proj: pd.DataFrame) -> pd.DataFrame:
    """One row per player-game and share of the game left: points so far and still to come.
    `proj` has season, week, player_id, mean, q10, q90."""
    key = ["season", "week", "player_id"]
    final = plays.groupby(key)["points"].sum().rename("final").reset_index()
    base = proj[proj["mean"] >= MIN_PROJ].merge(final, on=key)
    out = []
    for left in LEFT:
        now = (plays[plays["seconds"] >= left * 3600].groupby(key)["points"].sum()
               .rename("now").reset_index())
        d = base.merge(now, on=key, how="left").fillna({"now": 0.0})
        out.append(d.assign(left=left, to_come=d["final"] - d["now"]))
    return pd.concat(out, ignore_index=True)


def coverage(d: pd.DataFrame, power: float, seed: int = 0) -> pd.Series:
    """How the rule did at one share of the game left: for players, then for the summed points
    of random lineups from the same week."""
    left = d["left"].iloc[0]
    miss = d["to_come"] - left * d["mean"]
    sd = left ** power * (d["q90"] - d["q10"]) / Z80
    shuffled = d.assign(miss=miss, var=sd ** 2).sample(frac=1, random_state=seed)
    shuffled["team"] = shuffled.groupby(["season", "week"]).cumcount() // LINEUP
    teams = shuffled.groupby(["season", "week", "team"]).agg(
        miss=("miss", "sum"), var=("var", "sum"), n=("miss", "size")).query("n == @LINEUP")
    inside = teams["miss"].abs() <= Z80 / 2 * np.sqrt(teams["var"])
    early = d["now"] - (1 - left) * d["mean"]  # ahead of (or behind) his projection so far
    return pd.Series({
        "player-games": len(d), "average miss": miss.mean(), "real spread": miss.std(),
        "our spread": np.sqrt((sd ** 2).mean()),
        "carry-over of a hot start": np.polyfit(early, miss, 1)[0],
        "lineup totals inside 80% range": inside.mean()})


def table(rows: pd.DataFrame, power: float) -> pd.DataFrame:
    t = pd.DataFrame([coverage(d, power).rename(left) for left, d in
                      rows.groupby("left", sort=False)])
    t["player-games"] = t["player-games"].astype(int)
    t.insert(0, "game left", [f"{x:.1%}" for x in t.index])
    share = t["lineup totals inside 80% range"]
    return t.round(2).assign(**{"lineup totals inside 80% range": share.map("{:.1%}".format)})


def main() -> None:
    pbp = nfl.load_pbp(list(SEASONS)).select(COLUMNS).to_pandas()
    proj = pd.read_parquet(PROJECT_ROOT / "model_artifacts" / "backtest.parquet")
    rows = snapshots(scoring_plays(pbp), proj[proj["scoring"] == "ppr"])
    parts = []
    for season in SEASONS:
        d = rows[rows["season"] == season]
        for power in dict.fromkeys((0.5, SPREAD_POWER)):
            parts.append(f"### {season}, range x (time left)^{power}\n\n"
                         + table(d, power).to_markdown(index=False))
    report = f"""# Do the live projections hold up?

Generated by `scripts/live_check.py` from play-by-play. Players projected for {MIN_PROJ:.0f}+
points in full PPR, frozen with 75%, 50%, 25% and 12.5% of the game left.

**The rule** (`src/ffproj/simulate/live.py`): expected final = points so far + projection x
share of the game left. The range shrinks with the share left to the power {SPREAD_POWER}.

- **Average miss** is what was really still to come minus what we expected. Near 0 is good.
- **Carry-over of a hot start:** extra points still to come per point a player is ahead of his
  projection. Near 0 means a hot start says little about the rest of the game, so simply
  adding what he has is right.
- **Lineup totals:** random lineups of {LINEUP} players from the same week. 80% should land inside.
- A square root (power 0.5) is what independent plays would give. Real scoring is a little
  wilder late in games. {SPREAD_POWER} was chosen on {SEASONS[0]}; {SEASONS[1]} is the test.

{chr(10).join(p + chr(10) for p in parts)}
Kickers and defenses aren't covered, and neither is a game's score or a player leaving hurt.
"""
    out = PROJECT_ROOT / "reports" / "live.md"
    out.write_text(report, encoding="utf-8")
    print(report)


if __name__ == "__main__":
    main()
