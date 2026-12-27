"""During the week: points already scored are facts, only the rest is a projection."""

import pandas as pd

from ffproj.simulate.engine import QCOLS, Book, counting
from ffproj.simulate.league import League

# How fast a range closes: (share of the game left) ** this. Independent plays would give 0.5
# (a square root); real games stay a little wilder late (scripts/live_check.py).
SPREAD_POWER = 0.4
LOCKED = 1000.0  # added to a started player's start_rank: he can't leave the lineup


def lock_started(book: Book, league: League, left: dict[str, float]) -> Book:
    """The book with this week's games counted as far as they've been played.

    `left` maps NFL teams to the share of their game still to play (1 = not started, 0 = over;
    a team that isn't in it hasn't started). Players whose game has started:
    * in a fantasy lineup: the points they have, plus their projection for the time left. Their
      range narrows with that time (SPREAD_POWER) and closes completely at the final whistle.
      `start_rank` keeps them in the lineup. (A defense opens with its shutout points and loses
      them, so its points so far are weighed by the time played instead of added up);
    * on a bench, or a free agent: dropped for this week (nobody can start them any more).
      Picking one because he scored well would be hindsight. (In best ball nobody is on the
      bench: the whole roster can still count.)

    Needs the platform's lineups and live points (Sleeper). Teams whose lineup we don't know
    keep their projections. The input book isn't changed.
    """
    week = league.current_week
    proj = book.get(week)
    started_teams = {t for t, share in left.items() if share < 1}
    if not started_teams or proj is None or proj.empty or not league.live_points:
        return book
    unknown = {p for t in league.teams if not counting(t, league) for p in t.player_ids}
    lineups = {p for t in league.teams for p in counting(t, league) if p}
    begun = proj["team"].isin(started_teams) & ~proj.index.isin(unknown)
    keep = proj[~begun | proj.index.isin(lineups)].copy()
    cols = ["mean", *QCOLS]
    keep[cols] = keep[cols].astype(float)
    keep["start_rank"] = keep["mean"]
    locked = keep.index[begun.reindex(keep.index)]
    points = pd.Series({p: league.live_points.get(p, 0.0) for p in locked}, dtype=float)
    share = keep.loc[locked, "team"].map(left).astype(float)
    before = keep.loc[locked, "mean"]
    defense = keep.loc[locked, "position"].astype(str) == "DEF"
    now = points.where(~defense, (1 - share) * points) + share * before
    for c in QCOLS:
        keep.loc[locked, c] = now + share ** SPREAD_POWER * (keep.loc[locked, c] - before)
    keep.loc[locked, "mean"] = now
    keep.loc[locked, "start_rank"] = LOCKED + now
    keep["left"] = 1.0
    keep.loc[locked, "left"] = share
    keep["final"] = keep["left"] == 0
    return {**book, week: keep}
