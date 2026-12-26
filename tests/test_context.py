"""Usage, role and injury features, and hiding players who are ruled out."""

import numpy as np
import pandas as pd
import pytest

from ffproj.features.build import (
    build_features,
    inference_targets,
    prepare_history,
    training_targets,
)
from ffproj.features.context import CONTEXT_FEATURES, EXPECTED
from ffproj.features.load import Tables
from ffproj.ingest.clean import add_expected_points, clean_injuries
from ffproj.models.predict import add_current_outs
from tests.test_features import synthetic_league


def league():
    """The synthetic league with expected points, a second WR on AAA, and weekly rosters."""
    pw, snaps, games, players = synthetic_league()
    wr2 = pw[pw.player_id == "AAA-WR"].assign(player_id="AAA-WR2", target_share=1.0)
    pw = pd.concat([pw, wr2], ignore_index=True)
    rng = np.random.default_rng(5)
    for c in [*EXPECTED, "passing_epa", "x_receptions"]:
        pw[c] = rng.uniform(1, 9, len(pw))
    pw.loc[pw.player_id == "AAA-WR2", "x_points"] = 50.0  # clearly the WR1
    snaps = pw[["player_id", "game_id"]].assign(offense_pct=0.7)
    players = pd.concat([players, pd.DataFrame({
        "gsis_id": ["AAA-WR2"], "birth_date": [pd.Timestamp("1998-01-01")],
        "name": ["AAA-WR2"]})], ignore_index=True)
    rosters = pw[["player_id", "season", "week", "team", "position"]].assign(status="ACT")
    return pw, snaps, games, players, rosters


def report(pid, week, level, season=2023):
    return pd.DataFrame({"player_id": [pid], "season": [season], "week": [week],
                         "injury_report": [level], "practice_report": [3]})


def features(pw, snaps, games, players, rosters, injuries=None):
    h = prepare_history(pw, snaps)
    return build_features(training_targets(h), h, games, players, roster_weeks=rosters,
                          injuries=injuries)


def at(f, pid, week, season=2023):
    return f[(f.player_id == pid) & (f.season == season) & (f.week == week)].iloc[0]


def test_no_leakage_context_features_ignore_week_n_and_later():
    """Scramble stats at week >= N *and* rosters and injury reports after week N."""
    pw, snaps, games, players, rosters = league()
    inj = report("AAA-WR2", 5, 3)
    base = features(pw, snaps, games, players, rosters, inj)
    cut = 202305
    pw2, r2 = pw.copy(), rosters.copy()
    future = pw2.season * 100 + pw2.week >= cut
    cols = [*EXPECTED, "targets", "carries", "attempts", "target_share", "passing_epa",
            "fantasy_points_ppr"]
    pw2.loc[future, cols] = np.random.default_rng(1).uniform(50, 100, (future.sum(), len(cols)))
    r2.loc[r2.season * 100 + r2.week > cut, "status"] = "RES"
    pert = features(pw2, snaps, games, players, r2,
                    pd.concat([inj, report("AAA-RB", 6, 3)], ignore_index=True))
    key = ["player_id"]
    a, b = (x[(x.season == 2023) & (x.week == 5)].sort_values(key)[CONTEXT_FEATURES]
            .reset_index(drop=True) for x in (base, pert))
    pd.testing.assert_frame_equal(a, b)
    later = (base.season == 2023) & (base.week == 6)
    assert not np.allclose(base.loc[later, "last_x_points"].fillna(0),
                           pert.loc[later, "last_x_points"].fillna(0))


def test_absent_teammate_moves_others_up_and_vacates_his_work():
    pw, snaps, games, players, rosters = league()
    healthy = at(features(pw, snaps, games, players, rosters), "AAA-WR", 5)
    out = features(pw, snaps, games, players, rosters, report("AAA-WR2", 5, 3))
    hurt = at(out, "AAA-WR", 5)
    assert healthy["pos_rank"] == 2 and hurt["pos_rank"] == 1
    assert healthy["vacated_pos_targets"] == 0
    assert hurt["vacated_pos_targets"] == pytest.approx(1.0)  # WR2's share is always 1.0
    assert hurt["pos_x_share"] == pytest.approx(1.0)
    # Same team, other position: counts for the team, not the position.
    rb = at(out, "AAA-RB", 5)
    assert rb["vacated_team_targets"] == pytest.approx(1.0) and rb["vacated_pos_targets"] == 0
    # Other teams and other weeks are untouched.
    assert at(out, "BBB-WR", 5)["vacated_team_targets"] == 0
    assert at(out, "AAA-WR", 6)["vacated_pos_targets"] == 0


def test_questionable_and_gameday_inactive_teammates_still_count_as_available():
    pw, snaps, games, players, rosters = league()
    q = at(features(pw, snaps, games, players, rosters, report("AAA-WR2", 5, 1)), "AAA-WR", 5)
    assert q["pos_rank"] == 2
    ina = rosters.copy()
    ina.loc[(ina.player_id == "AAA-WR2") & (ina.season == 2023) & (ina.week == 5),
            "status"] = "INA"
    assert at(features(pw, snaps, games, players, ina), "AAA-WR", 5)["pos_rank"] == 2


def test_expected_points_follow_the_scoring_format():
    pw, snaps, *_ = league()
    ppr, half = (prepare_history(pw, snaps, f) for f in ("ppr", "half"))
    np.testing.assert_allclose(half["x_points"], ppr["x_points"] - 0.5 * ppr["x_receptions"])
    np.testing.assert_allclose(half["x_rush_points"], ppr["x_rush_points"])


def test_ruled_out_players_get_no_projection_that_week_only():
    pw, _, games, players, rosters = league()
    inj = pd.concat([report("AAA-QB", 5, 3), report("BBB-QB", 5, 2), report("CCC-QB", 5, 1)],
                    ignore_index=True)
    wk5 = set(inference_targets(2023, 5, rosters, games, players, inj).player_id)
    assert not {"AAA-QB", "BBB-QB"} & wk5 and "CCC-QB" in wk5
    assert "AAA-QB" in set(inference_targets(2023, 6, rosters, games, players, inj).player_id)


def test_sleeper_outs_are_added_to_the_official_report():
    pw, snaps, games, players, rosters = league()
    players["sleeper_id"] = [str(i) for i in range(len(players))]
    sid = players.set_index("gsis_id")["sleeper_id"]
    t = Tables(pw, snaps, games, players, rosters, report("AAA-QB", 5, 0))
    add_current_outs(t, 2023, 5, pd.DataFrame({
        "sleeper_id": [sid["AAA-QB"], sid["AAA-RB"], sid["AAA-WR"], "999999"],
        "injury_status": ["IR", "Out", "Questionable", "Out"]}))
    got = t.injuries.set_index("player_id")["injury_report"]
    assert got["AAA-QB"] >= 2 and got["AAA-RB"] == 3 and "AAA-WR" not in got.index
    assert t.injuries.duplicated(["player_id", "season", "week"]).sum() == 0
    add_current_outs(t, 2023, 5, None)  # Sleeper unreachable: official reports only
    assert len(t.injuries) == 2


def test_expected_points_are_zero_only_in_games_the_model_covers():
    pw = pd.DataFrame({"player_id": ["a", "b", "a"], "game_id": ["g1", "g1", "g2"]})
    opp = pd.DataFrame({"player_id": ["a"], "game_id": ["g1"], "total_fantasy_points_exp": [7.5],
                        "rec_fantasy_points_exp": [7.5], "rush_fantasy_points_exp": [0.0],
                        "pass_fantasy_points_exp": [0.0], "total_touchdown_exp": [0.4],
                        "receptions_exp": [3.0]})
    x = add_expected_points(pw, opp)["x_points"]
    assert x[0] == 7.5 and x[1] == 0 and np.isnan(x[2])


def test_clean_injuries_keeps_the_last_report():
    raw = pd.DataFrame({
        "gsis_id": ["a", "a", "b", None], "season": [2025.0] * 4, "week": [3.0] * 4,
        "game_type": ["REG"] * 4,
        "report_status": [None, "Out", None, "Out"],
        "practice_status": ["Limited Participation in Practice",
                            "Did Not Participate In Practice", "\n    ", None],
        "date_modified": pd.to_datetime(["2025-09-17", "2025-09-19", "2025-09-19",
                                         "2025-09-19"])})
    df = clean_injuries(raw).set_index("player_id")
    assert len(df) == 2
    assert df.loc["a", ["injury_report", "practice_report"]].tolist() == [3, 3]
    assert df.loc["b", ["injury_report", "practice_report"]].tolist() == [0, 0]
    # The 2026 file has no timestamps: the last row listed wins.
    df = clean_injuries(raw.drop(columns="date_modified")).set_index("player_id")
    assert df.loc["a", "injury_report"] == 3
