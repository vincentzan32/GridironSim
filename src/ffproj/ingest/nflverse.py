"""Fetch raw nflverse datasets, cached locally as parquet (one file per dataset-season).

nflreadpy returns polars DataFrames; we convert to pandas at this boundary so the rest
of the codebase (and scikit-learn / LightGBM) works with a single DataFrame library.
"""

import logging
from collections.abc import Callable
from datetime import date

import nflreadpy as nfl
import pandas as pd

from ffproj.config import RAW_DIR

log = logging.getLogger(__name__)

# dataset name -> function(seasons) returning a polars DataFrame
_LOADERS: dict[str, Callable] = {
    "player_stats": lambda seasons: nfl.load_player_stats(seasons, summary_level="week"),
    "rosters_weekly": nfl.load_rosters_weekly,
    "snap_counts": nfl.load_snap_counts,
    "schedules": nfl.load_schedules,
    "injuries": nfl.load_injuries,
    "depth_charts": nfl.load_depth_charts,
    "ff_opportunity": lambda seasons: nfl.load_ff_opportunity(seasons, stat_type="weekly"),
}


def load_dataset(name: str, seasons: list[int], refresh: bool = False) -> pd.DataFrame:
    """Load one dataset for the given seasons, using the parquet cache unless `refresh`.

    `refresh=True` re-downloads; use it for the in-progress season, whose data changes weekly.
    """
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    frames = []
    for season in seasons:
        path = RAW_DIR / f"{name}_{season}.parquet"
        if path.exists() and not refresh:
            frames.append(pd.read_parquet(path))
            continue
        log.info("downloading %s %s", name, season)
        df = _LOADERS[name]([season]).to_pandas()
        df.to_parquet(path, index=False)
        frames.append(df)
    return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()


def upcoming_season(today: date | None = None) -> int:
    """The season to project: the one being played or, from 1 August, the one about to start.

    nflreadpy's own "current season" only turns over on the Thursday after Labor Day, which is
    opening day (2026 even opened a day earlier): too late for anyone setting a week 1 lineup.
    """
    today = today or date.today()
    return today.year if today.month >= 8 else today.year - 1


def is_published(season: int) -> bool:
    """Whether nflverse has a season's schedule and rosters yet: enough to project week 1."""
    try:
        return not (load_dataset("schedules", [season], refresh=True).empty
                    or load_new_season("rosters_weekly", season).empty)
    except (ConnectionError, ValueError) as e:  # what nflreadpy raises for a missing file
        log.warning("nothing published for %s yet: %s", season, e)
        return False


def load_new_season(name: str, season: int, refresh: bool = True) -> pd.DataFrame:
    """A dataset for a season whose first week isn't over. Files that only appear once games
    have been played come back empty, with last season's columns.

    Weekly rosters start with the season too. Until then the plain roster file, which nflverse
    keeps all summer, stands in as week 1's.
    """
    try:
        return load_dataset(name, [season], refresh=refresh)
    except (ConnectionError, ValueError) as e:
        log.info("no %s for %s yet: %s", name, season, e)
    if name == "rosters_weekly":
        return nfl.load_rosters([season]).to_pandas().assign(week=1, game_type="REG")
    return load_dataset(name, [season - 1]).iloc[:0]


def load_players(refresh: bool = False) -> pd.DataFrame:
    """The nflverse player directory (not season-partitioned): our gsis <-> pfr ID map."""
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    path = RAW_DIR / "players.parquet"
    if path.exists() and not refresh:
        return pd.read_parquet(path)
    log.info("downloading players")
    df = nfl.load_players().to_pandas()
    df.to_parquet(path, index=False)
    return df
