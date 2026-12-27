"""Integration tests: the real database, model artifacts, league API and FastAPI app together.

Unit tests use small synthetic frames; these check the assembled system on real data, so
they catch problems no unit test can see (a team silently missing from projections, a
schema drift between DB and model, an endpoint failing on real rosters).

They run against DATABASE_URL (the app's own database, read-only apart from the migration
test, which uses TEST_DATABASE_URL) and skip when it has no projections, e.g. in CI.
Run just these with:  pytest -m integration
"""

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from ffproj.config import ALL_POSITIONS, get_settings
from ffproj.db.session import get_engine, normalize_db_url

pytestmark = pytest.mark.integration


@pytest.fixture(scope="module")
def engine():
    eng = get_engine()
    try:
        with eng.connect() as conn:
            n = conn.execute(text("select count(*) from projections")).scalar()
    except Exception:
        pytest.skip("app database not available")
    if not n:
        pytest.skip("no projections in the app database (run ingest/train/predict first)")
    return eng


def q(engine, sql, **params) -> pd.DataFrame:
    with engine.connect() as conn:
        return pd.read_sql(text(sql), conn, params=params)


@pytest.fixture(scope="module")
def next_week(engine):
    from ffproj.models.predict import next_week as nw
    return nw(q(engine, "select season, week, game_type, home_score from games"))


# ----------------------------------------------------------------------------- data

def test_natural_keys_are_unique(engine):
    """Idempotent ingest: re-running never duplicates rows."""
    for table, key in [("player_weeks", "player_id, season, week, season_type"),
                       ("games", "game_id"), ("snap_counts", "player_id, game_id"),
                       ("roster_weeks", "player_id, season, week")]:
        dupes = q(engine, f"select {key}, count(*) from {table} group by {key} "
                          "having count(*) > 1")
        assert dupes.empty, f"duplicate keys in {table}"


def test_every_completed_game_has_two_defense_rows(engine):
    games = q(engine, "select count(*) n from games where home_score is not null").n[0]
    defs = q(engine, "select count(*) n from player_weeks where position = 'DEF'").n[0]
    assert defs == 2 * games


def test_points_are_in_plausible_ranges(engine):
    stats = q(engine, "select position, avg(fantasy_points_ppr) avg, min(fantasy_points_ppr) lo, "
                      "max(fantasy_points_ppr) hi from player_weeks where season_type = 'REG' "
                      "group by position").set_index("position")
    assert set(stats.index) == set(ALL_POSITIONS)
    assert 6 < stats.loc["K", "avg"] < 10 and 5 < stats.loc["DEF", "avg"] < 10
    assert stats.loc["DEF", "lo"] >= -10 and stats.loc["DEF", "hi"] <= 60
    assert 12 < stats.loc["QB", "avg"] < 22


def test_old_team_codes_are_normalised(engine):
    old = q(engine, "select count(*) n from games where home_team in ('OAK','SD','STL') "
                    "or away_team in ('OAK','SD','STL')").n[0]
    assert old == 0


def test_every_team_playing_is_projected(engine, next_week):
    """Each team with a game in a projected week has a defense, a kicker and a full set of
    offensive starters (catches whole teams going missing, e.g. after a bye)."""
    season, first = next_week
    proj = q(engine, "select week, team, position, scoring from projections where season = :s",
             s=season)
    games = q(engine, "select week, home_team, away_team from games where season = :s "
                      "and game_type = 'REG' and week >= :w", s=season, w=first)
    # Every scoring format covers exactly the same player-weeks.
    counts = proj.groupby("scoring").size()
    assert counts.nunique() == 1, counts.to_dict()
    proj = proj[proj.scoring == "ppr"]
    for week, g in games.groupby("week"):
        playing = set(g.home_team) | set(g.away_team)
        wk = proj[proj.week == week]
        for team in playing:
            pos = wk.loc[wk.team == team, "position"].value_counts()
            assert pos.get("DEF", 0) == 1, f"week {week} {team}: no defense projection"
            assert pos.get("K", 0) >= 1, f"week {week} {team}: no kicker projection"
            for p, need in {"QB": 1, "RB": 2, "WR": 3, "TE": 1}.items():
                assert pos.get(p, 0) >= need, f"week {week} {team}: only {pos.get(p, 0)} {p}"
        assert set(wk.team.dropna()) <= playing, f"week {week}: a team on bye is projected"


def test_projection_quantiles_are_ordered_and_sane(engine):
    df = q(engine, "select position, mean, quantiles from projections")  # every format
    qs = pd.DataFrame(df["quantiles"].tolist())
    qs = qs[sorted(qs.columns, key=float)].to_numpy()
    assert (np.diff(qs, axis=1) >= -1e-9).all()
    assert ((df["mean"] > qs[:, 0]) & (df["mean"] < qs[:, -1])).mean() > 0.99
    assert df["mean"].between(-5, 45).all()


# ----------------------------------------------------------------------------- models

def test_fewer_points_per_catch_means_lower_projections(engine, next_week):
    """Half PPR sits below full PPR for pass catchers (by roughly half a point per catch),
    standard lower still; kickers and defenses are identical in every format."""
    season, week = next_week
    df = q(engine, "select player_id, position, scoring, mean from projections "
                   "where season = :s and week = :w", s=season, w=week)
    wide = df.pivot_table(index=["player_id", "position"], columns="scoring", values="mean")
    wide = wide.reset_index()
    special = wide[wide.position.isin(["K", "DEF"])]
    assert (special["ppr"] == special["half"]).all() and (special["ppr"] == special["std"]).all()
    wr = wide[(wide.position == "WR") & (wide["ppr"] > 10)]
    assert len(wr) > 20
    assert ((wr["half"] < wr["ppr"]) & (wr["std"] < wr["half"])).mean() > 0.95


def test_production_models_predict_on_real_features(engine, next_week):
    from ffproj.features.build import build_features, inference_targets
    from ffproj.features.load import load_tables
    from ffproj.models.predict import load_production_model

    model, version = load_production_model()
    assert model.special is not None, "K/DEF model artifact missing"
    tables = load_tables(engine)
    season, week = next_week
    targets = inference_targets(season, week, tables.roster_weeks, tables.games,
                                tables.players)
    feats = build_features(targets, tables.history, tables.games, tables.players,
                           **tables.context())
    preds = model.predict(feats)
    assert len(preds) == len(feats) and not preds.isna().any().any()
    by_pos = preds.groupby(feats["position"].astype(str))["mean"].mean()
    assert set(by_pos.index) == set(ALL_POSITIONS)
    assert 5 < by_pos["K"] < 11 and 4 < by_pos["DEF"] < 11


# ----------------------------------------------------------------------------- API

@pytest.fixture(scope="module")
def api(engine):
    from ffproj.api.main import app
    return TestClient(app)


def test_api_meta_and_projections(api, next_week):
    meta = api.get("/meta").json()
    assert (meta["season"], meta["next_week"]) == next_week
    for pos in ALL_POSITIONS:
        rows = api.get("/projections", params={"position": pos}).json()
        assert rows and all(r["position"] == pos for r in rows), pos


def test_api_search_and_player_detail(api):
    hits = api.get("/players/search", params={"q": "lions dst"}).json()
    assert hits[0]["player_id"] == "DET"
    assert api.get("/players/search", params={"q": "k"}).status_code == 422  # min length 2
    kickers = api.get("/players/search", params={"q": "pk"}).json()
    assert kickers and all(h["position"] == "K" for h in kickers)
    detail = api.get("/players/DET/projection").json()
    assert detail["upcoming"] and detail["recent"]


def test_api_startsit_with_real_players(api):
    top = api.get("/projections", params={"position": "DEF"}).json()
    a, b = top[0]["player_id"], top[-1]["player_id"]
    r = api.get("/startsit", params={"a": a, "b": b, "n_sims": 4000}).json()
    assert r["p_a"] + r["p_b"] == pytest.approx(1.0)
    assert r["p_a"] > 0.5  # the top-projected defense beats the bottom one more often


def test_api_league_rosters_are_matched(api):
    info = api.get("/league").json()
    assert len(info["teams"]) == 8
    assert len(info["unmatched_players"]) <= 2
    for t in info["teams"]:
        positions = {p["position"] for p in t["roster"]}
        assert {"K", "DEF"} <= positions, f"{t['name']} has no K or DEF matched"


def test_api_playoff_odds_are_consistent(api):
    odds = api.get("/league/playoff-odds", params={"n_sims": 2000}).json()
    teams = odds["teams"]
    assert sum(t["playoff_prob"] for t in teams) == pytest.approx(odds["playoff_teams"])
    if odds["playoff_weeks"]:
        assert sum(t["champion_prob"] for t in teams) == pytest.approx(1.0)
    for t in teams:
        assert sum(t["seed_dist"]) == pytest.approx(1.0)


def test_api_trade_round_trip(api):
    teams = api.get("/league").json()["teams"]
    a, b = teams[0], teams[1]
    give_a = max(a["roster"], key=lambda p: p["next_week_mean"] or 0)["player_id"]
    give_b = max(b["roster"], key=lambda p: p["next_week_mean"] or 0)["player_id"]
    body = {"team_a": a["team_id"], "team_b": b["team_id"], "a_gives": [give_a],
            "b_gives": [give_b], "n_sims": 2000}
    r = api.post("/trade/evaluate", json=body)
    assert r.status_code == 200, r.text
    res = r.json()
    for side in ("team_a", "team_b"):
        s = res[side]
        assert s["ros_points_after"] - s["ros_points_before"] == pytest.approx(
            s["ros_points_delta"], abs=0.01)
    assert api.post("/trade/evaluate", json=body).json() == res  # deterministic


# ----------------------------------------------------------------------------- migrations

def test_migrations_round_trip():
    """Every migration applies, reverts and re-applies cleanly on an empty database.

    Safety: this drops the schema, so it must only ever touch the TEST database. The URL is
    passed the way env.py reads it (`-x db_url=...`; a plain sqlalchemy.url is overridden),
    and the test checks the test database really changed before it downgrades anything.
    """
    from argparse import Namespace

    from alembic import command
    from alembic.config import Config

    settings = get_settings()
    url = normalize_db_url(settings.test_database_url)
    if url == normalize_db_url(settings.database_url):  # e.g. CI uses one database for both
        pytest.skip("TEST_DATABASE_URL is the app database; refusing to drop its schema")
    eng = create_engine(url)
    try:
        with eng.begin() as conn:
            conn.execute(text("drop schema public cascade; create schema public"))
    except Exception:
        pytest.skip("test database not available")
    cfg = Config("alembic.ini")
    cfg.cmd_opts = Namespace(x=[f"db_url={url}"])

    def test_db_version():
        with eng.connect() as conn:
            if conn.execute(text("select to_regclass('alembic_version')")).scalar() is None:
                return None
            return conn.execute(text("select version_num from alembic_version")).scalar()

    try:
        command.upgrade(cfg, "head")
        assert test_db_version() is not None, "upgrade did not reach the test database"
        command.downgrade(cfg, "base")
        assert test_db_version() is None
        command.upgrade(cfg, "head")
        with eng.connect() as conn:
            cols = {r[0] for r in conn.execute(text(
                "select column_name from information_schema.columns "
                "where table_name = 'player_weeks'"))}
        assert {"fg_made_50_59", "def_points_allowed"} <= cols
        # Projections are keyed per scoring format, so one player-week has a row per format.
        row = {"p": "X", "s": 2026, "w": 14, "q": "{}"}
        with eng.begin() as conn:
            for fmt in ("ppr", "half"):
                conn.execute(text(
                    "insert into projections (player_id, season, week, position, "
                    "model_version, scoring, mean, quantiles) "
                    "values (:p, :s, :w, 'WR', 'v1', :f, 1, cast(:q as json))"), {**row, "f": fmt})
            assert conn.execute(text(
                "select count(*) from projections where scoring = 'ppr'")).scalar() == 1
        with pytest.raises(Exception, match="unique|duplicate"), eng.begin() as conn:
            conn.execute(text(
                "insert into projections (player_id, season, week, position, model_version, "
                "mean, quantiles) values (:p, :s, :w, 'WR', 'v1', 1, cast(:q as json))"), row)
    finally:
        with eng.begin() as conn:
            conn.execute(text("drop schema public cascade; create schema public"))
        eng.dispose()
