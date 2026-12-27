"""Wind forecasts for outdoor games, from Open-Meteo (free, no key).

Why: passing gets harder in wind, and neither our model nor the other sites' projections fully
allow for it (see models/wind.py). Indoor and retractable-roof games are left out: we can't know
in advance whether a roof will be open. So are neutral sites, whose numbers we never tested.
"""

import logging
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta

import httpx
import pandas as pd
from sqlalchemy import Engine, text

from ffproj.config import RAW_DIR
from ffproj.ingest.tls import certificates

log = logging.getLogger(__name__)

FORECAST = "https://api.open-meteo.com/v1/forecast"
# What was forecast the day before (kept since 2024), and just before kickoff (older seasons).
DAY_BEFORE = "https://previous-runs-api.open-meteo.com/v1/forecast"
ARCHIVE = "https://historical-forecast-api.open-meteo.com/v1/forecast"
DAY_BEFORE_SINCE = 2024
DAYS_AHEAD = 7    # beyond a week a wind forecast says little
GAME_HOURS = 4    # kickoff hour and the three after it

# nflverse stadium_id -> latitude, longitude
STADIUMS = {
    "BAL00": (39.278, -76.623), "BOS00": (42.091, -71.264), "BUF00": (42.774, -78.787),
    "CAR00": (35.226, -80.853), "CHI98": (41.862, -87.617), "CIN00": (39.095, -84.516),
    "CLE00": (41.506, -81.700), "DEN00": (39.744, -105.020), "GNB00": (44.501, -88.062),
    "JAX00": (30.324, -81.637), "KAN00": (39.049, -94.484), "MIA00": (25.958, -80.239),
    "NAS00": (36.166, -86.771), "NYC01": (40.813, -74.074), "PHI00": (39.901, -75.168),
    "PIT00": (40.447, -80.016), "SEA00": (47.595, -122.332), "SFO01": (37.403, -121.970),
    "TAM00": (27.976, -82.503), "WAS00": (38.908, -76.864),
}


def hourly_wind(stadium: str, start: date, end: date, url: str = FORECAST) -> pd.Series:
    """Wind speed in mph for each hour (US Eastern, like nflverse kickoff times)."""
    lat, lon = STADIUMS[stadium]
    column = "wind_speed_10m" + ("_previous_day1" if url == DAY_BEFORE else "")
    r = httpx.get(url, timeout=60, verify=certificates(), params={
        "latitude": lat, "longitude": lon, "hourly": column, "wind_speed_unit": "mph",
        "timezone": "America/New_York", "start_date": str(start), "end_date": str(end)})
    r.raise_for_status()
    hours = r.json()["hourly"]
    return pd.Series(hours[column], index=pd.to_datetime(hours["time"]), dtype=float)


def outdoor(games: pd.DataFrame) -> pd.DataFrame:
    """Games we can forecast: an open-air stadium we know, and a kickoff time."""
    return games[games["stadium_id"].isin(STADIUMS) & (games["roof"] == "outdoors")
                 & games["game_date"].notna() & games["gametime"].notna()]


def game_wind(game_date, gametime: str, hourly: pd.Series) -> float | None:
    """Average wind over the hours a game is played, or None if the forecast stops short."""
    kickoff = pd.Timestamp(f"{game_date} {gametime}").floor("h")
    hours = hourly.reindex(pd.date_range(kickoff, periods=GAME_HOURS, freq="h"))
    return None if hours.isna().any() else round(float(hours.mean()), 1)


def sync_wind(engine: Engine, today: date | None = None) -> int:
    """Store the wind forecast of every outdoor game in the coming week."""
    today = today or date.today()
    last = today + timedelta(days=DAYS_AHEAD)
    with engine.connect() as conn:
        games = pd.read_sql(text("select * from games where home_score is null "
                                 "and game_date between :a and :b"), conn,
                            params={"a": today, "b": last})
    rows = []
    for stadium, group in outdoor(games).groupby("stadium_id"):
        # Night games on the last day run past midnight.
        hourly = hourly_wind(stadium, today, last + timedelta(days=1))
        rows += [{"id": g.game_id, "wind": game_wind(g.game_date, g.gametime, hourly)}
                 for g in group.itertuples()]
    if rows:
        with engine.begin() as conn:
            conn.execute(text("update games set wind = :wind where game_id = :id"), rows)
    return len(rows)


def past_wind(games: pd.DataFrame, season: int) -> pd.Series:
    """{game_id: wind forecast} for a season's outdoor games, for backtests: the forecast from
    the day before, or for seasons before 2024 the last one before kickoff. Finished seasons
    are cached in data/raw."""
    g = outdoor(games[(games["season"] == season) & games["home_score"].notna()])
    path = RAW_DIR / f"wind_{season}.parquet"
    if path.exists():
        known = pd.read_parquet(path)["wind"]
        if g["game_id"].isin(known.index).all():
            return known
    url = DAY_BEFORE if season >= DAY_BEFORE_SINCE else ARCHIVE

    def one(item) -> dict:
        stadium, group = item
        hourly = hourly_wind(stadium, min(group["game_date"]),
                             min(max(group["game_date"]) + timedelta(days=1), date.today()), url)
        return {x.game_id: game_wind(x.game_date, x.gametime, hourly) for x in group.itertuples()}

    with ThreadPoolExecutor(3) as pool:
        found = {k: v for d in pool.map(one, g.groupby("stadium_id")) for k, v in d.items()}
    out = pd.Series(found, name="wind", dtype=float).rename_axis("game_id")
    path.parent.mkdir(parents=True, exist_ok=True)
    out.to_frame().to_parquet(path)
    return out
