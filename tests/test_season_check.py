"""Do the odds come true: what lasts in the simulator, and the replay that measures it."""

import runpy
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from ffproj.simulate.engine import draw_players, drift, edge_kept, season_odds
from ffproj.simulate.league import League, Matchup, Team
from ffproj.simulate.noise import LASTING
from tests.test_simulate import _bracket_league, _proj

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"


@pytest.fixture(scope="module")
def sc():
    sys.path.insert(0, str(SCRIPTS))
    try:
        yield runpy.run_path(str(SCRIPTS / "season_check.py"), run_name="season_check")
    finally:
        sys.path.remove(str(SCRIPTS))


# ------------------------------------------------------------------ what lasts
def test_a_players_weeks_move_together_a_little():
    proj = pd.DataFrame([_proj(15).rename("p"), _proj(15).rename("q")])
    draws = draw_players({1: proj, 2: proj}, {"p", "q"}, [1, 2], 40_000)
    p1, p2, q1 = draws.get(1, "p"), draws.get(2, "p"), draws.get(1, "q")
    assert np.corrcoef(p1, p2)[0, 1] == pytest.approx(LASTING, abs=0.03)
    assert np.corrcoef(p1, q1)[0, 1] == pytest.approx(0, abs=0.02)
    assert p1.mean() == pytest.approx(15, abs=0.15)  # one week on its own is unchanged


def test_an_edge_fades_with_time_but_this_week_is_left_alone():
    kept = edge_kept(np.arange(0, 17))
    assert kept[0] == 1 and kept[1] == pytest.approx(0.69) and kept[-1] == 0.4
    assert (np.diff(kept) <= 0).all()


def _two_teams(**kw):
    league = League("L", 2026, 5, 6, 0, [Team("a", "A", ["x"]), Team("b", "B", ["y"])],
                    [Matchup(5, "a", "b"), Matchup(6, "a", "b")], **kw)
    rng = np.random.default_rng(0)
    return league, {"a": 120 + rng.normal(0, 20, (2, 500)), "b": 100 + rng.normal(0, 20, (2, 500))}


def test_drift_shrinks_the_gap_and_nothing_else():
    league, scores = _two_teams()
    out = drift(league, scores)
    gap, was = ({t: s.mean(axis=1) for t, s in x.items()} for x in (out, scores))
    assert (out["a"][0] == scores["a"][0]).all()
    assert gap["a"][1] - gap["b"][1] == pytest.approx(0.69 * (was["a"][1] - was["b"][1]))
    assert gap["a"][1] + gap["b"][1] == pytest.approx(was["a"][1] + was["b"][1])
    assert out["a"][1].std() == pytest.approx(scores["a"][1].std())
    odds = season_odds(league, scores).set_index("team_id")
    assert odds.at["a", "ros_points_mean"] == pytest.approx(scores["a"].sum(axis=0).mean())


def test_no_drift_where_rosters_cannot_change():
    league, scores = _two_teams(pickups_off=True)
    assert drift(league, scores) is scores


# ------------------------------------------------------------------ the replay
def _week(**players):
    """position, projected mean and real points of each player."""
    return pd.DataFrame.from_dict(players, orient="index",
                                  columns=["position", "mean", "fantasy_points"])


def test_as_of_hides_what_came_later(sc):
    from ffproj.features.load import Tables
    weeks = pd.DataFrame({"season": [2023, 2024, 2024, 2024], "week": [18, 4, 5, 6]})
    games = weeks.assign(spread_line=3.0, total_line=45.0)
    t = sc["as_of"](Tables(None, None, games, None, weeks, weeks, weeks), 2024, 5)
    assert t.roster_weeks["week"].tolist() == [18, 4, 5] and len(t.injuries) == 3
    assert t.games["spread_line"].isna().tolist() == [False, False, False, True]
    assert games["spread_line"].notna().all()  # the original isn't touched


def test_one_pickup_a_week_and_only_if_it_helps(sc):
    slots = {"RB": 1, "TE": 1}
    proj = _week(rb1=("RB", 10, 1), te1=("TE", 3, 1), te2=("TE", 9, 1), rb2=("RB", 13, 1),
                 rb3=("RB", 5, 1))
    rosters = {"me": ["rb1", "te1", "rb3"], "you": []}
    sc["pick_up"](rosters, "me", proj, slots)
    assert set(rosters["me"]) == {"rb1", "te2", "rb3"}  # +6 beats +3; the worst spare goes
    sc["pick_up"](rosters, "me", proj.drop("rb2"), slots)
    assert set(rosters["me"]) == {"rb1", "te2", "rb3"}


def test_a_season_is_played_out_with_real_points(sc):
    league, _ = _bracket_league(n_teams=4, playoff_teams=2)
    first, reg_end = 13, 14
    league.schedule = [Matchup(w, a, b) for w in (first, reg_end)
                       for a, b in (("T0", "T1"), ("T2", "T3"))]
    league.regular_season_weeks, league.playoff_weeks = reg_end, [15]
    scores = {"T0": {13: 90, 14: 90, 15: 50}, "T1": {13: 80, 14: 80, 15: 200},
              "T2": {13: 99, 14: 99, 15: 60}, "T3": {13: 10, 14: 10, 15: 10}}
    made, champion = sc["play_out"](league, scores)
    assert made == {"T0", "T2"} and champion == "T2"


def test_slope_and_skill_know_good_odds_from_bad(sc):
    rng = np.random.default_rng(1)
    true = rng.uniform(0.1, 0.9, 40_000)
    d = pd.DataFrame({"season": 2024, "start": np.arange(40_000) % 5, "teams": 10, "spots": 5,
                      "p_playoff": true, "playoff": rng.random(40_000) < true})
    assert sc["slope"](d, "playoff") == pytest.approx(1, abs=0.05)
    sure = d.assign(p_playoff=0.5 + 1.5 * (true - 0.5))
    assert sc["slope"](sure, "playoff") == pytest.approx(1 / 1.5, abs=0.05)
    assert sc["skill"](d, "playoff") > sc["skill"](sure, "playoff") > 0
    lo, hi = sc["interval"](d, lambda g: sc["slope"](g, "playoff"), 50)
    assert lo < 1.03 and hi > 0.97


def test_replay_and_report(sc):
    """Made-up players through the whole thing: draft, odds, real results, report."""
    rng = np.random.default_rng(0)
    rows = [_proj(18 - i * 0.12, pos=pos).rename(f"{pos}{i}")
            for pos in ("QB", "RB", "WR", "TE", "K", "DEF") for i in range(90)]
    book = {w: pd.DataFrame(rows).assign(team=None, opponent=None) for w in range(12, 18)}
    weekly = {w: d[["position", "mean"]].assign(
        fantasy_points=d["mean"].astype(float) + rng.normal(0, 6, len(d)))
        for w, d in book.items()}
    d = sc["replay_start"]((2024, book, weekly, 3, 300))
    per_league = d.groupby("league")
    assert (per_league["playoff"].sum() == per_league["spots"].first()).all()
    assert (per_league["champion"].sum() == 1).all()
    assert per_league["p_champion"].sum().tolist() == pytest.approx([1, 1, 1])
    text = sc["report"](d, resamples=10)
    assert "## Won the title" in text and "week 12:" in text
    site = sc["for_site"](d)
    assert site["leagues"] == 3 and all(0 <= b["did"] <= 1 for b in site["bands"])
