"""Start/sit pairs: right calls and calibration."""

import numpy as np
import pandas as pd
import pytest

from ffproj.models.pairs import calibration, right_calls, week_pairs

LEVELS = (0.05, 0.10, 0.25, 0.50, 0.75, 0.90, 0.95)


def test_pairs_stay_within_a_week_and_position():
    d = pd.DataFrame({"season": 2025, "week": [1, 1, 1, 2, 1], "position": list("WWRWW")},
                     index=[9, 8, 7, 6, 5])  # positions in the table are used, not the index
    i, j = week_pairs(d)
    assert sorted(zip(i, j, strict=True)) == [(0, 1), (0, 4), (1, 4)]
    assert len(week_pairs(d.iloc[:0])[0]) == 0


def test_right_calls_judge_every_source_on_the_same_close_pairs():
    d = pd.DataFrame({"week": 1, "position": "WR", "points": [20.0, 10.0, 10.0],
                      "a": [12.0, 11.0, 30.0], "b": [11.0, 12.0, 30.0]})
    r = right_calls(d, ["a", "b"])  # only the first two are close; the third is far ahead
    assert r == {"calls": 1, "right": {"a": 1.0, "b": 0.0}}
    tie = d.iloc[:2].assign(points=5.0)
    assert right_calls(tie, ["a", "b"])["right"] == {"a": 0.5, "b": 0.5}
    assert right_calls(d.iloc[:1], ["a", "b"]) == {"calls": 0, "right": None}


def _season(spread, weeks=60, players=16, seed=1):
    """Players whose real scores are normal with sd 6, projected with sd 6 * spread."""
    rng = np.random.default_rng(seed)
    mean = rng.uniform(8, 20, weeks * players)
    z = np.array([-1.645, -1.2816, -0.6745, 0, 0.6745, 1.2816, 1.645])
    d = pd.DataFrame({"season": 2025, "week": np.repeat(np.arange(weeks), players),
                      "position": "WR", "mean": mean,
                      "fantasy_points": mean + rng.normal(0, 6, len(mean))})
    for lv, k in zip(LEVELS, z, strict=True):
        d[f"q{lv:.2f}"] = mean + 6 * spread * k
    return d


def test_calibration_recognizes_honest_and_overconfident_percentages():
    good = calibration(_season(1.0), n_sims=500)
    assert (good["said"] - good["did"]).abs().max() < 0.05
    assert good["pairs"].sum() == 60 * 16 * 15 / 2
    sure = calibration(_season(0.3), n_sims=500).set_index("band")
    assert sure.loc[0.9, "said"] - sure.loc[0.9, "did"] > 0.1  # says 97%, happens far less


def test_calibration_without_pairs():
    assert calibration(_season(1.0).iloc[:1]).empty
    assert calibration(_season(1.0), n_sims=100, seed=3).equals(
        calibration(_season(1.0), n_sims=100, seed=3))
    assert pytest.approx(0.5, abs=0.03) == calibration(_season(1.0))["said"].min()
