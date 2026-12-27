"""Season-long projections for the draft board.

The weekly model can't answer "how many points will he score next season?", so this is a
small model of its own: for each position, a curve from draft-market rank (the 5th RB taken,
by average draft position) to the points such players went on to score, fit on every past
season with ADP (2020 on). Missed games count: the target is the season total.

Why only ADP? Adding a player's own record (points and expected points per game, games
missed, age) was tested walk-forward on 2022-2026 and didn't help: the market already knows
all of it, plus trades, depth charts and rookies. What ADP doesn't give is points, and
points are what value over replacement and draft strategy need (frontend/src/draft.ts).
"""

import logging
from collections.abc import Callable
from pathlib import Path

import numpy as np
import pandas as pd
from sqlalchemy import Engine, text

from ffproj.config import ALL_POSITIONS, PROJECT_ROOT, SCORING_FORMATS
from ffproj.db.models import DraftPlayer
from ffproj.db.upsert import upsert_df
from ffproj.ingest.sleeper_players import norm_name

log = logging.getLogger(__name__)

ADP_URL = "https://api.sleeper.com/projections/nfl/{season}"
ADP_HISTORY = PROJECT_ROOT / "model_artifacts" / "adp_history.csv"  # past seasons, committed
FIRST_ADP_SEASON = 2020
ADP_KEYS = {"ppr": "adp_ppr", "half": "adp_half_ppr", "std": "adp_std"}
MAX_ADP = 300
MIN_POINTS = 5.0  # floor for a projected season
NEIGHBORS = 6  # ranges come from players drafted within this many spots at the position
LAST_WEEK = 17  # fantasy seasons end here; a season is only learned from once it has
ADP_COLUMNS = ["season", "sleeper_id", "name", "position", "team", *ADP_KEYS]


# ----------------------------------------------------------------------- ADP
def parse_adp(raw: list[dict], season: int) -> pd.DataFrame:
    """ADP rows from Sleeper's season endpoint. Sleeper writes 999 for "undrafted"."""
    rows = []
    for r in raw:
        p, stats = r.get("player") or {}, r.get("stats") or {}
        adp = {f: stats.get(k) for f, k in ADP_KEYS.items()}
        adp = {f: float(v) if v and v < MAX_ADP else np.nan for f, v in adp.items()}
        if p.get("position") not in ALL_POSITIONS or all(np.isnan(v) for v in adp.values()):
            continue
        rows.append({"season": season, "sleeper_id": str(r["player_id"]),
                     "name": f"{p.get('first_name', '')} {p.get('last_name', '')}".strip(),
                     "position": p["position"], "team": r.get("team") or p.get("team"), **adp})
    return pd.DataFrame(rows, columns=ADP_COLUMNS)


def fetch_adp(season: int) -> pd.DataFrame:
    import httpx
    r = httpx.get(ADP_URL.format(season=season), timeout=60, params=[
        ("season_type", "regular"), *(("position[]", p) for p in ALL_POSITIONS)])
    r.raise_for_status()
    return parse_adp(r.json(), season)


def load_adp(target: int, path: Path = ADP_HISTORY, fetch: Callable = fetch_adp) -> pd.DataFrame:
    """ADP for every season from 2020 to `target`. Finished drafts come from the committed
    file; the coming season's (and any season missing from the file) is read live."""
    have = (pd.read_csv(path, dtype={"sleeper_id": str}) if path.exists()
            else pd.DataFrame(columns=ADP_COLUMNS))
    have = have[have["season"] < target]
    frames = [have]
    for s in range(FIRST_ADP_SEASON, target + 1):
        if s not in set(have["season"]):
            frames.append(fetch(s))
    return pd.concat([f for f in frames if not f.empty], ignore_index=True)


def with_player_ids(adp: pd.DataFrame, players: pd.DataFrame) -> pd.DataFrame:
    """ADP rows with our player id. Someone we can't match keeps "sleeper-<id>": a rookie can
    be drafted before nflverse knows him."""
    ids = players.dropna(subset=["sleeper_id"]).drop_duplicates("sleeper_id")
    names = {(norm_name(n), p): g for g, n, p in zip(
        players["gsis_id"], players["name"].fillna(""), players["position"], strict=True)}
    d = adp.copy()
    d["player_id"] = d["sleeper_id"].astype(str).map(
        dict(zip(ids["sleeper_id"].astype(str), ids["gsis_id"], strict=True)))
    dst = d["position"] == "DEF"
    d.loc[dst, "player_id"] = d.loc[dst, "sleeper_id"].replace({"LAR": "LA"})
    # nflverse has no Sleeper id for some players: fall back to name and position.
    by_name = pd.Series([names.get((norm_name(n), p)) for n, p in
                         zip(d["name"], d["position"], strict=True)], index=d.index, dtype=object)
    d["player_id"] = d["player_id"].fillna(by_name)
    d["player_id"] = d["player_id"].fillna("sleeper-" + d["sleeper_id"].astype(str))
    return d


def preseason_adp(players: pd.DataFrame, season: int, path: Path = ADP_HISTORY,
                  fetch: Callable = fetch_adp) -> pd.DataFrame:
    """Draft position before each season up to `season`, for the weekly model's features: one
    row per player-season, a column per scoring format. Only a season missing from the
    committed file is downloaded; if that fails, that season simply has none."""
    have = (pd.read_csv(path, dtype={"sleeper_id": str}) if path.exists()
            else pd.DataFrame(columns=ADP_COLUMNS))
    frames = [have[have["season"] <= season]]
    if season not in set(have["season"]):
        try:
            frames.append(fetch(season))
        except Exception as e:  # projections without it beat no projections
            log.warning("no ADP for %s: %s", season, e)
    frames = [f for f in frames if not f.empty]
    if not frames:
        return pd.DataFrame(columns=["player_id", "season", *ADP_KEYS])
    d = with_player_ids(pd.concat(frames, ignore_index=True), players)
    return d[["player_id", "season", *ADP_KEYS]].drop_duplicates(["player_id", "season"])


# ----------------------------------------------------------------------- features
def season_totals(player_weeks: pd.DataFrame, fmt: str) -> pd.DataFrame:
    """Points and games per player and regular season, in a scoring format."""
    off = 1.0 - SCORING_FORMATS[fmt]
    g = player_weeks[player_weeks["season_type"] == "REG"]
    pts = g["fantasy_points_ppr"] - off * g["receptions"].fillna(0)
    return (pd.DataFrame({"player_id": g["player_id"], "season": g["season"], "points": pts})
            .groupby(["player_id", "season"])
            .agg(points=("points", "sum"), games=("points", "size")).reset_index())


def draft_frame(adp: pd.DataFrame, totals: pd.DataFrame, players: pd.DataFrame, fmt: str
                ) -> pd.DataFrame:
    """One row per drafted player-season: what was known before the season
    (ADP, `rank` within the position, age, last season), and `points`
    (what he went on to score; 0 if he never played, missing if the season isn't played)."""
    d = with_player_ids(adp.dropna(subset=[fmt]).rename(columns={fmt: "adp"}), players)
    d["rank"] = d.groupby(["season", "position"])["adp"].rank(method="first")
    prev = totals.assign(season=totals["season"] + 1).rename(
        columns={"games": "last_games", "points": "last_points"})
    d = d.merge(prev, on=["player_id", "season"], how="left")
    born = players.drop_duplicates("gsis_id").set_index("gsis_id")["birth_date"]
    d["age"] = (pd.to_datetime(d["season"].astype(str) + "-09-01") - pd.to_datetime(
        d["player_id"].map(born), errors="coerce")).dt.days / 365.25
    now = totals[["player_id", "season", "points"]]
    d = d.merge(now, on=["player_id", "season"], how="left")
    known = ~d["player_id"].str.startswith("sleeper-")  # else we can't tell what he scored
    played = d["season"].isin(set(totals["season"])) & known
    d.loc[played, "points"] = d.loc[played, "points"].fillna(0.0)
    return d.drop_duplicates(["player_id", "season"]).reset_index(drop=True)


# ----------------------------------------------------------------------- model
def _design(rank: pd.Series) -> np.ndarray:
    """Points fall fast over the first few players at a position, then slowly: log + linear."""
    r = rank.to_numpy(dtype=float)
    return np.column_stack([np.ones(len(r)), np.log(r), r])


def _spread(rank: np.ndarray, ratio: np.ndarray, n: int) -> tuple[np.ndarray, np.ndarray]:
    """10th and 90th percentile of actual / projected points at ranks 1..n, from players
    drafted nearby: early picks bust far less often than late ones.

    "weibull" is the sample quantile for predicting the *next* value: with a few dozen
    neighbors the default one is too narrow (73% of results inside instead of 77%, 2022-25)."""
    near = [ratio[np.abs(rank - r) <= max(NEIGHBORS, r / 2)] for r in range(1, n + 1)]
    return (np.array([np.quantile(x, 0.10, method="weibull") for x in near]),
            np.array([np.quantile(x, 0.90, method="weibull") for x in near]))


class RankCurve:
    """Season points by position rank, with an 80% range."""

    def __init__(self) -> None:
        self.fits: dict[str, dict] = {}

    def fit(self, d: pd.DataFrame) -> "RankCurve":
        for pos, g in d.groupby("position"):
            y = g["points"].to_numpy(dtype=float)
            X = _design(g["rank"])
            coef = np.linalg.lstsq(X, y, rcond=None)[0]
            # Points at ranks 1, 2, 3...: never rising with rank, never below the floor.
            ranks = pd.Series(np.arange(1, int(g["rank"].max()) + 1))
            curve = np.maximum(np.minimum.accumulate(_design(ranks) @ coef), MIN_POINTS)
            low, high = _spread(g["rank"].to_numpy(), y / curve[g["rank"].astype(int) - 1],
                                len(curve))
            self.fits[pos] = {"curve": curve, "low": curve * low, "high": curve * high}
        return self

    def predict(self, d: pd.DataFrame) -> pd.DataFrame:
        """points, low, high."""
        out = pd.DataFrame(MIN_POINTS, index=d.index, columns=["points", "low", "high"])
        for pos, f in self.fits.items():
            g = d[d["position"] == pos]
            # Past the deepest rank ever seen, hold the curve flat rather than extrapolate.
            i = g["rank"].astype(int).clip(upper=len(f["curve"])) - 1
            for col, key in (("points", "curve"), ("low", "low"), ("high", "high")):
                out.loc[g.index, col] = f[key][i]
        return out


def build_board(engine: Engine, target: int, adp: pd.DataFrame | None = None) -> int:
    """Project every player with an ADP for season `target` and store the board, in every
    scoring format. Replaces that season's board. Returns the number of rows."""
    adp = load_adp(target) if adp is None else adp
    if not (adp["season"] == target).any():
        log.warning("no ADP for %s yet: draft board not updated", target)
        return 0
    with engine.connect() as conn:
        pw = pd.read_sql("select player_id, season, week, season_type, receptions, "
                         "fantasy_points_ppr from player_weeks", conn)
        players = pd.read_sql("select * from players", conn)
    last = pw[pw["season_type"] == "REG"].groupby("season")["week"].max()
    finished = set(last[last >= LAST_WEEK].index)
    rows = []
    for fmt in SCORING_FORMATS:
        d = draft_frame(adp, season_totals(pw, fmt), players, fmt)
        past, coming = d[d["season"].isin(finished - {target})], d[d["season"] == target]
        p = RankCurve().fit(past.dropna(subset=["points"])).predict(coming)
        rows.append(pd.DataFrame({
            "player_id": coming["player_id"], "season": target, "scoring": fmt,
            "name": coming["name"], "position": coming["position"], "team": coming["team"],
            "age": coming["age"].round(1), "adp": coming["adp"], **p.round(1),
            "last_points": coming["last_points"].round(1), "last_games": coming["last_games"]}))
    board = pd.concat(rows).drop_duplicates(["player_id", "scoring"])
    with engine.begin() as conn:
        conn.execute(text("delete from draft_board where season = :s"), {"s": target})
    return upsert_df(engine, DraftPlayer.__table__, board, ["player_id", "season", "scoring"])
