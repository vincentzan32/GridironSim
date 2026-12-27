"""Mid-week: finished games are facts, and the bracket shows what has been decided."""

import numpy as np
import pytest

from ffproj.simulate.engine import playoff_odds
from ffproj.simulate.live import LOCKED, lock_started
from tests.test_advisor import make_book, make_league

A = ["a_qb", "a_rb1", "a_rb2", "a_wr1", "a_wr2", "a_te", "a_wr3"]


@pytest.fixture
def league():
    lg = make_league(starters={"T0": A})
    lg.live_points = {"a_qb": 31.5, "a_rb3": 40.0, "f_rb": 25.0}
    return lg


def test_finished_players_are_locked_at_their_real_points(league):
    book = make_book()
    out = lock_started(book, league, {"A": 0, "F": 0})  # every a_* and free agent has played
    wk = out[3]
    assert wk.loc["a_qb", "mean"] == wk.loc["a_qb", "q0.95"] == 31.5
    assert wk.loc["a_qb", "start_rank"] == LOCKED + 31.5 and wk.loc["a_qb", "final"]
    assert wk.loc["a_te", "mean"] == 0.0  # played, and no points reported
    assert "a_rb3" not in wk.index        # 40 on the bench: nobody can start him any more
    assert "f_rb" not in wk.index
    assert wk.loc["b_qb", "mean"] == 17 and not wk.loc["b_qb", "final"]
    assert out[4] is book[4] and book[3].loc["a_qb", "mean"] == 18  # nothing else changes


def test_nothing_is_locked_without_lineups_or_live_points(league):
    book = make_book()
    assert lock_started(book, league, {}) is book
    assert lock_started(book, league, {"A": 1.0}) is book  # not started
    assert lock_started({}, league, {"A": 0}) == {}
    # T1's lineup is unknown, so its players keep their projections.
    assert lock_started(book, league, {"B": 0})[3].loc["b_rb3", "mean"] == 4
    league.live_points = {}
    assert lock_started(book, league, {"A": 0}) is book


def test_a_game_in_progress_adds_the_time_left(league):
    league.live_points = {"a_qb": 12.0}
    before = make_book()[3].loc["a_qb"]
    now = lock_started(make_book(), league, {"A": 0.25})[3].loc["a_qb"]
    assert now["mean"] == pytest.approx(12 + 0.25 * before["mean"])
    # A quarter of the time left: half the spread.
    assert now["q0.90"] - now["mean"] == pytest.approx((before["q0.90"] - before["mean"]) / 2)
    assert now["left"] == 0.25 and not now["final"]


def test_a_defense_does_not_keep_its_opening_shutout_points(league):
    """It shows 10 points at kickoff, which says nothing about the final score."""
    book = make_book()
    book[3].loc["a_te", "position"] = "DEF"
    before = book[3].loc["a_te", "mean"]
    league.live_points = {"a_te": 10.0}
    early = lock_started(book, league, {"A": 0.99})[3].loc["a_te", "mean"]
    assert early == pytest.approx(0.1 + 0.99 * before)
    assert lock_started(book, league, {"A": 0})[3].loc["a_te", "mean"] == 10


def test_a_locked_bad_game_still_counts(league):
    """The starter who flopped stays in the lineup, even with a better bench player left."""
    league.live_points = {"a_wr3": -2.0}
    book = lock_started(make_book(), league, {})
    before = playoff_odds(league, book, n_sims=2000, seed=0).set_index("team_id")
    for w in book:
        book[w].loc["a_wr3", "team"] = "ZZZ"
    locked = lock_started(book, league, {"ZZZ": 0})
    after = playoff_odds(league, locked, n_sims=2000, seed=0).set_index("team_id")
    assert after.loc["T0", "ros_points_mean"] < before.loc["T0", "ros_points_mean"] - 5


def test_bracket_shows_results_then_odds_then_undecided(league):
    league.current_week, league.schedule = 5, [m for m in league.schedule if m.week < 3]
    league.regular_season_weeks = 3
    for t, wins in zip(league.teams, (3, 2, 1, 0), strict=True):
        t.wins, t.losses = wins, 3 - wins
    league.actual_scores = {("T0", 4): 100.0, ("T3", 4): 90.0, ("T1", 4): 80.0, ("T2", 4): 95.0}
    odds = playoff_odds(league, {5: make_book()[5]}, n_sims=2000, seed=0)
    semis, final = odds.attrs["bracket"][:2], odds.attrs["bracket"][2]
    assert all(g["final"] and g["p_a"] in (0.0, 1.0) for g in semis)
    assert {(g["team_a"], g["score_a"]) for g in semis} <= {("T0", 100.0), ("T1", 80.0),
                                                            ("T2", 95.0), ("T3", 90.0)}
    assert {final["team_a"], final["team_b"]} == {"T0", "T2"} and not final["final"]
    champ = odds.set_index("team_id")["champion_prob"]
    assert champ["T0"] + champ["T2"] == pytest.approx(1)
    assert np.isclose(champ[final["team_a"]], final["p_a"])
