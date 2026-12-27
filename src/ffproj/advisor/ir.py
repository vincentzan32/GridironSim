"""IR moves and stashes for the fantasy playoffs.

Two kinds of advice, only when an IR slot is open:

* Move to IR: a player on my active roster whose injury status the league allows in IR.
  It frees a bench spot without losing him (the waiver list already uses that option).
* Stash: an injured, unrostered player put straight into IR, betting that he's back for the
  playoff weeks. Nobody knows return dates, so the value is a scenario, labeled as one:
  "if he plays every playoff week at his usual scoring rate". His usual rate is his own
  projection when the model has one, else his per-game average this season (or last season,
  if he barely played this one), rescaled to the model's scale for that week and position
  (`form_scale`) and given a typical spread for his position.
"""

import numpy as np
import pandas as pd

from ffproj.advisor.context import AdvisorContext
from ffproj.advisor.sim import Evaluator
from ffproj.ingest.sleeper_players import ir_eligible
from ffproj.simulate.engine import QCOLS

MIN_PPG = 8.0        # a stash has to be a real difference-maker when healthy
MIN_TITLE_GAIN = 0.003  # title odds if he returns must beat simulation noise
SIMULATE_TOP = 5


def move_to_ir(ctx: AdvisorContext) -> list[dict]:
    if ctx.open_ir_slots() == 0:
        return []
    week = ctx.next_week
    out = []
    for p in ctx.active_roster():
        i = ctx.info(p)
        if i.ir_eligible:
            out.append({"player": ctx.card(p, week), "status": i.injury_status,
                        "reason": f"{i.name} is listed {i.injury_status}, which your league "
                                  "allows in IR: moving him there frees a bench spot "
                                  "without dropping him."})
    return out


def quantile_template(book: dict[int, pd.DataFrame], position: str) -> np.ndarray | None:
    """Typical quantiles as multiples of the mean for a position (median over players
    projected for 5+ points), to give a returning player a realistic spread."""
    frames = [df[(df["position"] == position) & (df["mean"] >= 5)] for df in book.values()]
    rows = pd.concat([f for f in frames if not f.empty]) if frames else pd.DataFrame()
    if rows.empty:
        return None
    return np.median(rows[QCOLS].to_numpy(float) / rows["mean"].to_numpy(float)[:, None],
                     axis=0)


def return_projection(ctx: AdvisorContext, pid: str) -> tuple[dict[int, pd.DataFrame], str]:
    """Rows for `pid` in each playoff week if he plays, and where the numbers came from."""
    weeks = ctx.playoff_weeks
    raw = {w: ctx.raw_book[w].loc[[pid]] for w in weeks
           if w in ctx.raw_book and pid in ctx.raw_book[w].index}
    if len(raw) == len(weeks) and weeks:
        return raw, "his model projection"
    form = ctx.form.get(pid)
    info = ctx.info(pid)
    tmpl = quantile_template(ctx.book, info.position)
    if form is None or tmpl is None or form.ppg <= 0:
        return {}, ""
    out = {}
    for w in weeks:
        mean = form.ppg * form_scale(ctx, w, info.position)
        row = {"position": info.position, "team": info.nfl_team, "opponent": None,
               "mean": mean, "player_name": info.name}
        row.update(dict(zip(QCOLS, (tmpl * mean).round(3), strict=True)))
        out[w] = pd.DataFrame([row], index=pd.Index([pid], name="player_id"))
    return out, f"his {form.season} average ({form.ppg:.1f} pts/game in {form.games} games)"


def form_scale(ctx: AdvisorContext, week: int, position: str) -> float:
    """Model projection / per-game average, typical for the position in `week`.

    Puts a per-game average on the same scale as the projections it competes with: if the
    model projects healthy players at 90% of their season average that week, a returning
    player gets 90% of his too. 1.0 when there's too little data to tell."""
    key = ("form_scale", week, position)
    if key not in ctx._memo:
        ctx._memo[key] = _form_scale(ctx, week, position)
    return ctx._memo[key]


def _form_scale(ctx: AdvisorContext, week: int, position: str) -> float:
    proj = ctx.book.get(week)
    if proj is None:
        return 1.0
    ratios = [float(proj.at[p, "mean"]) / f.ppg for p, f in ctx.form.items()
              if f.ppg >= 5 and f.games >= 3 and p in proj.index
              and proj.at[p, "position"] == position]
    return float(np.median(ratios)) if len(ratios) >= 10 else 1.0


def stash_candidates(ctx: AdvisorContext) -> list[str]:
    """Unrostered injured players the league lets me put straight into IR, with a strong
    enough scoring rate when healthy."""
    out = []
    for p in ctx.injured_free_agents:
        i = ctx.info(p)
        if not ir_eligible(i.injury_status, ctx.league.ir_rules):
            continue
        form = ctx.form.get(p)
        if form is not None and form.ppg >= MIN_PPG:
            out.append(p)
    return sorted(out, key=lambda p: (-ctx.form[p].ppg, p))


def stashes(ctx: AdvisorContext, ev: Evaluator) -> list[dict]:
    if ctx.open_ir_slots() == 0 or not ctx.playoff_weeks:
        return []
    cands = []
    for p in stash_candidates(ctx):
        rows, source = return_projection(ctx, p)
        if rows:
            cands.append((p, rows, source))
    if not cands:
        return []
    extra = {w: pd.concat([rows[w] for _, rows, _ in cands if w in rows])
             for w in ctx.playoff_weeks}
    sev = ev.with_projections(extra)

    # Screen: when he's activated for the playoffs I need a bench spot, so pair him with
    # the cheapest drop over the playoff weeks.
    roster = list(ctx.me.player_ids)
    base = sev.expected_points(ctx.team_id, roster, ctx.playoff_weeks)
    screened = []
    for p, _, source in cands:
        best = None
        for d in ctx.active_roster():
            new = [q for q in roster if q != d] + [p]
            gain = sev.expected_points(ctx.team_id, new, ctx.playoff_weeks) - base
            key = (round(gain, 6), -ctx.ros_points(d))
            if best is None or key > best[0]:
                best = (key, gain, d)
        if best and best[1] > 0:
            screened.append((best[1], p, best[2], source))
    screened.sort(key=lambda r: (-r[0], r[1]))

    out = []
    for _, p, drop, source in screened[:SIMULATE_TOP]:
        new = [q for q in roster if q != drop] + [p]
        d = sev.compare({ctx.team_id: new})[ctx.team_id]
        title = d["champion_prob_delta"]
        too_small = (title < MIN_TITLE_GAIN if title is not None
                     else d["sim_points_delta"] <= 0)
        if too_small:
            continue  # with the drop it needs, the stash wouldn't help even if he returns
        i, form = ctx.info(p), ctx.form.get(p)
        out.append({
            "player": ctx.card(p),
            "status": i.injury_status, "body_part": i.injury_body_part,
            "notes": i.injury_notes,
            "form": None if form is None else {"ppg": round(form.ppg, 2), "games": form.games,
                                               "season": form.season,
                                               "last_week": form.last_week},
            "projection_source": source,
            "playoff_ppg_if_healthy": round(float(np.mean(
                [extra[w].at[p, "mean"] for w in ctx.playoff_weeks])), 2),
            "drop_when_activated": ctx.card(drop),
            "champion_prob_before": d["champion_prob_before"],
            "champion_prob_if_returns": d["champion_prob_after"],
            "champion_prob_delta_if_returns": d["champion_prob_delta"],
            "points_gain_if_returns": round(d["sim_points_delta"], 2),
            "assumption": (f"Assumes he plays every playoff week (weeks "
                           f"{ctx.playoff_weeks[0]}-{ctx.playoff_weeks[-1]}) at {source}. "
                           "His return date is unknown: if he doesn't come back, the stash is "
                           "worth nothing but costs nothing while he sits in IR."),
        })
    return out
