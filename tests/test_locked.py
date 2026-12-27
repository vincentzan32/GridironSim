"""Mid-week roster moves: a started player's points stay with the team that started him."""

import pytest

from ffproj.advisor.context import build_context
from ffproj.advisor.sim import Evaluator
from ffproj.advisor.waivers import drop_options, streaming, waivers
from ffproj.simulate.engine import evaluate_trade, locked_starters
from ffproj.simulate.live import lock_started
from tests.test_advisor import directory, make_book, make_league, players_table

A = ["a_qb", "a_rb1", "a_rb2", "a_wr1", "a_wr2", "a_te", "a_wr3"]


@pytest.fixture
def league():
    lg = make_league(starters={"T0": A})
    lg.live_points = {"a_qb": 1.0}  # a terrible game, and it's over
    return lg


@pytest.fixture
def book(league):
    b = make_book()
    for df in b.values():
        df.loc["a_qb", "team"] = "QQQ"
    return lock_started(b, league, {"QQQ": 0})


def context(league, book, statuses=None):
    return build_context(league, "T0", book, players_table(), directory(statuses or {}),
                         season=2026, n_sims=2000, seed=3)


def test_dropping_a_finished_starter_does_not_undo_his_game(league, book):
    ev = Evaluator(league, book, n_sims=2000)
    roster = league.team("T0").player_ids
    without = [p for p in roster if p != "a_qb"]
    better_qb = [*without, "b_qb"]
    for new in (without, better_qb):
        assert ev.expected_points("T0", new, [3]) == ev.expected_points("T0", roster, [3])
    assert ev.expected_points("T0", without, [4]) < ev.expected_points("T0", roster, [4])


def test_the_advisor_never_drops_a_locked_starter(league, book):
    ctx = context(league, book)
    assert ctx.locked == {"a_qb": "T0"}
    assert "a_qb" not in {o["player_id"] for o in drop_options(ctx)}
    ev = Evaluator(league, ctx.book, n_sims=2000)
    for w in waivers(ctx, ev):
        assert (w["drop"] or {}).get("player_id") != "a_qb"
    assert ctx.ros_points("a_qb") == pytest.approx(
        sum(ctx.mean("a_qb", w) for w in ctx.weeks if w > 3))


def test_a_trade_leaves_this_weeks_points_where_they_were(league, book):
    """Trading him away for a better QB helps from next week on, not this week."""
    league.regular_season_weeks, league.playoff_weeks = 3, []  # only this week is left
    r = evaluate_trade(league, book, "T0", "T1", ["a_qb"], ["b_qb"], n_sims=2000)
    assert r["team_a"]["ros_points_delta"] == pytest.approx(0, abs=1e-9)
    assert r["team_b"]["ros_points_delta"] < 0  # gave up its QB; a_qb has already played


def test_hurt_during_the_game_keeps_his_points(league, book):
    ctx = context(league, book, {"a_qb": "IR"})
    assert ctx.mean("a_qb", 3) == 1.0 and ctx.mean("a_qb", 4) is None


def test_no_streaming_once_my_defense_has_played(league, book):
    book[3].loc["a_te", "position"] = "DEF"
    ctx = context(league, book)
    ctx.players["a_te"].position = "DEF"
    ctx.players["f_rb"].position = "DEF"
    ctx.league.slots["DEF"] = 1
    ctx.locked["a_te"] = "T0"
    assert streaming(ctx, Evaluator(league, ctx.book, n_sims=500)) == []


def test_nothing_is_locked_before_kickoff(league):
    assert locked_starters(league, make_book()) == {} == locked_starters(league, {})


def test_no_advice_once_the_season_is_over():
    from ffproj.advisor.report import advise
    lg = make_league()
    lg.current_week = 1 + max([lg.regular_season_weeks, *lg.playoff_weeks])
    lg.actual_scores = {(t.team_id, w): 100.0 + i for i, t in enumerate(lg.teams)
                        for w in lg.playoff_weeks}
    r = advise(build_context(lg, "T0", make_book(), players_table(), None, None, season=2026,
                             n_sims=200, seed=0))
    assert r["season_over"] and r["odds"]["champion_prob"] in (0, 1)
    assert not (r["waivers"] or r["streaming"] or r["trades"]["two_team"]
                or r["start_sit"]["alerts"])


def test_no_advice_before_the_season_starts():
    from ffproj.advisor.report import advise
    lg = make_league()
    assert not lg.not_started(lg.season) and lg.not_started(lg.season - 1)  # last year's numbers
    assert not lg.not_started(None)
    for t in lg.teams:
        t.player_ids, t.starters = [], []
    assert lg.not_started(lg.season)  # nobody drafted
    r = advise(build_context(lg, "T0", make_book(), players_table(), None, None,
                             season=lg.season, n_sims=200, seed=0))
    assert r["not_started"] and not r["season_over"] and r["waivers"] == []


def test_no_trade_ideas_after_the_deadline():
    from ffproj.advisor.report import advise
    lg = make_league()
    lg.trade_deadline = lg.current_week - 1
    r = advise(build_context(lg, "T0", make_book(), players_table(), None, None, season=2026,
                             n_sims=200, seed=0))
    assert r["trades"] == {"open": False, "deadline": 2, "two_team": [], "three_way": [],
                           "closed_note": "The trade deadline (week 2) has passed."}
    assert r["start_sit"]["best"]  # the rest of the advice is still there


def test_a_pickup_whose_game_has_begun_reads_as_played_not_bye():
    from ffproj.advisor.waivers import _weekly
    lg, book = make_league(), make_book()
    team = book[3].loc["f_rb", "team"]
    book[3] = book[3].drop(index="f_rb")  # what lock_started does to a free agent
    rows = {}
    for started in (set(), {team}):
        ctx = build_context(lg, "T0", book, players_table(), None, None, season=2026,
                            n_sims=200, seed=0, started=started)
        rows[bool(started)] = [w["played"] for w in _weekly(ctx, "f_rb", None)]
    assert rows[True] == [True, False, False] and not any(rows[False])
