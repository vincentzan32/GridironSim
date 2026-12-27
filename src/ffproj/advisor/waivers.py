"""Waiver adds and drops, and K/DEF streaming.

Two stages, because simulating every (free agent, drop) pair is too slow:

1. Screen: for each free agent, find the drop that maximizes the expected points of my best
   lineup summed over the remaining weeks (`Evaluator.expected_points`, with regular-season
   weeks discounted once my playoff spot is settled). Lineup-based value handles positional
   need and byes on its own: a third QB adds nothing, and a player whose bye falls in a
   playoff week is worth less.
2. Simulate the shortlist with the full league: rest-of-season points plus playoff and title
   odds before vs after, on the same random numbers.
"""

from ffproj.advisor.context import AdvisorContext
from ffproj.advisor.sim import Evaluator

PER_POSITION = 15    # free agents screened per position (by projected points)
MIN_GAIN = 0.1       # screened gain (points over the remaining weeks) worth showing


def drop_options(ctx: AdvisorContext) -> list[dict]:
    """Ways to make room for one more player.

    {"kind": "drop", "player_id"} for each active player, plus {"kind": "open"} if a bench
    spot is free and {"kind": "ir", "player_id"} for an IR-eligible player who could move to
    an open IR slot (he stays on the team). A starter whose game has begun is locked: he
    can't be dropped until the week is over.
    """
    roster = [p for p in ctx.active_roster() if p not in ctx.locked]
    opts = [{"kind": "drop", "player_id": p} for p in roster]
    if (ctx.open_roster_spots() or 0) > 0:
        opts.append({"kind": "open", "player_id": None})
    if ctx.open_ir_slots() > 0:
        opts += [{"kind": "ir", "player_id": p} for p in roster if ctx.info(p).ir_eligible]
    return opts


def _kept_value(ctx: AdvisorContext, opt: dict) -> float:
    """Projected points a room option gives up (0 for an open spot or IR move)."""
    return ctx.ros_points(opt["player_id"]) if opt["kind"] == "drop" else 0.0


# On equal value, prefer using an open spot, then an IR move, then a drop: never cut a
# player you could keep for free.
ROOM_PREFERENCE = {"open": 2, "ir": 1, "drop": 0}


def roster_after(ctx: AdvisorContext, add: str, opt: dict) -> list[str]:
    """My full roster (IR included) after adding `add` using room option `opt`."""
    ids = list(ctx.me.player_ids)
    if opt["kind"] == "drop":
        ids.remove(opt["player_id"])
    return ids + [add]


def screen(ctx: AdvisorContext, ev: Evaluator, positions=None) -> list[dict]:
    """Best room option per free agent by expected lineup points, best first."""
    wts = ev.screen_weights(ctx.team_id)
    base = ev.expected_points(ctx.team_id, ctx.me.player_ids, weights=wts)
    opts = drop_options(ctx)
    by_pos: dict[str, list[str]] = {}
    for p in ctx.free_agents:
        pos = ctx.info(p).position
        if positions is None or pos in positions:
            by_pos.setdefault(pos, []).append(p)
    out = []
    for _pos, fas in sorted(by_pos.items()):
        fas = sorted(fas, key=lambda p: (-ctx.ros_points(p), p))[:PER_POSITION]
        for fa in fas:
            best = None
            for opt in opts:
                new = roster_after(ctx, fa, opt)
                gain = ev.expected_points(ctx.team_id, new, weights=wts) - base
                # Equal lineup value: give up the player with the fewest projected points
                # (keep the better insurance).
                key = (round(gain, 6), -_kept_value(ctx, opt), ROOM_PREFERENCE[opt["kind"]])
                if best is None or key > best[0]:
                    best = (key, gain, opt)
            if best and best[1] >= MIN_GAIN:
                out.append({"add": fa, "room": best[2], "screen_gain": best[1]})
    return sorted(out, key=lambda r: (-r["screen_gain"], r["add"]))


def simulate(ctx: AdvisorContext, ev: Evaluator, cands: list[dict]) -> list[dict]:
    """Full-league simulation of screened adds, ranked by title odds, playoff odds, points."""
    week = ctx.next_week
    out = []
    for c in cands:
        new = roster_after(ctx, c["add"], c["room"])
        d = ev.compare({ctx.team_id: new})[ctx.team_id]
        room = c["room"]
        out.append({
            "add": ctx.card(c["add"], week),
            "add_ros_points": round(ctx.ros_points(c["add"]), 2),
            "drop": ctx.card(room["player_id"], week) if room["kind"] == "drop" else None,
            "move_to_ir": (ctx.card(room["player_id"], week) if room["kind"] == "ir"
                           else None),
            "uses_open_spot": room["kind"] == "open",
            "points_gain": round(d["sim_points_delta"], 2),
            "playoff_prob_before": d["playoff_prob_before"],
            "playoff_prob_after": d["playoff_prob_after"],
            "champion_prob_before": d["champion_prob_before"],
            "champion_prob_after": d["champion_prob_after"],
            "playoff_prob_delta": d["playoff_prob_delta"],
            "champion_prob_delta": d["champion_prob_delta"],
            "weekly": _weekly(ctx, c["add"], room["player_id"] if room["kind"] == "drop"
                              else None),
        })
    return sorted(out, key=_rank_key)


def _rank_key(r: dict):
    return (-(r["champion_prob_delta"] or 0.0), -(r["playoff_prob_delta"] or 0.0),
            -r["points_gain"], r["add"]["player_id"])


def _weekly(ctx: AdvisorContext, add: str, drop: str | None) -> list[dict]:
    """Projected points per remaining week for the add (and the drop), byes show as None.
    `played`: the add has none this week because his game has already begun."""
    begun = ctx.info(add).nfl_team in ctx.started
    return [{"week": w, "add": _r(ctx.mean(add, w)),
             "drop": _r(ctx.mean(drop, w)) if drop else None,
             "played": begun and w == ctx.next_week and ctx.mean(add, w) is None}
            for w in ctx.weeks]


def _r(v):
    return None if v is None else round(v, 2)


def waivers(ctx: AdvisorContext, ev: Evaluator, top: int = 8, simulate_top: int = 12
            ) -> list[dict]:
    """Free agents worth adding, each with the best way to make room, simulated."""
    short = screen(ctx, ev)[:simulate_top]
    out, per_pos = [], {}
    for r in simulate(ctx, ev, short):  # at most two per position: they're alternatives
        pos = r["add"]["position"]
        useful = r["points_gain"] > 0 or (r["champion_prob_delta"] or 0) > 0
        if useful and per_pos.get(pos, 0) < 2:
            per_pos[pos] = per_pos.get(pos, 0) + 1
            out.append(r)
    return out[:top]


def streaming(ctx: AdvisorContext, ev: Evaluator, per_position: int = 3) -> list[dict]:
    """K and DEF free agents for this week's matchup vs the one I start now."""
    week = ctx.next_week
    lk = ev.lookups.get(week, {})
    out = []
    for pos in ("K", "DEF"):
        if pos not in ctx.league.slots:
            continue
        mine = [p for p in ctx.active_roster() if ctx.info(p).position == pos]
        current = max(mine, key=lambda p: (lk[p][1] if p in lk else -1.0, p), default=None)
        if current in ctx.locked:
            continue  # his game has begun: too late to stream this week
        cur_pts = lk[current][1] if current in lk else 0.0
        fas = sorted((p for p in ctx.free_agents if ctx.info(p).position == pos and p in lk),
                     key=lambda p: (-lk[p][1], p))[:per_position]
        for fa in fas:
            gain = lk[fa][1] - cur_pts
            if gain <= 0:
                continue
            drop = _cheapest_drop(ctx, ev, fa, mine)
            new = roster_after(ctx, fa, drop)
            d = ev.compare({ctx.team_id: new})[ctx.team_id]
            out.append({
                "position": pos, "add": ctx.card(fa, week),
                "current": ctx.card(current, week) if current else None,
                "drop": ctx.card(drop["player_id"], week) if drop["kind"] == "drop" else None,
                "move_to_ir": (ctx.card(drop["player_id"], week) if drop["kind"] == "ir"
                               else None),
                "uses_open_spot": drop["kind"] == "open",
                "week_gain": round(gain, 2),
                "points_gain": round(d["sim_points_delta"], 2),
                "champion_prob_delta": d["champion_prob_delta"],
                "playoff_prob_delta": d["playoff_prob_delta"],
            })
    return out


def _cheapest_drop(ctx: AdvisorContext, ev: Evaluator, add: str, same_pos: list[str]) -> dict:
    """Room for a streamer: whatever costs least over the remaining weeks, preferring an open
    spot or IR move, then the player at the same position."""
    base = ev.expected_points(ctx.team_id, ctx.me.player_ids)
    best = None
    for opt in drop_options(ctx):
        gain = ev.expected_points(ctx.team_id, roster_after(ctx, add, opt)) - base
        tie = 0 if opt["kind"] != "drop" else (1 if opt["player_id"] in same_pos else 2)
        key = (-round(gain, 6), tie, _kept_value(ctx, opt), opt["player_id"] or "")
        if best is None or key < best[0]:
            best = (key, opt)
    return best[1]
