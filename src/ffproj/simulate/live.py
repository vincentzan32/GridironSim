"""Mid-week updates: once a game is over, its players' points are facts, not projections."""

import pandas as pd

from ffproj.simulate.engine import QCOLS, Book
from ffproj.simulate.league import League

LOCKED = 1000.0  # added to a locked starter's start_rank: he can't leave the lineup


def lock_finished(book: Book, league: League, finished: set[str]) -> Book:
    """The book with this week's finished games locked in.

    `finished` holds the NFL teams whose game this week is over. Their players:
    * started by a fantasy team: a certain outcome, the points he scored, and `start_rank`
      keeps him in the lineup however few they were;
    * on a bench, or a free agent: dropped for this week (nobody can start him any more).
      Picking him because he scored well would be hindsight.

    Needs the platform's lineups and live points (Sleeper). Teams whose lineup we don't know
    keep their projections. The input book isn't changed.
    """
    week = league.current_week
    proj = book.get(week)
    if not finished or proj is None or proj.empty or not league.live_points:
        return book
    unknown = {p for t in league.teams if not t.starters for p in t.player_ids}
    started = {p for t in league.teams for p in t.starters if p}
    done = proj["team"].isin(finished) & ~proj.index.isin(unknown)
    keep = proj[~done | proj.index.isin(started)].copy()
    keep["start_rank"] = keep["mean"].astype(float)
    locked = keep.index[done.reindex(keep.index)]
    points = pd.Series({p: league.live_points.get(p, 0.0) for p in locked}, dtype=float)
    for c in ["mean", *QCOLS]:
        keep[c] = keep[c].astype(float)
        keep.loc[locked, c] = points
    keep.loc[locked, "start_rank"] = LOCKED + points
    keep["final"] = keep.index.isin(locked)
    return {**book, week: keep}
