"""Pure transformations from raw nflverse frames to the shapes stored in Postgres.

No I/O here, so every function is easy to unit test with small hand-built frames.
"""

import pandas as pd

from ffproj.config import POSITIONS, ScoringRules
from ffproj.ingest.scoring import (
    compute_defense_points,
    compute_fantasy_points,
    compute_kicker_points,
)

PLAYER_WEEK_STAT_COLUMNS = [
    "completions", "attempts", "passing_yards", "passing_tds", "passing_interceptions",
    "sacks_suffered", "sack_fumbles_lost", "passing_air_yards", "passing_2pt_conversions",
    "passing_epa",
    "carries", "rushing_yards", "rushing_tds", "rushing_fumbles_lost", "rushing_2pt_conversions",
    "rushing_epa",
    "receptions", "targets", "receiving_yards", "receiving_tds", "receiving_fumbles_lost",
    "receiving_air_yards", "receiving_yards_after_catch", "receiving_2pt_conversions",
    "receiving_epa", "target_share", "air_yards_share", "wopr",
    "special_teams_tds", "fumble_recovery_tds",
]

# Kicking columns kept as-is from nflverse, enough to recompute kicker points from the table.
KICK_STAT_COLUMNS = [
    "fg_att", "fg_made_0_19", "fg_made_20_29", "fg_made_30_39", "fg_made_40_49",
    "fg_made_50_59", "fg_made_60_", "fg_missed", "fg_blocked",
    "pat_att", "pat_made", "pat_missed", "pat_blocked",
]
# Team-defense columns, each summed over a team's players in one game (see
# clean_defense_weeks), plus the opponent's final score.
DEF_STAT_COLUMNS = [
    "def_sacks", "def_interceptions", "def_fumble_recoveries", "def_fumbles_forced",
    "def_tds", "def_safeties", "def_blocked_kicks", "def_points_allowed",
]

# Expected points from the ffverse opportunity model: our name -> theirs (full PPR).
EXPECTED_COLUMNS = {
    "x_points": "total_fantasy_points_exp", "x_rec_points": "rec_fantasy_points_exp",
    "x_rush_points": "rush_fantasy_points_exp", "x_pass_points": "pass_fantasy_points_exp",
    "x_tds": "total_touchdown_exp", "x_receptions": "receptions_exp",
}
REPORT_STATUS = {"Questionable": 1, "Doubtful": 2, "Out": 3}
PRACTICE_STATUS = {"Full Participation in Practice": 1, "Limited Participation in Practice": 2,
                   "Did Not Participate In Practice": 3}

# nflverse uses today's team codes in player stats but the code of the day in schedules
# (the Raiders are OAK in 2018-19). Normalise so both sides of a join agree.
TEAM_CODE_FIXES = {"OAK": "LV", "SD": "LAC", "STL": "LA"}

TEAM_NAMES = {
    "ARI": "Arizona Cardinals", "ATL": "Atlanta Falcons", "BAL": "Baltimore Ravens",
    "BUF": "Buffalo Bills", "CAR": "Carolina Panthers", "CHI": "Chicago Bears",
    "CIN": "Cincinnati Bengals", "CLE": "Cleveland Browns", "DAL": "Dallas Cowboys",
    "DEN": "Denver Broncos", "DET": "Detroit Lions", "GB": "Green Bay Packers",
    "HOU": "Houston Texans", "IND": "Indianapolis Colts", "JAX": "Jacksonville Jaguars",
    "KC": "Kansas City Chiefs", "LA": "Los Angeles Rams", "LAC": "Los Angeles Chargers",
    "LV": "Las Vegas Raiders", "MIA": "Miami Dolphins", "MIN": "Minnesota Vikings",
    "NE": "New England Patriots", "NO": "New Orleans Saints", "NYG": "New York Giants",
    "NYJ": "New York Jets", "PHI": "Philadelphia Eagles", "PIT": "Pittsburgh Steelers",
    "SEA": "Seattle Seahawks", "SF": "San Francisco 49ers", "TB": "Tampa Bay Buccaneers",
    "TEN": "Tennessee Titans", "WAS": "Washington Commanders",
}
# Sleeper identifies a team defense by its abbreviation, which differs from nflverse's here.
SLEEPER_TEAM_CODES = {"LA": "LAR"}


def clean_player_weeks(raw: pd.DataFrame, rules: ScoringRules | None = None) -> pd.DataFrame:
    """One row per (player, season, week, season_type) for fantasy positions, with our points."""
    df = raw[raw["position"].isin(POSITIONS)].copy()
    # raw has `player_name` ("T.Hill") and `player_display_name` ("Tyreek Hill"); keep the full one
    df = df.drop(columns=["player_name"], errors="ignore").rename(columns={
        "player_display_name": "player_name",
        "opponent_team": "opponent",
        "fantasy_points_ppr": "fantasy_points_ppr_nflverse",
    })
    df["fantasy_points_ppr"] = compute_fantasy_points(df, rules)
    keep = ["player_id", "player_name", "position", "season", "week", "season_type", "game_id",
            "team", "opponent", *PLAYER_WEEK_STAT_COLUMNS,
            "fantasy_points_ppr", "fantasy_points_ppr_nflverse"]
    # reindex (not df[keep]) so a stat column missing upstream becomes NaN instead of crashing
    df = df.reindex(columns=keep)
    return df.drop_duplicates(subset=["player_id", "season", "week", "season_type"], keep="last")


def add_expected_points(player_weeks: pd.DataFrame, opportunity: pd.DataFrame) -> pd.DataFrame:
    """Attach expected points to offensive player-weeks.

    A player with no row in a game the model covers had no targets, carries or throws: 0.
    A game it doesn't cover yet (it can lag the box scores) stays missing, not 0.
    """
    opp = opportunity[opportunity["player_id"].notna()].rename(
        columns={v: k for k, v in EXPECTED_COLUMNS.items()})
    cols = list(EXPECTED_COLUMNS)
    opp = opp.drop_duplicates(["player_id", "game_id"])[["player_id", "game_id", *cols]]
    out = player_weeks.drop(columns=cols, errors="ignore").merge(
        opp, on=["player_id", "game_id"], how="left")
    covered = out["game_id"].isin(opp["game_id"])
    out[cols] = out[cols].astype(float)
    out.loc[covered, cols] = out.loc[covered, cols].fillna(0.0)
    return out


def clean_injuries(raw: pd.DataFrame) -> pd.DataFrame:
    """The last injury report each player appeared on, per regular-season week.

    injury_report: 0 not listed, 1 questionable, 2 doubtful, 3 out.
    practice_report: 0 not listed, 1 full, 2 limited, 3 did not practice.
    """
    df = raw[raw["gsis_id"].notna() & (raw["game_type"] == "REG")]
    if "date_modified" in df:  # some seasons' files have no timestamp (2026 doesn't)
        df = df.sort_values("date_modified", kind="stable")
    df = df.drop_duplicates(["gsis_id", "season", "week"], keep="last")
    return pd.DataFrame({
        "player_id": df["gsis_id"], "season": df["season"].astype(int),
        "week": df["week"].astype(int),
        "injury_report": df["report_status"].map(REPORT_STATUS).fillna(0).astype(int),
        "practice_report": df["practice_status"].map(PRACTICE_STATUS).fillna(0).astype(int),
    }).reset_index(drop=True)


DEPTH_COLUMNS = ["player_id", "season", "week", "team", "depth"]
CHART_TEAM_FIXES = {**TEAM_CODE_FIXES, "LAR": "LA", "JAC": "JAX", "WSH": "WAS"}


def clean_depth_charts(raw: pd.DataFrame, games: pd.DataFrame, season: int) -> pd.DataFrame:
    """One row per QB/RB/WR/TE on a team's depth chart going into each regular-season week.
    depth: 1 = starter (a team has about three starting receivers).

    nflverse changed sources. Through 2024 there is one chart per week. Since 2025 there are
    dated snapshots: each game gets the last one from before game day, so a chart never
    knows what happened in the game. Games still to come all get the latest snapshot.
    """
    if raw.empty:
        return pd.DataFrame(columns=DEPTH_COLUMNS)
    if "dt" not in raw:
        d = raw[(raw["game_type"] == "REG") & (raw["formation"] == "Offense")
                & raw["position"].isin(["QB", "RB", "FB", "WR", "TE"])]
        d = d.rename(columns={"club_code": "team"}).assign(
            depth=pd.to_numeric(d["depth_team"], errors="coerce"))
    else:
        d = raw[raw["pos_abb"].isin(["QB", "RB", "WR", "TE"])].copy()
        d["taken"] = pd.to_datetime(d["dt"], utc=True).dt.tz_localize(None).astype(
            "datetime64[ns]")
        d["team"] = d["team"].replace(CHART_TEAM_FIXES)
        # Receivers are numbered 1, 2, 3, 4... across three starting spots.
        rank = d["pos_rank"].astype(int)
        d["depth"] = rank.where(d["pos_abb"] != "WR", (rank - 1) // 3 + 1)
        g = games[(games["season"] == season) & (games["game_type"] == "REG")]
        sides = pd.concat([g[["week", "game_date", side]].rename(columns={side: "team"})
                           for side in ("home_team", "away_team")])
        sides["game_date"] = pd.to_datetime(sides["game_date"]).astype("datetime64[ns]")
        snaps = d[["team", "taken"]].drop_duplicates().sort_values("taken")
        latest = pd.merge_asof(sides.sort_values("game_date"), snaps, left_on="game_date",
                               right_on="taken", by="team", allow_exact_matches=False)
        d = latest.dropna(subset=["taken"]).merge(d, on=["team", "taken"])
    d = d.dropna(subset=["gsis_id", "depth"]).rename(columns={"gsis_id": "player_id"})
    d = d.assign(season=season, week=d["week"].astype(int), depth=d["depth"].astype(int),
                 team=d["team"].replace(CHART_TEAM_FIXES))
    return (d.groupby(["player_id", "season", "week", "team"], as_index=False)["depth"].min()
            [DEPTH_COLUMNS])


def clean_kicker_weeks(raw: pd.DataFrame, rules: ScoringRules | None = None) -> pd.DataFrame:
    """One row per kicker-game, same key as clean_player_weeks, with kicker points."""
    df = raw[raw["position"] == "K"].copy()
    df = df.drop(columns=["player_name"], errors="ignore").rename(columns={
        "player_display_name": "player_name", "opponent_team": "opponent"})
    df["fantasy_points_ppr"] = compute_kicker_points(df, rules)
    keep = ["player_id", "player_name", "position", "season", "week", "season_type", "game_id",
            "team", "opponent", *KICK_STAT_COLUMNS, "fantasy_points_ppr"]
    df = df.reindex(columns=keep)
    return df.drop_duplicates(subset=["player_id", "season", "week", "season_type"], keep="last")


def clean_defense_weeks(raw: pd.DataFrame, games: pd.DataFrame,
                        rules: ScoringRules | None = None) -> pd.DataFrame:
    """One row per team defense per completed game. `player_id` is the team code ("DET").

    Box-score defensive stats are summed over the team's players (defenders make the sacks
    and interceptions; returners score the return TDs). Checked against Sleeper's own stat
    counts, which this follows:
    - Fumble-return TDs by defenders are in nflverse's `fumble_recovery_tds`, not `def_tds`.
    - Team-level rows with no player (e.g. a safety from a penalty) don't score for the
      defense.
    - Points allowed is the opponent's score minus points scored while this defense was
      off the field against the opponent's defense: its defensive TDs and all safeties.
      Kick and punt return TDs still count as allowed.
    """
    played = games[games["home_score"].notna() & games["away_score"].notna()]
    sides = []
    for team, opp, opp_score in [("home_team", "away_team", "away_score"),
                                 ("away_team", "home_team", "home_score")]:
        side = played[["game_id", "season", "week", "game_type", team, opp, opp_score]]
        sides.append(side.set_axis(["game_id", "season", "week", "game_type", "team",
                                    "opponent", "opp_score"], axis=1))
    df = pd.concat(sides, ignore_index=True)
    df["season_type"] = (df["game_type"] == "REG").map({True: "REG", False: "POST"})

    has_player = raw["position"].notna()
    defender = has_player & ~raw["position"].isin(POSITIONS)

    def col(name):
        return raw[name].fillna(0) if name in raw.columns else 0
    stats = pd.DataFrame({
        "game_id": raw["game_id"],
        "team": raw["team"].replace(TEAM_CODE_FIXES),
        "def_sacks": col("def_sacks") * has_player,
        "def_interceptions": col("def_interceptions") * has_player,
        "def_fumble_recoveries": col("fumble_recovery_opp") * has_player,
        "def_fumbles_forced": col("def_fumbles_forced") * has_player,
        "defensive_tds": (col("def_tds") + col("fumble_recovery_tds") * defender) * has_player,
        "return_tds": col("special_teams_tds") * has_player,
        "def_safeties": col("def_safeties") * has_player,
        "all_safeties": col("def_safeties"),
        "def_blocked_kicks": (col("def_punt_blocks") + col("def_fg_blocks")
                              + col("def_pat_blocks")) * has_player,
    }).groupby(["game_id", "team"], as_index=False).sum()
    stats["def_tds"] = stats["defensive_tds"] + stats["return_tds"]

    df = df.merge(stats, on=["game_id", "team"], how="left")
    helper_cols = ["defensive_tds", "return_tds", "all_safeties"]
    stat_cols = [c for c in DEF_STAT_COLUMNS if c != "def_points_allowed"] + helper_cols
    df[stat_cols] = df[stat_cols].fillna(0).astype(float)
    # The opponent's defensive scoring, from the opponent's own row of the same game.
    opp = df[["game_id", "team", "defensive_tds", "all_safeties"]].rename(columns={
        "team": "opponent", "defensive_tds": "opp_def_tds", "all_safeties": "opp_safeties"})
    df = df.merge(opp, on=["game_id", "opponent"], how="left")
    df["def_points_allowed"] = (df["opp_score"] - 6 * df["opp_def_tds"].fillna(0)
                                - 2 * df["opp_safeties"].fillna(0)).clip(lower=0).astype(float)
    df["player_id"] = df["team"]
    df["player_name"] = df["team"].map(TEAM_NAMES).fillna(df["team"]) + " D/ST"
    df["position"] = "DEF"
    df["fantasy_points_ppr"] = compute_defense_points(df, rules)
    keep = ["player_id", "player_name", "position", "season", "week", "season_type", "game_id",
            "team", "opponent", *DEF_STAT_COLUMNS, "fantasy_points_ppr"]
    return df[keep].drop_duplicates(subset=["player_id", "season", "week", "season_type"],
                                    keep="last")


def defense_players() -> pd.DataFrame:
    """Rows for the players table, one per team defense (gsis_id = team code)."""
    return pd.DataFrame({
        "gsis_id": list(TEAM_NAMES),
        "name": [f"{n} D/ST" for n in TEAM_NAMES.values()],
        "position": "DEF", "birth_date": None, "pfr_id": None, "espn_id": None,
        "sleeper_id": [SLEEPER_TEAM_CODES.get(t, t) for t in TEAM_NAMES],
    })


def clean_players(directory: pd.DataFrame, rosters: pd.DataFrame,
                  player_ids: set[str]) -> pd.DataFrame:
    """Player dimension table for every gsis_id we have stats or roster rows for.

    The directory supplies name/birth date/pfr_id; weekly rosters supply league-platform IDs
    (sleeper_id, espn_id) and fill in pfr_id where the directory lacks it.
    """
    d = directory.rename(columns={"display_name": "name"})
    d = d[d["gsis_id"].notna()][["gsis_id", "name", "position", "birth_date", "pfr_id",
                                 "espn_id"]]

    # Most recent roster row per player carries the freshest platform IDs.
    r = (rosters[rosters["gsis_id"].notna()]
         .sort_values(["season", "week"])
         .groupby("gsis_id", as_index=False)
         .last()[["gsis_id", "full_name", "position", "birth_date", "pfr_id", "espn_id",
                  "sleeper_id"]]
         .rename(columns={"full_name": "name"}))

    merged = d.merge(r, on="gsis_id", how="outer", suffixes=("", "_r"))
    for col in ["name", "position", "birth_date", "pfr_id", "espn_id"]:
        merged[col] = merged[col].combine_first(merged[f"{col}_r"])
    merged = merged[["gsis_id", "name", "position", "birth_date", "pfr_id", "espn_id",
                     "sleeper_id"]]
    merged = merged[merged["gsis_id"].isin(player_ids)]

    merged["birth_date"] = pd.to_datetime(merged["birth_date"], errors="coerce").dt.date
    for col in ["pfr_id", "espn_id", "sleeper_id"]:
        merged[col] = _id_to_str(merged[col])
    return merged.drop_duplicates(subset="gsis_id")


def clean_roster_weeks(raw: pd.DataFrame) -> pd.DataFrame:
    """Weekly roster status (ACT, INA, RES, ...) per fantasy-position player and kicker."""
    df = raw[raw["position"].isin([*POSITIONS, "K"]) & raw["gsis_id"].notna()]
    df = df.rename(columns={"gsis_id": "player_id"})
    df = df[["player_id", "season", "week", "game_type", "team", "position", "status"]]
    # A player traded mid-week can appear twice; keep the last listing.
    return df.drop_duplicates(subset=["player_id", "season", "week"], keep="last")


def clean_snap_counts(raw: pd.DataFrame, players: pd.DataFrame) -> tuple[pd.DataFrame, float]:
    """Offensive snaps keyed by gsis_id. Returns (rows, share of rows we could map).

    Snap counts come from Pro Football Reference and use PFR ids, so we map them to gsis
    ids via the players table. Unmapped rows are dropped, and the match rate is returned so
    the ingest script can report it.
    """
    df = raw[raw["position"].isin(POSITIONS)].copy()
    id_map = players.dropna(subset=["pfr_id"]).set_index("pfr_id")["gsis_id"]
    id_map = id_map[~id_map.index.duplicated()]
    df["player_id"] = df["pfr_player_id"].map(id_map)
    match_rate = float(df["player_id"].notna().mean()) if len(df) else 1.0
    df = df[df["player_id"].notna()]
    df = df[["player_id", "game_id", "season", "week", "game_type", "team",
             "offense_snaps", "offense_pct"]]
    return df.drop_duplicates(subset=["player_id", "game_id"], keep="last"), match_rate


def clean_games(raw: pd.DataFrame) -> pd.DataFrame:
    """Schedule + results + Vegas lines, one row per game.

    nflverse `spread_line` is from the home team's perspective: positive = home favored.
    A neutral-site game has no `stadium_id`: nflverse sometimes lists the home team's own.
    """
    df = raw.rename(columns={"gameday": "game_date"})
    df["stadium_id"] = df["stadium_id"].where(df["location"] == "Home")
    df = df.assign(home_team=df["home_team"].replace(TEAM_CODE_FIXES),
                   away_team=df["away_team"].replace(TEAM_CODE_FIXES))
    df = df[["game_id", "season", "week", "game_type", "game_date", "gametime", "home_team",
             "away_team", "home_score", "away_score", "home_rest", "away_rest", "spread_line",
             "total_line", "div_game", "roof", "stadium_id"]].copy()
    df["game_date"] = pd.to_datetime(df["game_date"]).dt.date
    return df.drop_duplicates(subset="game_id", keep="last")


def _id_to_str(s: pd.Series) -> pd.Series:
    """IDs sometimes arrive as floats (12345.0); normalise to clean strings or None."""
    def conv(v):
        if pd.isna(v):
            return None
        if isinstance(v, float) and v.is_integer():
            return str(int(v))
        return str(v)
    return s.map(conv).astype(object)
