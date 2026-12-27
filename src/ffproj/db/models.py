"""SQLAlchemy ORM models. Each table has a natural-key unique constraint so ingest can upsert."""

from datetime import date, datetime

from sqlalchemy import (
    JSON,
    BigInteger,
    Column,
    Date,
    DateTime,
    Float,
    Index,
    Integer,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from ffproj.ingest.clean import (
    DEF_STAT_COLUMNS,
    EXPECTED_COLUMNS,
    KICK_STAT_COLUMNS,
    PLAYER_WEEK_STAT_COLUMNS,
)


class Base(DeclarativeBase):
    pass


class Player(Base):
    __tablename__ = "players"

    gsis_id: Mapped[str] = mapped_column(String, primary_key=True)
    name: Mapped[str | None] = mapped_column(String)
    position: Mapped[str | None] = mapped_column(String(4))
    birth_date: Mapped[date | None] = mapped_column(Date)
    pfr_id: Mapped[str | None] = mapped_column(String, index=True)
    espn_id: Mapped[str | None] = mapped_column(String, index=True)
    sleeper_id: Mapped[str | None] = mapped_column(String, index=True)


class Game(Base):
    __tablename__ = "games"

    game_id: Mapped[str] = mapped_column(String, primary_key=True)
    season: Mapped[int] = mapped_column(Integer, index=True)
    week: Mapped[int] = mapped_column(Integer)
    game_type: Mapped[str] = mapped_column(String(4))  # REG, WC, DIV, CON, SB
    game_date: Mapped[date | None] = mapped_column(Date)
    gametime: Mapped[str | None] = mapped_column(String(8))
    home_team: Mapped[str] = mapped_column(String(4))
    away_team: Mapped[str] = mapped_column(String(4))
    home_score: Mapped[int | None] = mapped_column(Integer)
    away_score: Mapped[int | None] = mapped_column(Integer)
    home_rest: Mapped[int | None] = mapped_column(Integer)
    away_rest: Mapped[int | None] = mapped_column(Integer)
    spread_line: Mapped[float | None] = mapped_column(Float)  # + means home favored
    total_line: Mapped[float | None] = mapped_column(Float)
    div_game: Mapped[int | None] = mapped_column(Integer)
    roof: Mapped[str | None] = mapped_column(String(16))
    stadium_id: Mapped[str | None] = mapped_column(String(8))
    # Forecast wind in mph (ingest/weather.py): outdoor games only, refreshed until kickoff.
    wind: Mapped[float | None] = mapped_column(Float)


class PlayerWeek(Base):
    """One player's box score for one game, plus fantasy points."""

    __tablename__ = "player_weeks"
    __table_args__ = (UniqueConstraint("player_id", "season", "week", "season_type"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    player_id: Mapped[str] = mapped_column(String, index=True)
    player_name: Mapped[str | None] = mapped_column(String)
    position: Mapped[str] = mapped_column(String(4))
    season: Mapped[int] = mapped_column(Integer, index=True)
    week: Mapped[int] = mapped_column(Integer)
    season_type: Mapped[str] = mapped_column(String(4))  # REG or POST
    game_id: Mapped[str | None] = mapped_column(String)
    team: Mapped[str | None] = mapped_column(String(4))
    opponent: Mapped[str | None] = mapped_column(String(4))
    fantasy_points_ppr: Mapped[float] = mapped_column(Float)
    fantasy_points_ppr_nflverse: Mapped[float | None] = mapped_column(Float)


# The ~50 raw stat columns are all nullable floats; add them to the table programmatically
# rather than writing out 50 near-identical lines. (They're table columns used by Core
# inserts and pandas reads, not ORM attributes.) Kicker and team-defense rows share the
# table: each row fills only its own position's columns.
for _col in [*PLAYER_WEEK_STAT_COLUMNS, *KICK_STAT_COLUMNS, *DEF_STAT_COLUMNS,
             *EXPECTED_COLUMNS]:
    PlayerWeek.__table__.append_column(Column(_col, Float, nullable=True))


class SnapCount(Base):
    __tablename__ = "snap_counts"
    __table_args__ = (UniqueConstraint("player_id", "game_id"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    player_id: Mapped[str] = mapped_column(String, index=True)
    game_id: Mapped[str] = mapped_column(String)
    season: Mapped[int] = mapped_column(Integer, index=True)
    week: Mapped[int] = mapped_column(Integer)
    game_type: Mapped[str] = mapped_column(String(4))
    team: Mapped[str | None] = mapped_column(String(4))
    offense_snaps: Mapped[float | None] = mapped_column(Float)
    offense_pct: Mapped[float | None] = mapped_column(Float)


class RosterWeek(Base):
    __tablename__ = "roster_weeks"
    __table_args__ = (UniqueConstraint("player_id", "season", "week"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    player_id: Mapped[str] = mapped_column(String, index=True)
    season: Mapped[int] = mapped_column(Integer, index=True)
    week: Mapped[int] = mapped_column(Integer)
    game_type: Mapped[str | None] = mapped_column(String(4))
    team: Mapped[str | None] = mapped_column(String(4))
    position: Mapped[str | None] = mapped_column(String(4))
    status: Mapped[str | None] = mapped_column(String(8))  # ACT, INA, RES, CUT, ...


class InjuryReport(Base):
    """A player's final injury report for a week (codes in ingest.clean.clean_injuries)."""

    __tablename__ = "injury_reports"
    __table_args__ = (UniqueConstraint("player_id", "season", "week"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    player_id: Mapped[str] = mapped_column(String, index=True)
    season: Mapped[int] = mapped_column(Integer, index=True)
    week: Mapped[int] = mapped_column(Integer)
    injury_report: Mapped[int] = mapped_column(Integer)
    practice_report: Mapped[int] = mapped_column(Integer)


class DepthChart(Base):
    """A team's depth chart going into a week (ingest.clean.clean_depth_charts)."""

    __tablename__ = "depth_charts"

    player_id: Mapped[str] = mapped_column(String, primary_key=True)
    season: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    week: Mapped[int] = mapped_column(Integer, primary_key=True)
    team: Mapped[str] = mapped_column(String(4), primary_key=True)
    depth: Mapped[int] = mapped_column(Integer)  # 1 = starter


class Projection(Base):
    """Model output for one player-week: point estimate plus quantiles (Phase 3+)."""

    __tablename__ = "projections"
    __table_args__ = (UniqueConstraint(
        "player_id", "season", "week", "scoring", "model_version",
        name="projections_player_id_season_week_scoring_model_version_key"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    player_id: Mapped[str] = mapped_column(String, index=True)
    season: Mapped[int] = mapped_column(Integer)
    week: Mapped[int] = mapped_column(Integer)
    position: Mapped[str] = mapped_column(String(4))
    team: Mapped[str | None] = mapped_column(String(4))
    opponent: Mapped[str | None] = mapped_column(String(4))
    injury: Mapped[str | None] = mapped_column(String(16))  # Sleeper's status, this week only
    model_version: Mapped[str] = mapped_column(String(32))
    scoring: Mapped[str] = mapped_column(String(4), server_default="ppr")  # ppr | half | std
    mean: Mapped[float] = mapped_column(Float)
    quantiles: Mapped[dict] = mapped_column(JSON)  # {"0.1": x, "0.5": y, "0.9": z, ...}
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())


class MarketProjection(Base):
    """Another site's projection for one player-week, scored with our rules, in full PPR
    (ingest/market.py). Used in the blend and to compare accuracy."""

    __tablename__ = "market_projections"
    __table_args__ = (Index("ix_market_projections_season", "season", "week"),)

    player_id: Mapped[str] = mapped_column(String, primary_key=True)
    season: Mapped[int] = mapped_column(Integer, primary_key=True)
    week: Mapped[int] = mapped_column(Integer, primary_key=True)
    source: Mapped[str] = mapped_column(String(8), primary_key=True)  # sleeper | espn
    points: Mapped[float] = mapped_column(Float)
    receptions: Mapped[float | None] = mapped_column(Float)
    # {stat: projected amount} by the names in custom.RULES, for leagues with their own rules
    stats: Mapped[dict | None] = mapped_column(JSON(none_as_null=True))


class BacktestProjection(Base):
    """What our method would have projected in a past week, by a model trained only on
    earlier seasons (scripts/benchmark.py). Covers the weeks before the app was live."""

    __tablename__ = "backtest_projections"

    player_id: Mapped[str] = mapped_column(String, primary_key=True)
    season: Mapped[int] = mapped_column(Integer, primary_key=True)
    week: Mapped[int] = mapped_column(Integer, primary_key=True)
    scoring: Mapped[str] = mapped_column(String(8), primary_key=True)
    mean: Mapped[float] = mapped_column(Float)
    q10: Mapped[float] = mapped_column(Float)
    q90: Mapped[float] = mapped_column(Float)


class DraftPlayer(Base):
    """One player on the draft board for a coming season (models/draft.py)."""

    __tablename__ = "draft_board"

    player_id: Mapped[str] = mapped_column(String, primary_key=True)
    season: Mapped[int] = mapped_column(Integer, primary_key=True)
    scoring: Mapped[str] = mapped_column(String(8), primary_key=True)
    name: Mapped[str] = mapped_column(String)
    position: Mapped[str] = mapped_column(String(4))
    team: Mapped[str | None] = mapped_column(String(4))
    age: Mapped[float | None] = mapped_column(Float)
    adp: Mapped[float | None] = mapped_column(Float)
    points: Mapped[float] = mapped_column(Float)  # projected season total
    low: Mapped[float] = mapped_column(Float)
    high: Mapped[float] = mapped_column(Float)
    last_points: Mapped[float | None] = mapped_column(Float)
    last_games: Mapped[int | None] = mapped_column(Integer)
    updated_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())


class RateCount(Base):
    """Units of work counted per key per fixed time window: the rate limits shared by every
    server instance (api/ratelimit.py). Key: "<kind>:<client ip>" or "<kind>:*"."""

    __tablename__ = "rate_counts"

    key: Mapped[str] = mapped_column(String(80), primary_key=True)
    window_start: Mapped[int] = mapped_column(BigInteger, primary_key=True)  # unix seconds
    count: Mapped[float] = mapped_column(Float, nullable=False)
