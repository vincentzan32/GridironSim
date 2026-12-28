"""The whole pipeline on a made-up league, in the test database and temporary folders:
ingest -> features -> train -> predict -> refresh -> benchmark, each through its real script."""

import json
import runpy
import sys
from datetime import date
from functools import partial
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from ffproj import config
from ffproj.db.models import Base
from ffproj.ingest import nflverse
from ffproj.ingest.clean import EXPECTED_COLUMNS, KICK_STAT_COLUMNS, PLAYER_WEEK_STAT_COLUMNS
from ffproj.ingest.market import COLUMNS
from ffproj.models import draft, predict
from ffproj.models.train import OFFENSE_PARAMS

pytestmark = pytest.mark.db
SCRIPTS = Path(config.PROJECT_ROOT) / "scripts"
TEAMS = ["DET", "GB", "MIN", "CHI", "KC", "LV", "DEN", "LAC"]
ROSTER = [("QB", 18), ("RB", 14), ("RB", 8), ("WR", 15), ("WR", 9), ("TE", 8), ("K", 8), ("LB", 0)]
SEASONS, WEEKS, NOW = range(2021, 2027), 6, (2026, 5)  # weeks 5 and 6 of 2026 are to come


class Polars:
    def __init__(self, df):
        self.df = df

    def to_pandas(self):
        return self.df


def _chart(season) -> pd.DataFrame:
    """Depth charts in the shape nflverse used that year: weekly, or dated since 2025."""
    who = [(f"00-{t}{i}", t, pos) for t in TEAMS for i, (pos, _) in enumerate(ROSTER)]
    if season >= 2025:
        return pd.DataFrame([dict(season=season, dt=f"{season}-08-01T09:00:00Z", team=t, gsis_id=p,
                                  pos_abb=pos, pos_rank=1) for p, t, pos in who])
    return pd.DataFrame([dict(
        season=season, week=float(w), game_type="REG", formation="Offense", position=pos,
        depth_team="1", club_code=t, gsis_id=p) for p, t, pos in who for w in range(1, WEEKS + 1)])


def make_raw(seed=0) -> dict[str, pd.DataFrame]:
    """Raw nflverse-shaped tables for 8 teams with 8 players each."""
    rng = np.random.default_rng(seed)
    games, stats, rosters, snaps, opp = [], [], [], [], []
    people = [(f"00-{t}{i}", t, pos, mean) for t in TEAMS for i, (pos, mean) in enumerate(ROSTER)]
    for season in SEASONS:
        for week in range(1, WEEKS + 1):
            played = (season, week) < NOW
            order = TEAMS[:1] + TEAMS[1:][week:] + TEAMS[1:][:week]  # everyone plays, new foes
            foe = {}
            for home, away in zip(order[:4], order[4:], strict=True):
                gid = f"{season}_{week:02d}_{away}_{home}"
                foe[home], foe[away] = (away, gid), (home, gid)
                games.append(dict(
                    game_id=gid, season=season, week=week, game_type="REG", gametime="13:00",
                    gameday=f"{season}-09-{week * 4:02d}", home_team=home, away_team=away,
                    home_score=float(rng.integers(3, 40)) if played else None,
                    away_score=float(rng.integers(3, 40)) if played else None, home_rest=7,
                    away_rest=7, spread_line=float(rng.integers(-7, 8)),
                    total_line=float(rng.integers(38, 52)), div_game=0, roof="outdoors",
                    location="Home", stadium_id="BUF00"))
            for pid, team, pos, mean in people:
                name = f"Player {pid[3:]}"
                rosters.append(dict(
                    gsis_id=pid, season=season, week=week, game_type="REG", team=team,
                    position=pos, status="ACT", full_name=name, birth_date="1998-01-01",
                    pfr_id=f"pfr{pid}", espn_id=f"e{pid}", sleeper_id=f"s{pid}"))
                if not played:
                    continue
                row = dict.fromkeys([*PLAYER_WEEK_STAT_COLUMNS, *KICK_STAT_COLUMNS], 0.0)
                yards = max(0.0, rng.normal(mean, mean / 2 + 0.1)) * 5
                if pos in ("RB", "WR", "TE"):
                    row |= dict(receptions=yards // 12, targets=yards // 9, carries=yards // 8,
                                receiving_yards=yards, rushing_yards=yards / 2, target_share=0.2)
                elif pos == "QB":
                    row |= dict(attempts=30.0, completions=20.0, passing_yards=yards * 3,
                                passing_tds=float(rng.integers(0, 4)))
                elif pos == "K":
                    row |= dict(fg_att=2.0, fg_made_30_39=float(rng.integers(0, 3)), pat_made=2.0)
                opponent, gid = foe[team]
                stats.append(row | dict(
                    player_id=pid, player_name=name, player_display_name=name, position=pos,
                    season=season, week=week, season_type="REG", game_id=gid, team=team,
                    opponent_team=opponent, fantasy_points_ppr=1.0,
                    def_sacks=float(rng.integers(0, 5)) if pos == "LB" else 0.0))
                snaps.append(dict(
                    pfr_player_id=f"pfr{pid}", position=pos, game_id=gid, season=season,
                    week=week, game_type="REG", team=team, offense_snaps=50.0,
                    offense_pct=float(rng.uniform(0.4, 1))))
                opp.append(dict(player_id=pid, game_id=gid, season=season)
                           | {c: float(mean) for c in EXPECTED_COLUMNS.values()})
    injuries = pd.DataFrame([dict(
        gsis_id="00-DET3", season=s, week=2, game_type="REG", report_status="Questionable",
        practice_status="Limited Participation in Practice") for s in SEASONS])
    directory = pd.DataFrame([dict(
        gsis_id=p, display_name=f"Player {p[3:]}", position=pos, birth_date="1998-01-01",
        pfr_id=f"pfr{p}", espn_id=f"e{p}") for p, _, pos, _ in people])
    return {"schedules": pd.DataFrame(games), "player_stats": pd.DataFrame(stats),
            "rosters_weekly": pd.DataFrame(rosters), "snap_counts": pd.DataFrame(snaps),
            "ff_opportunity": pd.DataFrame(opp), "injuries": injuries, "players": directory,
            "depth_charts": pd.concat([_chart(s) for s in SEASONS], ignore_index=True)}


@pytest.fixture(scope="module")
def world(tmp_path_factory):
    """Everything redirected: the test database, temporary folders, made-up downloads."""
    from sqlalchemy import create_engine, text

    from ffproj.db.session import normalize_db_url
    engine = create_engine(normalize_db_url(config.get_settings().test_database_url))
    try:
        with engine.connect() as conn:
            conn.execute(text("select 1"))
    except Exception:
        pytest.skip("test database not available")
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    raw, root = make_raw(), tmp_path_factory.mktemp("project")
    mp = pytest.MonkeyPatch()
    mp.setattr(config, "ARTIFACTS_DIR", root / "artifacts")
    mp.setattr(config, "REPORTS_DIR", root / "reports")
    mp.setattr(config, "PROJECT_ROOT", root)
    mp.setattr(nflverse, "RAW_DIR", root / "raw")
    mp.setattr(predict, "PRODUCTION_DIR", root / "model_artifacts" / "current")
    mp.setattr("ffproj.db.session.get_engine", lambda: engine)
    mp.setattr(predict, "load_directory", lambda: pd.DataFrame({
        "sleeper_id": ["s00-GB3"], "injury_status": ["IR"]}))
    mp.setattr("ffproj.features.load.preseason_adp", lambda players, season: pd.DataFrame(
        [{"player_id": "00-DET3", "season": s, "ppr": 9.0, "half": 9.5, "std": 11.0}
         for s in SEASONS]))
    mp.setattr(nflverse.nfl, "get_current_season", lambda: 2026)
    mp.setattr(nflverse, "upcoming_season", lambda: 2026)
    mp.setattr(nflverse.nfl, "load_players", lambda: Polars(raw["players"]))
    def season_file(name, seasons):
        d = raw[name][raw[name]["season"].isin(seasons)].reset_index(drop=True)
        # Each season's chart file has only the columns nflverse used that year.
        return Polars(d.dropna(axis=1, how="all") if name == "depth_charts" else d)

    for name in nflverse._LOADERS:
        mp.setitem(nflverse._LOADERS, name, partial(season_file, name))
    # Tiny data needs few trees, and few threads.
    mp.setitem(OFFENSE_PARAMS, "num_threads", 2)
    yield SimpleNamespace(engine=engine, raw=raw, root=root, mp=mp)
    mp.undo()
    Base.metadata.drop_all(engine)
    engine.dispose()


def run_script(world, name, *args, **patches):
    """Run a script's main() with arguments, as the command line would."""
    space = runpy.run_path(str(SCRIPTS / f"{name}.py"), run_name=name)
    main = space["main"]
    main.__globals__.update(patches)
    world.mp.setattr(sys, "argv", [name, *map(str, args)])
    main()
    return main.__globals__


def table(world, name):
    return pd.read_sql(f"select * from {name}", world.engine)


@pytest.fixture(scope="module")
def ingested(world):
    run_script(world, "ingest", "--seasons", *SEASONS)
    return world


@pytest.fixture(scope="module")
def trained(ingested):
    """Models for two scoring formats plus kickers and defenses, from the real training script."""
    run_script(ingested, "build_features")
    formats = {"ppr": 1.0, "half": 0.5}
    (ingested.root / "model_artifacts" / "current").mkdir(parents=True)
    run_script(ingested, "train", SCORING_FORMATS=formats)
    return ingested


def test_ingest_stores_every_table_once(ingested):
    pw = table(ingested, "player_weeks")
    # 34 played weeks x 8 teams x (7 scoring players + a defense)
    assert len(pw) == 34 * 8 * 8
    assert set(pw["position"]) == {"QB", "RB", "WR", "TE", "K", "DEF"}
    assert pw.loc[pw["position"] == "WR", "x_points"].notna().all()
    assert len(table(ingested, "games")) == 6 * 6 * 4
    assert (table(ingested, "injury_reports")["injury_report"] == 1).all()
    # Every team, every week, both chart formats: 6 skill players (kickers aren't charted).
    assert len(table(ingested, "depth_charts")) == 6 * 6 * 8 * 6
    assert (ingested.root / "artifacts" / "scoring_mismatches.csv").exists()
    run_script(ingested, "ingest", "--seasons", 2026, "--refresh-current")
    assert len(table(ingested, "player_weeks")) == len(pw)  # safe to run again


def test_training_writes_models_and_an_honest_report(trained):
    current = trained.root / "model_artifacts" / "current"
    version = json.loads((current / "version.json").read_text())
    assert version["trained_through"] == "2026 wk 4" and set(version["formats"]) == {"ppr", "half"}
    assert predict.available_formats() == ["ppr", "half"]
    report = (trained.root / "reports" / "backtest.md").read_text(encoding="utf-8")
    for part in ("Test season 2025", "Kickers and team defenses", "half PPR", "Last-3 avg"):
        assert part in report
    assert (trained.root / "reports" / "calibration.png").exists()


def test_predict_projects_the_weeks_to_come(trained, capsys):
    trained.mp.setattr(predict.run, "__defaults__", (None, None, WEEKS, None))
    run_script(trained, "predict")
    assert "Top projections (ppr), week 5" in capsys.readouterr().out
    p = table(trained, "projections")
    assert set(p["week"]) == {5, 6} and set(p["scoring"]) == {"ppr", "half"}
    wk5 = p[(p["week"] == 5) & (p["scoring"] == "ppr")].set_index("player_id")
    assert {"DET", "00-DET0", "00-DET6"} <= set(wk5.index)  # defense, QB, kicker
    assert "00-GB3" not in wk5.index                        # Sleeper has him on injured reserve
    assert wk5.loc["00-DET3", "mean"] > wk5.loc["00-DET4", "mean"]  # the better receiver
    q = pd.DataFrame(wk5["quantiles"].tolist())
    assert (q.diff(axis=1).iloc[:, 1:] >= 0).all().all()
    # A past week can be projected too, one week at a time.
    tables = predict.load_tables(trained.engine)
    model, _ = predict.load_production_model("ppr")
    past = predict.project_week(tables, 2025, 3, model)
    assert set(past["week"]) == {3} and past["mean"].notna().all()
    assert predict.project_weeks(tables, 2026, [7], model)[7].empty  # no games that week
    assert predict.save_projections(trained.engine, {7: pd.DataFrame()}, 2026, "v") == 0


def test_an_unreachable_sleeper_directory_is_not_fatal(world, monkeypatch):
    monkeypatch.setattr(predict, "load_directory", lambda: 1 / 0)
    assert predict._sleeper_directory() is None


def _market(world, season, weeks, refresh=False):
    """Both sites, each close to the truth with its own errors."""
    pw = table(world, "player_weeks")
    pw = pw[(pw["season"] == season) & pw["week"].isin(weeks)
            & pw["position"].isin(["QB", "RB", "WR", "TE"])]
    rng = np.random.default_rng(season)
    frames = [pd.DataFrame({
        "source": s, "source_id": s[0] + pw["player_id"], "position": pw["position"],
        "team": pw["team"], "season": season, "week": pw["week"], "stats": "{}",
        "receptions": pw["receptions"],
        "points": pw["fantasy_points_ppr"] * 0.5 + rng.normal(6, 3, len(pw))})
        for s in ("sleeper", "espn")]
    return pd.concat(frames)[COLUMNS]


class InTurn:
    """Stands in for the benchmark's process pool, so patches apply to its jobs. Not a thread
    pool: LightGBM now and then crashes Python when two threads build datasets at once."""

    def __init__(self, workers):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    map = staticmethod(map)


def _gale(games, season):
    """Every game of the season was forecast to be windy."""
    return pd.Series(14.0, index=games.loc[games["season"] == season, "game_id"])


def test_benchmark_compares_on_equal_terms(trained, capsys):
    (trained.root / "frontend" / "src").mkdir(parents=True)
    run_script(trained, "benchmark", "--seasons", 2025, 2026, "--untouched", 2023, 2024,
               ProcessPoolExecutor=InTurn, load_directory=lambda: None,
               load_market=lambda s, w: _market(trained, s, w), past_wind=_gale,
               FORMAT_LABELS={"ppr": "full PPR", "half": "half PPR"},
               os=SimpleNamespace(cpu_count=lambda: 4))  # one thread per fit
    text = (trained.root / "reports" / "benchmark.md").read_text(encoding="utf-8")
    assert "vs Sleeper, RMSE" in text and "Our model alone" in text
    assert "RMSE after" in text and "The clean test" in text
    assert "close calls" in text and "it happened" in text
    cal = json.loads((trained.root / "frontend/src/calibration.json").read_text())
    assert cal["seasons"] == [2023, 2024, 2025, 2026]
    assert all(0 <= b["did"] <= 1 for b in cal["bands"])
    shown = pd.read_parquet(trained.root / "model_artifacts" / "backtest.parquet")
    assert set(shown["scoring"]) == {"ppr", "half"} and set(shown["season"]) == {2025, 2026}
    assert (shown["q10"] <= shown["q90"]).all()
    # Kickers and defenses are replayed by their own model. (The offense model once did it, and
    # put them points too low.) No site projects them here, so the replay is that model as is.
    pw = table(trained, "player_weeks")
    special = pw[pw["position"].isin(["K", "DEF"])]
    ours = shown[shown["scoring"] == "ppr"].merge(special, on=["player_id", "season", "week"])
    assert set(ours["position"]) == {"K", "DEF"}
    by_position = ours.groupby("position")[["mean", "fantasy_points_ppr"]].mean()
    assert (by_position["mean"] - by_position["fantasy_points_ppr"]).abs().max() < 1.5


def test_correlation_report_scores_the_simulated_ranges(trained, capsys, monkeypatch):
    # The script imports benchmark.py for its projections: point that at the made-up league.
    monkeypatch.syspath_prepend(str(SCRIPTS))
    import benchmark
    monkeypatch.setattr(benchmark, "ProcessPoolExecutor", InTurn)
    monkeypatch.setattr(benchmark, "load_directory", lambda: None)
    monkeypatch.setattr(benchmark, "load_market", lambda s, w: _market(trained, s, w))
    monkeypatch.setattr(benchmark, "PROJECT_ROOT", trained.root)
    monkeypatch.setattr(benchmark, "past_wind", _gale)
    monkeypatch.setattr(benchmark, "SEASONS", (2024, 2025))
    run_script(trained, "correlation", SIMS=200)
    text = (trained.root / "reports" / "correlation.md").read_text(encoding="utf-8")
    assert "QB + top receiver" in text and "share explained" in text


def test_refresh_runs_every_step_and_survives_a_failing_one(trained, caplog):
    ran = []

    def sync(engine, season, week, directory, started):
        ran.append(("market", season, week))
        raise RuntimeError("Sleeper is down")

    space = run_script(
        trained, "refresh", "--retrain", load_directory=lambda: None, sync_market=sync,
        subprocess=SimpleNamespace(run=lambda cmd, check: ran.append(
            (Path(cmd[1]).name, *cmd[2:]))),
        run_predictions=lambda e: {"ppr": {5: [1, 2]}}, sync_wind=lambda e: ran.append("wind"),
        build_board=lambda e, season: ran.append(("board", season)) or 3,
        BACKTEST=trained.root / "model_artifacts" / "backtest.parquet")
    assert ran == [("ingest.py", "--seasons", "2026", "--refresh-current"),
                   ("build_features.py",), ("train.py",), ("market", 2026, 5), "wind",
                   ("board", 2027)]
    assert "continuing without it" in caplog.text

    store, path = space["store_backtest"], trained.root / "model_artifacts" / "backtest.parquet"
    n = len(pd.read_parquet(path))
    from sqlalchemy import text
    with trained.engine.begin() as conn:
        conn.execute(text("delete from backtest_projections"))
    assert store(trained.engine, path) == n == len(table(trained, "backtest_projections"))
    assert store(trained.engine, path) == 0  # already there
    assert store(trained.engine, trained.root / "missing.parquet") == 0
    # History is loaded in full once, when past seasons have no expected points yet.
    assert not space["needs_backfill"](trained.engine)
    with trained.engine.begin() as conn:
        conn.execute(text("update player_weeks set x_points = null where season < 2026"))
    assert space["needs_backfill"](trained.engine)


def test_wind_is_stored_for_the_coming_week_and_lowers_passers(trained, monkeypatch):
    from ffproj.ingest import weather
    asked = []

    def hourly(stadium, start, end):
        asked.append(stadium)
        return pd.Series(18.0, index=pd.date_range(start, periods=24 * 9, freq="h"))
    monkeypatch.setattr(weather, "hourly_wind", hourly)
    model, _ = predict.load_production_model("ppr")
    calm = predict.project_weeks(predict.load_tables(trained.engine), 2026, [5], model)[5]
    # Week 5 is on 20 September and week 6 four days later: both within the week.
    assert weather.sync_wind(trained.engine, today=date(2026, 9, 18)) == 8
    assert asked == ["BUF00"]  # one request per stadium
    games = table(trained, "games").query("season == 2026")
    assert (games.groupby("week")["wind"].count() > 0).to_dict() == {
        1: False, 2: False, 3: False, 4: False, 5: True, 6: True}
    windy = predict.project_weeks(predict.load_tables(trained.engine), 2026, [5], model)[5]
    lost = (calm["mean"] - windy["mean"]).groupby(calm["position"]).mean()
    assert lost.round(6).to_dict() == {"DEF": 0, "K": 0.8, "QB": 2, "RB": 0, "TE": 1, "WR": 1}
    # The next schedule load must not wipe the forecast.
    run_script(trained, "ingest", "--seasons", 2026, "--refresh-current")
    assert table(trained, "games")["wind"].notna().sum() == 8
    assert weather.sync_wind(trained.engine, today=date(2027, 3, 1)) == 0


def test_refresh_before_a_season_starts(trained, monkeypatch):
    """August 2027: a schedule and rosters exist, but no file that needs a game played."""
    monkeypatch.setattr(nflverse, "upcoming_season", lambda: 2027)
    raw = trained.raw
    sched = raw["schedules"][raw["schedules"]["season"] == 2026].assign(
        season=2027, home_score=None, away_score=None, spread_line=None, total_line=None)
    sched["game_id"] = sched["game_id"].str.replace("2026", "2027")
    rosters = raw["rosters_weekly"]
    rosters = rosters[(rosters["season"] == 2026) & (rosters["week"] == 1)].assign(season=2027)

    real = dict(nflverse._LOADERS)

    def loader(name, seasons):
        if seasons != [2027]:
            return real[name](seasons)
        if name == "schedules":
            return Polars(sched)
        raise (ValueError if name == "player_stats" else ConnectionError)("not there yet")
    for name in real:
        monkeypatch.setitem(nflverse._LOADERS, name, partial(loader, name))
    monkeypatch.setattr(nflverse.nfl, "load_rosters", lambda seasons: Polars(
        rosters.drop(columns=["week", "game_type"], errors="ignore")))
    assert nflverse.is_published(2027)

    before = len(table(trained, "player_weeks"))
    for cut in (None, "00-GB3"):  # someone is cut between two runs
        rosters = rosters[rosters["gsis_id"] != cut]
        run_script(trained, "ingest", "--seasons", 2027, "--refresh-current")
        got = table(trained, "roster_weeks").query("season == 2027")
        assert set(got["week"]) == {1} and ("00-GB3" in set(got["player_id"])) == (cut is None)
    assert len(table(trained, "player_weeks")) == before

    tables = predict.load_tables(trained.engine)
    leftover = (tables.games["season"] == 2026) & tables.games["home_score"].isna()
    assert predict.next_week(tables.games[~leftover]) == (2027, 1)
    book = predict.project_weeks(tables, 2027, [1, 2], predict.load_production_model("ppr")[0])
    assert book[1].loc["00-DET3", "mean"] > book[1].loc["00-DET4", "mean"]
    assert not book[2].empty

    # Once week 1 is over, a missing file is a failure, not something to shrug off.
    sched = sched.assign(home_score=20.0, away_score=17.0)
    with pytest.raises((ValueError, ConnectionError)):
        run_script(trained, "ingest", "--seasons", 2027, "--refresh-current")
    monkeypatch.setattr(nflverse.nfl, "load_rosters", lambda seasons: 1 / 0)
    sched = sched.iloc[:0]
    assert not nflverse.is_published(2027)

    # Back to where the other tests expect to be.
    from sqlalchemy import text
    with trained.engine.begin() as conn:
        for name in ("roster_weeks", "games", "depth_charts"):
            conn.execute(text(f"delete from {name} where season = 2027"))


def test_draft_backtest_reports_the_edge_over_adp(trained, monkeypatch):
    adp = pd.DataFrame([dict(season=s, sleeper_id=f"s00-{t}{i}", name="x", position=pos, team=t,
                             ppr=100 - mean * 5 + j / 10, half=1.0, std=1.0)
                        for s in SEASONS for j, t in enumerate(TEAMS)
                        for i, (pos, mean) in enumerate(ROSTER) if pos != "LB"])
    path = trained.root / "adp.csv"
    adp.to_csv(path, index=False)
    sent = []

    def replay(data):  # stands in for the TypeScript engine
        sent.append(data)
        return pd.DataFrame([dict(season=int(y), teams=t, slot=slot, rep=0, mode=m, strict=v,
                                  streamed=v + 5, rank=1, QB=2, RB=5, WR=5, TE=2, K=1, DEF=1)
                             for y in data["seasons"] for t in data["teams"] for slot in (1, 2)
                             for m, v in (("new", 2060), ("old", 1990), ("adp", 2000))
                             if m in data["modes"]])

    run_script(trained, "draft_backtest", "--teams", 8, "--repeats", 1, ADP_HISTORY=path,
               default_league_key=lambda: None, replay=replay)
    text = (trained.root / "reports" / "draft.md").read_text(encoding="utf-8")
    assert "+60" in text and "-10" in text and "2025 (held out)" in text
    assert "draftConfig.json" in text
    data = sent[0]
    assert data["bench"] == 7 and data["slots"]["FLEX"] == 1
    assert data["teams"] == [8] and data["modes"] == ["new", "old", "adp"]
    season = data["seasons"]["2026"]
    best = min(season["pool"], key=lambda p: p["adp"])
    assert best["position"] == "QB" and best["points"] > draft.MIN_POINTS
    assert "actual" not in best and len(season["weeks"][best["player_id"]]) == 17

    # Tuning never sees the held-out season or the unfinished one.
    sent.clear()
    run_script(trained, "draft_backtest", "--tune", "--teams", 8, "--repeats", 1, ADP_HISTORY=path,
               default_league_key=lambda: None, replay=replay, TUNE=range(2025, 2026),
               GRID={"wait": [0.5], "bust": [0.0]})
    assert len(sent) == 4  # ADP, the shipped weights, and each change to them
    assert sent[1]["weights"] != sent[2]["weights"]
    assert all(set(d["seasons"]) == {"2025"} for d in sent)


def test_draft_backtest_follows_the_league(monkeypatch):
    space = runpy.run_path(str(SCRIPTS / "draft_backtest.py"), run_name="draft_backtest")
    settings = space["league_settings"]
    league = SimpleNamespace(starter_slots=["QB", "RB", "RB", "SUPER_FLEX"], bench_slots=5,
                             teams=[0] * 10, scoring_format="half~pass_td:2")
    settings.__globals__["fetch_league"] = lambda players, key: (league, [])
    got = settings("sleeper:1", pd.DataFrame())
    assert got["slots"] == {"QB": 1, "RB": 2, "SUPER_FLEX": 1}
    assert (got["bench"], got["teams"], got["scoring"]) == (5, 10, "half")

    def down(players, key):
        raise RuntimeError("no answer")
    settings.__globals__["fetch_league"] = down
    assert settings("sleeper:1", pd.DataFrame())["source"] == "draftConfig.json"


def test_draft_replay_reads_the_engines_output(world):
    space = runpy.run_path(str(SCRIPTS / "draft_backtest.py"), run_name="draft_backtest")
    seen = []

    def run(cmd, **kw):
        seen.append(cmd)
        return SimpleNamespace(stdout='{"season": 2025, "strict": 1}\n')

    space["replay"].__globals__["subprocess"] = SimpleNamespace(run=run)
    out = space["replay"]({"seasons": {}})
    assert len(out) == space["SHARDS"] == len(seen)
    assert sorted(cmd[3] for cmd in seen) == [str(i) for i in range(space["SHARDS"])]
