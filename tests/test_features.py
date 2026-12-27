import numpy as np
import pandas as pd
import pytest

from ffproj.features.build import (
    ROLL_STATS,
    build_features,
    feature_columns,
    inference_targets,
    prepare_history,
    special_feature_columns,
    training_targets,
)
from ffproj.models.baselines import last3_baseline, season_avg_baseline

TEAMS = ["AAA", "BBB", "CCC", "DDD"]
POSITIONS = ["QB", "RB", "WR", "TE", "K", "DEF"]


def synthetic_league(seasons=(2022, 2023), weeks=6, seed=0):
    """A tiny league: 4 teams, one QB/RB/WR/TE/K each plus a team defense (player_id = team
    code, as in the real data), round-robin schedule, random stats."""
    rng = np.random.default_rng(seed)
    games, rows = [], []
    for season in seasons:
        for week in range(1, weeks + 1):
            order = TEAMS[week % 4:] + TEAMS[:week % 4]
            for home, away in [(order[0], order[1]), (order[2], order[3])]:
                gid = f"{season}_{week:02d}_{away}_{home}"
                games.append(dict(game_id=gid, season=season, week=week, game_type="REG",
                                  game_date=pd.Timestamp(f"{season}-09-01")
                                  + pd.Timedelta(weeks=week),
                                  home_team=home, away_team=away, home_rest=7, away_rest=7,
                                  spread_line=3.0, total_line=44.0, div_game=0, roof="outdoors"))
                for team, opp in [(home, away), (away, home)]:
                    for pos in POSITIONS:
                        r = {c: float(rng.integers(0, 10)) for c in ROLL_STATS
                             if c not in ("td_total", "offense_pct", "fantasy_points")}
                        pid = team if pos == "DEF" else f"{team}-{pos}"
                        r.update(player_id=pid, position=pos, season=season,
                                 week=week, season_type="REG", game_id=gid, team=team,
                                 opponent=opp, player_name=f"{team} {pos}",
                                 passing_tds=0.0, rushing_tds=0.0, receiving_tds=0.0)
                        r["fantasy_points_ppr"] = float(rng.normal(12, 6))
                        rows.append(r)
    pw = pd.DataFrame(rows)
    snaps = pw[["player_id", "game_id"]].assign(offense_pct=rng.uniform(0.3, 1, len(pw)))
    players = pd.DataFrame({"gsis_id": pw["player_id"].unique(),
                            "birth_date": pd.Timestamp("1998-01-01")})
    players["name"] = players["gsis_id"]
    return pw, snaps, pd.DataFrame(games), players


def _features(pw, snaps, games, players):
    h = prepare_history(pw, snaps)
    return build_features(training_targets(h), h, games, players)


@pytest.mark.parametrize("cut_season,cut_week", [(2022, 4), (2023, 1), (2023, 5)])
def test_no_leakage_features_ignore_week_n_and_later(cut_season, cut_week):
    """Scramble every stat at week >= N for every player; week-N features must not change."""
    pw, snaps, games, players = synthetic_league()
    base = _features(pw, snaps, games, players)

    t = pw["season"] * 100 + pw["week"]
    cut = cut_season * 100 + cut_week
    future = t >= cut
    pw2, snaps2 = pw.copy(), snaps.copy()
    rng = np.random.default_rng(99)
    num_cols = [c for c in ROLL_STATS if c in pw2] + ["fantasy_points_ppr"]
    pw2.loc[future, num_cols] = rng.uniform(50, 100, (future.sum(), len(num_cols)))
    snaps2.loc[future.to_numpy(), "offense_pct"] = 0.01
    pert = _features(pw2, snaps2, games, players)

    # Both models' features: offense and kicker/defense.
    cols = list(dict.fromkeys(feature_columns(base) + special_feature_columns(base)))
    key = ["player_id", "season", "week"]
    a = base[(base.season == cut_season) & (base.week == cut_week)].sort_values(key)
    b = pert[(pert.season == cut_season) & (pert.week == cut_week)].sort_values(key)
    assert len(a) == 4 * len(POSITIONS)
    pd.testing.assert_frame_equal(a[cols].reset_index(drop=True),
                                  b[cols].reset_index(drop=True))

    # Sanity: the perturbation really does change later weeks (so the test isn't vacuous).
    later = (base.season * 100 + base.week) > cut
    if later.any():
        assert not np.allclose(base.loc[later, "roll3_fantasy_points"].sort_index(),
                               pert.loc[later, "roll3_fantasy_points"].sort_index())


def test_rolling_values_hand_checked():
    pw, snaps, games, players = synthetic_league()
    f = _features(pw, snaps, games, players)
    p = pw[(pw.player_id == "AAA-WR")].sort_values(["season", "week"])
    pts = p["fantasy_points_ppr"].to_numpy()
    row = f[(f.player_id == "AAA-WR") & (f.season == 2022) & (f.week == 5)].iloc[0]
    # week 5 sees weeks 1-4 only
    assert row["roll3_fantasy_points"] == pytest.approx(pts[1:4].mean())
    assert row["std_fantasy_points"] == pytest.approx(pts[0:4].mean())
    assert row["games_season"] == 4


def test_week1_has_no_season_to_date_but_has_prior_season():
    pw, snaps, games, players = synthetic_league()
    f = _features(pw, snaps, games, players)
    row = f[(f.player_id == "AAA-WR") & (f.season == 2023) & (f.week == 1)].iloc[0]
    prev = pw[(pw.player_id == "AAA-WR") & (pw.season == 2022)]["fantasy_points_ppr"]
    assert np.isnan(row["std_fantasy_points"])
    assert row["games_season"] == 0
    assert row["prev_season_ppg"] == pytest.approx(prev.mean())
    assert not np.isnan(row["roll3_fantasy_points"])  # last-3 spans the season boundary
    # very first game ever: no history at all
    first = f[(f.player_id == "AAA-WR") & (f.season == 2022) & (f.week == 1)].iloc[0]
    assert np.isnan(first["roll3_fantasy_points"]) and first["games_career"] == 0


def test_defense_points_allowed_uses_prior_games_only():
    pw, snaps, games, players = synthetic_league()
    f = _features(pw, snaps, games, players)
    row = f[(f.player_id == "AAA-WR") & (f.season == 2022) & (f.week == 4)].iloc[0]
    opp = row["opponent"]
    allowed = (pw[(pw.opponent == opp) & (pw.position == "WR") & (pw.season == 2022)
                  & (pw.week < 4)].sort_values("week")["fantasy_points_ppr"])
    assert row["def_std_pts_allowed"] == pytest.approx(allowed.mean())


def test_spread_and_implied_total_from_team_perspective():
    pw, snaps, games, players = synthetic_league()
    f = _features(pw, snaps, games, players)
    home = f[f.is_home == 1].iloc[0]
    away = f[f.is_home == 0].iloc[0]
    # spread_line=3 (home favored by 3), total 44: home 23.5, away 20.5
    assert home["team_spread"] == 3.0 and home["implied_team_total"] == 23.5
    assert away["team_spread"] == -3.0 and away["implied_team_total"] == 20.5
    # The opponent's implied total is the other side of the same line.
    assert home["opp_implied_total"] == 20.5 and away["opp_implied_total"] == 23.5


def test_missing_future_lines_use_each_teams_earlier_implied_totals():
    pw, snaps, games, players = synthetic_league(seasons=(2023,), weeks=6)
    # Distinct lines per game so the averages are checkable, then no lines for week 6.
    games["total_line"] = 40.0 + games["week"]
    games["spread_line"] = np.where(games["home_team"] == "AAA", 6.0, 2.0)
    games.loc[games["week"] == 6, ["spread_line", "total_line"]] = np.nan
    f = _features(pw, snaps, games, players)
    row = f[(f.week == 6) & (f.team == "AAA") & (f.position == "QB")].iloc[0]

    def avg_implied(team):
        g = games[(games.week < 6) & ((games.home_team == team) | (games.away_team == team))]
        home = g.home_team == team
        return np.where(home, g.total_line / 2 + g.spread_line / 2,
                        g.total_line / 2 - g.spread_line / 2).mean()

    it, oit = avg_implied("AAA"), avg_implied(row["opponent"])
    assert row["implied_team_total"] == pytest.approx(it)
    assert row["opp_implied_total"] == pytest.approx(oit)
    assert row["total_line"] == pytest.approx(it + oit)
    assert row["team_spread"] == pytest.approx(it - oit)
    # Weeks with real lines are untouched.
    wk5 = f[(f.week == 5) & (f.team == "AAA") & (f.position == "QB")].iloc[0]
    assert wk5["total_line"] == 45.0


def test_inference_rows_match_training_features():
    """A week built as 'upcoming' gets the same features as when it's built for training."""
    pw, snaps, games, players = synthetic_league()
    h = prepare_history(pw, snaps)
    train = build_features(training_targets(h), h, games, players)
    rosters = pw[["player_id", "season", "week", "team", "position"]].assign(status="ACT")
    up = inference_targets(2023, 3, rosters, games, players)
    inf = build_features(up, h, games, players)
    assert (up["position"] == "DEF").sum() == 4  # one defense per team playing
    cols = list(dict.fromkeys(feature_columns(train) + special_feature_columns(train)))
    key = ["player_id"]
    a = train[(train.season == 2023) & (train.week == 3)].sort_values(key)[cols]
    b = inf.sort_values(key)[cols]
    pd.testing.assert_frame_equal(a.reset_index(drop=True), b.reset_index(drop=True))


def test_baselines_fall_back_consistently():
    df = pd.DataFrame({"roll3_fantasy_points": [10.0, np.nan, np.nan],
                       "std_fantasy_points": [12.0, np.nan, np.nan],
                       "prev_season_ppg": [8.0, 9.0, np.nan]})
    assert last3_baseline(df).tolist() == [10.0, 9.0, 0.0]
    assert season_avg_baseline(df).tolist() == [12.0, 9.0, 0.0]


def test_asof_uses_current_form_with_future_game_context():
    """Projecting week 6 'as of' week 3: form from weeks 1-2, opponent/Vegas from week 6."""
    pw, snaps, games, players = synthetic_league()
    h = prepare_history(pw, snaps)
    rosters = pw[["player_id", "season", "week", "team", "position"]].assign(status="ACT")
    now = build_features(inference_targets(2023, 3, rosters, games, players), h, games,
                         players).set_index("player_id").sort_index()
    later = build_features(inference_targets(2023, 6, rosters, games, players), h, games,
                           players, asof=(2023, 3)).set_index("player_id").sort_index()
    form = [c for c in feature_columns(now) if c.startswith(("roll", "std_"))]
    pd.testing.assert_frame_equal(now[form], later[form])
    assert (later["weeks_since_last_game"] == 1).all()  # not 4: no fake absence
    assert (later["week"] == 6).all()


def test_defense_inference_rows_come_from_the_schedule():
    """Defenses aren't on weekly rosters: every team with a game that week gets one."""
    pw, snaps, games, players = synthetic_league()
    offense_only = pw[pw.position != "DEF"]
    rosters = offense_only[["player_id", "season", "week", "team", "position"]].assign(
        status="ACT")
    up = inference_targets(2023, 3, rosters, games, players).set_index("player_id")
    defs = up[up.position == "DEF"]
    assert sorted(defs.index) == TEAMS
    assert (defs["team"] == defs.index).all()
    # Each defense faces the right opponent.
    g = games[(games.season == 2023) & (games.week == 3)].iloc[0]
    assert defs.loc[g.home_team, "opponent"] == g.away_team


def test_special_features_are_numeric_and_include_position():
    pw, snaps, games, players = synthetic_league()
    f = _features(pw, snaps, games, players)
    cols = special_feature_columns(f)
    assert "position" in cols and "opp_implied_total" in cols
    assert all(f[c].dtype == "float64" for c in cols if c != "position")
    assert set(f.loc[f.position.isin(["K", "DEF"]), "position"].astype(str)) == {"K", "DEF"}


def test_inference_uses_each_teams_latest_roster_through_byes():
    """Team AAA is on bye in the newest roster week (no rows): its players must still be
    projected for later weeks from AAA's previous roster."""
    pw, snaps, games, players = synthetic_league()
    rosters = pw[["player_id", "season", "week", "team", "position"]].assign(status="ACT")
    rosters = rosters[(rosters.season == 2023) & (rosters.week <= 4)]
    rosters = rosters[~((rosters.week == 4) & (rosters.team == "AAA"))]  # AAA's bye week
    up = inference_targets(2023, 6, rosters, games, players)
    assert {"AAA-QB", "AAA-K"} <= set(up.player_id)
    assert len(up) == 4 * len(POSITIONS)


def test_inference_prefers_newest_team_after_a_trade():
    pw, snaps, games, players = synthetic_league()
    rosters = pw[["player_id", "season", "week", "team", "position"]].assign(status="ACT")
    rosters = rosters[(rosters.season == 2023) & (rosters.week <= 4)].copy()
    traded = (rosters.player_id == "AAA-WR") & (rosters.week == 4)
    rosters.loc[traded, "team"] = "BBB"  # traded to BBB in week 4
    up = inference_targets(2023, 5, rosters, games, players).set_index("player_id")
    assert up.loc["AAA-WR", "team"] == "BBB"


def test_points_in_each_scoring_format():
    from ffproj.features.build import points_in_format
    pw = pd.DataFrame({"fantasy_points_ppr": [20.0, 8.0, 10.0],
                       "receptions": [6.0, np.nan, 0.0]})  # NaN: a kicker or defense
    assert points_in_format(pw, "ppr").tolist() == [20.0, 8.0, 10.0]
    assert points_in_format(pw, "half").tolist() == [17.0, 8.0, 10.0]
    assert points_in_format(pw, "std").tolist() == [14.0, 8.0, 10.0]


def test_features_follow_the_scoring_format():
    """Half-PPR features are full-PPR ones minus half a point per catch, label included;
    a kicker's or defense's features are the same in every format."""
    pw, snaps, games, players = synthetic_league()
    feats = {}
    for fmt in ("ppr", "half"):
        h = prepare_history(pw, snaps, fmt)
        feats[fmt] = build_features(training_targets(h), h, games, players).set_index(
            ["player_id", "season", "week"]).sort_index()
    ppr, half = feats["ppr"], feats["half"]
    np.testing.assert_allclose(half["fantasy_points"],
                               ppr["fantasy_points"] - 0.5 * pw.set_index(
                                   ["player_id", "season", "week"]).sort_index()["receptions"])
    ok = ppr["roll3_fantasy_points"].notna()
    np.testing.assert_allclose(half.loc[ok, "roll3_fantasy_points"],
                               ppr.loc[ok, "roll3_fantasy_points"]
                               - 0.5 * ppr.loc[ok, "roll3_receptions"])
    # synthetic K/DEF rows carry random receptions; real ones have none, so zero them here
    pw0 = pw.assign(receptions=np.where(pw["position"].isin(["K", "DEF"]), 0.0,
                                        pw["receptions"]))
    f = {}
    for fmt in ("ppr", "std"):
        h = prepare_history(pw0, snaps, fmt)
        f[fmt] = build_features(training_targets(h), h, games, players).set_index(
            ["player_id", "season", "week"]).sort_index()
    sp = f["ppr"]["position"].astype(str).isin(["K", "DEF"])
    cols = [c for c in special_feature_columns(f["ppr"]) if c != "position"]
    pd.testing.assert_frame_equal(f["ppr"].loc[sp, cols], f["std"].loc[sp, cols])


def test_a_season_without_lines_yet_leans_on_last_seasons():
    from ffproj.features.build import _team_implied_history
    # AAA is the better offense: favored by 6 in every 2024 game with a total of 46.
    games = pd.DataFrame({"season": 2024, "week": [1, 2], "home_team": "AAA", "away_team": "BBB",
                          "spread_line": 6.0, "total_line": 46.0})
    t = _team_implied_history(games).set_index(["season", "team", "week"])["avg_implied"]
    assert t[2024, "AAA", 2] == 26.0  # no season before it: its own average
    # League average 23, and 60% of a team's distance from it is kept.
    assert t[2025, "AAA", 0] == pytest.approx(24.8) and t[2025, "BBB", 0] == pytest.approx(21.2)
    more = pd.concat([games, pd.DataFrame({
        "season": 2025, "week": [1], "home_team": ["BBB"], "away_team": ["AAA"],
        "spread_line": [0.0], "total_line": [40.0]})])
    t = _team_implied_history(more).set_index(["season", "team", "week"])["avg_implied"]
    assert t[2025, "AAA", 1] == pytest.approx((20 + 2 * 24.8) / 3)  # last season = 2 games
