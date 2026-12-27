"""Small modules without a file of their own: nflverse loading, engines, upserts, metrics."""

import json

import httpx
import numpy as np
import pandas as pd
import pytest

from ffproj.api import main
from ffproj.config import get_settings
from ffproj.db import session
from ffproj.db.upsert import upsert_df
from ffproj.ingest import nflverse, sleeper_players
from ffproj.models import evaluate as ev


class Polars:
    """Stands in for the polars frames nflreadpy returns."""

    def __init__(self, df):
        self.df = df

    def to_pandas(self):
        return self.df


def test_nflverse_is_downloaded_once_per_season(tmp_path, monkeypatch):
    calls = []

    def load(seasons):
        calls.append(seasons[0])
        return Polars(pd.DataFrame({"season": seasons, "x": [len(calls)]}))

    monkeypatch.setattr(nflverse, "RAW_DIR", tmp_path)
    monkeypatch.setitem(nflverse._LOADERS, "injuries", load)
    assert nflverse.load_dataset("injuries", [2024, 2025])["x"].tolist() == [1, 2]
    assert nflverse.load_dataset("injuries", [2024, 2025])["x"].tolist() == [1, 2]
    assert nflverse.load_dataset("injuries", [2025], refresh=True)["x"].tolist() == [3]
    assert calls == [2024, 2025, 2025]
    assert nflverse.load_dataset("injuries", []).empty

    monkeypatch.setattr(nflverse.nfl, "load_players",
                        lambda: calls.append("p") or Polars(pd.DataFrame({"gsis_id": ["a"]})))
    assert len(nflverse.load_players()) == len(nflverse.load_players()) == 1
    assert calls.count("p") == 1


def test_loaders_ask_for_weekly_rows(monkeypatch):
    seen = {}
    monkeypatch.setattr(nflverse.nfl, "load_player_stats",
                        lambda s, summary_level: seen.update(stats=summary_level))
    monkeypatch.setattr(nflverse.nfl, "load_ff_opportunity",
                        lambda s, stat_type: seen.update(opportunity=stat_type))
    nflverse._LOADERS["player_stats"]([2026])
    nflverse._LOADERS["ff_opportunity"]([2026])
    assert seen == {"stats": "week", "opportunity": "weekly"}


def test_hosted_database_urls_use_our_driver():
    want = "postgresql+psycopg://u:p@h/db"
    assert session.normalize_db_url("postgres://u:p@h/db") == want
    assert session.normalize_db_url("postgresql://u:p@h/db") == want
    assert session.normalize_db_url(want) == want
    # Creating an engine doesn't connect.
    engine = session.get_engine("postgres://u:p@nowhere.invalid/db")
    assert engine.url.host == "nowhere.invalid"
    assert session.get_sessionmaker("postgres://u:p@nowhere.invalid/db").kw["bind"] is engine


def test_the_api_builds_one_service(monkeypatch):
    monkeypatch.setattr(main, "_service", None)
    monkeypatch.setattr(main, "get_engine", lambda: "engine")
    first = main.get_service()
    assert first.engine == "engine" and main.get_service() is first


@pytest.mark.db
def test_upsert_edge_cases(db_engine):
    from ffproj.db.models import Player
    assert upsert_df(db_engine, Player.__table__, pd.DataFrame(), ["gsis_id"]) == 0
    keys_only = pd.DataFrame({"gsis_id": ["a", "b"]})
    upsert_df(db_engine, Player.__table__, keys_only, ["gsis_id"])
    upsert_df(db_engine, Player.__table__, keys_only, ["gsis_id"])  # again: no duplicates
    # numpy scalars inside an object column are turned into plain Python values.
    from ffproj.db.upsert import _to_records
    rec = _to_records(pd.DataFrame({"x": pd.Series([np.int64(3), np.nan], dtype=object)}))
    assert [type(r["x"]) for r in rec] == [int, type(None)]
    assert pd.read_sql("select count(*) n from players", db_engine)["n"].iloc[0] == 2


def test_sleeper_directory_download(tmp_path, monkeypatch):
    raw = {"7": {"first_name": "Al", "last_name": "One", "position": "WR", "gsis_id": " g1 "}}
    monkeypatch.setattr(httpx, "get", lambda url, **kw: httpx.Response(
        200, json=raw, request=httpx.Request("GET", url)))
    path = tmp_path / "players.json"
    d = sleeper_players.load_directory(path=path)
    assert (d["name"].iloc[0], d["gsis_id"].iloc[0]) == ("Al One", "g1")
    assert json.loads(path.read_text()) == raw


def test_metrics_table_covers_every_position():
    df = pd.DataFrame({"season": 2025, "week": 1, "position": ["WR"] * 6 + ["QB"] * 2,
                       "p": [1, 2, 3, 4, 5, 6, 9, 9], "fantasy_points": [2, 3, 4, 5, 6, 7, 9, 11]})
    t = ev.metrics_table(df, {"m": "p"}).set_index("position")
    assert t.loc["WR", ["n", "mae", "rmse", "spearman"]].tolist() == [6, 1, 1, 1]
    assert np.isnan(t.loc["QB", "spearman"])  # two players are too few to rank
    assert t.loc["ALL", "n"] == 8


def test_settings_have_no_league_in_a_bare_environment(monkeypatch):
    st = get_settings().model_copy(update={"league_id": "", "league_platform": "sleeper"})
    from ffproj.ingest.league import default_league_key
    assert default_league_key(st) is None


def test_the_season_turns_over_in_august():
    from datetime import date

    from ffproj.ingest.nflverse import upcoming_season
    assert [upcoming_season(date(*d)) for d in (
        (2027, 1, 10), (2027, 7, 31), (2027, 8, 1), (2027, 9, 7), (2027, 12, 31))] == [
        2026, 2026, 2027, 2027, 2027]
    assert upcoming_season() >= 2026
