"""API tests with an in-memory fake service (no database or ESPN needed)."""

from unittest.mock import MagicMock

import pandas as pd
import pytest
from fastapi.testclient import TestClient

import tests.test_advisor as ta
from ffproj.api import service
from ffproj.api.main import app, get_service
from ffproj.api.service import Service
from ffproj.config import get_settings
from ffproj.ingest import scoreboard
from ffproj.ingest.league import LeagueError
from ffproj.simulate.season import TeamWeek
from tests.test_simulate import _league


class NoDatabase(Service):
    """The queries behind search, mid-week locking and player info, answered without one."""

    def __init__(self):
        super().__init__(None)

    def _unprojected(self, season):  # everyone in the fake leagues is projected
        return pd.DataFrame(columns=["player_name", "position", "team", "mean"])

    def finished_teams(self, season, week):
        return frozenset()

    def player_info(self, player_id):
        return None


class FakeService(NoDatabase):
    def __init__(self):
        super().__init__()
        self.league_obj, raw_book = _league()
        self._b = {}
        for w, df in raw_book.items():
            df = df.copy()
            df["player_name"] = df.index
            df["team"], df["opponent"] = "AAA", "BBB"
            self._b[w] = df

    def projection_status(self, scoring="ppr"):
        return 2026, sorted(self._b), "test-model", "2026-12-09"

    def scoring_formats(self):
        return ["ppr"]

    def book(self, scoring=None):
        return 2026, self._b

    def players(self):
        ids = [p for t in self.league_obj.teams for p in t.player_ids]
        return pd.DataFrame({"gsis_id": ids, "name": ids,
                             "position": [i.split("-")[1] for i in ids]})

    def recent_games(self, player_id, n=8, scoring=None):
        return [{"season": 2026, "week": 12, "opponent": "CCC", "points": 14.2}]

    def league(self, key=None):
        return self.league_obj, []

    def directory(self):
        return None

    def form(self, season, scoring=None):
        return pd.DataFrame(columns=["player_id", "season", "games", "ppg", "last_week"])


@pytest.fixture
def client():
    app.dependency_overrides[get_service] = FakeService
    yield TestClient(app)
    app.dependency_overrides.clear()


def test_meta_and_health(client):
    assert client.get("/health").json() == {"status": "ok"}
    m = client.get("/meta").json()
    assert m["next_week"] == 13 and m["model_version"] == "test-model"


def test_only_shared_data_is_cached_by_the_cdn(client):
    for path in ("/meta", "/projections", "/players/search?q=T0"):
        assert "s-maxage" in client.get(path).headers["cache-control"], path
    matchups = client.get("/league/matchups").headers["cache-control"]
    assert "s-maxage=60" in matchups and "stale" not in matchups
    for path in ("/league/playoff-odds?n_sims=500", "/health",
                 "/players/nobody/projection"):  # a league's own data, and errors
        assert "cache-control" not in client.get(path).headers, path


def test_projection_endpoints(client):
    r = client.get("/players/T3-WR/projection").json()
    assert r["projection"]["week"] == 13
    assert set(r["projection"]["quantiles"]) == {"0.05", "0.10", "0.25", "0.50", "0.75",
                                                  "0.90", "0.95"}
    assert [u["week"] for u in r["upcoming"]] == [13, 14]
    assert client.get("/players/nobody/projection").status_code == 404
    top = client.get("/projections", params={"position": "WR", "limit": 2}).json()
    assert [p["player_id"] for p in top] == ["T3-WR", "T2-WR"]
    assert client.get("/projections", params={"week": 3}).status_code == 404


def test_rest_of_season_adds_up_the_weeks_left(client, monkeypatch):
    r = client.get("/projections/rest", params={"position": "WR", "limit": 2}).json()
    assert r["weeks"] == [13, 14]
    top = r["players"][0]
    weekly = client.get("/players/T3-WR/projection").json()["upcoming"]
    assert top["player_id"] == "T3-WR" and len(r["players"]) == 2
    assert top["total"] == pytest.approx(sum(w["mean"] for w in weekly), abs=0.11)
    assert top["per_game"] == pytest.approx(top["total"] / 2, abs=0.11)
    # Once this week's game kicks off, only the later weeks count.
    monkeypatch.setattr(FakeService, "games_left", lambda *a: {"AAA": 0.4})
    top = client.get("/projections/rest", params={"position": "WR"}).json()["players"][0]
    assert top["weeks"][0] is None and top["total"] == top["weeks"][1] == top["per_game"]


def test_rest_of_season_skips_week_18_until_it_is_all_that_remains(client, monkeypatch):
    _, book = FakeService().book()
    one = book[13]
    monkeypatch.setattr(FakeService, "book", lambda self, s=None: (2026, {17: one, 18: one}))
    assert client.get("/projections/rest").json()["weeks"] == [17]
    monkeypatch.setattr(FakeService, "book", lambda self, s=None: (2026, {18: one}))
    assert client.get("/projections/rest").json()["weeks"] == [18]
    monkeypatch.setattr(FakeService, "book", lambda self, s=None: (None, {}))
    assert client.get("/projections/rest").status_code == 404


def test_search(client):
    hits = client.get("/players/search", params={"q": "t3-"}).json()
    assert {h["player_id"] for h in hits} == {"T3-QB", "T3-RB", "T3-WR", "T3-TE"}


@pytest.mark.parametrize("q,expected", [
    ("jamarr", "T0-WR"),          # apostrophe ignored
    ("JA'MARR CHASE", "T0-WR"),   # case ignored
    ("marr cha", "T0-WR"),        # partial words, any order
    ("chase ja", "T0-WR"),
    ("amonra", "T1-WR"),          # hyphen ignored
    ("st brown", "T1-WR"),        # period ignored
    ("brown amon", "T1-WR"),
    ("jc", "T0-WR"),              # initials
    ("arsb", "T1-WR"),
])
def test_search_is_forgiving(q, expected):
    svc = FakeService()
    for df in svc._b.values():
        df.loc["T0-WR", "player_name"] = "Ja'Marr Chase"
        df.loc["T1-WR", "player_name"] = "Amon-Ra St. Brown"
    assert [h["player_id"] for h in svc.search(q)] == [expected]


def test_search_week_filter_and_team_token():
    svc = FakeService()
    svc._b[14] = svc._b[14].drop(index="T3-WR")      # T3-WR has no week-14 game
    assert "T3-WR" not in {h["player_id"] for h in svc.search("t3", week=14)}
    assert "T3-WR" in {h["player_id"] for h in svc.search("t3", week=13)}
    # "aaa" is every player's team in the fake book; "wr" narrows to receivers
    assert {h["position"] for h in svc.search("aaa wr")} == {"WR"}
    # a position word filters only: "wr" must not match a TE named Wright
    for df in svc._b.values():
        df.loc["T2-TE", "player_name"] = "Brock Wright"
    assert "T2-TE" not in {h["player_id"] for h in svc.search("wr")}


def test_start_options_rank_by_projection(client):
    ids = ["T0-WR", "T3-WR", "T1-WR", "T3-WR"]
    r = client.get("/startsit/options", params={"players": ids, "n_sims": 2000}).json()
    means = [p["projection"]["mean"] for p in r["players"]]
    assert len(means) == 3 and means == sorted(means, reverse=True)  # the repeat counts once
    assert sum(p["p_top"] for p in r["players"]) == pytest.approx(1)
    assert client.get("/startsit/options", params={"players": ["T0-WR", "zz"]}).status_code == 404
    assert client.get("/startsit/options", params={"players": ["T0-WR"]}).status_code == 422
    assert client.get("/startsit/options", params={"players": ["T0-WR", "T1-WR"], "week": 99}
                      ).status_code == 404


def test_startsit(client):
    r = client.get("/startsit", params={"a": "T3-WR", "b": "T0-WR", "n_sims": 2000}).json()
    assert r["p_a"] > 0.5 and r["p_a"] + r["p_b"] == pytest.approx(1.0)
    again = client.get("/startsit", params={"a": "T3-WR", "b": "T0-WR", "n_sims": 2000}).json()
    assert again["p_a"] == r["p_a"]  # fixed seed -> stable answer
    assert client.get("/startsit", params={"a": "T3-WR", "b": "zzz"}).status_code == 404


def test_league_odds_and_trade(client):
    info = client.get("/league").json()
    assert len(info["teams"]) == 4
    odds = client.get("/league/playoff-odds", params={"n_sims": 1000}).json()
    assert sum(t["playoff_prob"] for t in odds["teams"]) == pytest.approx(2)
    trade = client.post("/trade/evaluate", json={
        "team_a": "T0", "team_b": "T3", "a_gives": ["T0-WR"], "b_gives": ["T3-WR"],
        "n_sims": 1000}).json()
    assert trade["team_a"]["ros_points_delta"] > 0
    bad = client.post("/trade/evaluate", json={
        "team_a": "T0", "team_b": "T3", "a_gives": ["T3-QB"], "b_gives": ["T3-WR"]})
    assert bad.status_code == 400


def test_started_games_are_marked(client, monkeypatch):
    top = client.get("/projections").json()[0]
    assert top["game"] is None
    monkeypatch.setattr(scoreboard, "games_left", lambda season, week: {"AAA": 0.5})
    assert client.get("/projections").json()[0]["game"] == "live"
    monkeypatch.setattr(scoreboard, "games_left", lambda season, week: {"AAA": 0.0})
    detail = client.get(f"/players/{top['player_id']}/projection").json()
    assert detail["projection"]["game"] == "final"
    assert not any(u["game"] for u in detail["upcoming"][1:])
    rosters = [p for t in client.get("/league").json()["teams"] for p in t["roster"]]
    assert {p["game"] for p in rosters if p["team"] == "AAA"} == {"final"}


def test_league_matchups(client, monkeypatch):
    r = client.get("/league/matchups").json()
    assert r["games"] and not r["live"] and not r["has_live_points"]
    game = r["games"][0]
    assert game["a"]["win_prob"] + game["b"]["win_prob"] == pytest.approx(1)
    player = game["a"]["players"][0]
    assert player["name"] and player["team"] == "AAA" and player["opponent"] == "BBB"
    monkeypatch.setattr(scoreboard, "games_left", lambda season, week: {"AAA": 0.5})
    assert client.get("/league/matchups").json()["live"]


def test_season_review(client, monkeypatch):
    weeks = [TeamWeek(1, "T0", "T1", 100, ["T0-QB"], {"T0-QB": 100.0, "T0-RB": 9.0}),
             TeamWeek(1, "T1", "T0", 90, ["T1-QB"], {"T1-QB": 90.0})]
    calls = []

    def results(league_id, done, players):
        calls.append((league_id, done))
        return weeks
    past = pd.DataFrame({"player_id": ["T0-QB", "T1-QB"], "week": 1, "ours": 20.0, "low": 9.0,
                         "high": 30.0, "up": 0.0, "down": 0.0})
    svc = FakeService()
    svc.league_obj.key = "sleeper:5"
    svc.engine = MagicMock()
    monkeypatch.setattr(service, "fetch_sleeper_results", results)
    monkeypatch.setattr(service.pd, "read_sql", lambda *a, **k: past)
    app.dependency_overrides[get_service] = lambda: svc
    r = client.get("/league/review")
    assert "s-maxage" in r.headers["cache-control"]
    teams = r.json()["teams"]
    assert [(t["team_id"], t["wins"], t["luck"]) for t in teams] == [("T0", 1, 0), ("T1", 0, 0)]
    assert teams[0]["best"] == 109 and teams[0]["weeks"][0]["win_prob"] == 0.5
    client.get("/league/review")
    last = svc.league_obj.current_week - 1
    assert calls == [("5", list(range(1, last + 1)))]  # fetched once, finished weeks only

    def down(*a):
        raise LeagueError("Sleeper didn't answer")
    svc._reviews.clear()
    monkeypatch.setattr(service, "fetch_sleeper_results", down)
    assert client.get("/league/review").status_code == 502


def test_league_owners_maps_every_rostered_player(advisor_client):
    r = advisor_client.get("/league/owners").json()
    assert r["my_team_id"] == "T2"  # MY_TEAM, matched on the manager's name
    assert {t["team_id"] for t in r["teams"]} == {"T0", "T1", "T2", "T3"}
    lg = AdvisorFakeService().league()[0]
    for t in lg.teams:
        assert all(r["owners"][p] == t.team_id for p in t.player_ids)  # IR players too
    assert ta.INJURED_FA[0] not in r["owners"]  # free agents are absent


# ----------------------------------------------------------------- advisor
class AdvisorFakeService(NoDatabase):
    """The advisor unit tests' 4-team league (bench, IR slot, free agents, an injured
    player, a set lineup) behind the real Service methods."""

    def __init__(self):
        super().__init__()
        current = ["a_qb", "a_rb1", "a_rb2", "a_wr1", "a_wr2", "a_te", "a_wr3"]
        self.lg = ta.make_league(starters={"T0": current})
        self.b = ta.make_book()

    def projection_status(self, scoring="ppr"):
        return 2026, sorted(self.b), "test-model", "2026-12-09"

    def book(self, scoring=None):
        self._book_keys[scoring or "ppr"] = (2026, tuple(sorted(self.b)), "test-model",
                                             "2026-12-09")
        return 2026, self.b

    def players(self):
        return ta.players_table()

    def league(self, key=None):
        return self.lg, []

    def directory(self):
        return ta.directory({"a_inj": "IR", ta.INJURED_FA[0]: "IR"})

    def form(self, season, scoring=None):
        return ta.form_table()


@pytest.fixture
def advisor_client(monkeypatch):
    monkeypatch.setattr(get_settings(), "advisor_sims", 2000)
    monkeypatch.setattr(get_settings(), "my_team", "OWNER2")
    app.dependency_overrides[get_service] = AdvisorFakeService
    yield TestClient(app)
    app.dependency_overrides.clear()


def test_advisor_teams_defaults_to_my_team(advisor_client):
    r = advisor_client.get("/advisor/teams").json()
    assert r["default_team_id"] == "T2"  # matched on the manager's name, any case
    assert [t["team_id"] for t in r["teams"]] == ["T0", "T1", "T2", "T3"]


def test_advisor_report(advisor_client):
    r = advisor_client.get("/advisor/T0")
    assert r.status_code == 200
    rep = r.json()
    assert rep["team"]["team_id"] == "T0" and rep["projection_version"] == "test-model"
    assert [(s["start"]["player_id"], s["bench"]["player_id"])
            for s in rep["start_sit"]["swaps"]] == [("a_rb3", "a_wr3")]
    assert rep["waivers"] and rep["ir"]["move_to_ir"][0]["player"]["player_id"] == "a_inj"
    assert rep["ir"]["stashes"][0]["player"]["player_id"] == ta.INJURED_FA[0]
    for t in rep["trades"]["three_way"]:
        assert {"from", "to", "player"} <= set(t["moves"][0])
    again = advisor_client.get("/advisor/T0").json()
    strip = ("generated_at", "seconds")
    same = {k: v for k, v in rep.items() if k not in strip}
    assert same == {k: v for k, v in again.items() if k not in strip}


def test_advisor_unknown_team_is_404(advisor_client):
    assert advisor_client.get("/advisor/T9").status_code == 404


def test_advisor_without_projections_is_503(monkeypatch):
    class Empty(AdvisorFakeService):
        def book(self, scoring=None):
            return None, {}

    app.dependency_overrides[get_service] = Empty
    try:
        r = TestClient(app).get("/advisor/T0")
        assert r.status_code == 503 and "predict" in r.json()["detail"]
    finally:
        app.dependency_overrides.clear()


def test_advisor_works_on_a_bare_league(client, monkeypatch):
    """No bench/IR info, no free agents, no lineup, no bracket: still a valid report."""
    monkeypatch.setattr(get_settings(), "advisor_sims", 1000)
    r = client.get("/advisor/T0")
    assert r.status_code == 200
    assert r.json()["start_sit"]["alerts"]  # says it couldn't read the current lineup


def test_advisor_cache_reuses_reports():
    svc = AdvisorFakeService()
    get_settings().advisor_sims, old = 1000, get_settings().advisor_sims
    try:
        first = svc.advice("T0")
        assert svc.advice("T0") is first           # same projections + league: cached
        svc.lg.teams[0].wins += 1                   # league changed: recomputed
        assert svc.advice("T0") is not first
    finally:
        get_settings().advisor_sims = old


# ----------------------------------------------------------------- any league
class MultiLeagueService(AdvisorFakeService):
    """Serves the fake league under any valid key and fails the way real platforms do."""

    def __init__(self):
        super().__init__()
        self.keys: list = []

    def league(self, key=None):
        from ffproj.ingest.league import LeagueNotFound, LeaguePrivate, parse_league_key
        self.keys.append(key)
        if key is None:
            return self.lg, []
        platform, league_id = parse_league_key(key)  # BadLeagueKey -> 400
        if league_id == "403":
            raise LeaguePrivate("ESPN league 403 is private.")
        if league_id == "404":
            raise LeagueNotFound("No Sleeper league with ID 404.")
        import copy
        lg = copy.deepcopy(self.lg)
        lg.key, lg.scoring_format = f"{platform}:{league_id}", "half"
        return lg, []


@pytest.fixture
def multi(monkeypatch):
    monkeypatch.setattr(get_settings(), "advisor_sims", 1000)
    monkeypatch.setattr(get_settings(), "my_team", "OWNER2")
    svc = MultiLeagueService()
    app.dependency_overrides[get_service] = lambda: svc
    yield TestClient(app), svc
    app.dependency_overrides.clear()


def test_league_param_reaches_every_league_endpoint(multi):
    client, svc = multi
    q = {"league": "sleeper:42"}
    info = client.get("/league", params=q).json()
    assert info["key"] == "sleeper:42" and info["platform"] == "sleeper"
    assert (info["scoring_format"], info["scoring_label"]) == ("half", "half PPR")
    assert {t["owner"] for t in info["teams"]} >= {"owner2"}
    own = client.get("/league/owners", params=q).json()
    assert (own["key"], own["platform"], own["scoring_format"]) == ("sleeper:42", "sleeper",
                                                                    "half")
    # MY_TEAM only applies to the site's own league; elsewhere the UI remembers your team.
    assert own["my_team_id"] == "T0"
    assert client.get("/advisor/teams", params=q).json()["default_team_id"] == "T0"
    assert client.get("/advisor/teams").json()["default_team_id"] == "T2"
    assert client.get("/league/playoff-odds", params={**q, "n_sims": 500}).status_code == 200
    trade = client.post("/trade/evaluate", json={
        "league": "sleeper:42", "team_a": "T0", "team_b": "T1", "a_gives": ["a_wr1"],
        "b_gives": ["b_wr1"], "n_sims": 500})
    assert trade.status_code == 200
    rep = client.get("/advisor/T0", params=q)
    assert rep.status_code == 200 and rep.json()["scoring_format"] == "half"
    assert client.get("/advisor/T0").json()["scoring_format"] == "ppr"
    assert svc.keys.count("sleeper:42") >= 7


@pytest.mark.parametrize("key,status", [("yahoo:1", 400), ("sleeper:abc", 400),
                                        ("espn:403", 403), ("sleeper:404", 404)])
def test_league_errors_map_to_statuses(multi, key, status):
    client, _ = multi
    for r in (client.get("/league", params={"league": key}),
              client.get("/advisor/T0", params={"league": key}),
              client.post("/advisor/chat", json={"league": key, "team_id": "T0",
                                                 "message": "hi"})):
        assert r.status_code == status, r.text
        assert r.json()["detail"]


def test_league_key_length_is_capped(multi):
    client, _ = multi
    assert client.get("/league", params={"league": "sleeper:" + "1" * 40}).status_code == 422


def test_advice_is_cached_per_league():
    svc = MultiLeagueService()
    get_settings().advisor_sims, old = 1000, get_settings().advisor_sims
    try:
        mine = svc.advice("T0")
        other = svc.advice("T0", "espn:7")
        assert other is not mine and svc.advice("T0", "espn:7") is other
    finally:
        get_settings().advisor_sims = old


def test_service_demo_league_by_key(monkeypatch):
    from tests.test_simulate import _proj
    rows = [_proj(20 - i * 0.1, pos=pos).rename(f"{pos}{i}")
            for pos in ("QB", "RB", "WR", "TE", "K", "DEF") for i in range(40)]
    book = {w: pd.DataFrame(rows) for w in (14, 15)}

    class Demo(Service):
        def book(self, scoring=None):
            self._book_keys["ppr"] = ("batch-1",)
            return 2026, book

    svc = Demo(None)
    lg, unmatched = svc.league("demo")
    assert lg.key == "demo" and len(lg.teams) == 8 and unmatched == []
    assert svc.league("demo")[0] is lg  # drafted once per projection batch
    monkeypatch.setattr(get_settings(), "league_platform", "sleeper")
    monkeypatch.setattr(get_settings(), "league_id", "")
    with pytest.raises(RuntimeError, match="connect a league"):
        Demo(None).league()


def test_connect_sleeper(monkeypatch):
    import httpx

    def handler(request):
        path = request.url.path
        if path == "/v1/user/vz_test":
            return httpx.Response(200, json={"user_id": "77", "display_name": "VZ"})
        if path == "/v1/user/ghost":
            return httpx.Response(200, content=b"null")  # Sleeper: null = no such user
        if path == "/v1/state/nfl":
            return httpx.Response(200, json={"season": "2026", "league_season": "2026"})
        if path == "/v1/user/77/leagues/nfl/2026":
            return httpx.Response(200, json=[
                {"league_id": "111", "name": "Home", "season": "2026", "total_rosters": 8,
                 "status": "in_season", "scoring_settings": {"rec": 0.5}},
                {"league_id": "222", "name": "Work", "season": "2026", "total_rosters": 12,
                 "status": "in_season", "scoring_settings": {"rec": 1.0}}])
        return httpx.Response(500)

    real = httpx.Client
    monkeypatch.setattr(httpx, "Client",
                        lambda **kw: real(transport=httpx.MockTransport(handler), **kw))
    client = TestClient(app)
    r = client.get("/connect/sleeper/vz_test").json()
    assert r["user"] == {"user_id": "77", "display_name": "VZ"} and r["season"] == 2026
    assert [(lg["key"], lg["teams"], lg["scoring_format"]) for lg in r["leagues"]] == [
        ("sleeper:111", 8, "half"), ("sleeper:222", 12, "ppr")]
    assert client.get("/connect/sleeper/ghost").status_code == 404
    assert client.get("/connect/sleeper/bad%20name!").status_code == 400


# ----------------------------------------------------------------- scoring formats
class FormatService(FakeService):
    """Half-PPR projections are 1 point lower, standard 2 lower; ?league= gives a
    half-PPR league."""

    def book(self, scoring=None):
        off = {None: 0.0, "ppr": 0.0, "half": 1.0, "std": 2.0}[scoring]
        return 2026, {w: df.assign(mean=df["mean"] - off) for w, df in self._b.items()}

    def league(self, key=None):
        import copy
        lg = copy.deepcopy(self.league_obj)
        if key:
            lg.key, lg.scoring_format = key, "half"
        return lg, []


@pytest.fixture
def fmt_client():
    app.dependency_overrides[get_service] = FormatService
    yield TestClient(app)
    app.dependency_overrides.clear()


def test_player_endpoints_take_a_scoring_format(fmt_client):
    def top(**kw):
        return fmt_client.get("/projections", params={"position": "WR", "limit": 1,
                                                      **kw}).json()[0]["mean"]
    assert top(scoring="half") == pytest.approx(top() - 1)
    assert top(scoring="std") == pytest.approx(top(scoring="ppr") - 2)
    d = fmt_client.get("/players/T3-WR/projection", params={"scoring": "std"}).json()
    assert d["projection"]["mean"] == pytest.approx(top() - 2)
    assert fmt_client.get("/startsit", params={"a": "T3-WR", "b": "T2-WR", "scoring": "half",
                                               "n_sims": 500}).status_code == 200
    assert fmt_client.get("/players/search", params={"q": "T3", "scoring": "half"}).json()
    assert fmt_client.get("/projections", params={"scoring": "full"}).status_code == 422


def test_league_endpoints_use_the_league_format(fmt_client):
    def wr_mean(**kw):
        info = fmt_client.get("/league", params=kw).json()
        roster = next(t for t in info["teams"] if t["team_id"] == "T3")["roster"]
        return info["scoring_format"], next(r["next_week_mean"] for r in roster
                                            if r["player_id"] == "T3-WR")
    fmt, ppr = wr_mean()
    hfmt, half = wr_mean(league="sleeper:5")
    assert (fmt, hfmt) == ("ppr", "half") and half == pytest.approx(ppr - 1)
    assert fmt_client.get("/meta").json()["scoring_formats"] == ["ppr"]
