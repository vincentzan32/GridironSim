"""Best ball leagues, and leagues with pickups or trades turned off."""

import numpy as np
import pytest

from ffproj.advisor.context import build_context
from ffproj.advisor.report import advise
from ffproj.advisor.sim import Evaluator
from ffproj.simulate.engine import best_ball_points, playoff_odds
from ffproj.simulate.live import lock_started
from ffproj.simulate.matchups import week_matchups
from tests.test_advisor import directory, make_book, make_league, players_table

A = ["a_qb", "a_rb1", "a_rb2", "a_wr1", "a_wr2", "a_te", "a_wr3"]


@pytest.fixture
def league():
    return make_league(starters={"T0": A})


@pytest.fixture
def book():
    return make_book()


@pytest.fixture
def best_ball():
    lg = make_league(starters={"T0": A})
    lg.best_ball = True
    return lg


def report(league, book):
    return advise(build_context(league, "T0", book, players_table(), directory({}),
                                season=2026, n_sims=500, seed=0))


def test_the_best_lineup_counts_in_every_simulation():
    # Two simulations of three running backs, a receiver and a quarterback.
    points = {"rb1": [20, 1], "rb2": [5, 12], "rb3": [9, 11], "wr": [8, 30], "qb": [15, 0]}
    lookup = {p: (p.rstrip("123").upper(), 0.0, 0.0) for p in points}
    total = best_ball_points([*points, "on bye"], lookup, {"RB": 1, "WR": 1, "FLEX": 1, "QB": 1},
                             lambda p: np.array(points[p], dtype=float))
    # First: rb1 20, wr 8, flex rb3 9, qb 15. Second: rb2 12, wr 30, flex rb3 11, qb 0.
    assert total.tolist() == [52, 53]
    # A slot nobody can fill adds nothing, and nor does an empty roster.
    assert best_ball_points(["qb"], lookup, {"QB": 2, "TE": 1}, lambda p: np.array([15., 0.])
                            ).tolist() == [15, 0]
    assert best_ball_points([], lookup, {"QB": 1}, None) == 0


def test_best_ball_teams_score_more_than_a_lineup_set_beforehand(league, best_ball, book):
    n = 1000
    plain = playoff_odds(league, book, n).set_index("team_id")["ros_points_mean"]
    free = playoff_odds(best_ball, book, n).set_index("team_id")["ros_points_mean"]
    assert (free > plain).all()
    # The Advisor's fast simulation agrees with the Playoffs page's.
    mine = best_ball.teams[0]
    scores = Evaluator(best_ball, book, n).scores(mine.team_id, list(mine.player_ids))
    assert (scores >= Evaluator(league, book, n).scores(mine.team_id, list(mine.player_ids))
            - 1e-9).all()


def test_the_report_has_no_start_sit(best_ball, book):
    r = report(best_ball, book)
    assert r["best_ball"] and r["start_sit"]["swaps"] == []
    assert any("best ball" in n for n in r["notes"])


def test_a_finished_bench_player_still_counts_in_best_ball(league, best_ball, book):
    week = league.current_week
    mine = best_ball.teams[0]
    bench = next(p for p in mine.player_ids if p not in mine.starters and p in book[week].index)
    for df in book.values():
        df.loc[bench, "team"] = "QQQ"
    league.live_points = best_ball.live_points = {bench: 60.0}
    assert bench not in lock_started(book, league, {"QQQ": 0.0})[week].index
    locked = lock_started(book, best_ball, {"QQQ": 0.0})
    assert locked[week].at[bench, "mean"] == 60.0
    # Trading him now doesn't take back what he scored this week.
    lookup = Evaluator(best_ball, locked, 300)
    kept = lookup.week_scores("T0", mine.player_ids, week)
    gone = lookup.week_scores("T0", [p for p in mine.player_ids if p != bench], week)
    assert (kept == gone).all() and (kept > 60).all()


def test_matchups_use_the_whole_roster(league, best_ball, book):
    plain, free = (week_matchups(lg, book, n_sims=1000) for lg in (league, best_ball))
    total = lambda games: sum(g[s]["projected"] for g in games for s in "ab")  # noqa: E731
    assert total(free) > total(plain)
    assert not any(g["a"]["lineup_set"] for g in free)


def test_pickups_and_trades_can_be_turned_off(best_ball, book):
    best_ball.pickups_off = best_ball.trades_off = True
    r = report(best_ball, book)
    assert (r["waivers"], r["streaming"], r["ir"]["stashes"]) == ([], [], [])
    assert "Your league has pickups turned off." in r["notes"]
    assert not r["trades"]["open"] and "turned off" in r["trades"]["closed_note"]
