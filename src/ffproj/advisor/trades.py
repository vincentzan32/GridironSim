"""Trade ideas: 2-team (1-for-1, 2-for-2, 2-for-1) and 3-way.

Search, then simulate:

1. Screen with expected lineup points (`Evaluator.expected_points`, summed over the
   remaining weeks). A trade makes sense when needs complement: my lineup gains and theirs
   doesn't lose much, because I'm giving depth they can start and getting a player I'd
   start over someone weaker.
2. Simulate the best candidates with the full league (same random numbers as everything
   else) and keep the ones that raise my title odds while staying realistic for the other
   side: their simulated lineup points may drop at most POINTS_TOL and their playoff and
   title odds at most ODDS_TOL, and they can't be sending much more projected value than
   they get back (`balanced`). Win-win trades (they gain too) rank higher.

Kickers and defenses aren't traded. Rosters stay legal: a team that receives more players
than it sends drops its least valuable player if it's full.
"""

from itertools import combinations, permutations

from ffproj.advisor import messages
from ffproj.advisor.context import AdvisorContext
from ffproj.advisor.sim import Evaluator
from ffproj.simulate.engine import apply_moves

POINTS_TOL = 2.0     # points over the remaining weeks the other side may give up
ODDS_TOL = 0.01      # playoff/title odds the other side may give up
MIN_TITLE_GAIN = 0.003  # my title odds must rise by more than this (noise is ~0.1 pp)
SEEDS_PER_TEAM = 6
SIMULATE_TOP = 12
POOL_3WAY = (6, 5)   # my players / each other team's players considered for 3-way cycles


def tradeable(ctx: AdvisorContext, team_id: str) -> list[str]:
    return [p for p in ctx.active_roster(team_id)
            if ctx.info(p).position not in ("K", "DEF") and ctx.ros_points(p) > 0]


class Values:
    """Memoized screen values: expected lineup points of a team after giving/getting."""

    def __init__(self, ctx: AdvisorContext, ev: Evaluator):
        self.ctx, self.ev = ctx, ev
        # Weighted value: points in weeks that can change the team's outcome (see
        # Evaluator.screen_weights); it tracks title odds. Raw value: plain lineup points,
        # which is how a manager would judge an offer.
        self.weights = {t.team_id: ev.screen_weights(t.team_id) for t in ctx.league.teams}
        self._memo: dict = {}
        self.base = {(t.team_id, raw): self._value(t.team_id, t.player_ids, raw)
                     for t in ctx.league.teams for raw in (False, True)}

    def _value(self, team_id: str, roster: list[str], raw: bool) -> float:
        return self.ev.expected_points(team_id, roster,
                                       weights=None if raw else self.weights[team_id])

    def gain(self, team_id: str, give: tuple = (), get: tuple = (), drop: tuple = (),
             raw: bool = False) -> float:
        key = (team_id, frozenset(give), frozenset(get), frozenset(drop), raw)
        if key not in self._memo:
            roster = [p for p in self.ctx.league.team(team_id).player_ids
                      if p not in give and p not in drop] + list(get)
            self._memo[key] = self._value(team_id, roster, raw) - self.base[(team_id, raw)]
        return self._memo[key]

    def acceptable(self, team_id: str, give: tuple, get: tuple, drop: tuple = ()) -> bool:
        """Screen-level realism for the other side: its lineup doesn't get noticeably
        worse, in raw points or in the weeks that decide its season."""
        return (self.gain(team_id, give, get, drop, raw=True) >= -POINTS_TOL
                and self.gain(team_id, give, get, drop) >= -POINTS_TOL / 2)

    def bench(self, team_id: str) -> list[str]:
        """Active players a team never starts in any remaining week, fewest points first."""
        roster = self.ctx.league.team(team_id).player_ids
        starts = {p for w in self.ev.weeks for p in self.ev.lineup(roster, w)}
        return sorted((p for p in self.ctx.active_roster(team_id) if p not in starts),
                      key=lambda p: (self.ctx.ros_points(p), p))

    def cheapest_drop(self, team_id: str, get: tuple, give: tuple) -> tuple:
        """() if the team has room for its net new players, else its least costly drop
        (among its three weakest bench players: anyone else would be a starter)."""
        net = len(get) - len(give)
        room = self.ctx.open_roster_spots(team_id)
        if net <= 0 or (room is not None and room >= net):
            return ()
        cands = [p for p in self.bench(team_id) if p not in give][:3] or \
            [p for p in self.ctx.active_roster(team_id) if p not in give]
        best = max(cands, key=lambda d: (round(self.gain(team_id, give, get, (d,), raw=True),
                                               6), -self.ctx.ros_points(d), d))
        return (best,)


def balanced(ctx: AdvisorContext, sends: tuple, receives: tuple) -> bool:
    """Would a manager plausibly accept, judged on raw projected points? A team shouldn't
    send away much more than it gets back (25% plus a couple of points of slack), even
    if its lineup math works out: managers value players by their totals, not only by
    lineup fit."""
    out = sum(ctx.ros_points(p) for p in sends)
    back = sum(ctx.ros_points(p) for p in receives)
    return out <= 1.25 * back + 2.0


# --------------------------------------------------------------------------- 2-team
def screen_two_team(ctx: AdvisorContext, vals: Values) -> list[dict]:
    me = ctx.team_id
    mine = tradeable(ctx, me)
    out = []
    for team in ctx.league.teams:
        b = team.team_id
        if b == me:
            continue
        theirs = tradeable(ctx, b)
        seeds = []
        for a in mine:
            for p in theirs:
                if not balanced(ctx, (p,), (a,)):
                    continue
                g_me = vals.gain(me, (a,), (p,))
                if g_me > 0.5 and vals.acceptable(b, (p,), (a,)):
                    g_them = vals.gain(b, (p,), (a,), raw=True)
                    seeds.append(_cand(b, (a,), (p,), (), (), g_me, g_them))
        seeds.sort(key=_screen_key)
        seeds = seeds[:SEEDS_PER_TEAM]
        out += seeds
        # 2-for-2: two seeds with no player in common.
        for s1, s2 in combinations(seeds, 2):
            give, get = s1["give"] + s2["give"], s1["get"] + s2["get"]
            if len(set(give)) < 2 or len(set(get)) < 2 or not balanced(ctx, get, give):
                continue
            g_me = vals.gain(me, give, get)
            if g_me > 0.5 and vals.acceptable(b, get, give):
                out.append(_cand(b, give, get, (), (), g_me, vals.gain(b, get, give, raw=True)))
        # 2-for-1: add a sweetener from my bench to a seed they'd only just take.
        sweeteners = [p for p in vals.bench(me) if p in mine][-4:]  # my best spare parts
        for s in seeds:
            if s["screen_them"] >= 1.0:
                continue
            for extra in sweeteners:
                if extra in s["give"]:
                    continue
                give = s["give"] + (extra,)
                their_drop = vals.cheapest_drop(b, give, s["get"])
                g_them = vals.gain(b, s["get"], give, their_drop, raw=True)
                g_me = vals.gain(me, give, s["get"])
                if (g_me > 0.5 and g_them > s["screen_them"] + 0.5
                        and vals.acceptable(b, s["get"], give, their_drop)):
                    out.append(_cand(b, give, s["get"], (), their_drop, g_me, g_them))
    return sorted(_dedupe(out), key=_screen_key)


def _cand(b, give, get, my_drop, their_drop, g_me, g_them) -> dict:
    return {"team_id": b, "give": tuple(give), "get": tuple(get), "my_drop": tuple(my_drop),
            "their_drop": tuple(their_drop), "screen_me": g_me, "screen_them": g_them}


def _screen_key(c: dict):
    # Positive-sum first: my gain plus theirs. A trade only I like won't get accepted.
    return (-(c["screen_me"] + c["screen_them"]), c["team_id"], c["give"], c["get"])


def _dedupe(cands: list[dict]) -> list[dict]:
    seen, out = set(), []
    for c in cands:
        key = (c["team_id"], frozenset(c["give"]), frozenset(c["get"]))
        if key not in seen:
            seen.add(key)
            out.append(c)
    return out


def two_team(ctx: AdvisorContext, ev: Evaluator, top: int = 6) -> list[dict]:
    vals = Values(ctx, ev)
    cands = screen_two_team(ctx, vals)
    per_team: dict[str, int] = {}
    short = []
    for c in cands:  # at most 4 per partner so one team doesn't fill the list
        if per_team.get(c["team_id"], 0) < 4:
            per_team[c["team_id"]] = per_team.get(c["team_id"], 0) + 1
            short.append(c)
        if len(short) >= SIMULATE_TOP:
            break
    out = []
    for c in short:
        me, b = ctx.team_id, c["team_id"]
        transfers = [(p, me, b) for p in c["give"]] + [(p, b, me) for p in c["get"]]
        res = _simulate(ctx, ev, transfers, {b: c["their_drop"]} if c["their_drop"] else {})
        mine, theirs = res[me], res[b]
        if not _good_for_me(mine) or not _realistic(theirs):
            continue
        trade = {
            "kind": "2-team",
            "partner": _team(ctx, b),
            "give": [ctx.card(p) for p in c["give"]],
            "get": [ctx.card(p) for p in c["get"]],
            "partner_drops": [ctx.card(p) for p in c["their_drop"]],
            "me": mine, "them": theirs,
            "win_win": _gains(theirs),
        }
        trade["message"] = messages.two_team(ctx, trade)
        out.append(trade)
    return sorted(out, key=_final_key)[:top]


# --------------------------------------------------------------------------- 3-way
def trade_pool(ctx: AdvisorContext, vals: Values, team_id: str, n: int) -> list[str]:
    """Players a team could move: valuable, but not much of a loss to its lineup (depth)."""
    players = tradeable(ctx, team_id)
    return sorted(players, key=lambda p: (-(ctx.ros_points(p)
                                            + 0.5 * vals.gain(team_id, (p,), raw=True)), p))[:n]


def screen_three_way(ctx: AdvisorContext, vals: Values) -> list[dict]:
    """Cycles: I send a to B, B sends b to C, C sends c to me. Every team gives one player
    and gets one, so roster sizes don't change."""
    me = ctx.team_id
    others = [t.team_id for t in ctx.league.teams if t.team_id != me]
    pools = {me: trade_pool(ctx, vals, me, POOL_3WAY[0])}
    pools.update({t: trade_pool(ctx, vals, t, POOL_3WAY[1]) for t in others})
    out = []
    for b, c in permutations(others, 2):
        for pa in pools[me]:
            for pb in pools[b]:
                if not (balanced(ctx, (pb,), (pa,)) and vals.acceptable(b, (pb,), (pa,))):
                    continue
                for pc in pools[c]:
                    if not balanced(ctx, (pc,), (pb,)):
                        continue
                    g_me = vals.gain(me, (pa,), (pc,))
                    if g_me <= 0.5 or not vals.acceptable(c, (pc,), (pb,)):
                        continue
                    out.append({"b": b, "c": c, "pa": pa, "pb": pb, "pc": pc,
                                "screen": (g_me, vals.gain(b, (pb,), (pa,), raw=True),
                                           vals.gain(c, (pc,), (pb,), raw=True))})
    # Same trade in a different listing order can't appear: (b, c) is ordered by who
    # receives my player. Positive-sum first, as for 2-team trades.
    return sorted(out, key=lambda r: (-sum(r["screen"]), r["b"], r["c"], r["pa"], r["pb"],
                                      r["pc"]))


def three_way(ctx: AdvisorContext, ev: Evaluator, top: int = 3, simulate_top: int = 8
              ) -> list[dict]:
    vals = Values(ctx, ev)
    cands = screen_three_way(ctx, vals)
    pairs: set = set()
    per_player: dict[str, int] = {}
    short = []
    for c in cands:  # vary the ideas: one cycle per (give, get), each give at most twice
        if (c["pa"], c["pc"]) in pairs or per_player.get(c["pa"], 0) >= 2:
            continue
        pairs.add((c["pa"], c["pc"]))
        per_player[c["pa"]] = per_player.get(c["pa"], 0) + 1
        short.append(c)
        if len(short) >= simulate_top:
            break
    out = []
    me = ctx.team_id
    for c in short:
        b, cc = c["b"], c["c"]
        transfers = [(c["pa"], me, b), (c["pb"], b, cc), (c["pc"], cc, me)]
        res = _simulate(ctx, ev, transfers, {})
        if not _good_for_me(res[me]) or not (_realistic(res[b]) and _realistic(res[cc])):
            continue
        trade = {
            "kind": "3-way",
            "teams": [_team(ctx, b), _team(ctx, cc)],
            "moves": [
                {"player": ctx.card(c["pa"]), "from": _team(ctx, me), "to": _team(ctx, b)},
                {"player": ctx.card(c["pb"]), "from": _team(ctx, b), "to": _team(ctx, cc)},
                {"player": ctx.card(c["pc"]), "from": _team(ctx, cc), "to": _team(ctx, me)},
            ],
            "give": [ctx.card(c["pa"])], "get": [ctx.card(c["pc"])],
            "me": res[me], "others": {b: res[b], cc: res[cc]},
            "win_win": _gains(res[b]) and _gains(res[cc]),
        }
        trade["message"] = messages.three_way(ctx, trade)
        out.append(trade)
    return sorted(out, key=_final_key)[:top]


# --------------------------------------------------------------------------- shared
def _simulate(ctx: AdvisorContext, ev: Evaluator, transfers: list, drops: dict) -> dict:
    after = apply_moves(ev.base, transfers, drops=drops)
    teams = sorted({t for _, s, d in transfers for t in (s, d)})
    res = ev.compare({t: after[t] for t in teams})
    return {t: _side(res[t]) for t in teams}


def _side(r: dict) -> dict:
    keys = ("sim_points_delta", "playoff_prob_before", "playoff_prob_after",
            "playoff_prob_delta", "champion_prob_before", "champion_prob_after",
            "champion_prob_delta")
    out = {k: r[k] for k in keys}
    out["sim_points_delta"] = round(out["sim_points_delta"], 2)
    return out


def _good_for_me(r: dict) -> bool:
    """Title odds up by more than simulation noise. Raw points can even fall: points in a
    week that can't change my outcome (a first-round bye, a settled seed) don't count."""
    title = r["champion_prob_delta"]
    if title is None:  # no bracket: fall back to playoff odds and points
        return (r["playoff_prob_delta"] or 0) >= 0 and r["sim_points_delta"] > 0
    return title >= MIN_TITLE_GAIN


def _realistic(r: dict) -> bool:
    return (r["sim_points_delta"] >= -POINTS_TOL
            and (r["playoff_prob_delta"] or 0) >= -ODDS_TOL
            and (r["champion_prob_delta"] or 0) >= -ODDS_TOL)


def _gains(r: dict) -> bool:
    return r["sim_points_delta"] > 0 and (r["champion_prob_delta"] or 0) >= 0 \
        and (r["playoff_prob_delta"] or 0) >= 0


def _final_key(t: dict):
    others = [t["them"]] if "them" in t else list(t["others"].values())
    their_title = sum(o["champion_prob_delta"] or 0 for o in others)
    return (not t["win_win"], -((t["me"]["champion_prob_delta"] or 0) + 0.5 * their_title),
            [p["player_id"] for p in t["give"]])


def _team(ctx: AdvisorContext, team_id: str) -> dict:
    t = ctx.league.team(team_id)
    return {"team_id": t.team_id, "name": t.name, "owner": t.owner or t.name}
