"""Refresh job: pull the latest nflverse data, optionally retrain, re-project.

Runs on a schedule (.github/workflows/refresh.yml): Tuesday, once the week's games are in,
Saturday and Sunday morning, once the final injury reports are out, and before kickoff on
Thursday, Sunday and Monday.
    python scripts/refresh.py            # ingest current season + projections
    python scripts/refresh.py --retrain  # also rebuild features and refit the model
"""

import argparse
import logging
import subprocess
import sys
from pathlib import Path

import nflreadpy as nfl
import pandas as pd
from sqlalchemy import Engine, text

from ffproj.config import PROJECT_ROOT
from ffproj.db.models import BacktestProjection
from ffproj.db.session import get_engine
from ffproj.db.upsert import upsert_df
from ffproj.ingest.market import sync_market
from ffproj.ingest.nflverse import is_published, upcoming_season
from ffproj.ingest.sleeper_players import load_directory
from ffproj.ingest.weather import sync_wind
from ffproj.models.draft import build_board
from ffproj.models.predict import next_week, started_teams
from ffproj.models.predict import run as run_predictions

log = logging.getLogger(__name__)
SCRIPTS = Path(__file__).resolve().parent
BACKTEST = PROJECT_ROOT / "model_artifacts" / "backtest.parquet"


def needs_backfill(engine: Engine) -> bool:
    """True when past seasons have no expected points: the first refresh after they were
    added. The usage features look back across seasons, so history is loaded once."""
    with engine.connect() as conn:
        return conn.execute(text(
            "select count(x_points) from player_weeks where season < :s"),
            {"s": nfl.get_current_season()}).scalar() == 0


def store_backtest(engine: Engine, path: Path = BACKTEST) -> int:
    """Load the committed backtest projections, unless the database has them already."""
    if not path.exists():
        return 0
    df = pd.read_parquet(path)
    with engine.connect() as conn:
        n, total = conn.execute(text("select count(*), round(coalesce(sum(mean), 0)::numeric, 0) "
                                     "from backtest_projections")).one()
    if n == len(df) and abs(float(total) - df["mean"].sum()) < 1:
        return 0
    with engine.begin() as conn:
        conn.execute(text("delete from backtest_projections"))
    return upsert_df(engine, BacktestProjection.__table__, df,
                     ["player_id", "season", "week", "scoring"])


def optional(what: str, step, *args) -> None:
    """Run a step the projections don't depend on: log a failure and carry on."""
    try:
        print(f"{what}: {step(*args)} rows")
    except Exception:
        log.exception("%s failed; continuing without it", what)


def sync_other_sites(engine: Engine) -> int:
    with engine.connect() as conn:
        games = pd.read_sql("select * from games", conn)
    season, week = next_week(games)
    this_week = games[(games["season"] == season) & (games["week"] == week)]
    if this_week["home_score"].notna().all():  # season over: week 18 is history now, too
        week += 1
    return sync_market(engine, season, week, directory=load_directory(),
                       started=started_teams(games, season, week))


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    parser = argparse.ArgumentParser()
    parser.add_argument("--retrain", action="store_true")
    args = parser.parse_args()

    season = upcoming_season()
    # In August nflverse may have no rosters yet. Once the season is on, that's an error instead.
    if season > nfl.get_current_season() and not is_published(season):
        season -= 1
    # Only the in-progress season changes week to week; history stays cached.
    seasons = [] if needs_backfill(get_engine()) else ["--seasons", str(season)]
    subprocess.run([sys.executable, str(SCRIPTS / "ingest.py"), *seasons, "--refresh-current"],
                   check=True)
    if args.retrain:
        subprocess.run([sys.executable, str(SCRIPTS / "build_features.py")], check=True)
        subprocess.run([sys.executable, str(SCRIPTS / "train.py")], check=True)
    engine = get_engine()
    optional("Sleeper and ESPN projections", sync_other_sites, engine)
    optional("wind forecasts", sync_wind, engine)
    books = run_predictions(engine)
    for fmt, book in books.items():
        print(f"projections written ({fmt}):", {w: len(b) for w, b in book.items()})
    optional("backtest projections", store_backtest, engine)
    # nflreadpy's season turns over on opening day, so "next" is always the draft to prepare for.
    optional("draft board", build_board, engine, nfl.get_current_season() + 1)


if __name__ == "__main__":
    main()
