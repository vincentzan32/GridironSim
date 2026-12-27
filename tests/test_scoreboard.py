"""The live game clock, from ESPN's scoreboard."""

import httpx
import pytest

from ffproj.ingest import scoreboard

# The real function: conftest replaces the module's copy so no test uses the network.
from ffproj.ingest.scoreboard import games_left, parse_scoreboard


def event(home, away, state="in", period=1, clock=900.0, name="STATUS_IN_PROGRESS"):
    return {"competitions": [{
        "status": {"clock": clock, "period": period, "type": {"state": state, "name": name}},
        "competitors": [{"team": {"abbreviation": t}} for t in (home, away)]}]}


@pytest.mark.parametrize("kw, left", [
    ({"state": "pre", "period": 0, "clock": 0.0}, 1),
    ({"period": 1, "clock": 900.0}, 1),
    ({"period": 2, "clock": 0.0}, 0.5),            # halftime
    ({"period": 4, "clock": 450.0}, 0.125),
    ({"period": 5, "clock": 600.0}, scoreboard.OVERTIME_LEFT),
    ({"state": "post", "period": 4, "clock": 0.0}, 0),
    ({"state": "post", "name": "STATUS_POSTPONED"}, 1),
])
def test_share_of_the_game_left(kw, left):
    assert parse_scoreboard({"events": [event("KC", "DEN", **kw)]}) == {"KC": left, "DEN": left}


def test_team_names_match_ours():
    assert set(parse_scoreboard({"events": [event("LAR", "WSH")]})) == {"LA", "WAS"}
    assert parse_scoreboard({}) == {}


def test_asks_once_a_minute_and_survives_an_outage(monkeypatch):
    monkeypatch.setattr(scoreboard, "_cache", {})
    now, calls = [1000.0], []
    monkeypatch.setattr(scoreboard.time, "time", lambda: now[0])

    def get(url, params, timeout, verify):
        calls.append(params)
        if len(calls) == 2:
            raise httpx.ConnectError("down")
        return httpx.Response(200, json={"events": [event("KC", "DEN", period=3)]},
                              request=httpx.Request("GET", url))

    monkeypatch.setattr(scoreboard.httpx, "get", get)
    assert games_left(2026, 16) == {"KC": 0.5, "DEN": 0.5}
    assert games_left(2026, 16) and len(calls) == 1
    assert calls[0] == {"dates": 2026, "seasontype": 2, "week": 16}
    now[0] += scoreboard.CACHE_TTL
    assert games_left(2026, 16) is None
    assert games_left(2026, 16) is None and len(calls) == 2  # the outage is remembered too
