"""Season review: luck, lineups and win chances, on hand-checked weeks."""

import pandas as pd
import pytest

from ffproj.ingest.league import results_from_sleeper
from ffproj.simulate.season import TeamWeek, season_review, win_chance

SLOTS = {"QB": 1, "FLEX": 1}
POS = {"q1": "QB", "q2": "QB", "r1": "RB", "w1": "WR", "q9": "QB", "r9": "RB"}


def proj(rows, week=1):
    return pd.DataFrame([{"player_id": p, "week": week, "ours": m, "low": m - 5, "high": m + 5}
                         for p, m in rows.items()], columns=["player_id", "week", "ours", "low",
                                                              "high"])


def review(weeks, projections=None):
    return season_review(weeks, proj({}) if projections is None else projections, POS, SLOTS)


def test_luck_compares_wins_with_an_average_schedule():
    # Scores 100, 90, 80, 70: the second-best team met the best, the third met the worst.
    r = review([TeamWeek(1, "a", "b", 100), TeamWeek(1, "b", "a", 90),
                TeamWeek(1, "c", "d", 80), TeamWeek(1, "d", "c", 70)])["teams"]
    assert r["b"]["wins"] == 0 and r["b"]["expected_wins"] == pytest.approx(2 / 3)
    assert r["b"]["luck"] == pytest.approx(-2 / 3)
    assert r["c"]["wins"] == 1 and r["c"]["luck"] == pytest.approx(2 / 3)
    assert sum(t["luck"] for t in r.values()) == pytest.approx(0)  # luck is zero-sum
    assert r["a"]["lineup_weeks"] == 0 and r["a"]["weeks"][0]["best"] is None


def test_ties_and_weeks_without_a_game():
    r = review([TeamWeek(1, "a", "b", 90), TeamWeek(1, "b", "a", 90), TeamWeek(1, "c", None, 50)])
    assert r["teams"]["a"]["ties"] == 1 and r["teams"]["a"]["wins"] == 0
    c = r["teams"]["c"]
    assert (c["wins"], c["losses"], c["luck"]) == (0, 0, 0) and c["points"] == 50
    assert r["chances"] is None


def test_lineups_started_best_and_ours():
    points = {"q1": 10.0, "q2": 30.0, "r1": 5.0, "w1": 12.0}
    weeks = [TeamWeek(1, "a", "b", 15, ["q1", "r1"], points),
             TeamWeek(1, "b", "a", 20, ["q9", "r9"], {"q9": 15.0, "r9": 5.0})]
    # We'd have kept q1 (20 projected against 18) but started w1 over r1.
    r = review(weeks, proj({"q1": 20, "q2": 18, "r1": 8, "w1": 11, "q9": 30, "r9": 20}))
    a = r["teams"]["a"]
    assert (a["started"], a["best"], a["ours"]) == (15, 42, 22)
    assert a["weeks"][0]["win_prob"] < 0.01  # 28 projected against 50
    assert r["chances"] == {"games": 1, "favorite_chance": pytest.approx(1, abs=0.01),
                            "favorite_won": 1, "brier": pytest.approx(0, abs=0.01)}


def test_no_credit_for_knowing_a_starter_would_sit():
    # q1 was started but didn't play (no projection): our lineup keeps him too.
    weeks = [TeamWeek(1, "a", None, 5, ["q1", "r1"], {"q1": 0.0, "q2": 30.0, "r1": 5.0})]
    a = review(weeks, proj({"q2": 18, "r1": 8}))["teams"]["a"]
    assert a["ours"] == a["started"] == 5 and a["best"] == 35


def test_win_chance():
    p = (10.0, 5.0, 15.0)
    assert win_chance([p], [p]) == pytest.approx(0.5)
    assert win_chance([], []) == 0.5
    better = win_chance([(13.0, 8.0, 18.0)], [p])
    assert 0.5 < better < 1 and win_chance([p], [(13.0, 8.0, 18.0)]) == pytest.approx(1 - better)


def test_results_from_sleeper():
    ids = {"1": "q1", "2": "r1"}.get
    rows = [{"roster_id": 1, "matchup_id": 7, "points": 15.0, "custom_points": None,
             "starters": ["1", "0"], "players_points": {"1": 15.0, "2": 3.0, "99": 1.0}},
            {"roster_id": 2, "matchup_id": 7, "points": 9.0, "custom_points": 20.0,
             "starters": None, "players_points": None},
            {"roster_id": 3, "matchup_id": None, "points": 4.0}]
    a, b, c = results_from_sleeper({1: rows, 2: [{"roster_id": 1, "points": 0.0}]}, ids)
    assert a == TeamWeek(1, "1", "2", 15.0, ["q1"], {"q1": 15.0, "r1": 3.0})
    assert b.points == 20 and b.opponent == "1"  # the commissioner's correction counts
    assert c.opponent is None
