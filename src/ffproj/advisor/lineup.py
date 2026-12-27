"""Start/sit: the best lineup for this week vs the lineup currently set on the platform."""

from ffproj.advisor.context import AdvisorContext
from ffproj.advisor.sim import Evaluator
from ffproj.simulate.engine import assign_slots
from ffproj.simulate.league import SLOT_ELIGIBILITY

RISKY = {"Questionable", "Doubtful"}
MIN_GAIN = 0.25  # points: a smaller swap is a coin flip, not advice


def opponent(ctx: AdvisorContext, week: int, team_id: str | None = None,
             bracket: list[dict] | None = None) -> str | None:
    """The team `team_id` plays in `week`: from the regular-season schedule, or from the
    simulated `bracket` in the playoffs once that game's two sides are settled. None for a
    bye, an eliminated team or an undecided game."""
    tid = team_id or ctx.team_id
    for g in bracket or []:
        if week in g["weeks"] and tid in (g["team_a"], g["team_b"]):
            return g["team_b"] if g["team_a"] == tid else g["team_a"]
    for m in ctx.league.schedule:
        if m.week == week and tid in (m.team_a, m.team_b):
            return m.team_b if m.team_a == tid else m.team_a
    return None


def best_lineup(ctx: AdvisorContext, ev: Evaluator, team_id: str, week: int
                ) -> list[tuple[str, str]]:
    """[(slot, player_id)] of the best lineup by mean projection, in the platform's slot
    order when it's known."""
    lk = ev.lookups.get(week, {})
    roster = ctx.active_roster(team_id)
    filled = assign_slots([(lk[p][-1], lk[p][0], p) for p in roster if p in lk],
                          ctx.league.slots)
    order = ctx.league.starter_slots or list(ctx.league.slots)
    rank = {s: i for i, s in enumerate(dict.fromkeys(order))}
    return sorted(filled, key=lambda sp: rank.get(sp[0], len(rank)))


def pair_swaps(ins: list[tuple[str, str]], outs: list[tuple[str, str | None, str | None, float]],
               flex_slots: set[str]) -> list[tuple[str, tuple]]:
    """Pair each player coming into the lineup with the starter he replaces.

    ins:  [(player_id, position)], best first
    outs: [(slot, player_id, position, projection)]; player_id and position are None for an
          empty slot

    The new lineup itself is already decided (it's the best one); this only decides how to
    *describe* it as "start X, bench Y". A pairing must make sense to a manager: the same
    position, or a slot the newcomer can fill directly, or two flex-eligible players (the
    lineup reshuffles through FLEX). Never an RB for a kicker. Among compatible starters the
    weakest one goes first. The caller leaves out starters nobody replaces (a kicker on bye
    with no backup): the alerts and waiver adds cover those.
    """
    def rank(p_in_pos, out):
        slot, _, pos, _ = out
        if pos == p_in_pos:
            return 0                                   # same position
        if p_in_pos in SLOT_ELIGIBILITY.get(slot, set()):
            return 1                                   # fills that slot directly
        if pos and any(p_in_pos in SLOT_ELIGIBILITY[f] and pos in SLOT_ELIGIBILITY[f]
                       for f in flex_slots):
            return 2                                   # via a FLEX reshuffle
        return None

    pairs, left = [], list(outs)
    for pid, pos in ins:
        options = [(r, o) for o in left if (r := rank(pos, o)) is not None]
        if not options:
            continue
        best_rank = min(r for r, _ in options)
        pick = min((o for r, o in options if r == best_rank), key=lambda o: o[3])
        left.remove(pick)
        pairs.append((pid, pick))
    return pairs


def start_sit(ctx: AdvisorContext, ev: Evaluator) -> dict:
    """Swaps that turn the current lineup into the best one.

    Each swap carries its projected gain and the head-to-head win probability with just that
    swap made. The opponent is assumed to start their own best lineup by our projections.
    """
    week = ctx.next_week
    lk = ev.lookups.get(week, {})
    me = ctx.me
    slots_order = ctx.league.starter_slots
    current = list(me.starters) if me.starters else []
    have_current = bool(current) and len(current) == len(slots_order)

    best = best_lineup(ctx, ev, ctx.team_id, week)
    best_ids = [p for _, p in best]
    proj = {p: lk[p][1] if p in lk else 0.0 for p in set(best_ids) | {p for p in current if p}}

    opp = opponent(ctx, week, bracket=ev.odds().attrs["bracket"])
    opp_lineup = ev.lineup(ctx.active_roster(opp), week) if opp else None

    def win(lineup):
        return None if opp_lineup is None else round(ev.win_prob(lineup, opp_lineup, week), 4)

    alerts = []
    swaps = []
    if have_current:
        cur_ids = [p for p in current if p]
        for slot, p in zip(slots_order, current, strict=True):
            if p is None:
                alerts.append(f"Your {slot} slot is empty.")
            elif p not in lk:
                why = ctx.why_no_projection(p, week)
                alerts.append(f"{ctx.info(p).name} is in your lineup but won't play ({why}).")
            elif ctx.info(p).injury_status in RISKY:
                alerts.append(f"{ctx.info(p).name} is {ctx.info(p).injury_status}: check news "
                              "before kickoff (projections don't account for it).")
        ins = sorted((p for p in best_ids if p not in cur_ids), key=lambda p: -proj[p])
        outs = [(slot, p, ctx.info(p).position if p else None,
                 proj.get(p, 0.0) if p else -1.0)  # empty slots are filled first
                for slot, p in zip(slots_order, current, strict=True)
                if p is None or p not in best_ids]
        # A slot the best lineup leaves empty (a kicker on bye, no backup) has nobody to
        # replace its starter: leave that starter out of the pairing, weakest first.
        empty = {s: n - sum(slot == s for slot, _ in best)
                 for s, n in ctx.league.slots.items()}
        for o in sorted(outs, key=lambda o: o[3]):
            if empty.get(o[0], 0) > 0:
                empty[o[0]] -= 1
                outs.remove(o)
        flex = {s for s in ctx.league.slots if len(SLOT_ELIGIBILITY.get(s, ())) > 1}
        for p_in, (slot, p_out, _, _) in pair_swaps([(p, lk[p][0]) for p in ins], outs, flex):
            if p_out in lk and proj[p_in] - proj[p_out] < MIN_GAIN:
                continue
            lineup = [p_in if q == p_out else q for q in cur_ids] if p_out else cur_ids + [p_in]
            swaps.append({
                "start": ctx.card(p_in, week),
                "bench": ctx.card(p_out, week) if p_out else None,
                "slot": slot,
                "gain": round(proj[p_in] - (proj.get(p_out, 0.0) if p_out else 0.0), 2),
                "win_prob_after": win(lineup),
            })
        current_pts = sum(proj.get(p, 0.0) for p in cur_ids)
        win_current = win(cur_ids)
    else:
        current_pts, win_current = None, None
        alerts.append("Couldn't read your current lineup from the league platform; showing "
                      "the best lineup only.")

    best_pts = sum(proj[p] for p in best_ids)
    if len(best_ids) < sum(ctx.league.slots.values()):
        alerts.append("You don't have enough healthy players to fill every slot: "
                      "see the waiver adds.")
    return {
        "week": week,
        "opponent": None if opp is None else {"team_id": opp,
                                              "name": ctx.league.team(opp).name},
        "current": ([{"slot": s, "player": ctx.card(p, week) if p else None}
                     for s, p in zip(slots_order, current, strict=True)]
                    if have_current else []),
        "best": [{"slot": s, "player": ctx.card(p, week)} for s, p in best],
        "swaps": swaps,
        "projected_current": None if current_pts is None else round(current_pts, 2),
        "projected_best": round(best_pts, 2),
        "win_prob_current": win_current,
        "win_prob_best": win(best_ids),
        "alerts": alerts,
    }
