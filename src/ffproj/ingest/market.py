"""Other sites' weekly projections (Sleeper and ESPN), for benchmarking and blending.

Both are public JSON endpoints that keep past weeks. We read the projected *stat line* and
score it with our own rules, so every source is compared on the same scoring (ESPN's default
takes 2 points for an interception, this league takes 1).

Output: one row per (player_id, season, week, source) with `points` in full PPR and
`receptions`, from which half-PPR and standard follow (points - 0.5 or 1 per reception).
"""

import json
import logging
from collections.abc import Callable
from pathlib import Path

import pandas as pd
from sqlalchemy import Engine, text

from ffproj.config import LEAGUE_SCORING, RAW_DIR, ScoringRules
from ffproj.db.models import MarketProjection
from ffproj.db.upsert import upsert_df

log = logging.getLogger(__name__)

SOURCES = ("sleeper", "espn")
SLEEPER_URL = "https://api.sleeper.com/projections/nfl/{season}/{week}"
ESPN_URL = ("https://lm-api-reads.fantasy.espn.com/apis/v3/games/ffl/seasons/{season}"
            "/segments/0/leaguedefaults/3")
COLUMNS = ["source", "source_id", "position", "team", "season", "week", "points", "receptions"]

# ScoringRules field -> each site's name for the stat.
SLEEPER_STATS = {
    "passing_yards": "pass_yd", "passing_tds": "pass_td", "passing_interceptions": "pass_int",
    "passing_2pt_conversions": "pass_2pt", "rushing_yards": "rush_yd", "rushing_tds": "rush_td",
    "rushing_2pt_conversions": "rush_2pt", "receptions": "rec", "receiving_yards": "rec_yd",
    "receiving_tds": "rec_td", "receiving_2pt_conversions": "rec_2pt", "fumbles_lost": "fum_lost",
}
ESPN_STATS = {
    "passing_yards": "3", "passing_tds": "4", "passing_2pt_conversions": "19",
    "passing_interceptions": "20", "rushing_yards": "24", "rushing_tds": "25",
    "rushing_2pt_conversions": "26", "receiving_yards": "42", "receiving_tds": "43",
    "receiving_2pt_conversions": "44", "receptions": "53", "fumbles_lost": "72",
}
ESPN_POSITIONS = {1: "QB", 2: "RB", 3: "WR", 4: "TE"}
OFFENSE = ("QB", "RB", "WR", "TE")


def score(stats: dict, names: dict[str, str], rules: ScoringRules = LEAGUE_SCORING) -> float:
    """Fantasy points of a projected stat line under our rules."""
    return sum(getattr(rules, field) * float(stats.get(key) or 0) for field, key in names.items())


def parse_sleeper(raw: list[dict], season: int, week: int) -> pd.DataFrame:
    """Rows from a Sleeper projections response. Players without a projection are dropped
    (Sleeper lists everyone; the ones it doesn't expect to play have no points)."""
    rows = []
    for r in raw:
        stats, pos = r.get("stats") or {}, (r.get("player") or {}).get("position")
        if "pts_ppr" not in stats and "pts_std" not in stats:
            continue
        if pos in OFFENSE:
            points = score(stats, SLEEPER_STATS)
        elif pos in ("K", "DEF"):  # their scoring is Sleeper's default already
            points = float(stats.get("pts_std") or stats.get("pts_ppr") or 0)
        else:
            continue
        rows.append(("sleeper", str(r["player_id"]), pos, r.get("team"), season, week,
                     points, float(stats.get("rec") or 0)))
    return pd.DataFrame(rows, columns=COLUMNS)


def parse_espn(raw: dict, season: int, week: int) -> pd.DataFrame:
    """Rows from an ESPN player-info response: the weekly projection (statSourceId 1) of
    each offensive player. A zero projection means "not expected to play", so it's dropped."""
    rows = []
    for item in raw.get("players") or []:
        p = item["player"]
        pos = ESPN_POSITIONS.get(p.get("defaultPositionId"))
        if pos is None:
            continue
        for s in p.get("stats") or []:
            if (s.get("statSourceId"), s.get("statSplitTypeId"), s.get("scoringPeriodId"),
                    s.get("seasonId")) != (1, 1, week, season):
                continue
            points = score(s.get("stats") or {}, ESPN_STATS)
            if points:
                rows.append(("espn", str(p["id"]), pos, None, season, week, points,
                             float((s.get("stats") or {}).get("53") or 0)))
    return pd.DataFrame(rows, columns=COLUMNS)


def _get_sleeper(season: int, week: int) -> list[dict]:
    import httpx
    r = httpx.get(SLEEPER_URL.format(season=season, week=week), timeout=60, params=[
        ("season_type", "regular"), *(("position[]", p) for p in (*OFFENSE, "K", "DEF"))])
    r.raise_for_status()
    return r.json()


def _get_espn(season: int, week: int) -> dict:
    import httpx
    want = {"players": {
        "limit": 1500, "filterSlotIds": {"value": [0, 2, 4, 6]},
        "sortPercOwned": {"sortPriority": 1, "sortAsc": False},
        # Only this week's projection ("11" + season + week), not the whole season's stats.
        "filterStatsForTopScoringPeriodIds": {"value": 1,
                                              "additionalValue": [f"11{season}{week}"]}}}
    r = httpx.get(ESPN_URL.format(season=season), timeout=90,
                  params={"view": "kona_player_info", "scoringPeriodId": week},
                  headers={"X-Fantasy-Filter": json.dumps(want)})
    r.raise_for_status()
    return r.json()


FETCH: dict[str, Callable] = {"sleeper": _get_sleeper, "espn": _get_espn}
PARSE: dict[str, Callable] = {"sleeper": parse_sleeper, "espn": parse_espn}


def load_market(season: int, weeks: list[int], refresh: bool = False,
                cache_dir: Path = RAW_DIR / "market",
                fetch: dict[str, Callable] | None = None) -> pd.DataFrame:
    """Both sites' projections for some weeks, cached per source and week. A source that
    can't be reached is skipped with a warning: the app works without it."""
    fetch = fetch or FETCH
    frames = []
    for source in SOURCES:
        for week in weeks:
            path = cache_dir / f"{source}_{season}_{week:02d}.parquet"
            if refresh or not path.exists():
                try:
                    df = PARSE[source](fetch[source](season, week), season, week)
                except Exception as e:
                    log.warning("%s projections for %s week %s unavailable: %s",
                                source, season, week, e)
                    if not path.exists():
                        continue
                else:
                    path.parent.mkdir(parents=True, exist_ok=True)
                    df.to_parquet(path, index=False)
            frames.append(pd.read_parquet(path))
    frames = [f for f in frames if not f.empty]
    return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame(columns=COLUMNS)


def match_players(market: pd.DataFrame, players: pd.DataFrame,
                  directory: pd.DataFrame | None = None) -> pd.DataFrame:
    """Attach our player_id. Sleeper and ESPN ids come from the players table; Sleeper's own
    directory fills in players nflverse has no Sleeper id for. Defenses go by team code."""
    ids: dict[tuple[str, str], str] = {}
    if directory is not None:
        d = directory[directory["gsis_id"].notna()]
        ids.update({("sleeper", str(s)): g
                    for s, g in zip(d["sleeper_id"], d["gsis_id"], strict=True)})
    for source, col in (("sleeper", "sleeper_id"), ("espn", "espn_id")):
        have = players[players[col].notna()]
        ids.update({(source, str(s)): g for s, g in zip(have[col], have["gsis_id"], strict=True)})
    out = market.copy()
    out["player_id"] = [ids.get((s, i)) for s, i in zip(out["source"], out["source_id"],
                                                        strict=True)]
    dst = out["position"] == "DEF"
    out.loc[dst, "player_id"] = out.loc[dst, "source_id"].replace({"LAR": "LA"})
    out = out[out["player_id"].notna()]
    return out.drop_duplicates(["player_id", "season", "week", "source"])[
        ["player_id", "season", "week", "source", "points", "receptions"]].reset_index(drop=True)


def sync_market(engine: Engine, season: int, first_week: int, last_week: int = 18,
                directory: pd.DataFrame | None = None, load: Callable = load_market) -> int:
    """Store both sites' projections: re-read the weeks still to play, and fill in finished
    weeks of this season and last that aren't stored yet. A stored finished week is never
    touched again, so it stays what the sites said before kickoff. Returns rows written."""
    with engine.connect() as conn:
        players = pd.read_sql("select gsis_id, sleeper_id, espn_id from players", conn)
        have = {tuple(r) for r in conn.execute(text(
            "select distinct season, week from market_projections"))}
    past = [w for w in range(1, first_week) if (season, w) not in have]
    old = [w for w in range(1, last_week + 1) if (season - 1, w) not in have]
    frames = [load(season, list(range(first_week, last_week + 1)), refresh=True),
              load(season, past), load(season - 1, old)]
    rows = pd.concat([f for f in frames if not f.empty] or [pd.DataFrame(columns=COLUMNS)],
                     ignore_index=True)
    return upsert_df(engine, MarketProjection.__table__, match_players(rows, players, directory),
                     ["player_id", "season", "week", "source"])
