"""How much of each NFL game is left right now, from ESPN's public scoreboard.

Our database only learns that a game is over at the next scheduled refresh. This is what lets
the simulator treat Sunday's early games as facts on Sunday afternoon.
"""

import logging
import time

import httpx

from ffproj.ingest.clean import CHART_TEAM_FIXES
from ffproj.ingest.tls import certificates

log = logging.getLogger(__name__)

URL = "https://site.api.espn.com/apis/site/v2/sports/football/nfl/scoreboard"
CACHE_TTL = 60        # seconds between calls, however many people are looking
QUARTER = 15 * 60
OVERTIME_LEFT = 0.04  # any overtime clock: a drive or two
_cache: dict[tuple[int, int], tuple[float, dict[str, float] | None]] = {}


def parse_scoreboard(raw: dict) -> dict[str, float]:
    """{team: share of the game still to play}: 1 not started, 0 over. Postponed and
    cancelled games count as not started."""
    out = {}
    for event in raw.get("events") or []:
        game = event["competitions"][0]
        status = game["status"]
        kind = status["type"]
        if kind["state"] == "pre" or kind["name"] in ("STATUS_POSTPONED", "STATUS_CANCELED"):
            left = 1.0
        elif kind["state"] == "post":
            left = 0.0
        elif status["period"] > 4:
            left = OVERTIME_LEFT
        else:
            left = ((4 - status["period"]) * QUARTER + float(status["clock"])) / (4 * QUARTER)
        for side in game["competitors"]:
            team = side["team"]["abbreviation"]
            out[CHART_TEAM_FIXES.get(team, team)] = min(max(left, 0.0), 1.0)
    return out


def games_left(season: int, week: int) -> dict[str, float] | None:
    """parse_scoreboard for a regular-season week, at most once a minute. None if ESPN
    doesn't answer (callers fall back on the database)."""
    key = (season, week)
    hit = _cache.get(key)
    if hit and time.time() - hit[0] < CACHE_TTL:
        return hit[1]
    try:
        r = httpx.get(URL, params={"dates": season, "seasontype": 2, "week": week}, timeout=5,
                      verify=certificates())
        r.raise_for_status()
        left = parse_scoreboard(r.json())
    except Exception as e:
        log.warning("ESPN scoreboard unavailable: %s", e)
        left = None  # cached too: don't make every visitor wait for a timeout
    _cache[key] = (time.time(), left)
    return left
