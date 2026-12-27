"""Fetch raw nflverse datasets, cached locally as parquet (one file per dataset-season).

nflreadpy returns polars DataFrames; we convert to pandas at this boundary so the rest
of the codebase (and scikit-learn / LightGBM) works with a single DataFrame library.
"""

import logging
from collections.abc import Callable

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
