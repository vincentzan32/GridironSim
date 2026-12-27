import numpy as np
import pandas as pd
import pytest

from ffproj.simulate.distributions import QUANTILE_LEVELS, implied_mean, sample
from ffproj.simulate.engine import (
    QCOLS,
    chance_of_top,
    choose_lineup,
    evaluate_trade,
    playoff_odds,
    start_sit,
)
from ffproj.simulate.league import League, Matchup, Team

# ----------------------------------------------------------------- distributions


def test_samples_reproduce_the_quantiles():
    q = np.array([[2.0, 4.0, 8.0, 12.0, 17.0, 23.0, 27.0]])
    s = sample(q, None, 200_000, np.random.default_rng(0))[0]
    np.testing.assert_allclose(np.quantile(s, QUANTILE_LEVELS), q[0], atol=0.15)


def test_mean_matching_shifts_to_the_mean_projection():
    q = np.array([[2.0, 4.0, 8.0, 12.0, 17.0, 23.0, 27.0]])
    s = sample(q, np.array([15.0]), 200_000, np.random.default_rng(0))[0]
    assert s.mean() == pytest.approx(15.0, abs=0.05)


def test_implied_mean_of_symmetric_quantiles_is_the_median():
    q = np.array([[0.0, 2.0, 5.0, 10.0, 15.0, 18.0, 20.0]])
    assert implied_mean(q)[0] == pytest.approx(10.0)


def test_nan_projection_samples_zero():
    q = np.array([[np.nan] * 7, [1, 2, 3, 4, 5, 6, 7]], dtype=float)
    s = sample(q, None, 100, np.random.default_rng(0))
    assert (s[0] == 0).all() and (s[1] != 0).any()


# ----------------------------------------------------------------- start/sit


def _proj(mean, spread=1.0, pos="WR"):
    qs = mean + spread * np.array([-8, -6, -3, 0, 3, 6, 8])
    return pd.Series({"position": pos, "mean": mean, **dict(zip(QCOLS, qs, strict=True))})


def test_start_sit_deterministic_and_sums_to_one():
    week = pd.DataFrame({"a": _proj(15), "b": _proj(12)}).T
    r1 = start_sit(week, "a", "b", n_sims=5000, seed=7)
    r2 = start_sit(week, "a", "b", n_sims=5000, seed=7)
    assert r1 == r2
    assert r1["p_a"] + r1["p_b"] == pytest.approx(1.0)
    assert r1["p_a"] > 0.5


def test_chance_of_top_shares_one_and_matches_start_sit_for_two():
    week = pd.DataFrame({"a": _proj(15), "b": _proj(12), "c": _proj(9, pos="RB")}).T
    p = chance_of_top(week, ["a", "b", "c"], n_sims=5000, seed=7)
    assert sum(p.values()) == pytest.approx(1) and p["a"] > p["b"] > p["c"] > 0
    two = chance_of_top(week, ["a", "b"], n_sims=5000, seed=7)
    assert two["a"] == pytest.approx(start_sit(week, "a", "b", n_sims=5000, seed=7)["p_a"])


def test_start_sit_identical_players_is_coin_flip():
    week = pd.DataFrame({"a": _proj(12), "b": _proj(12)}).T
    r = start_sit(week, "a", "b", n_sims=20_000, seed=1)
    assert r["p_a"] == pytest.approx(0.5, abs=0.02)


# ----------------------------------------------------------------- lineups


def test_lineup_fills_fixed_slots_before_flex():
    proj = pd.DataFrame({
        "position": ["QB", "RB", "RB", "RB", "WR", "WR", "WR", "TE", "TE"],
        "mean": [20, 15, 14, 9, 13, 12, 11, 10, 2],
    }, index=["qb", "rb1", "rb2", "rb3", "wr1", "wr2", "wr3", "te1", "te2"])
    slots = {"QB": 1, "RB": 2, "WR": 2, "TE": 1, "FLEX": 1}
    starters = choose_lineup(list(proj.index), proj, slots)
    assert set(starters) == {"qb", "rb1", "rb2", "wr1", "wr2", "te1", "wr3"}  # wr3 (11) > rb3 (9)


def test_lineup_skips_players_without_projection():
    proj = pd.DataFrame({"position": ["QB"], "mean": [18.0]}, index=["qb2"])
    assert choose_lineup(["qb1", "qb2"], proj, {"QB": 1}) == ["qb2"]


# ----------------------------------------------------------------- league sims


def _league(n_teams=4, weeks_left=(13, 14), playoff_teams=2, records=None):
    """Each team owns one QB/RB/WR/TE; team i's players are projected at 10 + 2*i."""
    teams, book_rows = [], []
    for i in range(n_teams):
        tid = f"T{i}"
        pids = [f"{tid}-{p}" for p in ["QB", "RB", "WR", "TE"]]
        w, losses = (records or {}).get(tid, (6, 6))
        teams.append(Team(tid, f"Team {i}", pids, wins=w, losses=losses,
                          points_for=1000 + i))
        for pid, pos in zip(pids, ["QB", "RB", "WR", "TE"], strict=True):
            book_rows.append(_proj(10 + 2 * i, pos=pos).rename(pid))
    proj = pd.DataFrame(book_rows)
    schedule = []
    ids = [t.team_id for t in teams]
    for k, w in enumerate(weeks_left):
        rot = ids[k % n_teams:] + ids[:k % n_teams]
        schedule += [Matchup(w, rot[j], rot[n_teams - 1 - j]) for j in range(n_teams // 2)]
    league = League("test", 2026, weeks_left[0], weeks_left[-1], playoff_teams, teams,
                    schedule, slots={"QB": 1, "RB": 1, "WR": 1, "TE": 1})
    return league, {w: proj for w in weeks_left}


@pytest.mark.parametrize("tiebreaker", ["points_for", "head_to_head"])
def test_playoff_odds_probabilities_are_consistent(tiebreaker):
    league, book = _league()
    league.tiebreaker = tiebreaker
    n = 2000 if tiebreaker == "head_to_head" else 5000
    odds = playoff_odds(league, book, n_sims=n, seed=3)
    assert odds["playoff_prob"].sum() == pytest.approx(league.playoff_teams)
    assert odds["first_seed_prob"].sum() == pytest.approx(1.0)
    for dist in odds["seed_dist"]:
        assert sum(dist) == pytest.approx(1.0)
    # Better projected team -> better odds.
    by_team = odds.set_index("team_id")["playoff_prob"]
    assert by_team["T3"] > by_team["T0"]


def test_playoff_odds_deterministic_with_seed():
    league, book = _league()
    a = playoff_odds(league, book, n_sims=3000, seed=11)
    b = playoff_odds(league, book, n_sims=3000, seed=11)
    pd.testing.assert_frame_equal(a, b)
    c = playoff_odds(league, book, n_sims=3000, seed=12)
    assert not a["expected_wins"].equals(c["expected_wins"])


def test_clinched_and_eliminated_teams():
    # 2 weeks left, top 2 make it. T0 is 12-0 (clinched), T3 is 0-12 (can reach 2 wins max).
    records = {"T0": (12, 0), "T1": (8, 4), "T2": (8, 4), "T3": (0, 12)}
    league, book = _league(records=records)
    odds = playoff_odds(league, book, n_sims=2000, seed=0).set_index("team_id")
    assert odds.loc["T0", "playoff_prob"] == 1.0
    assert odds.loc["T3", "playoff_prob"] == 0.0


def test_trade_moves_points_between_teams():
    league, book = _league()
    # T0 (weak players) gives its WR for T3's (strong) WR: T0 should gain, T3 lose.
    r = evaluate_trade(league, book, "T0", "T3", ["T0-WR"], ["T3-WR"], n_sims=4000, seed=5)
    assert r["team_a"]["ros_points_delta"] > 0 > r["team_b"]["ros_points_delta"]
    # Common random numbers: the gain and loss mirror each other exactly here.
    assert r["team_a"]["ros_points_delta"] == pytest.approx(-r["team_b"]["ros_points_delta"])
    assert r["team_a"]["playoff_prob_delta"] > 0


def test_trade_rejects_players_not_on_roster():
    league, book = _league()
    with pytest.raises(ValueError):
        evaluate_trade(league, book, "T0", "T3", ["T1-WR"], ["T3-WR"], n_sims=100)


# ----------------------------------------------------------------- playoff bracket


def _bracket_league(n_teams=8, playoff_teams=6):
    league, book = _league(n_teams=n_teams, weeks_left=(14,), playoff_teams=playoff_teams)
    league.playoff_weeks = [15, 16, 17]
    for w in league.playoff_weeks:
        book[w] = book[14]
    return league, book


def test_bracket_probabilities_are_consistent():
    league, book = _bracket_league()
    odds = playoff_odds(league, book, n_sims=4000, seed=2).set_index("team_id")
    assert odds["champion_prob"].sum() == pytest.approx(1.0)
    assert odds["finals_prob"].sum() == pytest.approx(2.0)
    assert (odds["champion_prob"] <= odds["finals_prob"] + 1e-12).all()
    assert (odds["finals_prob"] <= odds["playoff_prob"] + 1e-12).all()
    # Best projected team (T7) is the most likely champion.
    assert odds["champion_prob"].idxmax() == "T7"


def test_bracket_seeds_and_byes_hand_checked():
    """Deterministic scores: higher seed number always loses, so seed 1 always wins."""
    from ffproj.simulate.engine import _simulate_bracket
    n_t, n_sims = 6, 3
    seeds = np.tile(np.arange(1, n_t + 1)[:, None], (1, n_sims))  # team i has seed i+1
    po = np.tile((100.0 - np.arange(n_t))[:, None, None], (1, 3, n_sims))
    champ, finals = _simulate_bracket(seeds, po, 6)
    assert (champ == 0).all()                         # seed 1
    assert sorted(finals[:, 0].tolist()) == [0, 1]    # seeds 1 and 2 meet in the final
    # Upset: seed 6 outscores everyone in every round -> 6 beats 3, then 2, then 1.
    po[5] = 200.0
    champ, finals = _simulate_bracket(seeds, po, 6)
    assert (champ == 5).all()
    assert sorted(finals[:, 0].tolist()) == [0, 5]    # 6 meets 1 (who beat winner of 4v5)


def test_completed_playoff_weeks_use_actual_scores():
    league, book = _bracket_league()
    league.current_week = 16           # regular season and round 1 are done
    league.regular_season_weeks = 14
    seeds_order = ["T7", "T6", "T5", "T4", "T3", "T2", "T1", "T0"]
    for rank, tid in enumerate(seeds_order):
        t = league.team(tid)
        t.wins, t.losses = 13 - rank, rank
    # Round 1 (week 15): seed 6 (T2) upsets seed 3 (T5); seed 5 (T3) beats seed 4 (T4).
    league.actual_scores = {("T5", 15): 80.0, ("T2", 15): 120.0,
                            ("T4", 15): 90.0, ("T3", 15): 95.0}
    odds = playoff_odds(league, book, n_sims=2000, seed=0).set_index("team_id")
    assert odds.loc["T5", "champion_prob"] == 0.0     # eliminated in real life
    assert odds.loc["T4", "champion_prob"] == 0.0
    # Only the 4 teams still alive (two byes + two round-1 winners) can win the title.
    alive = ["T7", "T6", "T2", "T3"]
    assert odds.loc[alive, "champion_prob"].sum() == pytest.approx(1.0)
    assert odds.loc["T0", "playoff_prob"] == 0.0


def test_lineup_starts_projected_kicker_and_defense():
    from ffproj.simulate.engine import choose_lineup
    proj = pd.DataFrame({"position": ["K", "K", "DEF", "DEF", "WR"],
                         "mean": [7.5, 9.0, 6.0, 8.5, 12.0]},
                        index=["k1", "k2", "DET", "SF", "wr1"])
    starters = choose_lineup(list(proj.index), proj, {"WR": 1, "FLEX": 1, "K": 1, "DEF": 1})
    assert sorted(starters) == ["SF", "k2", "wr1"]  # best K and DEF; neither can flex


def test_team_score_includes_kicker_and_defense_draws():
    from ffproj.simulate.engine import draw_players, team_scores
    book = {14: pd.DataFrame([_proj(10, pos="WR"), _proj(8, pos="K"), _proj(6, pos="DEF")],
                             index=["wr1", "k1", "DET"])}
    rosters = {"1": ["wr1", "k1", "DET"]}
    draws = draw_players(book, set(rosters["1"]), [14], 20_000, 0)
    pts = team_scores(rosters, book, draws, [14], {"WR": 1, "K": 1, "DEF": 1})["1"][0]
    assert pts.mean() == pytest.approx(24.0, abs=0.2)  # 10 + 8 + 6, no extra noise


# --------------------------------------------------------------------------- fast lineups
def _reference_lineup(player_ids, week_proj, slots):
    """The original pandas implementation, kept as the specification."""
    from ffproj.simulate.league import SLOT_ELIGIBILITY
    avail = week_proj.reindex([p for p in player_ids if p in week_proj.index])
    avail = avail.sort_values("mean", ascending=False, kind="stable")
    starters = []
    for slot in sorted((s for s in slots if s in SLOT_ELIGIBILITY),
                       key=lambda s: len(SLOT_ELIGIBILITY[s])):
        for _ in range(slots[slot]):
            pick = avail[avail["position"].isin(SLOT_ELIGIBILITY[slot])
                         & ~avail.index.isin(starters)]
            if not pick.empty:
                starters.append(pick.index[0])
    return starters


def test_fast_lineups_match_the_reference_implementation():
    from ffproj.simulate.engine import choose_lineup, lineup_from_lookup, week_lookup
    rng = np.random.default_rng(5)
    positions = rng.choice(["QB", "RB", "WR", "TE", "K", "DEF"], 300)
    proj = pd.DataFrame({"position": positions, "mean": rng.uniform(0, 25, 300)},
                        index=[f"p{i}" for i in range(300)])
    slots = {"QB": 1, "RB": 2, "WR": 2, "TE": 1, "FLEX": 1, "SUPER_FLEX": 1, "K": 1,
             "DEF": 1}
    lookup = week_lookup(proj)
    for _ in range(300):
        roster = list(rng.choice(proj.index, 16, replace=False)) + ["not-projected"]
        ref = _reference_lineup(roster, proj, slots)
        assert choose_lineup(roster, proj, slots) == ref
        assert lineup_from_lookup(roster, lookup, slots) == ref


def test_lineup_never_starts_a_player_twice_or_out_of_position():
    from ffproj.simulate.engine import choose_lineup
    from ffproj.simulate.league import SLOT_ELIGIBILITY
    proj = pd.DataFrame({"position": ["RB", "RB", "WR"], "mean": [20.0, 15.0, 10.0]},
                        index=["r1", "r2", "w1"])
    slots = {"RB": 1, "WR": 1, "FLEX": 2, "QB": 1}
    starters = choose_lineup(["r1", "r1", "r2", "w1"], proj, slots)
    assert sorted(starters) == ["r1", "r2", "w1"]  # duplicate id ignored; QB left empty
    assert len(set(starters)) == len(starters)
    assert all(proj.loc[p, "position"] in SLOT_ELIGIBILITY["FLEX"] for p in starters)


# --------------------------------------------------------------------------- season split
def test_season_odds_from_scores_matches_playoff_odds():
    from ffproj.simulate.engine import draw_players, season_odds, team_scores
    league, book = _league()
    rosters = {t.team_id: t.player_ids for t in league.teams}
    draws = draw_players(book, {p for r in rosters.values() for p in r}, league.sim_weeks,
                         3000, 4)
    scores = team_scores(rosters, book, draws, league.sim_weeks, league.slots)
    direct = playoff_odds(league, book, 3000, 4, rosters, draws)
    pd.testing.assert_frame_equal(season_odds(league, scores), direct)


# --------------------------------------------------------------------------- multi-team moves
def test_apply_moves_three_way_trade_and_waivers():
    from ffproj.simulate.engine import apply_moves
    rosters = {"A": ["a1", "a2"], "B": ["b1"], "C": ["c1"]}
    after = apply_moves(rosters, [("a1", "A", "B"), ("b1", "B", "C"), ("c1", "C", "A")],
                        adds={"A": ["fa1"]}, drops={"A": ["a2"]})
    assert after == {"A": ["c1", "fa1"], "B": ["a1"], "C": ["b1"]}
    assert rosters["A"] == ["a1", "a2"]  # input untouched
    assert sorted(p for r in after.values() for p in r) == ["a1", "b1", "c1", "fa1"]


@pytest.mark.parametrize("kwargs,msg", [
    ({"transfers": [("b1", "A", "B")]}, "not on team A"),
    ({"transfers": [("a1", "A", "B"), ("a1", "A", "C")]}, "traded twice"),
    ({"transfers": [("a1", "A", "A")]}, "itself"),
    ({"transfers": [("a1", "A", "Z")]}, "unknown team"),
    ({"adds": {"A": ["b1"]}}, "already on a roster"),
    ({"drops": {"A": ["zz"]}}, "to drop"),
])
def test_apply_moves_rejects_impossible_moves(kwargs, msg):
    from ffproj.simulate.engine import apply_moves
    with pytest.raises(ValueError, match=msg):
        apply_moves({"A": ["a1"], "B": ["b1"], "C": ["c1"]}, **kwargs)


def test_evaluate_moves_three_teams_is_deterministic_and_reports_each_team():
    from ffproj.simulate.engine import evaluate_moves
    league, book = _league()
    # T3 has the best players: send T3's WR to T0, T0's WR to T1, T1's WR to T3.
    moves = [("T3-WR", "T3", "T0"), ("T0-WR", "T0", "T1"), ("T1-WR", "T1", "T3")]
    r1 = evaluate_moves(league, book, moves, n_sims=2000, seed=2)
    r2 = evaluate_moves(league, book, moves, n_sims=2000, seed=2)
    assert r1 == r2
    assert sorted(r1["teams"]) == ["T0", "T1", "T3"]
    assert r1["teams"]["T0"]["ros_points_delta"] > 0   # got the best WR
    assert r1["teams"]["T3"]["ros_points_delta"] < 0   # gave it up for a worse one


# ----------------------------------------------------------------- any league shape


def test_bracket_matches_the_classic_layouts():
    from ffproj.simulate.engine import bracket
    assert bracket(2) == (((1, 2),),)
    assert bracket(4) == (((1, 4), (2, 3)), (("W0", "W1"),))
    assert bracket(8) == (((1, 8), (4, 5), (2, 7), (3, 6)), (("W0", "W1"), ("W2", "W3")),
                          (("W0", "W1"),))
    # 6 teams: seeds 1-2 have byes and meet the winners of 4v5 and 3v6.
    assert bracket(6) == (((4, 5), (3, 6)), ((1, "W0"), (2, "W1")), (("W0", "W1"),))


@pytest.mark.parametrize("k", range(2, 17))
def test_bracket_any_size_is_a_valid_single_elimination(k):
    from ffproj.simulate.engine import bracket, n_rounds
    plan = bracket(k)
    assert len(plan) == n_rounds(k)
    assert sum(len(r) for r in plan) == k - 1          # every game eliminates one team
    assert len(plan[-1]) == 1                          # one final
    byes = 2 ** n_rounds(k) - k
    first = [s for g in plan[0] for s in g]
    assert sorted(first) == list(range(byes + 1, k + 1))  # the top `byes` seeds sit out
    later = [s for r in plan[1:] for g in r for s in g if isinstance(s, int)]
    assert sorted(later) == list(range(1, byes + 1))      # ...and join in round 2


@pytest.mark.parametrize("k", [3, 5, 7, 10, 12])
def test_top_seed_wins_when_better_seeds_always_score_more(k):
    from ffproj.simulate.engine import _simulate_bracket, n_rounds
    n_t, n_sims = 14, 2
    seeds = np.tile(np.arange(1, n_t + 1)[:, None], (1, n_sims))
    po = np.tile((100.0 - np.arange(n_t))[:, None, None], (1, n_rounds(k), n_sims))
    rounds: list = []
    for reseed in (False, True):
        champ, finals = _simulate_bracket(seeds, po, k, rounds, reseed=reseed)
        assert (champ == 0).all()
        assert sorted(finals[:, 0].tolist()) == [0, 1]  # seeds 1 and 2 meet in the final
    # Nobody seeded below k ever plays.
    assert all((r < k).all() for r in rounds)


def test_reseeding_sends_the_top_seed_against_the_lowest_survivor():
    from ffproj.simulate.engine import _simulate_bracket
    n_t, n_sims = 6, 1
    seeds = np.arange(1, n_t + 1)[:, None]
    po = np.tile((100.0 - np.arange(n_t))[:, None, None], (1, 3, n_sims))
    po[4, 0], po[5, 0] = 200.0, 200.0   # round 1 upsets: 5 beats 4, 6 beats 3
    fixed, reseeded = [], []
    _simulate_bracket(seeds, po, 6, fixed)
    _simulate_bracket(seeds, po, 6, reseeded, reseed=True)
    pairs = lambda r: {frozenset(r[i:i + 2, 0].tolist()) for i in range(0, len(r), 2)}  # noqa: E731
    assert pairs(fixed[1]) == {frozenset({0, 4}), frozenset({1, 5})}     # 1v5, 2v6
    assert pairs(reseeded[1]) == {frozenset({0, 5}), frozenset({1, 4})}  # 1v6, 2v5


@pytest.mark.parametrize("n_teams,playoff_teams", [(10, 6), (12, 7), (14, 6), (16, 10),
                                                   (6, 3), (12, 12)])
def test_title_odds_for_any_league_size(n_teams, playoff_teams):
    from ffproj.simulate.engine import n_rounds
    league, book = _league(n_teams=n_teams, weeks_left=(14,), playoff_teams=playoff_teams)
    league.playoff_weeks = list(range(15, 15 + n_rounds(playoff_teams)))
    for w in league.playoff_weeks:
        book[w] = book[14]
    odds = playoff_odds(league, book, n_sims=2000, seed=1).set_index("team_id")
    assert odds["playoff_prob"].sum() == pytest.approx(playoff_teams)
    assert odds["champion_prob"].sum() == pytest.approx(1.0)
    assert odds["finals_prob"].sum() == pytest.approx(2.0)
    assert odds["champion_prob"].idxmax() == f"T{n_teams - 1}"   # best projected team


def test_playoff_size_above_team_count_is_capped():
    league, book = _league(n_teams=4, weeks_left=(14,), playoff_teams=6)
    league.playoff_weeks = [15, 16]
    book[15] = book[16] = book[14]
    odds = playoff_odds(league, book, n_sims=500, seed=0)
    assert odds["playoff_prob"].tolist() == [1.0] * 4
    assert odds["champion_prob"].sum() == pytest.approx(1.0)


def test_two_week_rounds_add_both_weeks():
    league, book = _league(n_teams=4, weeks_left=(14,), playoff_teams=4)
    league.playoff_weeks = [15, 16, 17]
    league.playoff_rounds = [[15], [16, 17]]           # two-week championship
    for w in league.playoff_weeks:
        book[w] = book[14]
    odds = playoff_odds(league, book, n_sims=2000, seed=0).set_index("team_id")
    assert odds["champion_prob"].sum() == pytest.approx(1.0)
    # The final's real scores are the sum of both weeks: T1 wins it 70 + 70 vs 60 + 90.
    league.current_week = 18
    league.actual_scores = {("T3", 15): 100.0, ("T0", 15): 50.0, ("T1", 15): 90.0,
                            ("T2", 15): 80.0, ("T3", 16): 60.0, ("T3", 17): 90.0,
                            ("T1", 16): 70.0, ("T1", 17): 70.0}
    for rank, tid in enumerate(["T3", "T2", "T1", "T0"]):   # seeds 1-4
        league.team(tid).wins = 10 - rank
    odds = playoff_odds(league, book, n_sims=100, seed=0).set_index("team_id")
    assert odds.loc["T3", "champion_prob"] == 1.0           # 150 vs 140
    league.actual_scores[("T1", 17)] = 90.0                 # now 160 vs 150
    odds = playoff_odds(league, book, n_sims=100, seed=0).set_index("team_id")
    assert odds.loc["T1", "champion_prob"] == 1.0


def test_median_game_adds_a_win_for_a_top_half_score():
    league, book = _league(n_teams=4, weeks_left=(14,), playoff_teams=2)
    # Make scores deterministic: zero spread, team i scores 4 * (10 + 2i).
    flat = book[14].copy()
    for q in QCOLS:
        flat[q] = flat["mean"]
    book = {14: flat}
    base = playoff_odds(league, book, n_sims=50, seed=0).set_index("team_id")
    league.median_game = True
    med = playoff_odds(league, book, n_sims=50, seed=0).set_index("team_id")
    # T2 and T3 are the top half of the league: one extra win each; T0 and T1 none.
    delta = (med["expected_wins"] - base["expected_wins"]).round(6)
    assert delta.to_dict() == {"T0": 0.0, "T1": 0.0, "T2": 1.0, "T3": 1.0}
