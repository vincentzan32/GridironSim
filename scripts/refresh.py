"""Refresh job: pull the latest nflverse data, optionally retrain, re-project.

Runs on a schedule (.github/workflows/refresh.yml): Tuesday, once the week's games are in, and
Saturday and Sunday morning, once the final injury reports are out.
    python scripts/refresh.py            # ingest current season + projections
    python scripts/refresh.py --retrain  # also rebuild features and refit the model
"""

import argparse
import logging
import subprocess
import sys
from pathlib import Path

import nflreadpy as nfl
from sqlalchemy import Engine, text

from ffproj.db.session import get_engine
from ffproj.models.predict import run as run_predictions

SCRIPTS = Path(__file__).resolve().parent


def needs_backfill(engine: Engine) -> bool:
    """True when past seasons have no expected points: the first refresh after they were
    added. The usage features look back across seasons, so history is loaded once."""
    with engine.connect() as conn:
        return conn.execute(text(
            "select count(x_points) from player_weeks where season < :s"),
            {"s": nfl.get_current_season()}).scalar() == 0


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    parser = argparse.ArgumentParser()
    parser.add_argument("--retrain", action="store_true")
    args = parser.parse_args()

    season = nfl.get_current_season()
    # Only the in-progress season changes week to week; history stays cached.
    seasons = [] if needs_backfill(get_engine()) else ["--seasons", str(season)]
    subprocess.run([sys.executable, str(SCRIPTS / "ingest.py"), *seasons, "--refresh-current"],
                   check=True)
    if args.retrain:
        subprocess.run([sys.executable, str(SCRIPTS / "build_features.py")], check=True)
        subprocess.run([sys.executable, str(SCRIPTS / "train.py")], check=True)
    books = run_predictions(get_engine())
    for fmt, book in books.items():
        print(f"projections written ({fmt}):", {w: len(b) for w, b in book.items()})


if __name__ == "__main__":
    main()
