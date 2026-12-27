"""Feature engineering: one row per player-week, using only information from before that week.

How leakage is prevented
------------------------
1. For each player we compute rolling stats over their game history *including* each game
   (e.g. "average of my last 3 games, as of the end of this game").
2. We attach those to a target row (the week we want to predict) with
   `pd.merge_asof(..., allow_exact_matches=False)`: it joins the most recent history row
   *strictly before* the target week. So week N can only ever see weeks < N.

Training rows and inference rows (an upcoming week nobody has played yet) go through the
exact same function, so features can't drift between training and serving.

Scoring formats
---------------
Everything point-based (the label, rolling points, points allowed by the opponent, last
season's PPG) is in one scoring format, chosen in `prepare_history(fmt=...)`: full PPR,
half PPR or standard. Each format gets its own feature table and models.
"""

import numpy as np
import pandas as pd

from ffproj.config import ALL_POSITIONS, DEFAULT_FORMAT, SCORING_FORMATS
from ffproj.features.context import CONTEXT_FEATURES, DOUBTFUL, add_context, latest_rosters

# Per-game stats we roll. td_total and offense_pct are derived in `prepare_history`.
ROLL_STATS = [
    "fantasy_points", "targets", "receptions", "carries", "rushing_yards",
    "receiving_yards", "passing_yards", "attempts", "passing_tds", "td_total",
    "target_share", "air_yards_share", "wopr", "offense_pct",
]
WINDOWS = (3, 5)
TARGET = "fantasy_points"  # in the format prepare_history was given

# Week ordinal: sortable across seasons (2024 wk 18 < 2025 wk 1).
def _t(season, week):
    return season * 100 + week


def points_in_format(player_weeks: pd.DataFrame, fmt: str = DEFAULT_FORMAT) -> pd.Series:
    """Fantasy points in a scoring format, from the stored full-PPR points.

    The formats differ only in points per reception (1 / 0.5 / 0), so half PPR is full PPR
    minus half a point per catch. Kickers and defenses have no receptions: same in all.
    """
    per_catch_off = 1.0 - SCORING_FORMATS[fmt]
    rec = player_weeks["receptions"].fillna(0) if "receptions" in player_weeks else 0.0
    return player_weeks["fantasy_points_ppr"] - per_catch_off * rec


def prepare_history(player_weeks: pd.DataFrame, snaps: pd.DataFrame,
                    fmt: str = DEFAULT_FORMAT) -> pd.DataFrame:
    """Regular-season box scores with snap share attached, sorted for rolling.
    `fantasy_points` (the label and every points feature) is in scoring format `fmt`."""
    h = player_weeks[player_weeks["season_type"] == "REG"].copy()
    h["fantasy_points"] = points_in_format(h, fmt)
    if "x_receptions" in h:  # expected points are stored in full PPR too
        off = (1.0 - SCORING_FORMATS[fmt]) * h["x_receptions"]
        h["x_points"] = h["x_points"] - off
        h["x_rec_points"] = h["x_rec_points"] - off
    h = h.merge(snaps[["player_id", "game_id", "offense_pct"]],
                on=["player_id", "game_id"], how="left")
    h["td_total"] = h[["passing_tds", "rushing_tds", "receiving_tds"]].fillna(0).sum(axis=1)
    h["t"] = _t(h["season"], h["week"])
    return h.sort_values(["player_id", "t"]).reset_index(drop=True)


def _player_rolling(h: pd.DataFrame) -> pd.DataFrame:
    """Inclusive rolling stats per player at each game they played."""
    h = h.reset_index(drop=True)  # rolling results below align on this index
    out = h[["player_id", "season", "week", "t"]].copy()
    stats = h[ROLL_STATS].astype(float)
    g = stats.groupby(h["player_id"])
    season_keys = [h["player_id"], h["season"]]

    for w in WINDOWS:
        r = g.rolling(w, min_periods=1).mean().reset_index(level=0, drop=True).sort_index()
        out[[f"roll{w}_{c}" for c in ROLL_STATS]] = r[ROLL_STATS].to_numpy()

    # Season-to-date mean = running sum / running count of non-null values (resets each season).
    sums = stats.fillna(0).groupby(season_keys).cumsum()
    counts = stats.notna().astype(int).groupby(season_keys).cumsum()
    std = sums / counts.where(counts > 0)
    out[[f"std_{c}" for c in ROLL_STATS]] = std.to_numpy()

    # Volatility of recent scoring: useful for the model and the uncertainty bands.
    fp = g[TARGET]
    out["roll8_fp_std"] = fp.rolling(8, min_periods=2).std().reset_index(level=0, drop=True)
    out["roll5_fp_max"] = fp.rolling(5, min_periods=1).max().reset_index(level=0, drop=True)
    out["games_season"] = h.groupby(["player_id", "season"]).cumcount() + 1
    out["games_career"] = h.groupby("player_id").cumcount() + 1
    return out


def _defense_rolling(h: pd.DataFrame) -> pd.DataFrame:
    """Fantasy points each defense allowed to each position, rolled over its prior games."""
    d = (h.groupby(["opponent", "position", "season", "week", "t"], as_index=False)[TARGET]
         .sum().rename(columns={TARGET: "pts_allowed"})
         .sort_values(["opponent", "position", "t"]))
    d = d.reset_index(drop=True)
    g = d.groupby(["opponent", "position"])["pts_allowed"]
    d["def_roll5_pts_allowed"] = (g.rolling(5, min_periods=1).mean()
                                  .reset_index(level=[0, 1], drop=True))
    gs = d.groupby(["opponent", "position", "season"])["pts_allowed"]
    d["def_std_pts_allowed"] = gs.cumsum() / (gs.cumcount() + 1)
    return d.rename(columns={"season": "def_season"})[
        ["opponent", "position", "t", "def_season", "def_roll5_pts_allowed",
         "def_std_pts_allowed"]]


def _prior_season(h: pd.DataFrame) -> pd.DataFrame:
    """Each player's points-per-game and games played in the previous season."""
    p = (h.groupby(["player_id", "season"])[TARGET].agg(["mean", "count"]).reset_index()
         .rename(columns={"mean": "prev_season_ppg", "count": "prev_season_games"}))
    p["season"] += 1  # attach season S stats to season S+1 rows
    return p


def _game_context(targets: pd.DataFrame, games: pd.DataFrame) -> pd.DataFrame:
    """Home/away, rest, and Vegas lines from the player's team's perspective."""
    g = games[["game_id", "game_date", "home_team", "away_team", "home_rest", "away_rest",
               "spread_line", "total_line", "div_game", "roof"]]
    df = targets.merge(g, on="game_id", how="left")
    home = df["team"] == df["home_team"]
    df["is_home"] = home.astype(int)
    # nflverse spread_line is positive when the home team is favored.
    df["team_spread"] = np.where(home, df["spread_line"], -df["spread_line"])
    df["implied_team_total"] = df["total_line"] / 2 + df["team_spread"] / 2
    # What Vegas expects the opponent to score: the main signal for a team defense.
    df["opp_implied_total"] = df["total_line"] - df["implied_team_total"]
    df["rest_days"] = np.where(home, df["home_rest"], df["away_rest"])
    df["opp_rest_days"] = np.where(home, df["away_rest"], df["home_rest"])
    df["is_dome"] = df["roof"].isin(["dome", "closed"]).astype(int)
    df = _fill_missing_lines(df, games)
    return df.drop(columns=["home_team", "away_team", "home_rest", "away_rest", "spread_line",
                            "roof"])


PRIOR_GAMES, PRIOR_KEPT = 2, 0.6


def _team_implied_history(games: pd.DataFrame) -> pd.DataFrame:
    """What Vegas thinks of each team's offense: its average implied total over its games so
    far that season (only games that have lines), one row per team-game.

    Last season counts as PRIOR_GAMES more games, pulled 40% of the way to the league average
    (about how much of a team's edge is gone a year later). A week 0 row holds just that, for
    when a season has no lines yet. Tested on 2019-2026: this predicts a team's later lines
    better than its average alone through week 8 or so, and as well after that.
    """
    g = games.dropna(subset=["spread_line", "total_line"])
    sides = [pd.DataFrame({"season": g["season"], "week": g["week"], "team": g[team],
                           "implied": g["total_line"] / 2 + sign * g["spread_line"] / 2})
             for team, sign in (("home_team", 1), ("away_team", -1))]
    t = pd.concat(sides).sort_values(["season", "team", "week"])
    last = t.groupby(["season", "team"])["implied"].mean()
    league = last.groupby("season").transform("mean")
    prior = (league + PRIOR_KEPT * (last - league)).rename("prior").reset_index()
    prior["season"] += 1
    t = t.merge(prior, on=["season", "team"], how="left")
    by_team = t.groupby(["season", "team"])["implied"]
    n, total = by_team.cumcount() + 1, by_team.cumsum()
    t["avg_implied"] = ((total + PRIOR_GAMES * t["prior"]) / (n + PRIOR_GAMES)).fillna(total / n)
    t = pd.concat([t, prior.assign(week=0, avg_implied=prior["prior"])], ignore_index=True)
    t["week"] = t["week"].astype("int64")
    return t[["season", "team", "week", "avg_implied"]].sort_values("week")


def _fill_missing_lines(df: pd.DataFrame, games: pd.DataFrame) -> pd.DataFrame:
    """Fill Vegas lines for games that don't have them yet.

    Sportsbooks post lines about a week ahead, so rest-of-season projections (weeks 2+ out)
    had no spread or total. The model was trained on games that all had lines, so it read
    "missing" as a bad sign and projected those weeks about 25% lower across the board.
    A missing line becomes each team's usual implied total (_team_implied_history), combined
    into a total and spread the same way real lines are. Only earlier weeks are used, so
    nothing leaks.
    """
    missing = df["total_line"].isna() | df["team_spread"].isna()
    if not missing.any():
        return df
    hist = _team_implied_history(games)
    rows = df.loc[missing, ["season", "week", "team", "opponent"]].copy()
    rows["_row"] = rows.index
    rows["week"] = rows["week"].astype("int64")
    rows = rows.sort_values("week")
    own = pd.merge_asof(rows, hist, on="week", by=["season", "team"],
                        allow_exact_matches=False)
    opp = pd.merge_asof(rows, hist.rename(columns={"team": "opponent"}), on="week",
                        by=["season", "opponent"], allow_exact_matches=False)
    it = own.set_index("_row")["avg_implied"]
    oit = opp.set_index("_row")["avg_implied"]
    ok = it.notna() & oit.reindex(it.index).notna()
    idx = it.index[ok]
    it, oit = it[idx], oit.reindex(idx)
    df.loc[idx, "implied_team_total"] = it
    df.loc[idx, "opp_implied_total"] = oit
    df.loc[idx, "total_line"] = it + oit
    df.loc[idx, "team_spread"] = it - oit
    return df


def build_features(targets: pd.DataFrame, history: pd.DataFrame, games: pd.DataFrame,
                   players: pd.DataFrame, asof: tuple[int, int] | None = None,
                   roster_weeks: pd.DataFrame | None = None,
                   injuries: pd.DataFrame | None = None,
                   charts: pd.DataFrame | None = None,
                   adp: pd.DataFrame | None = None) -> pd.DataFrame:
    """Attach pre-game features to `targets`.

    `targets` needs: player_id, position, season, week, game_id, team, opponent
    (plus the target column if it's training data). `history` comes from `prepare_history`.

    `asof=(season, week)` computes form features as known before that week instead of before
    each row's own week. Used for rest-of-season projections: week 17 projected from today
    should use today's form (and not look like the player sat out 3 games).

    `roster_weeks` and `injuries` tell the role and injury features which teammates are
    available (see context.py); without them everyone in `targets` counts as healthy.
    """
    tg = targets.copy()
    tg["t"] = _t(tg["season"], tg["week"])
    tg["t_join"] = tg["t"] if asof is None else _t(*asof)
    tg["ref_week"] = tg["week"] if asof is None else asof[1]
    tg = tg.sort_values("t_join")

    # Player form: latest history row strictly before the target (or as-of) week.
    roll = _player_rolling(history).rename(columns={"season": "last_season",
                                                    "week": "last_week", "t": "t_join"})
    roll = roll.sort_values("t_join")
    df = pd.merge_asof(tg, roll, on="t_join", by="player_id", allow_exact_matches=False)

    # Season-to-date features only make sense within the same season.
    new_season = df["last_season"] != df["season"]
    std_cols = [c for c in df.columns if c.startswith("std_")]
    df.loc[new_season, std_cols] = np.nan
    df.loc[new_season, "games_season"] = 0
    df["games_season"] = df["games_season"].fillna(0)
    df["games_career"] = df["games_career"].fillna(0)
    df["weeks_since_last_game"] = np.where(new_season, np.nan,
                                           df["ref_week"] - df["last_week"])

    df = add_context(df, history, roster_weeks, injuries, charts, adp)

    # Opponent defense vs this position.
    dfn = _defense_rolling(history).rename(columns={"t": "t_join"}).sort_values("t_join")
    df = pd.merge_asof(df.sort_values("t_join"), dfn, on="t_join", by=["opponent", "position"],
                       allow_exact_matches=False)
    df.loc[df["def_season"] != df["season"], "def_std_pts_allowed"] = np.nan

    df = df.merge(_prior_season(history), on=["player_id", "season"], how="left")
    df = _game_context(df, games)

    bd = players.set_index("gsis_id")["birth_date"]
    birth = pd.to_datetime(df["player_id"].map(bd), errors="coerce")
    df["age"] = (pd.to_datetime(df["game_date"]) - birth).dt.days / 365.25

    df["position"] = pd.Categorical(df["position"], categories=list(ALL_POSITIONS))
    df = df.drop(columns=["last_season", "last_week", "def_season", "t_join", "ref_week"])
    df = df.reset_index(drop=True)
    # Fixed dtypes regardless of input: an int column becomes float as soon as one row is
    # missing, and we want training and inference frames to be identical in schema.
    num = [c for c in dict.fromkeys(feature_columns(df) + special_feature_columns(df))
           if c != "position"]
    df[num] = df[num].astype("float64")
    return df


def feature_columns(df: pd.DataFrame) -> list[str]:
    """Columns the model trains on (everything that isn't an id, label, or raw stat)."""
    # "def_roll"/"def_std" (opponent-vs-position features), not raw "def_" defense stats.
    prefixes = ("roll", "std_", "def_roll", "def_std", "prev_season_")
    extra = ["games_season", "games_career", "weeks_since_last_game", "is_home", "team_spread",
             "total_line", "implied_team_total", "rest_days", "opp_rest_days", "div_game",
             "is_dome", "age", "week", "position"]
    return ([c for c in df.columns if c.startswith(prefixes)] + [c for c in extra if c in df]
            + [c for c in CONTEXT_FEATURES if c in df])


def special_feature_columns(df: pd.DataFrame) -> list[str]:
    """Features for the kicker / team-defense model.

    Kickers and defenses have no targets, carries or snap shares, so this is the subset that
    means something for them: recent and season scoring, how the opponent has fared against
    the position, and the game environment (Vegas totals drive both kicker volume and
    points allowed).
    """
    cols = [f"{w}_fantasy_points" for w in ("roll3", "roll5", "std")]
    cols += ["roll8_fp_std", "roll5_fp_max", "def_roll5_pts_allowed", "def_std_pts_allowed",
             "prev_season_ppg", "prev_season_games", "games_season", "games_career",
             "weeks_since_last_game", "is_home", "team_spread", "total_line",
             "implied_team_total", "opp_implied_total", "rest_days", "opp_rest_days",
             "div_game", "is_dome", "week", "position"]
    return [c for c in cols if c in df.columns]


def training_targets(history: pd.DataFrame) -> pd.DataFrame:
    """Every historical player-game becomes a training row (label = points scored)."""
    return history[["player_id", "player_name", "position", "season", "week", "game_id",
                    "team", "opponent", TARGET]].copy()


def inference_targets(season: int, week: int, roster_weeks: pd.DataFrame,
                      games: pd.DataFrame, players: pd.DataFrame,
                      injuries: pd.DataFrame | None = None) -> pd.DataFrame:
    """Rows for an upcoming week: active-roster players whose team has a game that week.

    Players ruled out or doubtful on that week's injury report are left out, so they get no
    projection that week (later weeks are unaffected).
    """
    r = latest_rosters(season, week, roster_weeks)
    r = r[r["status"] == "ACT"]
    if injuries is not None and not injuries.empty:
        i = injuries[(injuries["season"] == season) & (injuries["week"] == week)
                     & (injuries["injury_report"] >= DOUBTFUL)]
        r = r[~r["player_id"].isin(i["player_id"])]
    g = games[(games["season"] == season) & (games["week"] == week)
              & (games["game_type"] == "REG")]
    home = g[["game_id", "home_team", "away_team"]].rename(
        columns={"home_team": "team", "away_team": "opponent"})
    away = g[["game_id", "home_team", "away_team"]].rename(
        columns={"away_team": "team", "home_team": "opponent"})
    sched = pd.concat([home, away], ignore_index=True)
    out = r[["player_id", "team", "position"]].merge(sched, on="team", how="inner")
    # Every team playing this week fields a defense; its player_id is the team code.
    defenses = sched.assign(player_id=sched["team"], position="DEF")
    out = pd.concat([out, defenses[out.columns]], ignore_index=True)
    out["season"], out["week"] = season, week
    names = players.set_index("gsis_id")["name"]
    out["player_name"] = out["player_id"].map(names)
    return out.drop_duplicates("player_id")
