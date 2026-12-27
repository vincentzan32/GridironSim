"""What an ESPN league's reply says about lineups, points so far, and its own rules."""

from datetime import UTC, datetime
from types import SimpleNamespace as NS

import pytest

from ffproj.ingest import league as lg
from ffproj.ingest.league import espn_deadline, league_from_espn, unfinished_round
from tests.test_league import PLAYERS, _espn


@pytest.fixture
def espn():
    league = _espn()
    qb, wr, k, dst, _ = league.teams[0].roster
    rb = league.teams[1].roster[0]
    for p, slot, points in ((qb, "QB", 21.4), (wr, "RB/WR/TE", 0.0), (k, "BE", 9.0),
                            (dst, "D/ST", None), (rb, "IR", None)):
        p.lineupSlot = slot
        p.stats = {} if points is None else {2: {"points": points}, 1: {"points": 99.0}}
    league.teams[0].roster[4].lineupSlot = "WR"  # a player we can't match
    league.settings._raw_schedule_settings = {"playoffReseed": True}
    return league


def test_lineups_and_points_so_far(espn):
    league, _ = league_from_espn(espn, PLAYERS, 2026)
    assert league.starter_slots == ["QB", "RB", "RB", "WR", "WR", "TE", "FLEX", "K", "DEF"]
    a, b = league.teams
    assert a.starters == ["g-qb", None, None, None, None, None, "g-wr", None, "WAS"]
    assert league.live_points == {"g-qb": 21.4, "g-wr": 0.0, "g-k": 9.0}
    assert b.starters == [] and b.reserve == ["g-rb"] and b.roster_size == 0
    assert (league.bench_slots, league.ir_slots, league.max_active) == (7, 1, 16)
    assert league.reseed


def _rule(stat, points, overrides=None):
    return {"statId": stat, "points": points, "pointsOverrides": overrides or {}}


def _score(espn, *rules):
    espn.settings.scoring_format = [{"id": r["statId"], "points": r["points"]} for r in rules]
    espn.settings._raw_scoring_settings = {"scoringItems": list(rules)}
    return league_from_espn(espn, PLAYERS, 2026)[0]


def test_tight_end_premium(espn):
    league = _score(espn, _rule(53, 1.0, {"6": 1.5}), _rule(93, 6.0, {"16": 2.0}))
    assert league.scoring_format == "ppr~bonus_rec_te:0.5" and league.notes == []


def test_other_position_rules_get_a_note(espn):
    league = _score(espn, _rule(53, 1.0, {"2": 0.5}))
    assert league.scoring_format == "ppr" and "some positions differently" in league.notes[0]


def _ms(*when):
    return datetime(*when, tzinfo=UTC).timestamp() * 1000


def test_trade_deadline_becomes_a_week():
    noon = _ms(2026, 12, 2, 17)  # Wednesday of NFL week 13 (week 1 began September 8)
    before, after = datetime(2026, 12, 1, tzinfo=UTC), datetime(2026, 12, 3, tzinfo=UTC)
    assert espn_deadline(noon, 2026, 13, now=before) == 13
    assert espn_deadline(noon, 2026, 13, now=after) == 12   # closed earlier this week
    assert espn_deadline(noon, 2026, 16, now=after) == 13
    assert espn_deadline(0, 2026, 13) is None


def test_the_first_week_of_an_unfinished_round_counts():
    points = {("1", 14): 90.0, ("1", 15): 101.0, ("1", 16): 12.0}
    rounds = [[14], [15, 16]]
    assert unfinished_round(points, rounds, 16) == {("1", 15): 101.0}
    assert unfinished_round(points, rounds, 15) == unfinished_round(points, rounds, 17) == {}


def test_week_points_are_fetched_only_mid_round(monkeypatch):
    import espn_api.football
    asked = []

    def reply(params):
        asked.append(params["view"])
        if len(asked) > 1:
            raise OSError
        return {"schedule": [{"home": {"teamId": 1, "pointsByScoringPeriod": {"3": 101.0}}}]}

    league = _espn()
    league.settings.playoff_team_count = league.settings.team_count = 2
    league.settings.matchup_periods = {"1": [1], "2": [2], "3": [3, 4]}
    league.espn_request = NS(league_get=reply)
    monkeypatch.setattr(espn_api.football, "League", lambda **kw: league)
    league.current_week = 3
    lg.fetch_espn("7", PLAYERS, 2026)
    assert asked == []
    league.current_week = 4
    assert lg.fetch_espn("7", PLAYERS, 2026)[0].actual_scores == {("1", 3): 101.0}
    with pytest.raises(lg.LeagueError):
        lg.fetch_espn("7", PLAYERS, 2026)
