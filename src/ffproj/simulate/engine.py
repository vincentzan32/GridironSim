"""Monte Carlo engine: start/sit, team scores, playoff odds, and trade evaluation.

Projections come in as a "book": {week: DataFrame indexed by player_id with columns
position, mean, q0.05 ... q0.95}. Players missing from a week (bye, injured, unmodeled)
score zero that week and are never started.

Determinism: everything takes a `seed`, and each player-week has its own random stream derived
from it (simulate.noise), so identical inputs give identical outputs.
"""

from dataclasses import dataclass
from functools import lru_cache

import numpy as np
import pandas as pd

from ffproj.simulate.distributions import at_quantiles
from ffproj.simulate.league import SLOT_ELIGIBILITY, League
from ffproj.simulate.noise import Noise

QCOLS = ["q0.05", "q0.10", "q0.25", "q0.50", "q0.75", "q0.90", "q0.95"]
DEFAULT_SIMS = 10_000

Book = dict[int, pd.DataFrame]


# --------------------------------------------------------------------------- sampling
@dataclass
class Draws:
    """Sampled points: draws[week][player_id] -> array of n_sims outcomes."""
    by_week: dict[int, dict[str, np.ndarray]]
    n_sims: int

    def get(self, week: int, player_id: str) -> np.ndarray:
        return self.by_week[week].get(player_id, np.zeros(self.n_sims))


def draw_players(book: Book, player_ids: set[str], weeks: list[int], n_sims: int,
                 seed: int = 0) -> Draws:
    ids = sorted(player_ids)
    noise = Noise(book, n_sims, seed)
    by_week = {}
    for w in weeks:
        proj = book.get(w, pd.DataFrame(columns=["mean", *QCOLS]))
        p = proj.reindex(ids)
        u = np.array([noise(pid, w) for pid in ids]).reshape(len(ids), n_sims)
        s = at_quantiles(p[QCOLS].to_numpy(dtype=float), p["mean"].to_numpy(dtype=float), u)
        by_week[w] = dict(zip(ids, s, strict=True))
    return Draws(by_week, n_sims)


# --------------------------------------------------------------------------- start/sit
def start_sit(proj: pd.DataFrame, player_a: str, player_b: str, n_sims: int = DEFAULT_SIMS,
              seed: int = 0) -> dict:
    """P(player A outscores player B) in one week, from that week's projections. Ties split
    evenly so p_a + p_b = 1."""
    draws = draw_players({0: proj}, {player_a, player_b}, [0], n_sims, seed)
    a, b = draws.get(0, player_a), draws.get(0, player_b)
    p_a = float(np.mean(a > b) + 0.5 * np.mean(a == b))
    return {
        "p_a": p_a, "p_b": 1.0 - p_a, "n_sims": n_sims,
        "a": _summary(a), "b": _summary(b),
        "margin": _summary(a - b),
    }


def chance_of_top(proj: pd.DataFrame, players: list[str], n_sims: int = DEFAULT_SIMS,
                  seed: int = 0) -> dict[str, float]:
    """{player: chance he outscores all the others} in one week. Ties are shared equally, so
    the chances sum to 1, and for two players this is `start_sit`."""
    draws = draw_players({0: proj}, set(players), [0], n_sims, seed)
    points = np.stack([draws.get(0, p) for p in players])
    top = points == points.max(axis=0)
    return dict(zip(players, (top / top.sum(axis=0)).mean(axis=1).tolist(), strict=True))


def _summary(x: np.ndarray) -> dict:
    return {"mean": float(x.mean()), "p10": float(np.percentile(x, 10)),
            "p50": float(np.percentile(x, 50)), "p90": float(np.percentile(x, 90))}


# --------------------------------------------------------------------------- lineups
def choose_lineup(player_ids: list[str], week_proj: pd.DataFrame, slots: dict) -> list[str]:
    """Start the highest-projected eligible player in each slot (by mean projection).

    Fixed slots (QB, RB, ...) are filled before flex slots so a flex never steals a player
    a dedicated slot needed. Decisions use projections only, never sampled outcomes, as a
    real manager would. Players without a projection that week (bye, out) are never started.
    """
    if week_proj.empty or not player_ids:
        return []
    ids = list(dict.fromkeys(player_ids))  # a player listed twice can't start twice
    idx = week_proj.index.get_indexer(ids)
    pos = week_proj["position"].to_numpy()
    mean = _start_rank(week_proj).to_numpy(dtype=float)
    return _fill_slots([(mean[i], pos[i], ids[k]) for k, i in enumerate(idx) if i >= 0],
                       slots)


def _start_rank(week_proj: pd.DataFrame) -> pd.Series:
    """What lineups are picked by: the mean projection, unless simulate.live set a
    `start_rank` (a starter whose game is over stays in, whatever he scored)."""
    return week_proj["start_rank" if "start_rank" in week_proj else "mean"].astype(float)


def week_lookup(week_proj: pd.DataFrame) -> dict[str, tuple[str, float, float]]:
    """{player_id: (position, mean, start rank)} for one week, for lineup_from_lookup."""
    return dict(zip(week_proj.index, zip(week_proj["position"].astype(str),
                                         week_proj["mean"].astype(float),
                                         _start_rank(week_proj), strict=True),
                    strict=True))


def lineup_from_lookup(player_ids: list[str], lookup: dict, slots: dict) -> list[str]:
    """choose_lineup over a precomputed week_lookup: same rules, microseconds per call
    (the advisor scores thousands of candidate rosters)."""
    ids = list(dict.fromkeys(player_ids))
    return _fill_slots([(lookup[p][-1], lookup[p][0], p) for p in ids if p in lookup], slots)


def _fill_slots(cands: list[tuple[float, str, str]], slots: dict) -> list[str]:
    """Greedy slot filling. cands: (mean, position, player_id) in roster order; ties on
    mean go to roster order. Plain Python: pandas filtering cost ~20 ms a call."""
    return [pid for _, pid in assign_slots(cands, slots)]


def assign_slots(cands: list[tuple[float, str, str]], slots: dict) -> list[tuple[str, str]]:
    """_fill_slots, keeping which slot each starter fills: [(slot, player_id)], fixed slots
    first (most restrictive first), then flex slots."""
    avail = sorted(((-m, k, pid, pos) for k, (m, pos, pid) in enumerate(cands)
                    if not np.isnan(m)))
    starters: list[tuple[str, str]] = []
    taken: set[str] = set()
    order = sorted((s for s in slots if s in SLOT_ELIGIBILITY),
                   key=lambda s: len(SLOT_ELIGIBILITY[s]))  # most restrictive first
    for slot in order:
        elig = SLOT_ELIGIBILITY[slot]
        for _ in range(slots[slot]):
            for _, _, pid, p in avail:
                if p in elig and pid not in taken:
                    starters.append((slot, pid))
                    taken.add(pid)
                    break
    return starters


def best_ball_points(roster: list[str], lookup: dict, slots: dict, draw) -> np.ndarray | float:
    """A best ball team's points in each simulation: its best lineup given what everyone
    scored. draw(player) is his simulated points; lookup is the week's week_lookup.

    The same greedy filling as assign_slots, for all simulations at once: each slot, most
    restrictive first, takes the top scorer who is eligible and not used yet.
    """
    ids = [p for p in dict.fromkeys(roster) if p in lookup]
    if not ids:
        return 0.0
    points = np.array([draw(p) for p in ids], dtype=float)
    pos = np.array([lookup[p][0] for p in ids])
    sims = np.arange(points.shape[1])
    total = np.zeros(points.shape[1])
    for slot in sorted((s for s in slots if s in SLOT_ELIGIBILITY),
                       key=lambda s: len(SLOT_ELIGIBILITY[s])):
        rows = np.flatnonzero(np.isin(pos, list(SLOT_ELIGIBILITY[slot])))
        for _ in range(slots[slot] if len(rows) else 0):
            best = rows[points[rows].argmax(axis=0)]
            got = points[best, sims]
            total += np.where(np.isfinite(got), got, 0.0)  # -inf: nobody left for this slot
            points[best, sims] = -np.inf
    return total


def counting(team, league: League) -> list:
    """The players who can score for a team this week: its lineup, or in best ball anyone."""
    return team.player_ids if league.best_ball else team.starters


def locked_starters(league: League, book: Book) -> dict[str, str]:
    """{player: the team that started him}, for this week's starters whose game has begun."""
    proj = book.get(league.current_week)
    if proj is None or "left" not in proj:  # set by simulate.live
        return {}
    begun = set(proj.index[proj["left"] < 1])
    return {p: t.team_id for t in league.teams for p in counting(t, league) if p in begun}


def roster_this_week(roster: list[str], team_id: str, locked: dict[str, str]) -> list[str]:
    """A (possibly changed) roster as it counts this week: a player whose game has begun
    scores for the team that started him, even if he is dropped or traded now."""
    if not locked:
        return roster
    return ([p for p in roster if p not in locked]
            + [p for p, team in locked.items() if team == team_id])


def team_scores(rosters: dict[str, list[str]], book: Book, draws: Draws, weeks: list[int],
                slots: dict, unavailable_first_week: set | None = None,
                locked: dict[str, str] | None = None, best_ball: bool = False,
                ) -> dict[str, np.ndarray]:
    """Simulated points per team: {team_id: array (n_weeks, n_sims)}. `locked` is this
    week's locked_starters."""
    out = {}
    lookups = {w: week_lookup(book[w]) if w in book else {} for w in weeks} if best_ball else {}
    for tid in sorted(rosters):
        weekly = []
        for wi, w in enumerate(weeks):
            proj = book.get(w, pd.DataFrame(columns=["position", "mean"]))
            roster = rosters[tid]
            if wi == 0 and unavailable_first_week:
                roster = [p for p in roster if p not in unavailable_first_week]
            if wi == 0:
                roster = roster_this_week(roster, tid, locked or {})
            if best_ball:
                weekly.append(np.zeros(draws.n_sims) + best_ball_points(
                    roster, lookups[w], slots, lambda p, w=w: draws.get(w, p)))
                continue
            starters = choose_lineup(roster, proj, slots)
            pts = np.zeros(draws.n_sims)
            for pid in starters:
                pts += draws.get(w, pid)
            weekly.append(pts)
        out[tid] = np.array(weekly).reshape(len(weeks), draws.n_sims)
    return out


# --------------------------------------------------------------------------- playoff odds
def playoff_odds(league: League, book: Book, n_sims: int = DEFAULT_SIMS, seed: int = 0,
                 rosters: dict[str, list[str]] | None = None, draws: Draws | None = None,
                 ) -> pd.DataFrame:
    """Simulate the rest of the season: regular season -> seeds -> playoff bracket."""
    rosters = rosters or {t.team_id: t.player_ids for t in league.teams}
    sim_weeks = league.sim_weeks
    if draws is None:
        draws = draw_players(book, {p for r in rosters.values() for p in r}, sim_weeks, n_sims,
                             seed)
    scores = team_scores(rosters, book, draws, sim_weeks, league.slots,
                         league.unavailable_now, locked_starters(league, book), league.best_ball)
    return season_odds(league, scores)


def edge_kept(weeks_ahead: np.ndarray) -> np.ndarray:
    """How much of a team's projected edge over its league is left some weeks from now: about
    70% next week, falling to 40% from nine weeks out. Managers patch their weak spots with
    free agents and lose players to injury, so rosters drift back toward the average. Measured
    by replaying made-up leagues through 2020-25 (scripts/season_check.py)."""
    return np.where(weeks_ahead <= 0, 1.0, np.maximum(0.4, 0.73 - 0.04 * weeks_ahead))


def drift(league: League, scores: dict[str, np.ndarray]) -> dict[str, np.ndarray]:
    """Team scores with each team's edge in later weeks cut to what usually lasts. Only the
    gap between averages shrinks: a team's good and bad weeks stay as wide as they were."""
    if league.pickups_off or not league.sim_weeks:
        return scores
    kept = edge_kept(np.array(league.sim_weeks) - league.current_week)
    means = {t: s.mean(axis=1) for t, s in scores.items()}
    average = np.mean(list(means.values()), axis=0)
    return {t: s - ((1 - kept) * (means[t] - average))[:, None] for t, s in scores.items()}


def season_odds(league: League, scores: dict[str, np.ndarray]) -> pd.DataFrame:
    """Play out the season from simulated team scores: standings -> seeds -> bracket.

    `scores[team_id]` has shape (len(league.sim_weeks), n_sims). Split from playoff_odds so
    callers comparing many roster scenarios (the advisor) can re-score only the teams a
    move changes and reuse every other team's scores.
    """
    as_projected, scores = scores, drift(league, scores)
    weeks = league.remaining_weeks
    sim_weeks = league.sim_weeks
    n_sims = next(iter(scores.values())).shape[1]
    n_reg = len(weeks)

    team_ids = sorted(scores)
    ix = {t: i for i, t in enumerate(team_ids)}
    n_t = len(team_ids)
    wins = np.array([[league.team(t).wins + 0.5 * league.team(t).ties] for t in team_ids],
                    dtype=float).repeat(n_sims, axis=1)
    pf = np.array([[league.team(t).points_for] for t in team_ids],
                  dtype=float).repeat(n_sims, axis=1)
    h2h = np.zeros((n_t, n_t, n_sims))  # h2h[i, j] = wins of i over j
    points = {(r.week, r.team_id): r.points for r in league.results if r.week < league.current_week}
    for r in league.results:  # finished games (when the platform sent them), once per side
        if (r.week, r.team_id) in points and (r.week, r.opponent) in points:
            theirs = points[r.week, r.opponent]
            h2h[ix[r.team_id], ix[r.opponent]] += (r.points > theirs) + 0.5 * (r.points == theirs)

    for wi, w in enumerate(weeks):
        for m in (m for m in league.schedule if m.week == w):
            a, b = ix[m.team_a], ix[m.team_b]
            sa, sb = scores[m.team_a][wi], scores[m.team_b][wi]
            a_win = (sa > sb) + 0.5 * (sa == sb)
            wins[a] += a_win
            wins[b] += 1 - a_win
            h2h[a, b] += a_win
            h2h[b, a] += 1 - a_win
        if league.median_game:
            # Every team also plays the league median: a win for a top-half score. With an
            # even team count the median falls between the two middle scores, so exactly
            # half the league wins. Median games don't count as head-to-head results.
            week = np.array([scores[t][wi] for t in team_ids])  # (n_teams, n_sims)
            med = np.median(week, axis=0)
            wins += (week > med) + 0.5 * (week == med)
    for t in team_ids:
        pf[ix[t]] += scores[t][:n_reg].sum(axis=0)

    seeds = _rank(wins, pf, h2h, league.tiebreaker)  # (n_teams, n_sims), 1 = best
    seeds = _division_winners_first(seeds, [league.team(t).division for t in team_ids])
    if league.playoff_seeds and not weeks:  # the playoffs have started: the real seeds
        seeds = np.array([[league.playoff_seeds[t]] for t in team_ids]).repeat(n_sims, axis=1)
    k = min(league.playoff_teams, n_t)
    rounds_weeks = league.bracket_rounds

    champ = finals = None
    rounds: list[np.ndarray] = []
    games: list[dict] = []
    # Simulate the bracket only when the league's playoff weeks match its playoff size
    # (one entry per round); otherwise report playoff odds without title odds.
    if k >= 2 and len(rounds_weeks) == n_rounds(k):
        # Playoff scores per team and round (a two-week round adds both weeks): real points
        # for completed weeks, else simulated.
        po = np.zeros((n_t, len(rounds_weeks), n_sims))
        for r, round_weeks in enumerate(rounds_weeks):
            for w in round_weeks:
                for t in team_ids:
                    if (t, w) in league.actual_scores:
                        po[ix[t], r] += league.actual_scores[(t, w)]
                    elif w in sim_weeks:
                        po[ix[t], r] += scores[t][sim_weeks.index(w)]
        winners: list[list[np.ndarray]] = []
        champ, finals = _simulate_bracket(seeds, po, k, rounds, reseed=league.reseed,
                                          winners_log=winners)
        games = _bracket_games(league, team_ids, rounds, winners)

    rows = []
    for t in team_ids:
        i = ix[t]
        row = {
            "team_id": t, "name": league.team(t).name,
            "wins": league.team(t).wins, "losses": league.team(t).losses,
            "ties": league.team(t).ties, "points_for": league.team(t).points_for,
            "playoff_prob": float(np.mean(seeds[i] <= k)),
            "first_seed_prob": float(np.mean(seeds[i] == 1)),
            "expected_wins": float(wins[i].mean()),
            "expected_seed": float(seeds[i].mean()),
            # Every week still to play, fantasy playoffs included.
            "ros_points_mean": float(as_projected[t].sum(axis=0).mean()),
            "seed_dist": [float(np.mean(seeds[i] == s)) for s in range(1, n_t + 1)],
            "finals_prob": None if finals is None else float(np.mean((finals == i).any(axis=0))),
            "champion_prob": None if champ is None else float(np.mean(champ == i)),
            # P(the team plays a game in each playoff round), e.g. 0 in round 1 for a bye.
            "round_play_prob": (None if champ is None else
                                [float(np.mean((r == i).any(axis=0))) for r in rounds]),
        }
        rows.append(row)
    df = pd.DataFrame(rows)
    # Expected wins order the table when nobody can make the playoffs (a league without any).
    sort = ["champion_prob"] if champ is not None else []
    sort += ["playoff_prob", "expected_wins"]
    df = df.sort_values(sort, ascending=False).reset_index(drop=True)
    df.attrs["bracket"] = games
    return df


def _bracket_games(league: League, team_ids: list[str], rounds: list[np.ndarray],
                   winners: list[list[np.ndarray]]) -> list[dict]:
    """The bracket as it stands: one entry per game, in round order.

    A side is a team id once every simulation agrees on it, else None (still to be decided).
    `p_a` is the chance side A wins, given only when both sides are known.
    """
    def known(side: np.ndarray) -> str | None:
        return team_ids[side[0]] if (side == side[0]).all() else None

    def points(team: str | None, weeks: list[int]) -> float | None:
        got = [league.actual_scores[(team, w)] for w in weeks if (team, w) in league.actual_scores]
        return round(sum(got), 2) if got else None

    out = []
    for r, (playing, won) in enumerate(zip(rounds, winners, strict=True)):
        weeks = league.bracket_rounds[r]
        for g, w in enumerate(won):
            a, b = playing[2 * g], playing[2 * g + 1]
            ta, tb = known(a), known(b)
            out.append({"round": r + 1, "weeks": weeks, "team_a": ta, "team_b": tb,
                        "p_a": float(np.mean(w == a)) if ta and tb else None,
                        "score_a": points(ta, weeks), "score_b": points(tb, weeks),
                        "final": max(weeks) < league.current_week})
    return out


def n_rounds(k: int) -> int:
    """Bracket rounds for k playoff teams: ceil(log2 k) (4 -> 2, 5..8 -> 3, 9..16 -> 4)."""
    return max(0, (k - 1).bit_length())


def seeds_from_bracket(tree, standings: dict[str, int], k: int) -> dict[str, int] | None:
    """The seeds that put a platform's real bracket into our layout: a commissioner can seed
    the playoffs by hand. None if its shape isn't our bracket for k teams.

    `tree` is nested pairs of team ids, e.g. (("1", ("4", "5")), ("2", ("3", "6"))): the final
    at the top. Swapping the two sides of a game changes nothing, so of the ways to line the
    trees up we take the one that gives the better seed to the team higher in `standings`.
    Teams outside the bracket follow in standings order.
    """
    previous: list = []
    for games in bracket(k):  # our bracket as the same kind of tree, with seeds as leaves
        previous = [tuple(previous[int(x[1:])] if isinstance(x, str) else x for x in g)
                    for g in games]

    def best(side, of) -> int:
        return min(best(x, of) for x in side) if isinstance(side, tuple) else of(side)

    def match(ours, theirs) -> dict | None:
        if not isinstance(ours, tuple) or not isinstance(theirs, tuple):
            both_leaves = not isinstance(ours, tuple) and not isinstance(theirs, tuple)
            return {theirs: ours} if both_leaves else None
        a, b = sorted(ours, key=lambda x: best(x, int))
        x, y = sorted(theirs, key=lambda t: best(t, standings.__getitem__))
        for p, q in ((x, y), (y, x)):
            left, right = match(a, p), match(b, q)
            if left is not None and right is not None:
                return left | right
        return None

    seeds = match(previous[0], tree)
    if seeds is None or len(seeds) != k:
        return None
    rest = sorted((t for t in standings if t not in seeds), key=standings.__getitem__)
    return seeds | {t: k + 1 + i for i, t in enumerate(rest)}


@lru_cache(maxsize=64)
def bracket(k: int) -> tuple:
    """The fixed (non-reseeding) bracket for k playoff teams, any k >= 2.

    Each round is a tuple of games; a side is an int (a seed) or "Wj" (the winner of game j
    in the previous round). The field is padded to the next power of two, P, and seeded the
    standard way (1 v P, then 1's side meets the P/2 side...); a game against a seed above k
    is a bye. So the top P - k seeds skip round 1, and with 6 teams seeds 1-2 get byes and
    meet the winners of 4v5 and 3v6, which is Sleeper's and ESPN's default.
    """
    if k < 2:
        raise ValueError("a bracket needs at least 2 teams")
    order = [1]
    while len(order) < 2 ** n_rounds(k):  # 1,2 -> 1,4,2,3 -> 1,8,4,5,2,7,3,6
        size = 2 * len(order)
        order = [x for s in order for x in (s, size + 1 - s)]
    sides: list = order
    rounds = []
    while len(sides) > 1:
        games, nxt = [], []
        for a, b in zip(sides[::2], sides[1::2], strict=True):
            if isinstance(b, int) and b > k:      # a bye: a advances without playing
                nxt.append(a)
            else:
                nxt.append(f"W{len(games)}")
                games.append((a, b))
        rounds.append(tuple(games))
        sides = nxt
    return tuple(rounds)


def _simulate_bracket(seeds: np.ndarray, po: np.ndarray, k: int,
                      rounds: list | None = None, reseed: bool = False,
                      winners_log: list | None = None):
    """Play the bracket in every simulation at once.

    seeds: (n_teams, n_sims) final seed of each team. po: (n_teams, n_rounds, n_sims) scores.
    Returns (champion team index per sim, finalists array (2, n_sims)). Ties go to the
    higher seed. If `rounds` is a list, each round's participants (array (2 * games,
    n_sims) of team indices) are appended to it, and `winners_log` gets each round's list of
    winners (one array per game).

    reseed: after round 1, instead of following the fixed bracket, the remaining teams are
    re-sorted by seed and the best plays the worst, second-best the second-worst, and so on.
    """
    n_sims = seeds.shape[1]
    sims = np.arange(n_sims)
    team_at_seed = np.argsort(seeds, axis=0)  # [seed-1, sim] -> team index

    def play(r, ta, tb, winners, playing):
        sa, sb = po[ta, r, sims], po[tb, r, sims]
        a_better_seed = seeds[ta, sims] < seeds[tb, sims]
        a_wins = (sa > sb) | ((sa == sb) & a_better_seed)
        winners.append(np.where(a_wins, ta, tb))
        playing += [ta, tb]

    plan = bracket(k)
    prev: list[np.ndarray] = []
    finalists = None
    for r in range(len(plan)):
        winners: list[np.ndarray] = []
        playing: list[np.ndarray] = []
        if reseed and r > 0:
            # Survivors: round-1 byes (seeds 1..byes) plus every winner so far.
            byes = 2 ** len(plan) - k if r == 1 else 0
            alive = np.vstack([team_at_seed[s] for s in range(byes)] + prev)
            order = np.argsort(seeds[alive, sims], axis=0)    # best seed first, per sim
            alive = np.take_along_axis(alive, order, axis=0)
            m = len(alive)
            for i in range(m // 2):
                play(r, alive[i], alive[m - 1 - i], winners, playing)
        else:
            for a, b in plan[r]:
                ta = prev[int(a[1:])] if isinstance(a, str) else team_at_seed[a - 1]
                tb = prev[int(b[1:])] if isinstance(b, str) else team_at_seed[b - 1]
                play(r, ta, tb, winners, playing)
        finalists = np.vstack(playing[-2:])
        if rounds is not None:
            rounds.append(np.vstack(playing))
        if winners_log is not None:
            winners_log.append(winners)
        prev = winners
    return prev[0], finalists


def _rank(wins: np.ndarray, pf: np.ndarray, h2h: np.ndarray, tiebreaker: str) -> np.ndarray:
    """Final standings per simulation. Returns seeds (1 = best), shape (n_teams, n_sims)."""
    if tiebreaker == "points_for":
        keys = (-pf, -wins)  # lexsort: the last key matters most
    elif tiebreaker == "head_to_head":
        # Wins against the teams with the same record, then points-for.
        tied = wins[:, None] == wins[None, :]  # (n_teams, n_teams, n_sims)
        keys = (-pf, -(h2h * tied).sum(axis=1), -wins)
    else:
        raise ValueError(f"unknown tiebreaker {tiebreaker!r}")
    return np.argsort(np.lexsort(keys, axis=0), axis=0) + 1  # team by rank -> rank by team


def _division_winners_first(seeds: np.ndarray, divisions: list) -> np.ndarray:
    """Each division's best team is seeded ahead of everyone else (the rule on Sleeper and
    ESPN), so a division winner can have a higher seed than a team with a better record."""
    names = set(divisions) - {None}
    if len(names) < 2:
        return seeds
    n_t = len(seeds)
    winner = np.zeros_like(seeds, dtype=bool)
    for name in names:
        rows = np.flatnonzero([d == name for d in divisions])
        winner[rows] = seeds[rows] == seeds[rows].min(axis=0)
    return np.argsort(np.argsort(seeds + n_t * ~winner, axis=0), axis=0) + 1


# --------------------------------------------------------------------------- trades
def apply_moves(rosters: dict[str, list[str]], transfers=(), adds: dict | None = None,
                drops: dict | None = None) -> dict[str, list[str]]:
    """New rosters after a set of moves. Raises ValueError for an impossible move.

    transfers: (player_id, from_team, to_team) triples: any number of teams, so 2-team and
        3-way trades are the same thing.
    adds / drops: {team_id: [player_ids]} for free-agent pickups and releases.
    """
    after = {t: list(r) for t, r in rosters.items()}
    moved: set[str] = set()
    for pid, src, dst in transfers:
        if src == dst:
            raise ValueError(f"{pid}: a team can't trade with itself")
        if pid in moved:
            raise ValueError(f"{pid} is traded twice")
        if pid not in rosters.get(src, []):
            raise ValueError(f"{pid} is not on team {src}")
        if dst not in rosters:
            raise ValueError(f"unknown team {dst}")
        moved.add(pid)
    for pid, src, dst in transfers:
        after[src].remove(pid)
        after[dst].append(pid)
    for t, pids in (drops or {}).items():
        for pid in pids:
            if pid not in after[t]:
                raise ValueError(f"{pid} is not on team {t} to drop")
            after[t].remove(pid)
    rostered = {p for r in after.values() for p in r}
    for t, pids in (adds or {}).items():
        for pid in pids:
            if pid in rostered:
                raise ValueError(f"{pid} is already on a roster")
            after[t].append(pid)
            rostered.add(pid)
    return after


def evaluate_moves(league: League, book: Book, transfers=(), adds: dict | None = None,
                   drops: dict | None = None, n_sims: int = DEFAULT_SIMS, seed: int = 0,
                   ) -> dict:
    """Points and playoff/title odds for every team a set of moves touches, before vs after.

    Both scenarios reuse the same player draws (common random numbers), so the difference
    reflects the roster change rather than simulation noise.
    """
    before = {t.team_id: list(t.player_ids) for t in league.teams}
    after = apply_moves(before, transfers, adds, drops)
    touched = sorted({t for _, src, dst in transfers for t in (src, dst)}
                     | set(adds or {}) | set(drops or {}))
    pool = {p for r in before.values() for p in r} | {p for r in after.values() for p in r}
    draws = draw_players(book, pool, league.sim_weeks, n_sims, seed)
    odds_before = playoff_odds(league, book, n_sims, seed, before, draws).set_index("team_id")
    odds_after = playoff_odds(league, book, n_sims, seed, after, draws).set_index("team_id")

    def side(t):
        b, a = odds_before.loc[t], odds_after.loc[t]
        return {
            "team_id": t, "name": b["name"],
            "ros_points_before": b["ros_points_mean"], "ros_points_after": a["ros_points_mean"],
            "ros_points_delta": a["ros_points_mean"] - b["ros_points_mean"],
            "playoff_prob_before": b["playoff_prob"], "playoff_prob_after": a["playoff_prob"],
            "playoff_prob_delta": a["playoff_prob"] - b["playoff_prob"],
            "champion_prob_before": _opt(b["champion_prob"]),
            "champion_prob_after": _opt(a["champion_prob"]),
        }

    return {"teams": {t: side(t) for t in touched}, "weeks": league.sim_weeks,
            "n_sims": n_sims}


def evaluate_trade(league: League, book: Book, team_a: str, team_b: str,
                   a_gives: list[str], b_gives: list[str], n_sims: int = DEFAULT_SIMS,
                   seed: int = 0) -> dict:
    """Two-team trade: rest-of-season points and playoff odds for both teams, before vs after."""
    transfers = [(p, team_a, team_b) for p in a_gives] + [(p, team_b, team_a) for p in b_gives]
    r = evaluate_moves(league, book, transfers, n_sims=n_sims, seed=seed)
    return {"team_a": r["teams"][team_a], "team_b": r["teams"][team_b], "weeks": r["weeks"],
            "n_sims": n_sims}


def _opt(v):
    return None if v is None or pd.isna(v) else float(v)
