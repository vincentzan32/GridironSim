"""Build the training feature tables from Postgres, one per scoring format, cached to
data/artifacts/features_<format>.parquet (ppr, half, std).

Usage: python scripts/build_features.py [--formats ppr half std]
"""

import argparse
import time

from ffproj.config import ARTIFACTS_DIR, SCORING_FORMATS
from ffproj.db.session import get_engine
from ffproj.features.build import build_features, feature_columns, training_targets
from ffproj.features.load import load_tables


def features_path(fmt: str):
    return ARTIFACTS_DIR / f"features_{fmt}.parquet"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--formats", nargs="+", choices=list(SCORING_FORMATS),
                        default=list(SCORING_FORMATS))
    args = parser.parse_args()
    tables = load_tables(get_engine())
    ARTIFACTS_DIR.mkdir(parents=True, exist_ok=True)
    for fmt in args.formats:
        start = time.time()
        history = tables.history_for(fmt)
        df = build_features(training_targets(history), history, tables.games, tables.players,
                            roster_weeks=tables.roster_weeks, injuries=tables.injuries)
        out = features_path(fmt)
        df.to_parquet(out, index=False)
        cols = feature_columns(df)
        print(f"[{fmt}] {len(df):,} rows x {len(cols)} features -> {out} "
              f"({time.time() - start:.1f}s)")
    print(df[cols].isna().mean().sort_values(ascending=False).head(8).round(3).to_string())


if __name__ == "__main__":
    main()
