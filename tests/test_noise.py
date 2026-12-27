"""Correlated luck: a QB with his receivers, a defense against the other offense."""

import numpy as np
import pandas as pd
import pytest

from ffproj.simulate.engine import QCOLS, draw_players
from ffproj.simulate.noise import Noise, links

N = 40_000


def week_of(*teams):
    """Two or more teams, each with a QB, 2 RB, 3 WR, TE and DEF, paired off in order."""
    rows = {}
    for i, t in enumerate(teams):
        for pos, mean in (("QB", 18), ("QB", 3), ("RB", 14), ("RB", 8), ("WR", 15), ("WR", 12),
                          ("WR", 8), ("TE", 9), ("DEF", 7)):
            k = sum(r["position"] == pos and r["team"] == t for r in rows.values()) + 1
            rows[f"{t}_{pos}{k}"] = {
                "position": pos, "team": t, "opponent": teams[i ^ 1], "mean": float(mean),
                **dict(zip(QCOLS, mean + np.array([-8, -6, -3, 0, 3, 6, 8.0]), strict=True))}
    return pd.DataFrame.from_dict(rows, orient="index")


def corr(noise, a, b):
    return np.corrcoef(noise(a, 1), noise(b, 1))[0, 1]


def test_qb_moves_with_receivers_and_defense_against_the_other_offense():
    noise = Noise({1: week_of("AA", "BB")}, N)
    assert corr(noise, "AA_QB1", "AA_WR1") == pytest.approx(0.32, abs=0.03)
    assert corr(noise, "AA_QB1", "AA_TE1") == pytest.approx(0.20, abs=0.03)
    assert corr(noise, "AA_DEF1", "BB_QB1") == pytest.approx(-0.39, abs=0.03)
    for a, b in (("AA_WR1", "AA_WR2"), ("AA_QB1", "BB_WR1"), ("AA_QB2", "AA_WR1"),
                 ("AA_DEF1", "AA_QB1")):
        assert corr(noise, a, b) == pytest.approx(0, abs=0.02)


def test_correlation_leaves_each_players_own_range_alone():
    noise = Noise({1: week_of("AA", "BB")}, N)
    for p in ("AA_QB1", "AA_DEF1", "AA_WR1"):
        u = noise(p, 1)
        assert np.histogram(u, 10, (0, 1))[0] / N == pytest.approx(0.1, abs=0.01)
        assert 0 <= u.min() and u.max() <= 1


def test_luck_does_not_depend_on_who_else_is_simulated():
    book = {1: week_of("AA", "BB")}
    alone = draw_players(book, {"AA_QB1"}, [1], 500, seed=3).get(1, "AA_QB1")
    together = draw_players(book, set(book[1].index), [1], 500, seed=3).get(1, "AA_QB1")
    np.testing.assert_array_equal(alone, together)
    other_seed = draw_players(book, {"AA_QB1"}, [1], 500, seed=4).get(1, "AA_QB1")
    assert not np.array_equal(alone, other_seed)


def test_links_use_the_starting_qb_and_whoever_is_playing():
    week = week_of("AA", "BB").drop(index=["AA_WR1"])  # the top receiver is out
    got = links(week)
    assert set(got) == {"AA_QB1", "BB_QB1", "AA_DEF1", "BB_DEF1"}
    assert got["AA_QB1"]["AA_WR2"] == got["BB_QB1"]["BB_WR1"]  # the next man up is the WR1
    assert "AA_WR1" not in got["AA_QB1"]


def test_projections_without_teams_are_independent():
    assert links(week_of("AA", "BB").drop(columns="opponent")) == {}
    assert links(None) == {}
