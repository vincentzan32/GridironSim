"""Wind forecasts: fetching them, and what they do to projections."""

from datetime import date

import pandas as pd
import pytest

from ffproj.ingest import weather
from ffproj.models.wind import apply_wind, points_lost, team_wind


def _games(**kw):
    row = {"game_id": "g1", "season": 2025, "week": 3, "game_type": "REG",
           "home_team": "BUF", "away_team": "MIA", "game_date": date(2025, 9, 21),
           "gametime": "13:00", "roof": "outdoors", "stadium_id": "BUF00",
           "home_score": None, "wind": 18.0}
    return pd.DataFrame([{**row, **kw}])


def _hourly(start="2025-09-21", hours=48, mph=10.0):
    return pd.Series(mph, index=pd.date_range(start, periods=hours, freq="h"))


def test_wind_costs_passers_and_kickers_only_above_a_breeze():
    pos = pd.Series(["QB", "WR", "TE", "K", "RB", "DEF", "QB", "QB", "QB"])
    mph = pd.Series([18, 18, 18, 18, 18, 18, 8, 50, None], dtype=float)
    lost = points_lost(pos, mph)
    assert lost.tolist() == pytest.approx([2.0, 1.0, 1.0, 0.8, 0, 0, 0, 2.4, 0])


def test_the_whole_range_moves_and_only_for_teams_in_the_wind():
    rows = pd.DataFrame({"position": ["QB", "QB", "WR"], "season": 2025, "week": 3,
                         "team": ["MIA", "KC", "BUF"]}, index=[7, 8, 9])
    preds = pd.DataFrame({"mean": 20.0, "q0.10": 10.0}, index=[7, 8, 9])
    out = apply_wind(preds, rows, _games())
    assert out["mean"].tolist() == [18, 20, 19] and out["q0.10"].tolist() == [8, 10, 9]
    assert preds["mean"].eq(20).all()  # the input isn't changed
    assert apply_wind(preds, rows, _games(wind=None)) is preds
    assert apply_wind(preds, rows, _games().drop(columns="wind")) is preds
    assert team_wind(_games(game_type="WC")).empty


def test_game_wind_averages_the_hours_played():
    hourly = _hourly(mph=4.0)
    hourly["2025-09-21 13:00":"2025-09-21 14:00"] = 20.0
    assert weather.game_wind(date(2025, 9, 21), "13:00", hourly) == 12.0
    assert weather.game_wind(date(2025, 9, 21), "13:25", hourly) == 12.0
    assert weather.game_wind(date(2025, 9, 22), "22:00", hourly) is None  # past the forecast


def test_only_open_air_games_at_known_stadiums():
    assert len(weather.outdoor(_games())) == 1
    for other in ({"roof": "closed"}, {"stadium_id": "LON02"}, {"stadium_id": None},
                  {"gametime": None}):
        assert weather.outdoor(_games(**other)).empty


def test_hourly_wind_asks_for_eastern_time_in_mph(monkeypatch):
    seen = {}

    class Reply:
        def raise_for_status(self):
            pass

        def json(self):
            return {"hourly": {"time": ["2025-09-21T13:00"], seen["params"]["hourly"]: [9.5]}}

    def get(url, params, **kw):
        seen.update(url=url, params=params)
        return Reply()

    monkeypatch.setattr(weather.httpx, "get", get)
    day = date(2025, 9, 21)
    assert weather.hourly_wind("BUF00", day, day)["2025-09-21 13:00"] == 9.5
    assert seen["params"]["timezone"] == "America/New_York"
    assert seen["params"]["wind_speed_unit"] == "mph"
    weather.hourly_wind("BUF00", day, day, weather.DAY_BEFORE)
    assert seen["params"]["hourly"] == "wind_speed_10m_previous_day1"


def test_past_wind_uses_the_forecast_from_before_the_game_and_is_cached(monkeypatch, tmp_path):
    calls = []

    def hourly(stadium, start, end, url):
        calls.append(url)
        return _hourly(str(start))

    monkeypatch.setattr(weather, "hourly_wind", hourly)
    monkeypatch.setattr(weather, "RAW_DIR", tmp_path)
    old = _games(season=2023, home_score=20, game_date=date(2023, 9, 24))
    assert weather.past_wind(old, 2023).to_dict() == {"g1": 10.0}
    assert weather.past_wind(old, 2023).to_dict() == {"g1": 10.0}
    assert calls == [weather.ARCHIVE]
    weather.past_wind(_games(home_score=20), 2025)
    assert calls[1:] == [weather.DAY_BEFORE]
    weather.past_wind(pd.concat([_games(home_score=20), _games(home_score=9, game_id="g2")]), 2025)
    assert len(calls) == 3  # a new game came in
