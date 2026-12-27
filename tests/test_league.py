from types import SimpleNamespace as NS

import pandas as pd
import pytest

from ffproj.ingest.league import league_from_espn
from ffproj.ingest.sleeper_players import norm_name

PLAYERS = pd.DataFrame({
    "gsis_id": ["g-qb", "g-wr", "g-rb", "g-k", "DET"],
    "name": ["Josh Allen", "Amon-Ra St. Brown", "Bijan Robinson", "Justin Tucker",
             "Detroit Lions D/ST"],
    "position": ["QB", "WR", "RB", "K", "DEF"],
    "espn_id": ["3918298", None, "4430807", None, None],
})


def _player(pid, name, pos, injury="ACTIVE", pro_team=None):
    return NS(playerId=pid, name=name, position=pos, injuryStatus=injury, proTeam=pro_team)


def _espn():
    t1 = NS(team_id=1, team_name="Alpha", wins=8, losses=5, ties=0, points_for=1500.5,
            roster=[_player(3918298, "Josh Allen", "QB"),
                    _player(999, "Amon-Ra St. Brown", "WR"),        # matched by name
                    _player(1, "Justin Tucker", "K"),               # K: matched by name
                    _player(-16, "Commanders D/ST", "D/ST", pro_team="WSH"),  # -> "WAS"
                    _player(5, "Mystery Rookie", "RB")])            # unmatched
    t2 = NS(team_id=2, team_name="Bravo", wins=5, losses=8, ties=0, points_for=1300.0,
            roster=[_player(4430807, "Bijan Robinson", "RB", injury="OUT")])
    t1.schedule = [t2, t2, t2]
    t2.schedule = [t1, t1, t1]
    settings = NS(name="Test League", reg_season_count=2, playoff_team_count=1,
                  matchup_periods={"1": [1], "2": [2], "3": [3]},
                  position_slot_counts={"QB": 1, "RB": 2, "WR": 2, "TE": 1, "RB/WR/TE": 1,
                                        "D/ST": 1, "K": 1, "BE": 7, "IR": 1, "OP": 0},
                  playoff_seed_tie_rule="TOTAL_POINTS_SCORED")
    return NS(teams=[t1, t2], settings=settings, current_week=2)


def test_league_conversion():
    league, unmatched = league_from_espn(_espn(), PLAYERS, 2026)
    a = league.team("1")
    assert a.player_ids == ["g-qb", "g-wr", "g-k", "WAS"]
    assert a.wins == 8 and a.points_for == 1500.5
    assert unmatched == [{"team": "Alpha", "name": "Mystery Rookie", "position": "RB"}]
    assert league.unavailable_now == {"g-rb"}
    # 2 regular-season periods, one matchup each, no duplicates from both teams' schedules
    assert [(m.week, m.team_a, m.team_b) for m in league.schedule] == [(1, "1", "2"),
                                                                       (2, "1", "2")]
    assert league.slots == {"QB": 1, "RB": 2, "WR": 2, "TE": 1, "FLEX": 1, "DEF": 1, "K": 1}
    assert league.tiebreaker == "points_for"
    assert league.remaining_weeks == [2]


def test_h2h_tiebreak_detected():
    espn = _espn()
    espn.settings.playoff_seed_tie_rule = "H2H_RECORD"
    league, _ = league_from_espn(espn, PLAYERS, 2026)
    assert league.tiebreaker == "head_to_head"


def test_name_normalization():
    assert norm_name("Amon-Ra St. Brown") == norm_name("Amon-Ra St Brown")
    assert norm_name("Kenneth Walker III") == norm_name("Kenneth Walker")
    assert norm_name("Marvin Harrison Jr.") == "marvinharrison"


def test_demo_league_is_valid_and_deterministic():
    from ffproj.ingest.league import demo_league
    from ffproj.simulate.engine import playoff_odds
    from tests.test_simulate import _proj

    rows = [_proj(20 - i * 0.1, pos=pos).rename(f"{pos}{i}")
            for pos in ("QB", "RB", "WR", "TE", "K", "DEF") for i in range(60)]
    book = {w: pd.DataFrame(rows) for w in (14, 15, 16)}
    a, b = demo_league(book, 2026), demo_league(book, 2026)
    assert len(a.teams) == 8
    assert all(len(t.player_ids) == 16 for t in a.teams)
    assert len({p for t in a.teams for p in t.player_ids}) == 8 * 16  # nobody drafted twice
    assert [t.wins for t in a.teams] == [t.wins for t in b.teams]
    # Sleeper-like: a set lineup from each roster, bench and IR rules, manager names.
    assert a.max_active == 16 and a.ir_slots == 1
    for t in a.teams:
        assert len(t.starters) == len(a.starter_slots) == 9
        assert all(p in t.player_ids for p in t.starters if p)
        assert t.owner and t.starters == [x for x in b.team(t.team_id).starters]
    assert all(t.wins + t.losses == 13 for t in a.teams)
    odds = playoff_odds(a, book, n_sims=500, seed=0)
    assert odds["playoff_prob"].sum() == pytest.approx(4)


def test_sleeper_conversion():
    from ffproj.ingest.league import league_from_sleeper

    players = PLAYERS.assign(sleeper_id=["4984", "7547", "9509", "17", "DET"])
    league = {"name": "Sleeper Test", "season": "2026",
              "settings": {"playoff_week_start": 15, "playoff_teams": 4, "reserve_slots": 2,
                           "trade_deadline": 13, "reserve_allow_out": 1},
              "roster_positions": ["QB", "RB", "RB", "WR", "WR", "TE", "FLEX", "SUPER_FLEX",
                                   "K", "DEF", "BN", "BN", "IR"],
              "scoring_settings": {"rec": 0.5, "pass_td": 4.0, "pass_int": -1.0}}
    rosters = [
        {"roster_id": 1, "owner_id": "u1", "players": ["4984", "7547", "DET", "1234"],
         "reserve": ["7547"], "settings": {"wins": 9, "losses": 4, "ties": 0,
                                           "fpts": 1500, "fpts_decimal": 25}},
        {"roster_id": 2, "owner_id": "u2", "players": ["9509"], "reserve": None,
         "settings": {"wins": 4, "losses": 9, "ties": 0, "fpts": 1200, "fpts_decimal": 5}},
    ]
    users = [{"user_id": "u1", "display_name": "vince", "metadata": {"team_name": "Alpha"}},
             {"user_id": "u2", "display_name": "bob", "metadata": {}}]
    matchups = {14: [{"roster_id": 1, "matchup_id": 1}, {"roster_id": 2, "matchup_id": 1}],
                15: []}
    lg, unmatched = league_from_sleeper(league, rosters, users, matchups, 14, players)
    assert not (lg.best_ball or lg.pickups_off or lg.trades_off)

    a, b = lg.team("1"), lg.team("2")
    assert (a.name, b.name) == ("Alpha", "bob")  # team name, else display name
    assert a.player_ids == ["g-qb", "g-wr", "DET"] and a.points_for == 1500.25
    assert lg.unavailable_now == {"g-wr"}        # in an IR slot
    assert unmatched == [{"team": "Alpha", "sleeper_id": "1234"}]  # "DET" matched as a DEF
    assert [(m.week, m.team_a, m.team_b) for m in lg.schedule] == [(14, "1", "2")]
    assert lg.slots == {"QB": 1, "RB": 2, "WR": 2, "TE": 1, "FLEX": 1, "SUPER_FLEX": 1,
                        "K": 1, "DEF": 1}
    assert lg.regular_season_weeks == 14 and lg.remaining_weeks == [14]
    # Roster state and rules for the advisor.
    assert a.owner == "vince" and b.owner == "bob"
    assert a.reserve == ["g-wr"]
    assert a.roster_size == 3  # 4 players, 1 in an IR slot (the unmatched one still counts)
    assert lg.ir_slots == 2 and lg.bench_slots == 2 and lg.max_active == 12  # 10 starters + 2 BN
    assert lg.trade_deadline == 13 and not lg.trades_open
    assert (a.owner_id, b.owner_id) == ("u1", "u2")
    # rec=0.5 picks the half-PPR projections; pass_td/pass_int match them, so no notes.
    assert lg.scoring_format == "half" and lg.notes == []


def test_sleeper_custom_rules_go_into_the_format():
    from ffproj.ingest.league import league_from_sleeper

    players = PLAYERS.assign(sleeper_id=["4984", "7547", "9509", "17", "DET"])
    league = {"name": "6pt", "season": "2026", "settings": {"playoff_week_start": 15},
              "roster_positions": ["QB"],
              "scoring_settings": {"rec": 0.0, "pass_td": 6.0, "bonus_rec_te": 0.5,
                                   "rec_fd": 1.0, "xpmiss": -2.0}}
    lg, _ = league_from_sleeper(league, [], [], {}, 14, players)
    assert lg.scoring_format == "std~bonus_rec_te:0.5,pass_td:2"
    # First downs and kicker rules can't be: each gets a note.
    assert len(lg.notes) == 2 and "first downs" in lg.notes[0] and "kickers" in lg.notes[1]


def test_espn_scoring_and_owner():
    espn = _espn()
    espn.teams[0].owners = [{"id": "{ABC}", "displayName": "vz"}]
    espn.teams[1].owners = [{"id": "{DEF}", "firstName": "Bo", "lastName": "Ng"}]
    espn.settings.scoring_format = [{"id": 53, "points": 0.5}, {"id": 4, "points": 6},
                                    {"id": 20, "points": -2}, {"id": 213, "points": 0.5}]
    league, _ = league_from_espn(espn, PLAYERS, 2026)
    assert (league.team("1").owner, league.team("1").owner_id) == ("vz", "{ABC}")
    assert league.team("2").owner == "Bo Ng"
    assert league.scoring_format == "half~pass_int:-1,pass_td:2"
    assert len(league.notes) == 1 and "first downs" in league.notes[0]
    # Scoring items without receptions mean 0 per catch; no items at all means unknown.
    espn.settings.scoring_format = [{"id": 4, "points": 4}]
    assert league_from_espn(espn, PLAYERS, 2026)[0].scoring_format == "std"
    del espn.settings.scoring_format
    assert league_from_espn(espn, PLAYERS, 2026)[0].scoring_format == "ppr"


@pytest.mark.parametrize("key,expected", [
    ("sleeper:1402335382120476672", ("sleeper", "1402335382120476672")),
    (" ESPN:12345 ", ("espn", "12345")), ("demo", ("demo", "")),
])
def test_parse_league_key(key, expected):
    from ffproj.ingest.league import parse_league_key
    assert parse_league_key(key) == expected


@pytest.mark.parametrize("key", ["yahoo:1", "sleeper:", "sleeper:12a", "espn:1/../x",
                                 "sleeper:" + "1" * 26, ""])
def test_parse_league_key_rejects(key):
    from ffproj.ingest.league import BadLeagueKey, parse_league_key
    with pytest.raises(BadLeagueKey):
        parse_league_key(key)


def test_nearest_format_and_rules():
    from ffproj.config import format_rules, nearest_format
    assert [nearest_format(x) for x in (1.0, 0.5, 0.0, 0.75, 0.25, 1.5, -1)] == \
        ["ppr", "half", "std", "ppr", "half", "ppr", "std"]  # ties go to more PPR
    assert format_rules("half").receptions == 0.5
    assert format_rules("std").passing_interceptions == format_rules("ppr").passing_interceptions


def test_default_league_key():
    from ffproj.config import Settings
    from ffproj.ingest.league import default_league_key
    assert default_league_key(Settings(league_platform="sleeper", league_id="42")) == \
        "sleeper:42"
    assert default_league_key(Settings(league_platform="demo", league_id="")) == "demo"
    assert default_league_key(Settings(league_platform="sleeper", league_id="")) is None


def test_demo_league_without_kickers_still_terminates():
    """A book with no K/DEF rows (older model) must not hang the draft."""
    from ffproj.ingest.league import demo_league
    from tests.test_simulate import _proj

    rows = [_proj(20 - i * 0.1, pos=pos).rename(f"{pos}{i}")
            for pos in ("QB", "RB", "WR", "TE") for i in range(60)]
    league = demo_league({14: pd.DataFrame(rows)}, 2026)
    assert all(len(t.player_ids) == 14 for t in league.teams)


def test_sleeper_starters_keep_slot_order():
    """A "0" is an empty slot; a Sleeper id we don't know is reported."""
    from ffproj.ingest.league import league_from_sleeper

    players = PLAYERS.assign(sleeper_id=["4984", "7547", "9509", "17", "DET"])
    league = {"name": "L", "season": "2026", "settings": {"playoff_week_start": 15},
              "roster_positions": ["QB", "WR", "FLEX", "DEF", "BN"]}
    rosters = [{"roster_id": 1, "owner_id": "u1", "players": ["4984", "7547", "DET", "555"],
                "starters": ["4984", "7547", "0", "DET"], "settings": {}}]
    users = [{"user_id": "u1", "display_name": "vince"}]
    lg, unmatched = league_from_sleeper(league, rosters, users, {}, 14, players)
    t = lg.team("1")
    assert t.player_ids == ["g-qb", "g-wr", "DET"]
    assert t.starters == ["g-qb", "g-wr", None, "DET"]       # empty FLEX slot
    assert unmatched == [{"team": "vince", "sleeper_id": "555"}]
    assert lg.starter_slots == ["QB", "WR", "FLEX", "DEF"]
    assert lg.trade_deadline is None and lg.trades_open


@pytest.mark.parametrize("teams,round_type,expected", [
    (4, 0, [[15], [16]]),
    (6, 0, [[15], [16], [17]]),
    (7, 0, [[15], [16], [17]]),
    (10, 0, [[15], [16], [17], [18]]),
    (4, 1, [[15], [16, 17]]),               # two-week championship
    (4, 2, [[15, 16], [17, 18]]),           # two weeks per round
    (0, 0, []),                             # no playoffs
])
def test_sleeper_playoff_rounds(teams, round_type, expected):
    from ffproj.ingest.league import sleeper_playoff_rounds, sleeper_playoff_weeks
    lg = {"settings": {"playoff_teams": teams, "playoff_week_start": 15,
                       "playoff_round_type": round_type}}
    assert sleeper_playoff_rounds(lg) == expected
    assert sleeper_playoff_weeks(lg) == [w for r in expected for w in r]


def test_sleeper_median_and_reseed_settings():
    from ffproj.ingest.league import league_from_sleeper
    players = PLAYERS.assign(sleeper_id=["4984", "7547", "9509", "17", "DET"])
    league = {"name": "L", "season": "2026", "total_rosters": 12,
              "settings": {"playoff_week_start": 15, "playoff_teams": 7,
                           "league_average_match": 1, "playoff_seed_type": 1},
              "roster_positions": ["QB"], "scoring_settings": {"rec": 1.0}}
    rosters = [{"roster_id": i, "owner_id": f"u{i}", "players": [], "settings": {}}
               for i in range(1, 13)]
    lg, _ = league_from_sleeper(league, rosters, [], {}, 14, players)
    assert len(lg.teams) == 12 and lg.playoff_teams == 7
    assert lg.median_game and lg.reseed
    assert lg.bracket_rounds == [[15], [16], [17]]


def _espn_playoffs(playoff_teams=4, current_week=17, **settings):
    espn = _espn()
    s = espn.settings
    s.team_count, s.reg_season_count, s.playoff_team_count = 4, 14, playoff_teams
    s.matchup_periods = {str(p): [p] for p in range(1, 17)}
    for k, v in settings.items():
        setattr(s, k, v)
    espn.current_week = current_week
    espn.teams[0].scores = [100.0] * 14 + [120.0, 130.0]
    espn.teams[1].scores = [90.0] * 14 + [110.0, 95.0]
    return espn


def test_espn_playoff_weeks_and_completed_scores():
    league, _ = league_from_espn(_espn_playoffs(), PLAYERS, 2026)
    assert league.bracket_rounds == [[15], [16]]
    assert league.playoff_weeks == [15, 16]
    # Week 17 is in progress: rounds in weeks 15 and 16 are done.
    assert league.actual_scores == {("1", 15): 120.0, ("2", 15): 110.0,
                                    ("1", 16): 130.0, ("2", 16): 95.0}
    assert not league.median_game


def test_espn_two_week_rounds_and_median():
    espn = _espn_playoffs(current_week=17, median_scoring=True)
    espn.settings.matchup_periods.update({"15": [15, 16], "16": [17, 18]})
    league, _ = league_from_espn(espn, PLAYERS, 2026)
    assert league.bracket_rounds == [[15, 16], [17, 18]]
    # Round 1 (weeks 15-16) is done; ESPN's two-week total goes on its first week.
    assert league.actual_scores == {("1", 15): 120.0, ("1", 16): 0.0,
                                    ("2", 15): 110.0, ("2", 16): 0.0}
    assert league.median_game


def test_espn_rounds_without_a_period_map():
    espn = _espn_playoffs(playoff_teams=6, team_count=8, playoff_matchup_period_length=1)
    espn.settings.matchup_periods = {}
    league, _ = league_from_espn(espn, PLAYERS, 2026)
    assert league.bracket_rounds == [[15], [16], [17]]


def test_espn_results_cover_finished_regular_season_weeks():
    espn = _espn()
    a, b = espn.teams
    a.scores, b.scores = [100.0, 60.0, 0.0], [90.0, 0.0, 0.0]
    got = league_from_espn(espn, PLAYERS, 2026)[0].results  # week 2 is being played
    assert [(w.week, w.team_id, w.opponent, w.points) for w in got] == [
        (1, "1", "2", 100.0), (1, "2", "1", 90.0)]
    a.schedule[0] = a  # ESPN lists a team as its own opponent in a bye week
    assert league_from_espn(espn, PLAYERS, 2026)[0].results[0].opponent is None


@pytest.mark.parametrize("state,week", [
    ({"season": "2026", "week": 16, "season_type": "regular"}, 16),
    ({"season": "2026", "week": 18, "season_type": "regular"}, 18),  # the final was week 17
    ({"season": "2026", "week": 1, "season_type": "post"}, 18),  # NFL playoffs count from 1
    ({"season": "2027", "week": 0, "season_type": "off"}, 18),
    ({"season": "2027", "week": 3, "season_type": "regular"}, 18),  # last year's league
    ({"season": "2026", "week": 2, "season_type": "pre"}, 1),
    ({"season": "2025", "week": 9, "season_type": "regular"}, 1),  # made for next season
])
def test_the_week_a_sleeper_league_is_in(state, week):
    from ffproj.ingest.league import sleeper_week
    lg = {"season": "2026", "settings": {"playoff_week_start": 15, "playoff_teams": 6}}
    assert sleeper_week(state, lg) == week


def test_an_espn_league_can_finish():
    espn = _espn()
    espn.settings.playoff_team_count, espn.settings.team_count = 2, 2
    espn.teams[0].scores, espn.teams[1].scores = [100, 90, 80], [90, 95, 120]
    espn.current_week = 3  # espn_api stops at the league's last week...
    playing = league_from_espn(espn, PLAYERS, 2026)[0]
    assert not playing.over and playing.actual_scores == {}
    espn.scoringPeriodId = 4  # ...ESPN itself doesn't
    done = league_from_espn(espn, PLAYERS, 2026)[0]
    assert done.over and not done.trades_open
    assert done.actual_scores == {("1", 3): 80.0, ("2", 3): 120.0}


def test_a_sleeper_league_without_playoffs_plays_on():
    from ffproj.ingest.league import league_from_sleeper, sleeper_regular_season, sleeper_week
    state = {"season": "2026", "season_type": "regular", "week": 16}
    lg = {"season": "2026", "settings": {"playoff_week_start": 15, "playoff_teams": 0}}
    assert sleeper_regular_season(lg) == 17 and sleeper_week(state, lg) == 16
    assert sleeper_week(state | {"season_type": "post", "week": 1}, lg) == 18  # over
    # A league that doesn't say how many teams make it is assumed to have playoffs.
    assert sleeper_regular_season({"settings": {}}) == 14
    parsed, _ = league_from_sleeper(lg, [], [], {}, 16, PLAYERS.assign(sleeper_id=None))
    assert parsed.playoff_teams == 0 and not parsed.over and parsed.playoff_weeks == []


def test_sleeper_league_options():
    from ffproj.ingest.league import league_from_sleeper

    league = {"name": "BB", "season": "2026", "roster_positions": ["QB"], "settings": {
        "playoff_week_start": 15, "best_ball": 1, "disable_adds": 1, "disable_trades": 1}}
    lg, _ = league_from_sleeper(league, [], [], {}, 14, PLAYERS.assign(sleeper_id=None))
    assert lg.best_ball and lg.pickups_off and not lg.trades_open
    assert lg.trades_note() == "Trades are turned off in this league."


def test_espn_seeds_and_divisions():
    espn = _espn()
    for t, standing in zip(espn.teams, (2, 1), strict=True):
        t.standing, t.division_id = standing, t.team_id - 1
    assert league_from_espn(espn, PLAYERS, 2026)[0].playoff_seeds == {}  # still week 2
    espn.current_week = 3
    league, _ = league_from_espn(espn, PLAYERS, 2026)
    assert league.playoff_seeds == {"1": 2, "2": 1} and league.divisions == 2
