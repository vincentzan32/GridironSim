"""Who gets which playoff seed: divisions, head-to-head ties, and seeds set by hand."""

import numpy as np
import pytest

from ffproj.ingest.league import league_from_sleeper, sleeper_seeds
from ffproj.simulate.engine import (
    _division_winners_first,
    _rank,
    bracket,
    playoff_odds,
    season_odds,
    seeds_from_bracket,
)
from ffproj.simulate.season import TeamWeek
from tests.test_league_fetch import PLAYERS, _pages
from tests.test_simulate import _bracket_league, _league


def test_division_winners_are_seeded_first():
    # Standings order A B C D; A, B and C share a division, so D's team wins its own.
    seeds = np.array([[1], [2], [3], [4]])
    out = _division_winners_first(seeds, ["east", "east", "east", "west"])
    assert out[:, 0].tolist() == [1, 3, 4, 2]


@pytest.mark.parametrize("divisions", [[None] * 4, ["only"] * 4])
def test_no_or_one_division_changes_nothing(divisions):
    seeds = np.array([[3], [1], [2], [4]])
    assert (_division_winners_first(seeds, divisions) == seeds).all()


def test_a_weak_division_winner_makes_the_playoffs():
    records = {"T0": (3, 9), "T1": (2, 10), "T2": (10, 2), "T3": (11, 1)}
    league, book = _league(records=records)
    before = playoff_odds(league, book, n_sims=500).set_index("team_id")["playoff_prob"]
    for t in league.teams:
        t.division = "1" if t.team_id in ("T0", "T1") else "2"
    after = playoff_odds(league, book, n_sims=500).set_index("team_id")["playoff_prob"]
    assert before["T0"] + before["T1"] == 0 and before["T2"] == 1
    assert after["T0"] + after["T1"] == pytest.approx(1) and after.sum() == pytest.approx(2)


def _rank_one_by_one(wins, pf, h2h):
    """Head-to-head ranking written the obvious way, to check the fast one."""
    seeds = np.empty(wins.shape, dtype=int)
    for s in range(wins.shape[1]):
        def key(i, s=s):
            tied = np.flatnonzero(wins[:, s] == wins[i, s])
            return -wins[i, s], -h2h[i, tied, s].sum(), -pf[i, s], i
        for rank, i in enumerate(sorted(range(len(wins)), key=key), start=1):
            seeds[i, s] = rank
    return seeds


def test_head_to_head_ranking_matches_the_obvious_way():
    rng = np.random.default_rng(0)
    wins = rng.integers(4, 7, (6, 300)).astype(float)
    h2h = rng.integers(0, 3, (6, 6, 300)).astype(float)
    pf = rng.normal(1000, 50, (6, 300))
    assert (_rank(wins, pf, h2h, "head_to_head") == _rank_one_by_one(wins, pf, h2h)).all()


def test_finished_games_settle_head_to_head_ties():
    league, _ = _league(weeks_left=(14,), records=dict.fromkeys(["T0", "T1", "T2", "T3"], (6, 7)))
    league.tiebreaker, league.schedule = "head_to_head", []
    # T0 has the fewest points but beat T3, who has the most.
    league.results = [TeamWeek(1, "T0", "T3", 90.0), TeamWeek(1, "T3", "T0", 80.0)]
    scores = {t.team_id: np.zeros((1, 10)) for t in league.teams}
    seeds = season_odds(league, scores).set_index("team_id")["expected_seed"]
    assert seeds["T0"] == 1 and seeds["T3"] == 2


def _tree(k, name=str):
    """Our bracket for k teams as nested pairs, with name(seed) as leaves."""
    prev = []
    for games in bracket(k):
        prev = [tuple(prev[int(x[1:])] if isinstance(x, str) else name(x) for x in g)
                for g in games]
    return prev[0]


@pytest.mark.parametrize("k", range(2, 13))
def test_a_normal_bracket_gives_back_the_standings(k):
    def flipped(t):
        return tuple(flipped(x) for x in reversed(t)) if isinstance(t, tuple) else t
    standings = {str(i): i for i in range(1, k + 3)}  # two teams missed the playoffs
    assert seeds_from_bracket(flipped(_tree(k)), standings, k) == standings


def test_seeds_set_by_hand_are_kept():
    # The commissioner gave the 3 seed's bye spot away: "3" sits out round 1, "2" plays "6".
    standings = {str(i): i for i in range(1, 8)}
    tree = (("1", ("4", "5")), ("3", ("2", "6")))
    seeds = seeds_from_bracket(tree, standings, 6)
    assert (seeds["3"], seeds["2"], seeds["6"], seeds["7"]) == (2, 3, 6, 7)
    assert seeds_from_bracket(tree, standings, 4) is None  # not a 4-team bracket


SLEEPER_BRACKET = [  # 6 teams: a real reply's shape. Roster 6 is the 1 seed.
    {"m": 1, "r": 1, "t1": 4, "t2": 8, "w": 4, "l": 8},
    {"m": 2, "r": 1, "t1": 7, "t2": 3, "w": 3, "l": 7},
    {"m": 3, "r": 2, "t1": 6, "t2": 4, "t2_from": {"w": 1}, "w": None, "l": None},
    {"m": 4, "r": 2, "t1": 1, "t2": 3, "t2_from": {"w": 2}, "w": None, "l": None},
    {"m": 5, "r": 2, "p": 5, "t1": 8, "t2": 7, "t1_from": {"l": 1}, "t2_from": {"l": 2}},
    {"m": 6, "r": 3, "p": 1, "t1": None, "t2": None, "t1_from": {"w": 3}, "t2_from": {"w": 4}},
    {"m": 7, "r": 3, "p": 3, "t1": None, "t2": None, "t1_from": {"l": 3}, "t2_from": {"l": 4}}]


def test_sleeper_bracket_becomes_seeds():
    league, _ = _bracket_league()
    records = {6: 12, 1: 11, 3: 10, 4: 9, 8: 8, 7: 7, 2: 5, 5: 4}
    for team, (rid, wins) in zip(league.teams, records.items(), strict=True):
        team.team_id, team.wins, team.losses = str(rid), wins, 14 - wins
    seeds = sleeper_seeds(SLEEPER_BRACKET, league)
    assert seeds == {"6": 1, "1": 2, "3": 3, "4": 4, "8": 5, "7": 6, "2": 7, "5": 8}
    assert sleeper_seeds([], league) == {}
    assert sleeper_seeds(SLEEPER_BRACKET[2:], league) == {}  # games missing


def test_real_seeds_replace_the_standings_once_the_playoffs_start():
    league, book = _bracket_league()
    league.current_week = league.playoff_weeks[0]
    standings = playoff_odds(league, book, n_sims=200).sort_values("expected_seed")["team_id"]
    league.playoff_seeds = {t: i for i, t in enumerate(reversed(list(standings)), start=1)}
    odds = playoff_odds(league, book, n_sims=200).set_index("team_id")["expected_seed"]
    assert odds.to_dict() == league.playoff_seeds


def test_sleeper_divisions_are_read():
    pages = _pages()
    rosters = pages["/league/5/rosters"]
    rosters[0]["settings"] = {"wins": 5, "division": 2}
    league, _ = league_from_sleeper(pages["/league/5"], rosters, [], {}, 3, PLAYERS)
    assert [t.division for t in league.teams] == ["2", None] and league.divisions == 1
