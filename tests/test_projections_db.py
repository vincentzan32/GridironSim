"""Projections stored per scoring format, and the service reading them back (test DB)."""

import pandas as pd
import pytest

from ffproj.api.service import Service
from ffproj.db.models import Game, PlayerWeek
from ffproj.db.upsert import upsert_df
from ffproj.models.predict import load_book, save_projections

pytestmark = pytest.mark.db


def _book(mean, weeks=(14, 15)):
    q = {f"q{x:.2f}": mean + d for x, d in zip((0.05, 0.10, 0.25, 0.50, 0.75, 0.90, 0.95),
                                               (-9, -7, -4, -1, 3, 7, 10), strict=True)}
    return {w: pd.DataFrame({"position": ["WR"], "team": ["DET"], "opponent": ["GB"],
                             "mean": [mean], **{k: [v] for k, v in q.items()}},
                            index=pd.Index(["p1"], name="player_id")) for w in weeks}


def test_injury_status_is_kept_with_the_projection(db_engine):
    book = _book(15.0)
    book[14]["injury"] = "Questionable"
    save_projections(db_engine, book, 2026, "v1", "ppr")
    back = load_book(db_engine, 2026, [14, 15], "ppr")
    assert back[14].loc["p1", "injury"] == "Questionable"
    assert not back[15].loc["p1", "injury"]


def test_each_format_is_stored_and_replaced_on_its_own(db_engine):
    save_projections(db_engine, _book(15.0), 2026, "v1", "ppr")
    save_projections(db_engine, _book(12.5), 2026, "v1", "half")
    save_projections(db_engine, _book(16.0), 2026, "v2", "ppr")  # a new ppr batch
    ppr = load_book(db_engine, 2026, [14, 15], "ppr")
    half = load_book(db_engine, 2026, [14, 15], "half")
    assert ppr[14].loc["p1", "mean"] == 16.0 and half[14].loc["p1", "mean"] == 12.5
    assert half[15].loc["p1", "q0.90"] == 19.5
    assert load_book(db_engine, 2026, [14], "std")[14].empty


def test_service_books_per_format_with_fallback(db_engine):
    save_projections(db_engine, _book(15.0), 2026, "v1", "ppr")
    save_projections(db_engine, _book(12.5), 2026, "v1", "half")
    svc = Service(db_engine)
    assert svc.scoring_formats() == ["ppr", "half"]
    assert svc.book("half")[1][14].loc["p1", "mean"] == 12.5
    assert svc.book()[1][14].loc["p1", "mean"] == 15.0
    assert svc.book("std")[1][14].loc["p1", "mean"] == 15.0  # never projected: full PPR
    assert svc._book_key_now("std") == svc._book_key_now("ppr")
    assert svc._book_key_now("half") != svc._book_key_now("ppr")


def test_recent_games_and_form_in_each_format(db_engine):
    upsert_df(db_engine, PlayerWeek.__table__, pd.DataFrame({
        "player_id": ["p1", "p1", "k1"], "position": ["WR", "WR", "K"],
        "season": [2026, 2026, 2026], "week": [12, 13, 13], "season_type": ["REG"] * 3,
        "opponent": ["GB", "MIN", "MIN"], "fantasy_points_ppr": [20.0, 10.0, 9.0],
        "receptions": [6.0, 2.0, None]}), ["player_id", "season", "week", "season_type"])
    svc = Service(db_engine)
    pts = {f: [g["points"] for g in svc.recent_games("p1", scoring=f)]
           for f in ("ppr", "half", "std")}
    assert pts == {"ppr": [20.0, 10.0], "half": [17.0, 9.0], "std": [14.0, 8.0]}
    assert svc.recent_games("k1", scoring="std")[0]["points"] == 9.0  # no catches
    form = svc.form(2026, "half").set_index("player_id")
    assert form.loc["p1", "ppg"] == pytest.approx(13.0)


def test_app_moves_on_when_a_week_is_finished(db_engine):
    """Finished weeks stay stored as a record, but aren't "next week" any more."""
    save_projections(db_engine, _book(15.0, weeks=(14, 15, 16)), 2026, "v1", "ppr")

    def games(scores):
        upsert_df(db_engine, Game.__table__, pd.DataFrame({
            "game_id": [f"g{i}" for i in range(4)], "season": 2026, "week": [14, 15, 15, 16],
            "game_type": "REG", "home_team": "DET", "away_team": "GB", "home_score": scores}),
            ["game_id"])

    svc = Service(db_engine)
    games([20, None, None, None])
    assert svc.projection_status()[1] == [15, 16] and svc.week_or_next(None)[1] == 15
    games([20, 17, None, None])  # Thursday's game is done, Sunday's isn't
    assert svc.week_or_next(None)[1] == 15
    games([20, 17, 31, None])
    assert svc.week_or_next(None)[1] == 16
    games([20, 17, 31, 10])  # season over
    assert svc.projection_status()[1] == [16]
    assert set(load_book(db_engine, 2026, [14], "ppr")[14].index) == {"p1"}  # still stored


def test_a_projection_is_frozen_at_kickoff(db_engine):
    save_projections(db_engine, _book(15.0), 2026, "v1", "ppr")
    team = pd.read_sql("select team from projections", db_engine)["team"].iloc[0]
    started = frozenset([team])
    save_projections(db_engine, _book(9.0), 2026, "v2", "ppr", started)
    book = load_book(db_engine, 2026, [14, 15])
    assert set(book[14]["mean"]) == {15.0} and set(book[15]["mean"]) == {9.0}
    # Hurt in the game, so no longer projected: what we said before it stays.
    empty = {14: _book(9.0)[14].iloc[:0], 15: _book(8.0)[15]}
    save_projections(db_engine, empty, 2026, "v2", "ppr", started)
    book = load_book(db_engine, 2026, [14, 15])
    assert set(book[14]["mean"]) == {15.0} and set(book[15]["mean"]) == {8.0}


def test_a_team_never_projected_before_kickoff_still_gets_stored(db_engine):
    book = _book(9.0)
    save_projections(db_engine, book, 2026, "v1", "ppr", frozenset(book[14]["team"]))
    assert set(load_book(db_engine, 2026, [14])[14]["mean"]) == {9.0}


def test_started_teams_by_eastern_kickoff():
    from datetime import UTC, datetime

    from ffproj.models.predict import started_teams
    games = pd.DataFrame({
        "season": 2026, "week": 16, "game_type": "REG",
        "game_date": ["2026-12-25", "2026-12-27", "2026-12-27", None],
        "gametime": ["13:00", "13:00", "16:25", None], "home_team": ["CHI", "DET", "KC", "SF"],
        "away_team": ["GB", "NYG", "LV", "LA"], "home_score": [21, None, None, None]})
    at = datetime(2026, 12, 27, 18, 1, tzinfo=UTC)  # 1:01 PM in New York
    assert started_teams(games, 2026, 16, at) == {"CHI", "GB", "DET", "NYG"}
    assert started_teams(games, 2026, 17, at) == frozenset()
