"""Season review: what already happened in a league, week by week.

Three questions a record can't answer:
- Luck: how many games would a team have won against an average opponent each week? (All-play:
  compare its score with every other team's score that week.)
- Lineups: how many points did the manager start, how many did the best possible lineup have,
  and how many would the lineup picked by our projections have scored?
- Win chances: before kickoff, how likely was each result by our projections?
"""

from dataclasses import dataclass, field
from math import erf, inf, sqrt

import pandas as pd

from ffproj.simulate.engine import assign_slots

Z80 = 2.5631  # standard deviations between a normal distribution's 10th and 90th percentiles


@dataclass
class TeamWeek:
    """One team's finished week. `players` is every rostered player's points; it and
    `starters` are empty when the platform only gives us the team's score."""
    week: int
    team_id: str
    opponent: str | None
    points: float
    starters: list[str] = field(default_factory=list)
    players: dict[str, float] = field(default_factory=dict)


def lineup_points(tw: TeamWeek, rank: dict[str, float], position: dict[str, str],
                  slots: dict) -> float:
    """Points scored by the lineup that starts the best players by `rank`."""
    picked = assign_slots([(rank[p], position[p], p) for p in tw.players
                           if p in rank and p in position], slots)
    return sum(tw.players[p] for _, p in picked)


def win_chance(a: list[tuple], b: list[tuple]) -> float:
    """P(lineup a outscores lineup b) from each starter's (mean, low, high), treating a
    team's total as a normal distribution (a sum of nine players is close to one)."""
    mean = sum(m for m, _, _ in a) - sum(m for m, _, _ in b)
    var = sum(((hi - lo) / Z80) ** 2 for _, lo, hi in a + b)
    if var == 0:
        return 0.5
    return 0.5 * (1 + erf(mean / sqrt(2 * var)))


def season_review(weeks: list[TeamWeek], projections: pd.DataFrame, position: dict[str, str],
                  slots: dict) -> dict:
    """{"teams": {team_id: summary}, "chances": how often favorites won}.

    `projections` has player_id, week, ours, low, high: what we projected before each game.
    A player who didn't play has none. If the manager started him anyway, our lineup does
    too: we may well have made the same mistake, and shouldn't get credit for hindsight.
    """
    proj = {w: {r.player_id: (r.ours, r.low, r.high) for r in g.itertuples()}
            for w, g in projections.dropna(subset=["ours", "low", "high"]).groupby("week")}
    by_week: dict[int, dict[str, TeamWeek]] = {}
    for tw in weeks:
        by_week.setdefault(tw.week, {})[tw.team_id] = tw

    teams: dict[str, dict] = {}
    chances = []
    for w, played in sorted(by_week.items()):
        known = proj.get(w, {})
        for t, tw in sorted(played.items()):
            others = [o.points for o in played.values() if o.team_id != t]
            beaten = sum((tw.points > o) + 0.5 * (tw.points == o) for o in others)
            opp = played.get(tw.opponent)
            row = {
                "week": w, "points": tw.points, "opponent": tw.opponent,
                "opponent_points": opp.points if opp else None,
                "result": None if opp is None else
                1.0 if tw.points > opp.points else 0.5 if tw.points == opp.points else 0.0,
                "all_play": beaten / len(others) if others else None,
                "started": None, "best": None, "ours": None, "win_prob": None,
            }
            if tw.starters:
                row["started"] = sum(tw.players.get(p, 0.0) for p in tw.starters)
                row["best"] = lineup_points(tw, tw.players, position, slots)
                if known:
                    rank = ({p: known[p][0] for p in tw.players if p in known}
                            | {p: inf for p in tw.starters if p not in known})
                    row["ours"] = lineup_points(tw, rank, position, slots)
                if known and opp and opp.starters:
                    row["win_prob"] = win_chance([known[p] for p in tw.starters if p in known],
                                                 [known[p] for p in opp.starters if p in known])
                    if t < tw.opponent:  # each game once
                        chances.append((row["win_prob"], row["result"]))
            teams.setdefault(t, []).append(row)
    return {"teams": {t: _summary(rows) for t, rows in teams.items()},
            "chances": _chances(chances)}


def _summary(rows: list[dict]) -> dict:
    games = [r for r in rows if r["result"] is not None]
    wins = sum(r["result"] for r in games)
    expected = sum(r["all_play"] for r in games if r["all_play"] is not None)
    lineups = [r for r in rows if r["ours"] is not None]

    def total(key, among=rows):
        return sum(r[key] for r in among)
    return {
        "wins": sum(r["result"] == 1 for r in games),
        "losses": sum(r["result"] == 0 for r in games),
        "ties": sum(r["result"] == 0.5 for r in games),
        "points": total("points"), "expected_wins": expected, "luck": wins - expected,
        # Over the weeks we have projections for, so the three totals compare fairly.
        "lineup_weeks": len(lineups),
        "started": total("started", lineups), "best": total("best", lineups),
        "ours": total("ours", lineups), "weeks": rows,
    }


def _chances(games: list[tuple[float, float]]) -> dict | None:
    """How the pre-game win chances did: favorites' average chance vs how often they won,
    and the Brier score (mean squared error; always saying 50% scores 0.25)."""
    if not games:
        return None
    fav = [(p, r) if p >= 0.5 else (1 - p, 1 - r) for p, r in games]
    return {"games": len(fav), "favorite_chance": sum(p for p, _ in fav) / len(fav),
            "favorite_won": sum(r for _, r in fav) / len(fav),
            "brier": sum((p - r) ** 2 for p, r in fav) / len(fav)}
