"""Reading stored projections back. Kept apart from predict.py so the API never imports
the training stack (LightGBM, scikit-learn, scipy): it only reads what predict wrote."""

import pandas as pd
from sqlalchemy import Engine, text

from ffproj.config import DEFAULT_FORMAT


def load_book(engine: Engine, season: int, weeks: list[int],
              scoring: str = DEFAULT_FORMAT) -> dict[int, pd.DataFrame]:
    """Read stored projections (one scoring format) back into the simulator's book format."""
    with engine.connect() as conn:
        df = pd.read_sql(text(
            "select p.player_id, p.week, p.position, p.team, p.opponent, p.mean, p.quantiles, "
            "p.injury, pl.name as player_name, g.wind, "
            "g.away_team = p.team as away from projections p "
            "left join players pl on pl.gsis_id = p.player_id "
            "left join games g on g.season = p.season and g.week = p.week "
            "and g.game_type = 'REG' and p.team in (g.home_team, g.away_team) "
            "where p.season = :s and p.week = any(:w) and p.scoring = :f"), conn,
            params={"s": season, "w": [int(w) for w in weeks], "f": scoring})
    # NaN would read as "has an injury"; None is JSON null.
    df["injury"] = df["injury"].astype(object).where(df["injury"].notna(), None)
    q = pd.DataFrame(df["quantiles"].tolist(), index=df.index)
    q.columns = [f"q{float(c):.2f}" for c in q.columns]
    df = pd.concat([df.drop(columns="quantiles"), q], axis=1)
    return {w: df[df["week"] == w].drop(columns="week").set_index("player_id")
            for w in weeks}
