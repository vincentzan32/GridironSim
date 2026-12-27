"""Loading leagues over the network, with Sleeper's and ESPN's replies made up."""

import json
from types import SimpleNamespace

import httpx
import pandas as pd
import pytest

from ffproj.config import get_settings
from ffproj.ingest import league as lg

PLAYERS = pd.DataFrame({"gsis_id": ["g1", "g2"], "name": ["Al One", "Bo Two"],
                        "position": ["WR", "RB"], "sleeper_id": ["1", "2"],
                        "espn_id": [None, None]})


def _pages(week=16, league_season="2026"):
    team = {"settings": {"wins": 5, "losses": 9, "fpts": 900}}
    return {
        "/league/5": {"name": "L", "season": league_season, "roster_positions": ["WR", "RB", "BN"],
                      "settings": {"playoff_week_start": 15, "playoff_teams": 2},
                      "scoring_settings": {"rec": 1.0, "bonus_rec_te": 0.5}},
        "/league/5/rosters": [
            {"roster_id": 1, "owner_id": "u1", "players": ["1"], "starters": ["1"], **team},
            {"roster_id": 2, "owner_id": "u2", "players": ["2"], "starters": ["0"], **team}],
        "/league/5/users": [{"user_id": "u1", "display_name": "Ann"},
                            {"user_id": "u2", "display_name": "Bob"}],
        "/state/nfl": {"season": "2026", "week": week},
    }


@pytest.fixture
def sleeper(monkeypatch):
    """Serve made-up Sleeper pages; records the paths asked for."""
    state = {"pages": _pages(), "asked": []}

    def handler(request):
        path = request.url.path.removeprefix("/v1")
        state["asked"].append(path)
        if path in state["pages"]:
            return httpx.Response(200, text=json.dumps(state["pages"][path]))
        if "/matchups/" in path:
            return httpx.Response(200, json=[
                {"roster_id": 1, "matchup_id": 1, "points": 50.0, "players_points": {"1": 12.5}},
                {"roster_id": 2, "matchup_id": 1, "points": 40.0, "players_points": {"2": 9.0}}])
        return httpx.Response(state.get("missing", 404), text="nope")

    real = httpx.Client
    monkeypatch.setattr(httpx, "Client", lambda **kw: real(
        transport=httpx.MockTransport(handler), **kw))
    monkeypatch.setattr(lg, "_cache", type(lg._cache)())
    return state


def test_playoff_week_reads_this_weeks_live_points(sleeper):
    sleeper["pages"] = _pages(week=15)  # the only round: two teams make it
    league, unmatched = lg.fetch_sleeper("5", PLAYERS)
    assert league.current_week == 15 and unmatched == []
    assert league.live_points == {"g1": 12.5, "g2": 9.0}
    assert [p for p in sleeper["asked"] if "matchups" in p] == ["/league/5/matchups/15"]
    assert "bonus_rec_te" in league.scoring_format


def test_a_league_from_another_season_is_treated_as_finished(sleeper):
    sleeper["pages"] = _pages(league_season="2025", week=3)
    league = lg.fetch_sleeper("5", PLAYERS)[0]
    assert league.over and league.actual_scores  # the final (week 15) counts at its real score


def test_sleeper_problems_become_league_errors(sleeper, monkeypatch):
    sleeper["pages"]["/league/5"] = None
    with pytest.raises(lg.LeagueNotFound):
        lg.fetch_sleeper("5", PLAYERS)
    sleeper["pages"], sleeper["missing"] = {}, 500
    with pytest.raises(lg.LeagueError):
        lg.fetch_sleeper("5", PLAYERS)


def test_a_league_that_does_not_exist_says_so(sleeper):
    with pytest.raises(lg.LeagueNotFound):  # Sleeper answers 404, which isn't an outage
        lg.fetch_sleeper("999", PLAYERS)


def test_fetch_league_caches_by_key(sleeper, monkeypatch):
    a, _ = lg.fetch_league(PLAYERS, season=2026, key="sleeper:5")
    n = len(sleeper["asked"])
    assert lg.fetch_league(PLAYERS, season=2026, key="SLEEPER:5 ")[0] is a
    assert len(sleeper["asked"]) == n and a.key == "sleeper:5"
    assert lg.is_cached("sleeper:5", 2026) and not lg.is_cached("sleeper:5", 2025)
    assert not lg.is_cached("nonsense", 2026)

    monkeypatch.setattr("ffproj.ingest.nflverse.upcoming_season", lambda: 2026)
    assert lg.fetch_league(PLAYERS, key="sleeper:5")[0] is a  # the season is worked out
    monkeypatch.setattr(lg, "CACHE_SIZE", 1)
    sleeper["pages"]["/league/6"] = sleeper["pages"]["/league/5"]
    sleeper["pages"]["/league/6/rosters"] = sleeper["pages"]["/league/5/rosters"]
    sleeper["pages"]["/league/6/users"] = []
    lg.fetch_league(PLAYERS, season=2026, key="sleeper:6")
    assert not lg.is_cached("sleeper:5", 2026)  # the oldest makes room
    with pytest.raises(RuntimeError):
        lg.fetch_league(PLAYERS, get_settings().model_copy(update={
            "league_id": "", "league_platform": "sleeper"}), season=2026)


def test_espn_errors_and_cookies(monkeypatch):
    import espn_api.football
    from espn_api.requests.espn_requests import ESPNAccessDenied, ESPNInvalidLeague
    seen = []

    def espn(result):
        def make(**kw):
            seen.append(kw)
            if isinstance(result, Exception):
                raise result
            return result
        monkeypatch.setattr(espn_api.football, "League", make)

    for error, want in ((ESPNAccessDenied("x"), lg.LeaguePrivate),
                        (ESPNInvalidLeague("x"), lg.LeagueNotFound),
                        (OSError("x"), lg.LeagueError)):
        espn(error)
        with pytest.raises(want):
            lg.fetch_espn("7", PLAYERS, 2026)

    # The site's own ESPN cookies never go to anyone else's league.
    espn("league")
    monkeypatch.setattr(lg, "_cache", type(lg._cache)())
    monkeypatch.setattr(lg, "league_from_espn", lambda e, p, s: (
        SimpleNamespace(playoff_rounds=[]), []))
    own = get_settings().model_copy(update={"league_platform": "espn", "league_id": "7",
                                            "espn_s2": "secret", "espn_swid": "id"})
    lg.fetch_league(PLAYERS, own, season=2026)
    lg.fetch_league(PLAYERS, own, season=2026, key="espn:8")
    assert [k["espn_s2"] for k in seen[-2:]] == ["secret", None]


def test_finished_weeks_are_fetched_for_the_season_review(sleeper):
    weeks = lg.fetch_sleeper_results("5", [1, 2], PLAYERS)
    assert [(w.week, w.team_id, w.opponent, w.points) for w in weeks] == [
        (1, "1", "2", 50.0), (1, "2", "1", 40.0), (2, "1", "2", 50.0), (2, "2", "1", 40.0)]
    assert weeks[1].players == {"g2": 9.0}


def _renewal(sleeper, status, now="2027"):
    sleeper["pages"]["/state/nfl"] = {"season": now, "week": 3, "league_season": now}
    sleeper["pages"]["/league/5"]["league_id"] = "5"
    new = {**sleeper["pages"]["/league/5"], "league_id": "50", "season": "2027",
           "previous_league_id": "5", "status": status, "name": "L again"}
    sleeper["pages"] |= {"/league/50": new, "/league/50/users": [],
                         "/league/50/rosters": sleeper["pages"]["/league/5/rosters"],
                         "/user/u1/leagues/nfl/2027": [{"league_id": "9"}, new]}


def test_a_renewed_sleeper_league_is_followed_once_it_has_drafted(sleeper):
    _renewal(sleeper, "pre_draft")
    league = lg.fetch_league(PLAYERS, season=2027, key="sleeper:5")[0]
    assert league.season == 2026 and league.over and league.platform_id == "5"

    lg._cache.clear()
    _renewal(sleeper, "in_season")
    league = lg.fetch_league(PLAYERS, season=2027, key="sleeper:5")[0]
    assert (league.name, league.season, league.current_week) == ("L again", 2027, 3)
    assert league.key == "sleeper:5" and league.platform_id == "50"  # old links keep working

    # Two years on, and the 2028 league hasn't drafted: stay with 2027's.
    lg._cache.clear()
    _renewal(sleeper, "complete", now="2028")
    sleeper["pages"]["/user/u1/leagues/nfl/2028"] = [
        {"league_id": "500", "previous_league_id": "50", "status": "pre_draft"}]
    assert lg.fetch_league(PLAYERS, season=2028, key="sleeper:5")[0].platform_id == "50"


def test_an_espn_league_not_renewed_yet_shows_last_season(monkeypatch):
    asked = []

    def fetch(league_id, players, season, **cookies):
        asked.append(season)
        if season == 2027 or league_id == "404":
            raise lg.LeagueNotFound(f"no {league_id} for {season}")
        return type("L", (), {"season": season})(), []
    monkeypatch.setattr(lg, "fetch_espn", fetch)
    monkeypatch.setattr(lg, "_cache", type(lg._cache)())
    assert lg.fetch_league(PLAYERS, season=2027, key="espn:7")[0].season == 2026
    assert asked == [2027, 2026]
    with pytest.raises(lg.LeagueNotFound, match="2027"):
        lg.fetch_league(PLAYERS, season=2027, key="espn:404")
