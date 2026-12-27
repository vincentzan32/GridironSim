"""Leagues with their own scoring rules (ffproj.custom)."""

import pandas as pd
import pytest

from ffproj import custom
from ffproj.config import format_rules

USUAL = {"rec": 1.0, "pass_td": 4.0, "pass_yd": 0.03999999910593033, "pass_int": -1.0,
         "rush_td": 6.0, "fum_lost": -2.0}


def test_formats_read_and_write_the_same_way():
    assert custom.split_format(None) == ("ppr", {})
    assert custom.split_format("half~pass_td:2,rush_att:0.25") == (
        "half", {"pass_td": 2.0, "rush_att": 0.25})
    # Any order or spelling of the same rules is one format.
    assert custom.check_format("ppr~rush_att:0.250,pass_td:2.0") == "ppr~pass_td:2,rush_att:0.25"
    assert custom.check_format("ppr~pass_td:0") == "ppr" and custom.check_format(None) is None


@pytest.mark.parametrize("bad", ["full", "ppr~nope:1", "ppr~pass_td", "ppr~pass_td:x",
                                 "ppr~pass_td:101", "ppr~pass_td:2;drop", "~pass_td:2"])
def test_anything_else_is_refused(bad):
    with pytest.raises(ValueError):
        custom.check_format(bad)


def test_a_leagues_rules_become_the_nearest_format_plus_differences():
    assert custom.league_format(USUAL) == "ppr"  # Sleeper sends floats that are a hair off
    assert custom.league_format({**USUAL, "pass_td": 6, "bonus_rec_te": 0.5}) == (
        "ppr~bonus_rec_te:0.5,pass_td:2")
    assert custom.league_format({**USUAL, "rec": 0.75}) == "ppr~rec:-0.25"
    assert custom.league_format({**USUAL, "rec": 2}) == "ppr~rec:1"
    assert custom.league_format({"rec": 0, "rush_att": 0.2}) == "std~rush_att:0.2"
    assert custom.league_format({}) == "std"


def test_every_rule_with_a_usual_value_matches_our_scoring():
    rules = format_rules("ppr")
    assert all(hasattr(rules, field) for field, *_ in custom.RULES.values() if field)


def test_descriptions():
    assert custom.describe("half") == "half PPR"
    assert custom.describe("ppr~pass_td:2") == "full PPR, with passing TDs +2"
    assert custom.describe("ppr~bonus_rec_te:0.5,pass_int:-1,pass_td:2") == (
        "full PPR, with TE catches +0.5, interceptions -1 and passing TDs +2")


def test_notes_only_for_what_the_projections_leave_out():
    assert custom.sleeper_notes({**USUAL, "pass_td": 6, "sack": 1.0, "fgm_40_49": 4}) == []
    assert "first downs" in custom.sleeper_notes({"rec_fd": 0.5})[0]
    assert "first downs" in custom.sleeper_notes({"bonus_pass_yd_300": 3})[0]
    assert custom.sleeper_notes({"rec_fd": 0.0}) == []
    assert "kickers or defenses" in custom.sleeper_notes({"pts_allow_0": 5})[0]


def test_added_points_widen_the_range_and_lost_points_only_shift_it():
    d = pd.DataFrame({"mean": [20.0, 20.0, 0.0, 10.0], "q0.10": [10.0, 10.0, 0.0, 5.0],
                      "q0.90": [30.0, 30.0, 0.0, 15.0]}, index=list("abcd"))
    up, down = pd.Series({"a": 4.0, "c": 1.0}), pd.Series({"b": -1.0})
    out = custom.adjust(d, up, down, quantiles=["q0.10", "q0.90"])
    assert out.loc["a"].tolist() == pytest.approx([24.0, 12.0, 36.0])  # all 20% higher
    assert out.loc["b"].tolist() == pytest.approx([19.0, 9.0, 29.0])
    assert out.loc["c", "mean"] == 1.0
    assert out.loc["d"].tolist() == d.loc["d"].tolist()  # no stat line: left alone
