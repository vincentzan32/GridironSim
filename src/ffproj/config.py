"""Central configuration: environment settings plus league scoring rules."""

import os
from functools import lru_cache
from pathlib import Path

from pydantic import BaseModel
from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parents[2]
# Local cache. FFPROJ_DATA_DIR moves it, e.g. to /tmp on Vercel, where only /tmp is writable.
DATA_DIR = Path(os.environ.get("FFPROJ_DATA_DIR") or PROJECT_ROOT / "data")
RAW_DIR = DATA_DIR / "raw"
ARTIFACTS_DIR = DATA_DIR / "artifacts"
REPORTS_DIR = PROJECT_ROOT / "reports"

# Offensive skill positions: scored from box-score stats, projected by the main model.
POSITIONS = ("QB", "RB", "WR", "TE")
# Kickers and team defenses: their own scoring and their own (smaller) model.
SPECIAL_POSITIONS = ("K", "DEF")
ALL_POSITIONS = POSITIONS + SPECIAL_POSITIONS

HISTORY_SEASONS = list(range(2018, 2026))  # 2018-2025: complete seasons for training/backtest


class ScoringRules(BaseModel):
    """Points per unit of each stat. Defaults are standard full PPR."""

    passing_yards: float = 0.04  # 1 pt / 25 yds
    passing_tds: float = 4.0
    passing_interceptions: float = -2.0
    passing_2pt_conversions: float = 2.0
    rushing_yards: float = 0.1
    rushing_tds: float = 6.0
    rushing_2pt_conversions: float = 2.0
    receptions: float = 1.0
    receiving_yards: float = 0.1
    receiving_tds: float = 6.0
    receiving_2pt_conversions: float = 2.0
    fumbles_lost: float = -2.0  # applied to rushing + receiving + sack fumbles lost
    special_teams_tds: float = 6.0
    fumble_recovery_tds: float = 6.0  # offensive player recovers a fumble for a TD

    # Kickers (Sleeper defaults). A blocked kick counts as a miss.
    fg_made_0_39: float = 3.0
    fg_made_40_49: float = 4.0
    fg_made_50_59: float = 5.0
    fg_made_60_plus: float = 6.0
    fg_missed: float = -1.0
    pat_made: float = 1.0
    pat_missed: float = -1.0

    # Team defense / special teams (Sleeper defaults).
    def_sacks: float = 1.0
    def_interceptions: float = 2.0
    def_fumble_recoveries: float = 2.0
    def_fumbles_forced: float = 1.0
    def_tds: float = 6.0             # defensive and return touchdowns
    def_safeties: float = 2.0
    def_blocked_kicks: float = 2.0
    # Points-allowed tiers: (most points allowed in the tier, fantasy points). 35+ is the rest.
    def_points_allowed_tiers: tuple = ((0, 10.0), (6, 7.0), (13, 4.0), (20, 1.0), (27, 0.0),
                                       (34, -1.0))
    def_points_allowed_35_plus: float = -4.0


# The league's actual scoring (Sleeper "2026 Fantasy Full PPR"): standard full PPR except
# interceptions are -1. Stored fantasy points, the model and projections all use this.
LEAGUE_SCORING = ScoringRules(passing_interceptions=-1.0)

# Scoring formats with their own models: points per reception. Every other rule is
# LEAGUE_SCORING's. Stored points are full PPR, so a format's points are
# PPR - (1 - ppr) * receptions, with no re-ingest (see docs/multi-league.md).
SCORING_FORMATS = {"ppr": 1.0, "half": 0.5, "std": 0.0}
FORMAT_LABELS = {"ppr": "full PPR", "half": "half PPR", "std": "standard"}
DEFAULT_FORMAT = "ppr"


def format_rules(fmt: str) -> ScoringRules:
    """The scoring rules a format's projections assume."""
    return LEAGUE_SCORING.model_copy(update={"receptions": SCORING_FORMATS[fmt]})


def features_path(fmt: str) -> Path:
    """Where scripts/build_features.py writes a format's training features."""
    return ARTIFACTS_DIR / f"features_{fmt}.parquet"


def nearest_format(points_per_reception: float) -> str:
    """The format closest to a league's reception scoring (ties go to more PPR)."""
    return min(SCORING_FORMATS,
               key=lambda f: (abs(SCORING_FORMATS[f] - points_per_reception), -SCORING_FORMATS[f]))


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=PROJECT_ROOT / ".env", extra="ignore")

    database_url: str = "postgresql+psycopg://ffproj:ffproj@localhost:5433/ffproj"
    test_database_url: str = "postgresql+psycopg://ffproj:ffproj@localhost:5433/ffproj_test"

    league_platform: str = "sleeper"  # "sleeper", "espn", or "demo"
    league_id: str = ""
    espn_s2: str = ""
    espn_swid: str = ""

    # Advisor. MY_TEAM (team name or manager's display name) is the team the page opens on.
    my_team: str = ""
    advisor_sims: int = 20_000
    # Chat (backend only; the browser never sees these). Everything else works without a key.
    llm_provider: str = "gemini"      # "gemini", "anthropic" or "fake"
    gemini_api_key: str = ""
    gemini_model: str = ""            # blank: the default in advisor/llm.py
    # Comma-separated models tried in order when the main one returns 429/503. On the free
    # tier the full Flash models often answer "high demand" while Flash-Lite has room.
    # Set it empty to turn fallback off.
    gemini_fallback_models: str = "gemini-3.5-flash-lite"
    anthropic_api_key: str = ""
    anthropic_model: str = ""

    # Rate limits (api/ratelimit.py). CLIENT_IP_HEADER: the header a proxy in front of the
    # app writes the caller's IP into (X-Real-IP on Railway); blank = the connection's
    # address. Set it only behind a proxy that overwrites the header.
    rate_limits: bool = True
    client_ip_header: str = ""
    # Also count compute and chat in Postgres, so the limits hold across server instances
    # (needed on serverless hosts like Vercel, where each instance has its own memory).
    shared_rate_limits: bool = False

    scoring: ScoringRules = LEAGUE_SCORING


@lru_cache
def get_settings() -> Settings:
    return Settings()
