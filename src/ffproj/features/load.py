"""Read the tables feature engineering needs from Postgres into DataFrames."""

from dataclasses import dataclass, field

import pandas as pd
from sqlalchemy import Engine

from ffproj.config import DEFAULT_FORMAT
from ffproj.features.build import prepare_history
from ffproj.models.draft import preseason_adp


@dataclass
class Tables:
    player_weeks: pd.DataFrame
    snaps: pd.DataFrame
    games: pd.DataFrame
    players: pd.DataFrame
    roster_weeks: pd.DataFrame
    injuries: pd.DataFrame | None = None
    charts: pd.DataFrame | None = None  # depth charts, one per team-week
    adp: pd.DataFrame | None = None  # preseason draft position, every format (models/draft.py)
    market: pd.DataFrame | None = None  # other sites' projections (models/blend.py)
    _history: dict = field(default_factory=dict, repr=False)

    def context(self, fmt: str = DEFAULT_FORMAT) -> dict:
        """The optional inputs of build_features, for scoring format `fmt`."""
        adp = None if self.adp is None else (
            self.adp[["player_id", "season", fmt]].rename(columns={fmt: "adp"}).dropna())
        return {"roster_weeks": self.roster_weeks, "injuries": self.injuries,
                "charts": self.charts, "adp": adp}

    def history_for(self, fmt: str = DEFAULT_FORMAT) -> pd.DataFrame:
        """Prepared history with points in scoring format `fmt` (built once per format)."""
        if fmt not in self._history:
            self._history[fmt] = prepare_history(self.player_weeks, self.snaps, fmt)
        return self._history[fmt]

    @property
    def history(self) -> pd.DataFrame:
        return self.history_for(DEFAULT_FORMAT)


def load_tables(engine: Engine) -> Tables:
    with engine.connect() as conn:
        players = pd.read_sql("select * from players", conn)
        games = pd.read_sql("select * from games", conn)
        return Tables(
            player_weeks=pd.read_sql("select * from player_weeks", conn),
            snaps=pd.read_sql("select player_id, game_id, offense_pct from snap_counts", conn),
            games=games,
            players=players,
            roster_weeks=pd.read_sql("select * from roster_weeks", conn),
            injuries=pd.read_sql("select * from injury_reports", conn),
            charts=pd.read_sql("select * from depth_charts", conn),
            adp=preseason_adp(players, int(games["season"].max())),
            market=pd.read_sql("select * from market_projections where season = "
                               "(select max(season) from market_projections)", conn),
        )
