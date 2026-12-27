"""This week's head-to-head games."""

import numpy as np
import pytest

from ffproj.simulate.live import lock_started
from ffproj.simulate.matchups import pairings, swing, week_matchups
from tests.test_advisor import make_book, make_league

A = ["a_qb", "a_rb1", "a_rb2", "a_wr1", "a_wr2", "a_te", "a_wr3"]


def sides(games):
    return {g[s]["team_id"]: g[s] for g in games for s in ("a", "b")}


def test_every_game_of_the_week_with_both_lineups():
    lg = make_league(starters={"T0": A})
    games = week_matchups(lg, make_book())
    assert {(g["a"]["team_id"], g["b"]["team_id"]) for g in games} == {("T0", "T3"), ("T1", "T2")}
    for g in games:
        assert g["a"]["win_prob"] + g["b"]["win_prob"] == pytest.approx(1)
        for s in (g["a"], g["b"]):
            assert s["low"] < s["projected"] < s["high"] and s["points"] == 0
    t = sides(games)
    assert t["T0"]["lineup_set"] and [p["player_id"] for p in t["T0"]["players"]] == A
    assert not t["T3"]["lineup_set"]  # ours to guess: his best players
    assert len(t["T3"]["players"]) == len(lg.starter_slots)
    closeness = [abs(g["a"]["win_prob"] - 0.5) for g in games]
    assert closeness == sorted(closeness)


def test_points_already_scored_count():
    lg = make_league(starters={"T0": A})
    lg.live_points = {"a_qb": 50.0}
    book = lock_started(make_book(), lg, {"A": 0})
    side = sides(week_matchups(lg, book))["T0"]
    # Everyone has played: the score is the score.
    assert side["points"] == side["projected"] == side["low"] == side["high"] == 50
    assert side["players"][0]["points"] == 50 and side["players"][0]["left"] == 0


def test_a_lineup_nobody_has_set_is_guessed():
    lg = make_league(starters={"T0": [None] * len(A)})  # every slot empty, as after a draft
    side = sides(week_matchups(lg, make_book()))["T0"]
    assert not side["lineup_set"] and side["projected"] > 0


def test_an_empty_slot_scores_nothing():
    lg = make_league(starters={"T0": [*A[:-1], None]})
    empty = sides(week_matchups(lg, make_book()))["T0"]["players"][-1]
    assert empty["player_id"] is None and empty["projected"] == 0 and empty["left"] is None


def playoffs(weeks):
    lg = make_league()
    lg.regular_season_weeks, lg.schedule = 2, [m for m in lg.schedule if m.week < 3]
    lg.playoff_weeks = weeks
    for t, wins in zip(lg.teams, (2, 2, 0, 0), strict=True):
        t.wins, t.losses = wins, 2 - wins
        t.points_for = 100.0 * wins
    return lg


def test_playoff_games_come_from_the_bracket():
    lg, book = playoffs([3, 4]), make_book()
    games = pairings(lg, book)
    assert len(games) == 2 and len({t for g in games for t in g}) == 4
    lg.playoff_weeks = []
    assert pairings(lg, book) == []
    assert week_matchups(lg, {}) == []


def test_two_week_rounds_carry_last_weeks_points():
    lg = playoffs([2, 3, 4, 5])
    lg.regular_season_weeks, lg.playoff_rounds = 1, [[2, 3], [4, 5]]
    lg.actual_scores = {("T0", 2): 111.0}
    t = sides(week_matchups(lg, make_book()))
    assert t["T0"]["points"] == 111 and t["T0"]["projected"] > 111


def test_a_players_swing_is_his_teams_chance_on_a_bad_and_a_good_day():
    points = np.array([0.0, 10.0, 20.0, 30.0])
    assert swing(points, np.array([0.0, 0.5, 1.0, 1.0])) == {
        "bad": 0.0, "good": 1.0, "bad_points": 0.0, "good_points": 30.0}


def test_only_players_still_to_play_swing_a_game():
    lg = make_league(starters={"T0": A})
    lg.live_points = {"a_qb": 10.0}
    book = make_book()
    for df in book.values():
        df.loc["a_qb", "team"] = "QQQ"
    side = sides(week_matchups(lg, lock_started(book, lg, {"QQQ": 0})))["T0"]
    players = {p["player_id"]: p["swing"] for p in side["players"]}
    assert players["a_qb"] is None
    s = players["a_rb1"]
    assert s["bad"] < side["win_prob"] < s["good"] and s["bad_points"] < s["good_points"]
