"""The API's stats, accuracy, draft and mid-week queries against a real (test) database."""

import json

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from ffproj.api import service as service_module
from ffproj.api.main import app, get_service
from ffproj.api.service import Service, score_sources
from ffproj.db.models import (
    BacktestProjection,
    DraftPlayer,
    Game,
    MarketProjection,
    Player,
    PlayerWeek,
)
from ffproj.db.upsert import upsert_df
from ffproj.models.predict import save_projections
from tests.test_projections_db import _book

pytestmark = pytest.mark.db


@pytest.fixture
def engine(db_engine):
    """p1 is healthy and projected; p2 is hurt (stats, no projection); k1 is a kicker."""
    def put(model, key, **cols):
        upsert_df(db_engine, model.__table__, pd.DataFrame(cols), key)

    put(Player, ["gsis_id"], gsis_id=["p1", "p2", "k1"], name=["Al One", "Bo Two", "Kip Three"],
        position=["WR", "WR", "K"], birth_date=[pd.Timestamp("2000-01-01").date(), None, None])
    week = ["player_id", "season", "week", "season_type"]
    put(PlayerWeek, week, player_id=["p1", "p1", "p1", "p2"],
        player_name=["Al One"] * 3 + ["Bo Two"],
        position="WR", season=[2025, 2026, 2026, 2026], week=[1, 1, 2, 1], season_type="REG",
        team=["CHI", "DET", "DET", "GB"], opponent="MIN", receptions=[4.0, 6.0, 2.0, 5.0],
        targets=[6.0, 9.0, 4.0, 7.0], fantasy_points_ppr=[12.0, 20.0, 8.0, 11.0])
    put(PlayerWeek, week, player_id=["k1"], player_name="Kip Three", position="K", season=2026,
        week=1, season_type="REG", team="DET", opponent="GB", fg_att=4.0, fg_made_0_19=0.0,
        fg_made_20_29=1.0, fg_made_30_39=0.0, fg_made_40_49=1.0, fg_made_50_59=1.0,
        fg_made_60_=0.0, pat_made=2.0, fantasy_points_ppr=14.0)
    put(BacktestProjection, ["player_id", "season", "week", "scoring"], player_id=["p1", "p2"],
        season=2026, week=1, scoring="ppr", mean=[15.0, 12.0], q10=[5.0, 3.0], q90=[25.0, 10.0])
    put(MarketProjection, ["player_id", "season", "week", "source"],
        player_id=["p1", "p1", "p2", "p2"], season=2026, week=1,
        source=["sleeper", "espn"] * 2, points=[14.0, 22.0, 13.0, 9.0], receptions=4.0,
        stats=[{"rec_td": 1.0}, {"rec_td": 0.5}, {"rec": 4.0}, None])
    put(Game, ["game_id"], game_id=["g1", "g2", "g3", "g4"], season=2026, week=[1, 2, 3, 3],
        game_type="REG", home_team=["DET", "DET", "DET", "KC"],
        away_team=["GB", "MIN", "CHI", "LV"], home_score=[20, 24, 31, None],
        game_date=[pd.Timestamp("2026-09-10").date()] * 3 + [pd.Timestamp("2099-01-01").date()])
    save_projections(db_engine, _book(9.0, weeks=(2, 3)), 2026, "v1", "ppr")
    return db_engine


@pytest.fixture
def client(engine):
    app.dependency_overrides[get_service] = lambda: Service(engine)
    yield TestClient(app)
    app.dependency_overrides.clear()


def test_stats_show_every_game_with_what_was_projected(client):
    r = client.get("/players/p1/stats").json()
    assert [(s["season"], s["games"], s["points"], s["ppg"]) for s in r["seasons"]] == [
        (2026, 2, 28.0, 14.0), (2025, 1, 12.0, 12.0)]
    one, two = r["games"]
    assert (one["points"], one["ours"], one["low"], one["high"]) == (20.0, 15.0, 5.0, 25.0)
    assert (one["sleeper"], one["espn"], one["targets"]) == (14.0, 22.0, 9.0)
    # Week 2 has no backtest row, so it shows the projection the site made then.
    assert (two["ours"], two["sleeper"]) == (9.0, None)
    assert client.get("/players/p1/stats", params={"season": 2025}).json()["games"][0][
        "team"] == "CHI"


def test_stats_follow_the_scoring_format(client):
    game = client.get("/players/p1/stats", params={"scoring": "half"}).json()["games"][0]
    assert (game["points"], game["sleeper"]) == (17.0, 12.0)  # half a point less per catch
    assert game["ours"] is None  # nothing stored in half PPR


def test_a_leagues_own_rules_reach_every_number(client, engine):
    """Two more points per receiving TD: p1 scored one in week 1, and the sites had him
    down for 1.0 and 0.5 of one, so our projection goes up by 1.5."""
    upsert_df(engine, MarketProjection.__table__, pd.DataFrame({
        "player_id": ["p1"], "season": 2026, "week": 3, "source": "espn", "points": 9.0,
        "receptions": 4.0, "stats": [{"rec_td": 0.5}]}),
        ["player_id", "season", "week", "source"])
    with engine.begin() as conn:
        conn.exec_driver_sql("update player_weeks set receiving_tds = 1 where player_id = 'p1' "
                             "and season = 2026 and week = 1")
    rules = {"scoring": "ppr~rec_td:2"}
    game = client.get("/players/p1/stats", params=rules).json()["games"][0]
    assert (game["points"], game["ours"], game["sleeper"], game["espn"]) == (22.0, 16.5, 16.0, 23.0)
    assert game["low"] == pytest.approx(5.5) and game["high"] == pytest.approx(27.5)
    plain, custom = (client.get("/players/p1/projection", params=p).json()["projection"]
                     for p in ({}, rules))
    assert custom["mean"] == pytest.approx(plain["mean"] + 1.0)
    assert custom["quantiles"]["0.90"] > plain["quantiles"]["0.90"] + 1.0  # wider, too
    svc = Service(engine)
    assert svc.book("ppr~rec_td:2")[1] is svc.book("ppr~rec_td:2")[1]  # kept in memory
    for i in range(1, 12):
        svc.book(f"ppr~rec_td:{i}")
    assert sum("~" in f for f in svc._books) == service_module.CUSTOM_BOOKS


def test_a_kickers_made_field_goals_are_added_up(client):
    r = client.get("/players/k1/stats").json()
    assert (r["seasons"][0]["fg_made"], r["games"][0]["fg_made"], r["games"][0]["fg_att"]) == (
        3.0, 3.0, 4.0)
    assert client.get("/players/nobody/stats").status_code == 404


def test_an_injured_player_has_a_page_and_shows_up_in_search(client):
    r = client.get("/players/p2/projection").json()
    assert r["projection"] is None and r["upcoming"] == []
    assert (r["player"]["name"], r["player"]["team"], r["player"]["age"]) == ("Bo Two", "GB", None)
    assert client.get("/players/p1/projection").json()["player"]["age"] > 25
    assert client.get("/players/nobody/projection").status_code == 404
    assert [h["player_id"] for h in client.get("/players/search", params={"q": "bo two"}).json()
            ] == ["p2"]


def test_accuracy_scores_each_source_on_the_same_games(client):
    r = client.get("/accuracy").json()
    assert (r["season"], r["games"]) == (2026, 2)  # p1 and p2 in week 1; week 2 has no sites
    assert r["overall"]["ours"]["mae"] == pytest.approx((5 + 1) / 2)
    assert r["overall"]["sleeper"]["mae"] == pytest.approx((6 + 2) / 2)
    assert r["overall"]["espn"]["mae"] == pytest.approx((2 + 2) / 2)
    assert r["in_range"] == 0.5  # 11 points is above p2's range of 3 to 10
    assert [w["week"] for w in r["by_week"]] == [1]
    assert r["start_sit"] == {"calls": 0, "right": None}  # 3+ points apart: not a close call
    assert [p["position"] for p in r["by_position"]] == ["WR"]
    empty = client.get("/accuracy", params={"season": 2024}).json()
    assert (empty["games"], empty["overall"]) == (0, None)


def test_accuracy_is_cached_until_new_games_arrive(engine):
    svc = Service(engine)
    assert svc.accuracy(2026) is svc.accuracy(2026)


def test_accuracy_ignores_players_not_worth_starting():
    d = pd.DataFrame({"position": "WR", "week": 1, "points": [30.0, 10.0], "low": 0.0, "high": 20.0,
                      "ours": [2.0, 9.0], "sleeper": [2.0, 9.0], "espn": [2.0, 9.0]})
    assert score_sources(d)["games"] == 1  # chosen by projection, never by the result


def test_draft_board(client, engine):
    assert client.get("/draft/board").status_code == 503  # not built yet
    row = {"player_id": "p1", "name": "Al One", "position": "WR", "team": "DET", "age": 26.7,
           "adp": 3.1, "points": 250.0, "low": 150.0, "high": 330.0, "last_points": None,
           "last_games": None, "scoring": "ppr"}
    upsert_df(engine, DraftPlayer.__table__, pd.DataFrame(
        [{**row, "season": 2026}, {**row, "season": 2027},
         {**row, "season": 2027, "player_id": "p2", "adp": 1.5},
         {**row, "season": 2027, "player_id": "sleeper-77", "adp": 9.0}]),
        ["player_id", "season", "scoring"])
    r = client.get("/draft/board").json()
    assert r["season"] == 2027
    assert [p["player_id"] for p in r["players"]] == ["p2", "p1", "sleeper-77"]
    assert r["players"][2]["sleeper_id"] == "77"  # a rookie we have no id of our own for
    assert r["players"][0]["last_points"] is None
    # Another point per catch: receivers caught 17 passes on the way to 51 points.
    more = client.get("/draft/board", params={"scoring": "ppr~rec:1"}).json()["players"][0]
    assert more["points"] == pytest.approx(250 * (1 + 17 / 51), abs=0.1)
    assert client.get("/draft/board", params={"scoring": "std"}).status_code == 503


def test_nothing_projected_yet(db_engine):
    app.dependency_overrides[get_service] = lambda: Service(db_engine)
    try:
        c = TestClient(app)
        assert c.get("/meta").json()["next_week"] == 0
        assert c.get("/accuracy").status_code == 503
        assert c.get("/projections").status_code == 404
        assert c.get("/players/p1/projection").status_code == 404
        assert c.get("/startsit", params={"a": "x", "b": "y"}).status_code == 404
        assert c.get("/players/search", params={"q": "al"}).json() == []
        assert c.get("/league", params={"league": "demo"}).status_code == 503
    finally:
        app.dependency_overrides.clear()


def test_week_3_moves_on_game_by_game(engine):
    svc = Service(engine)
    assert svc.projection_status()[1] == [3]
    assert svc.finished_teams(2026, 3) == {"DET", "CHI"}
    # Kicked off long ago with no score loaded yet: over, whatever the refresh says.
    upsert_df(engine, Game.__table__, pd.DataFrame({
        "game_id": ["g4"], "season": 2026, "week": 3, "game_type": "REG", "home_team": "KC",
        "away_team": "LV", "gametime": "13:00", "game_date": [pd.Timestamp("2026-09-20").date()]}),
        ["game_id"])
    assert "KC" in svc.finished_teams(2026, 3)


def test_league_book_locks_finished_games(engine):
    from tests.test_advisor import make_league
    lg = make_league(starters={"T0": ["p1"]})
    lg.teams[0].player_ids.append("p1")
    svc = Service(engine)
    assert svc.league_book(lg)[1][3].loc["p1", "mean"] == 9.0
    lg.live_points = {"p1": 21.5}
    assert svc.league_book(lg)[1][3].loc["p1", "mean"] == 21.5


def test_the_live_scoreboard_is_ahead_of_the_database(engine, monkeypatch):
    svc = Service(engine)
    assert svc.games_left(2026, 3) == {"DET": 0, "CHI": 0}  # no scoreboard: stored results
    monkeypatch.setattr(service_module.scoreboard, "games_left",
                        lambda season, week: {"KC": 0.4, "LV": 0.4, "GB": 1.0})
    assert svc.games_left(2026, 3) == {"DET": 0, "CHI": 0, "KC": 0.4, "LV": 0.4}
    ttl = []
    monkeypatch.setattr(service_module, "fetch_league",
                        lambda *_, ttl_seconds, **__: (ttl.append(ttl_seconds), []))
    svc.league("sleeper:123")
    monkeypatch.setattr(service_module.scoreboard, "games_left", lambda season, week: None)
    svc.league("sleeper:123")
    assert ttl == [service_module.LIVE_TTL, service_module.CACHE_TTL]


def test_league_loading_and_the_sleeper_directory(engine, monkeypatch):
    svc = Service(engine)
    seen = {}

    def fetch(players, season, key, ttl_seconds):
        seen.update(season=season, key=key, players=len(players))
        return "league", []

    monkeypatch.setattr(service_module, "fetch_league", fetch)
    assert svc.league("sleeper:123")[0] == "league"
    assert seen == {"season": 2026, "key": "sleeper:123", "players": 3}
    assert svc.league_cached(None) and svc.league_cached("demo")
    assert not svc.league_cached("sleeper:999")

    monkeypatch.setattr(service_module, "load_directory", lambda: "directory")
    assert svc.directory() == "directory"
    monkeypatch.setattr(service_module, "load_directory", lambda: 1 / 0)
    assert svc.directory() == "directory"  # still the copy from a moment ago
    assert Service(engine).directory() is None  # and an outage isn't fatal


def test_the_book_is_reloaded_when_a_new_batch_lands(engine):
    svc = Service(engine)
    assert svc.book()[1][3].loc["p1", "mean"] == 9.0
    players, form = svc.players(), svc.form(2026)
    svc.book()
    assert svc.players() is players and svc.form(2026) is form  # kept between refreshes
    save_projections(engine, _book(13.0, weeks=(2, 3)), 2026, "v2", "ppr")
    assert svc.book()[1][3].loc["p1", "mean"] == 13.0
    assert svc.players() is not players and svc.form(2026) is not form
    assert json.dumps(svc.search("al"))
