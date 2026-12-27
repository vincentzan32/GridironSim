"""This week's head-to-head games: both lineups, points so far, and who is likely to win."""

import numpy as np
import pandas as pd

from ffproj.simulate.engine import (
    DEFAULT_SIMS,
    Book,
    assign_slots,
    best_ball_points,
    draw_players,
    playoff_odds,
    week_lookup,
)
from ffproj.simulate.league import League


def pairings(league: League, book: Book) -> list[tuple[str, str]]:
    """Who plays whom this week: the schedule, or in the playoffs the bracket games whose
    two teams are known."""
    week = league.current_week
    if week <= league.regular_season_weeks:
        return [(m.team_a, m.team_b) for m in league.schedule if m.week == week]
    if not league.bracket_rounds:
        return []
    # The teams in a round being played are settled, so a few simulations find them all.
    odds = playoff_odds(league, book, n_sims=100)
    return [(g["team_a"], g["team_b"]) for g in odds.attrs["bracket"]
            if week in g["weeks"] and g["team_a"] and g["team_b"]]


def lineup(league: League, team_id: str, proj: pd.DataFrame) -> tuple[list[tuple], bool]:
    """([(slot, player id or None)], whether it is the lineup the manager set). Without one
    (or with every slot empty) we assume the best lineup by our projections."""
    team = league.team(team_id)
    full = len(team.starters) == len(league.starter_slots)
    if any(team.starters) and full and not league.best_ball:
        return list(zip(league.starter_slots, team.starters, strict=True)), True
    lookup = week_lookup(proj)
    best = assign_slots([(lookup[p][-1], lookup[p][0], p) for p in active(league, team_id)
                         if p in lookup], league.slots)
    return best, False


def active(league: League, team_id: str) -> list[str]:
    """A team's players who aren't on IR or out."""
    team = league.team(team_id)
    out = set(team.reserve) | league.unavailable_now
    return [p for p in team.player_ids if p not in out]


def swing(points: np.ndarray, won: np.ndarray) -> dict:
    """How much a player's day matters: his team's win chance in the quarter of simulations
    where he scores least, and in the quarter where he scores most."""
    order = np.argsort(points, kind="stable")
    n = len(order) // 4
    bad, good = order[:n], order[-n:]
    return {"bad": float(won[bad].mean()), "good": float(won[good].mean()),
            "bad_points": float(points[bad].max()), "good_points": float(points[good].min())}


def week_matchups(league: League, book: Book, n_sims: int = DEFAULT_SIMS, seed: int = 0
                  ) -> list[dict]:
    """One entry per game this week, closest first. `book` should have started games counted
    (simulate.live). In a two-week playoff round, last week's points carry over."""
    week = league.current_week
    proj = book.get(week)
    if proj is None or proj.empty:
        return []
    games = pairings(league, book)
    lineups = {t: lineup(league, t, proj) for g in games for t in g}
    ids = {p for slots, _ in lineups.values() for _, p in slots if p in proj.index}
    if league.best_ball:
        ids |= {p for t in lineups for p in active(league, t) if p in proj.index}
    draws = draw_players({week: proj}, ids, [week], n_sims, seed)
    round_weeks = next((r for r in league.bracket_rounds if week in r), [])

    def side(team_id: str) -> tuple[dict, np.ndarray]:
        slots, is_set = lineups[team_id]
        carried = sum(league.actual_scores.get((team_id, w), 0.0) for w in round_weeks if w < week)
        total = np.full(n_sims, carried)
        players = []
        for slot, p in slots:
            if p in proj.index:
                total = total + draws.get(week, p)
                row = proj.loc[p]
                left = float(row.get("left", 1.0))
                players.append({"slot": slot, "player_id": p, "projected": float(row["mean"]),
                                "points": league.live_points.get(p, 0.0) if left < 1 else None,
                                "left": left})
            else:  # empty slot, bye, or ruled out
                players.append({"slot": slot, "player_id": p, "projected": 0.0, "points": None,
                                "left": None})
        projected = carried + sum(p["projected"] for p in players)
        if league.best_ball:  # anyone on the roster can count, so expect more than that lineup
            total = carried + best_ball_points(active(league, team_id), week_lookup(proj),
                                               league.slots, lambda p: draws.get(week, p))
            projected = float(np.mean(total))
        low, high = np.percentile(total, [10, 90])
        return {"team_id": team_id, "name": league.team(team_id).name, "lineup_set": is_set,
                "points": carried + sum(p["points"] or 0.0 for p in players),
                "projected": projected,
                "low": float(low), "high": float(high), "players": players}, total

    out = []
    for a, b in games:
        (sa, ta), (sb, tb) = side(a), side(b)
        won = (ta > tb) + 0.5 * (ta == tb)
        p = float(won.mean())
        for s, result in ((sa, won), (sb, 1 - won)):
            for player in s["players"]:
                player["swing"] = swing(draws.get(week, player["player_id"]), result) if (
                    player["left"]) else None
        out.append({"a": {**sa, "win_prob": p}, "b": {**sb, "win_prob": 1 - p}})
    return sorted(out, key=lambda g: abs(g["a"]["win_prob"] - 0.5))
