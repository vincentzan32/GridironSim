"""Usage, role and injury features: what a player's workload is worth, where he stands among
the teammates available this week, and whose work is up for grabs.

Leakage rules, on top of the ones in build.py:
- Form comes from `merge_asof(..., allow_exact_matches=False)`: only games before the week.
- A teammate counts as out only from what is public before kickoff: the final injury report
  (Out / Doubtful) or a reserve list. Game-day inactives (INA) are not used.
"""

import numpy as np
import pandas as pd

# Expected points / TDs from the ffverse opportunity model: what an average player would have
# scored from the same targets, carries and throws. Less noisy than points actually scored.
EXPECTED = ["x_points", "x_rec_points", "x_rush_points", "x_pass_points", "x_tds"]
EWM_STATS = ["fantasy_points", "x_points", "target_share", "carry_share", "offense_pct",
             "attempts", "epa_per_att"]
HALF_LIVES = (2, 8)  # games: one fast (current role), one slow (true talent, spans seasons)
LAST_STATS = ["fantasy_points", "x_points", "targets", "carries", "offense_pct"]

FORM_FEATURES = (
    [f"{p}_{c}" for p in ("xroll3", "xroll6") for c in EXPECTED]
    + [f"ewm{h}_{c}" for h in HALF_LIVES for c in EWM_STATS]
    + [f"last_{c}" for c in LAST_STATS]
)
CHART_FEATURES = ["chart_depth", "chart_rank", "adp"]
ROLE_FEATURES = ["pos_rank", "pos_x_share", "is_qb1", "new_team", "qb_epa", "qb_attempts",
                 "qb_points"]
HEALTH_FEATURES = ["injury_report", "practice_report"] + [
    f"vacated_{scope}_{c}" for scope in ("team", "pos") for c in ("targets", "carries", "x")]
CONTEXT_FEATURES = FORM_FEATURES + ROLE_FEATURES + CHART_FEATURES + HEALTH_FEATURES

UNDRAFTED = 300.0
DOUBTFUL = 2  # injury_report: 0 none, 1 questionable, 2 doubtful, 3 out
RECENT_GAMES = 6  # an absent player's work is "vacated" only if he played for the team lately
VACATED = {"targets": "ewm2_target_share", "carries": "ewm2_carry_share", "x": "ewm2_x_points"}
TEAM_WEEK = ["team", "season", "week"]


def latest_rosters(season: int, week: int, roster_weeks: pd.DataFrame) -> pd.DataFrame:
    """Every rostered player (any status) for a week, one row per player.

    Each team's roster is its latest published one up to `week`, chosen per team: a team on
    bye in the newest roster week has no rows that week, and a league-wide "latest week"
    would drop all of its players from every later week. A player traded mid-season appears
    on two teams' latest rosters: keep the newer one.
    """
    r = roster_weeks[(roster_weeks["season"] == season) & (roster_weeks["week"] <= week)]
    r = r[r["week"] == r.groupby("team")["week"].transform("max")]
    return (r.sort_values("week", ascending=False, kind="stable")
            .drop_duplicates("player_id").assign(week=week))


def player_form(h: pd.DataFrame) -> pd.DataFrame:
    """Usage form per player as of the end of each game he played (inclusive)."""
    h = h.sort_values(["player_id", "t"]).reset_index(drop=True)
    for c in EXPECTED + ["passing_epa"]:
        if c not in h:
            h[c] = np.nan
    team_carries = h.groupby(TEAM_WEEK)["carries"].transform("sum")
    h["carry_share"] = h["carries"] / team_carries.replace(0, np.nan)
    h["epa_per_att"] = h["passing_epa"] / h["attempts"].where(h["attempts"] >= 5)
    g = h.groupby("player_id")
    cols = {}
    for name, n in (("xroll3", 3), ("xroll6", 6)):
        for c in EXPECTED:
            cols[f"{name}_{c}"] = (g[c].rolling(n, min_periods=1).mean()
                                   .reset_index(level=0, drop=True))
    for hl in HALF_LIVES:
        for c in EWM_STATS:
            cols[f"ewm{hl}_{c}"] = (g[c].ewm(halflife=hl, ignore_na=True).mean()
                                    .reset_index(level=0, drop=True))
    for c in LAST_STATS:
        cols[f"last_{c}"] = h[c]
    keys = h[["player_id", "t", "season", "week", "team"]].rename(columns={
        "t": "t_join", "season": "form_season", "week": "form_week", "team": "form_team"})
    return pd.concat([keys, pd.DataFrame(cols)], axis=1).astype({"t_join": "int64"})


def _week_players(targets: pd.DataFrame, roster_weeks: pd.DataFrame | None) -> pd.DataFrame:
    """Everyone on a roster in each target week, plus any target the rosters are missing."""
    own = targets[["player_id", *TEAM_WEEK, "position", "t_join"]].assign(status="ACT")
    own["position"] = own["position"].astype(str)
    if roster_weeks is None or roster_weeks.empty:
        return own
    weeks = targets[["season", "week", "t_join"]].drop_duplicates()
    frames = []
    for season, week, t_join in weeks.itertuples(index=False):
        r = latest_rosters(season, week, roster_weeks)
        frames.append(r[["player_id", *TEAM_WEEK, "position", "status"]].assign(t_join=t_join))
    return pd.concat([*frames, own], ignore_index=True).drop_duplicates(
        ["player_id", "season", "week"], keep="first")


def _add_charts(p: pd.DataFrame, out: pd.Series, charts: pd.DataFrame | None,
                adp: pd.DataFrame | None) -> pd.DataFrame:
    """Depth chart and preseason draft position: what a player's role is *meant* to be, which
    past usage can't show for a new starter, a rookie or someone who changed teams.

    chart_depth: 1 = listed starter (NaN: not on the chart).
    chart_rank: place at the position once absent teammates are skipped, so the backup is
    first when the starter is out.
    adp: average draft position before the season; UNDRAFTED if nobody drafted him.
    """
    if charts is None or charts.empty:
        p["chart_depth"] = np.nan
    else:
        c = charts[["player_id", "season", "week", "team", "depth"]].rename(
            columns={"depth": "chart_depth"})
        p = p.merge(c, on=["player_id", *TEAM_WEEK], how="left")
    here = ~out.to_numpy() & p["chart_depth"].notna()
    order = p.loc[here].sort_values(["chart_depth", "ewm2_x_points"], ascending=[True, False],
                                    kind="stable")
    p["chart_rank"] = order.groupby([*TEAM_WEEK, "position"]).cumcount() + 1.0
    if adp is None or adp.empty:
        p["adp"] = np.nan
    else:
        p = p.merge(adp[["player_id", "season", "adp"]], on=["player_id", "season"], how="left")
        p.loc[p["season"].isin(adp["season"]), "adp"] = p["adp"].fillna(UNDRAFTED)
    return p


def add_context(targets: pd.DataFrame, history: pd.DataFrame,
                roster_weeks: pd.DataFrame | None = None,
                injuries: pd.DataFrame | None = None,
                charts: pd.DataFrame | None = None,
                adp: pd.DataFrame | None = None) -> pd.DataFrame:
    """Attach CONTEXT_FEATURES. `targets` needs player_id, team, position, season, week and
    `t_join` (form is taken from games strictly before it)."""
    offense = history[history["position"].astype(str).isin(["QB", "RB", "WR", "TE"])]
    p = _week_players(targets[targets["position"].astype(str).isin(["QB", "RB", "WR", "TE"])],
                      roster_weeks)
    p = p[p["position"].isin(["QB", "RB", "WR", "TE"])].copy()
    if injuries is not None and not injuries.empty:
        p = p.merge(injuries[["player_id", "season", "week", "injury_report",
                              "practice_report"]], on=["player_id", "season", "week"], how="left")
    for c in ("injury_report", "practice_report"):
        p[c] = p[c].fillna(0).astype(float) if c in p else 0.0

    p["t_join"] = p["t_join"].astype("int64")
    p = pd.merge_asof(p.sort_values("t_join"), player_form(offense).sort_values("t_join"),
                      on="t_join", by="player_id", allow_exact_matches=False)
    p.loc[p["season"] - p["form_season"] > 1, FORM_FEATURES] = np.nan  # out over a year
    asof_week = p["t_join"] - p["season"] * 100
    same_season = p["season"] == p["form_season"]
    games_ago = asof_week - p["form_week"]
    p["new_team"] = (p["form_team"] != p["team"]).astype(float)
    recent = same_season & (games_ago <= RECENT_GAMES) & (p["new_team"] == 0)
    out = (p["injury_report"] >= DOUBTFUL) | ~p["status"].isin(["ACT", "INA"])

    # Work left behind by absent teammates (a player's own share never counts as vacated).
    for name, col in VACATED.items():
        lost = p[col].fillna(0) * out * recent
        for scope, keys in (("team", TEAM_WEEK), ("pos", [*TEAM_WEEK, "position"])):
            total = lost.groupby([p[k] for k in keys]).transform("sum")
            p[f"vacated_{scope}_{name}"] = total - lost

    # Pecking order among the available players at the position, by recent expected points.
    keys = [p.loc[~out, k] for k in [*TEAM_WEEK, "position"]]
    x = p.loc[~out, "ewm2_x_points"].fillna(0)
    p["pos_rank"] = x.groupby(keys).rank(ascending=False, method="first")
    p["pos_x_share"] = x / x.groupby(keys).transform("sum").replace(0, np.nan)

    p = _add_charts(p, out, charts, adp)

    # The team's likely starting QB: the highest on the depth chart who is available, else
    # the one with the most recent attempts, discounted for weeks missed.
    qb = p[~out & (p["position"] == "QB")].copy()
    missed = (games_ago.loc[qb.index] - 1).clip(0, 8).where(same_season.loc[qb.index], 0)
    qb["pick"] = qb["ewm2_attempts"].fillna(0) * recent.loc[qb.index] / (1 + 0.3 * missed)
    qb = (qb.sort_values(["chart_depth", "pick"], ascending=[True, False], kind="stable")
          .drop_duplicates(TEAM_WEEK)
          .rename(columns={"player_id": "qb_id", "ewm8_epa_per_att": "qb_epa",
                           "ewm8_attempts": "qb_attempts", "ewm8_fantasy_points": "qb_points"}))
    p = p.merge(qb[[*TEAM_WEEK, "qb_id", "qb_epa", "qb_attempts", "qb_points"]],
                on=TEAM_WEEK, how="left")
    p["is_qb1"] = (p["player_id"] == p["qb_id"]).astype(float)

    return targets.merge(p[["player_id", "season", "week", *CONTEXT_FEATURES]],
                         on=["player_id", "season", "week"], how="left").copy()
