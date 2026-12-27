import pandas as pd

from ffproj.ingest.clean import (
    clean_defense_weeks,
    clean_games,
    clean_kicker_weeks,
    clean_player_weeks,
    clean_players,
    clean_roster_weeks,
    clean_snap_counts,
)


def _raw_stats(**overrides):
    row = {"player_id": "00-1", "player_name": "T.Hill", "player_display_name": "Tyreek Hill",
           "position": "WR", "season": 2024, "week": 1, "season_type": "REG",
           "game_id": "2024_01_JAX_MIA", "team": "MIA", "opponent_team": "JAX",
           "receptions": 7, "receiving_yards": 130, "receiving_tds": 1,
           "fantasy_points_ppr": 26.0}
    row.update(overrides)
    return row


def test_player_weeks_filters_positions_and_scores():
    raw = pd.DataFrame([_raw_stats(), _raw_stats(player_id="00-2", position="K")])
    out = clean_player_weeks(raw)
    assert out["player_id"].tolist() == ["00-1"]
    assert out["player_name"].iloc[0] == "Tyreek Hill"  # full name, not the abbreviation
    assert out["fantasy_points_ppr"].iloc[0] == 26.0  # 7 + 13 + 6
    assert out["fantasy_points_ppr_nflverse"].iloc[0] == 26.0
    assert out["opponent"].iloc[0] == "JAX"


def test_player_weeks_unique_natural_key():
    raw = pd.DataFrame([_raw_stats(), _raw_stats(receptions=8)])
    out = clean_player_weeks(raw)
    assert len(out) == 1
    assert not out.duplicated(["player_id", "season", "week", "season_type"]).any()


def test_snap_counts_map_pfr_to_gsis_and_report_match_rate():
    players = pd.DataFrame({"gsis_id": ["00-1", "00-2"], "pfr_id": ["HillTy00", None]})
    raw = pd.DataFrame({
        "pfr_player_id": ["HillTy00", "Unknown00"], "position": ["WR", "WR"],
        "game_id": ["g1", "g1"], "season": [2024, 2024], "week": [1, 1],
        "game_type": ["REG", "REG"], "team": ["MIA", "MIA"],
        "offense_snaps": [50, 10], "offense_pct": [0.8, 0.15],
    })
    out, rate = clean_snap_counts(raw, players)
    assert out["player_id"].tolist() == ["00-1"]
    assert rate == 0.5


def test_roster_weeks_dedupes_mid_week_trades():
    raw = pd.DataFrame({
        "gsis_id": ["00-1", "00-1"], "season": [2024, 2024], "week": [9, 9],
        "game_type": ["REG", "REG"], "team": ["OLD", "NEW"], "position": ["WR", "WR"],
        "status": ["ACT", "ACT"],
    })
    out = clean_roster_weeks(raw)
    assert out["team"].tolist() == ["NEW"]


def test_players_merges_directory_and_roster_ids():
    directory = pd.DataFrame({
        "gsis_id": ["00-1"], "display_name": ["Tyreek Hill"], "position": ["WR"],
        "birth_date": ["1994-03-01"], "pfr_id": [None], "espn_id": [3116406.0],
    })
    rosters = pd.DataFrame({
        "gsis_id": ["00-1", "00-1"], "season": [2023, 2024], "week": [1, 1],
        "full_name": ["Tyreek Hill"] * 2, "position": ["WR"] * 2,
        "birth_date": ["1994-03-01"] * 2, "pfr_id": ["HillTy00"] * 2,
        "espn_id": [None, None], "sleeper_id": ["3321", "3321"],
    })
    out = clean_players(directory, rosters, {"00-1"})
    row = out.iloc[0]
    assert row["pfr_id"] == "HillTy00"   # filled from rosters
    assert row["espn_id"] == "3116406"   # float id normalised to string
    assert row["sleeper_id"] == "3321"
    assert str(row["birth_date"]) == "1994-03-01"


def test_kicker_weeks_keep_only_kickers_with_kicker_points():
    raw = pd.DataFrame([_raw_stats(),
                        _raw_stats(player_id="00-9", player_display_name="Jake Elliott",
                                   position="K", fg_made_40_49=1, pat_made=2,
                                   receptions=None, receiving_yards=None, receiving_tds=None)])
    out = clean_kicker_weeks(raw)
    assert out["player_id"].tolist() == ["00-9"]
    assert out["fantasy_points_ppr"].iloc[0] == 6.0  # 40-49 yd FG 4 + 2 XP


def _schedule(**overrides):
    row = {"game_id": "2019_01_OAK_DEN", "season": 2019, "week": 1, "game_type": "REG",
           "gameday": "2019-09-09", "gametime": "22:20", "home_team": "OAK",
           "away_team": "DEN", "home_score": 24, "away_score": 16, "home_rest": 7,
           "away_rest": 7, "spread_line": 1.0, "total_line": 43.0, "div_game": 1,
           "roof": "outdoors", "stadium_id": "OAK00", "location": "Home"}
    row.update(overrides)
    return pd.DataFrame([row])


def _d(team, position, **stats):
    return {"game_id": "2019_01_OAK_DEN", "team": team, "position": position, **stats}


def test_neutral_sites_have_no_stadium():
    assert clean_games(_schedule())["stadium_id"].iloc[0] == "OAK00"
    assert clean_games(_schedule(location="Neutral"))["stadium_id"].isna().all()


def test_defense_weeks_follow_sleeper_rules():
    games = clean_games(_schedule())
    assert games["home_team"].iloc[0] == "LV"  # 2019 Raiders normalised to today's code
    raw = pd.DataFrame([
        _d("LV", "DE", def_sacks=2.5),
        _d("LV", "CB", def_interceptions=1, def_tds=1),      # pick-six
        _d("LV", "LB", fumble_recovery_opp=1, fumble_recovery_tds=1),  # fumble-return TD
        _d("LV", "WR", fumble_recovery_tds=1),               # offense recovering: not DEF
        _d("LV", None, def_safeties=1),                      # team-level safety
        _d("DEN", "WR", special_teams_tds=1),                # punt-return TD
        _d("DEN", "SAF", def_fumbles_forced=1, def_punt_blocks=1),
    ])
    out = clean_defense_weeks(raw, games).set_index("player_id")
    lv, den = out.loc["LV"], out.loc["DEN"]

    assert lv["player_name"] == "Las Vegas Raiders D/ST" and lv["opponent"] == "DEN"
    assert lv["def_tds"] == 2       # pick-six + defender's fumble return; not the WR's
    assert lv["def_safeties"] == 0  # the team-level row doesn't score for the defense
    # DEN scored 16 including a punt-return TD, which still counts against LV  -> 16
    assert lv["def_points_allowed"] == 16
    # LV scored 24: minus 2 defensive TDs (12) and the safety (2)  -> 10 allowed by DEN
    assert den["def_points_allowed"] == 10
    # LV: 2.5 sacks + INT 2 + fumble recovery 2 + 2 TDs 12 + 16 allowed (+1)  -> 19.5
    assert lv["fantasy_points_ppr"] == 19.5
    # DEN: return TD 6 + forced fumble 1 + blocked punt 2 + 10 allowed (+4)  -> 13.0
    assert den["fantasy_points_ppr"] == 13.0


def test_defense_weeks_skip_unplayed_games():
    games = clean_games(_schedule(home_score=None, away_score=None))
    assert clean_defense_weeks(pd.DataFrame([_d("LV", "DE", def_sacks=1)]), games).empty
