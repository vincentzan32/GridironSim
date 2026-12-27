"""Ingest nflverse data into Postgres. Safe to re-run (upserts on natural keys).

Usage:
    python scripts/ingest.py                       # 2018 through the current season
    python scripts/ingest.py --seasons 2024 2025
    python scripts/ingest.py --refresh-current     # re-download the in-progress season
"""

import argparse
import logging

import nflreadpy as nfl
import pandas as pd
from sqlalchemy import Engine, text

from ffproj.config import ARTIFACTS_DIR, HISTORY_SEASONS, ScoringRules, get_settings
from ffproj.db.models import (
    DepthChart,
    Game,
    InjuryReport,
    Player,
    PlayerWeek,
    RosterWeek,
    SnapCount,
)
from ffproj.db.session import get_engine
from ffproj.db.upsert import upsert_df
from ffproj.ingest import clean
from ffproj.ingest.nflverse import load_dataset, load_players
from ffproj.ingest.scoring import compare_to_nflverse
from ffproj.ingest.sleeper_players import fill_sleeper_ids, load_directory

log = logging.getLogger("ingest")


def store_depth_charts(engine: Engine, games: pd.DataFrame, seasons: list[int],
                       refresh: bool, refresh_current: bool) -> int:
    """Replace each season's depth charts. (An upsert would leave players a team has since
    dropped on the charts of the weeks to come.)"""
    n = 0
    for season in seasons:
        fresh = refresh or (refresh_current and season == nfl.get_current_season())
        charts = clean.clean_depth_charts(load_dataset("depth_charts", [season], refresh=fresh),
                                          games, season)
        if charts.empty:
            continue
        with engine.begin() as conn:
            conn.execute(text("delete from depth_charts where season = :s"), {"s": season})
        n += upsert_df(engine, DepthChart.__table__, charts,
                       ["player_id", "season", "week", "team"])
    return n


def with_sleeper_ids(players: pd.DataFrame, roster_weeks: pd.DataFrame) -> pd.DataFrame:
    """Players with missing Sleeper ids filled in from Sleeper's directory, if it answers."""
    try:
        directory = load_directory()
    except Exception as e:
        log.warning("Sleeper directory unavailable (%s); some players keep no Sleeper id", e)
        return players
    latest = roster_weeks["season"].max()
    recent = set(roster_weeks.loc[roster_weeks["season"] == latest, "player_id"])
    out = fill_sleeper_ids(players, directory, recent)
    log.info("matched %d more players to Sleeper",
             out["sleeper_id"].notna().sum() - players["sleeper_id"].notna().sum())
    return out


def run(seasons: list[int], refresh: bool = False, refresh_current: bool = False) -> None:
    engine = get_engine()
    current = nfl.get_current_season()

    def load(name):
        hist = [s for s in seasons if s != current]
        cur = [s for s in seasons if s == current]
        frames = [load_dataset(name, hist, refresh=refresh)]
        if cur:
            frames.append(load_dataset(name, cur, refresh=refresh or refresh_current))
        return pd.concat([f for f in frames if not f.empty], ignore_index=True)

    stats_raw = load("player_stats")
    rosters_raw = load("rosters_weekly")
    snaps_raw = load("snap_counts")
    sched_raw = load("schedules")
    injuries_raw = load("injuries")
    opportunity_raw = load("ff_opportunity")
    directory = load_players(refresh=refresh or refresh_current)

    # Stored points use the league's scoring (config.LEAGUE_SCORING).
    rules = get_settings().scoring
    games = clean.clean_games(sched_raw)
    offense = clean.add_expected_points(clean.clean_player_weeks(stats_raw, rules),
                                        opportunity_raw)
    kickers = clean.clean_kicker_weeks(stats_raw, rules)
    defenses = clean.clean_defense_weeks(stats_raw, games, rules)
    # One table for every position; each row fills only its own position's stat columns.
    player_weeks = pd.concat([offense, kickers, defenses], ignore_index=True)
    roster_weeks = clean.clean_roster_weeks(rosters_raw)
    ids = set(offense["player_id"]) | set(kickers["player_id"]) | set(roster_weeks["player_id"])
    players = pd.concat([clean.clean_players(directory, rosters_raw, ids),
                         clean.defense_players()], ignore_index=True)
    players = with_sleeper_ids(players, roster_weeks)
    snaps, match_rate = clean.clean_snap_counts(snaps_raw, players)

    # Scoring audit: our standard-PPR calculation vs nflverse's column, so the audit checks
    # the arithmetic regardless of league-specific rules. Disagreements go to a CSV.
    mismatches = compare_to_nflverse(clean.clean_player_weeks(stats_raw, ScoringRules()))
    ARTIFACTS_DIR.mkdir(parents=True, exist_ok=True)
    mismatches.to_csv(ARTIFACTS_DIR / "scoring_mismatches.csv", index=False)

    upsert_df(engine, Player.__table__, players, ["gsis_id"])
    upsert_df(engine, Game.__table__, games, ["game_id"])
    upsert_df(engine, PlayerWeek.__table__, player_weeks,
              ["player_id", "season", "week", "season_type"])
    upsert_df(engine, SnapCount.__table__, snaps, ["player_id", "game_id"])
    upsert_df(engine, RosterWeek.__table__, roster_weeks, ["player_id", "season", "week"])

    upsert_df(engine, InjuryReport.__table__, clean.clean_injuries(injuries_raw),
              ["player_id", "season", "week"])

    charts = store_depth_charts(engine, games, seasons, refresh, refresh_current)

    print("\n=== Ingest summary ===")
    print(player_weeks.groupby(["season", "position"]).size().unstack(fill_value=0))
    print(f"players: {len(players)}  games: {len(games)}  snap rows: {len(snaps)}  "
          f"roster rows: {len(roster_weeks)}  depth chart rows: {charts}")
    print(f"snap-count ID match rate: {match_rate:.1%}")
    print(f"scoring mismatches vs nflverse: {len(mismatches)} of {len(offense)} "
          f"(see data/artifacts/scoring_mismatches.csv)")


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seasons", type=int, nargs="+",
                        help="default: 2018 through the current season")
    parser.add_argument("--refresh", action="store_true", help="re-download everything")
    parser.add_argument("--refresh-current", action="store_true",
                        help="re-download only the in-progress season")
    args = parser.parse_args()
    seasons = args.seasons or sorted(set(HISTORY_SEASONS) | {nfl.get_current_season()})
    run(seasons, refresh=args.refresh, refresh_current=args.refresh_current)


if __name__ == "__main__":
    main()
