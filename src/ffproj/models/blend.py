"""Average our projection with Sleeper's and ESPN's.

Why it works: each source is wrong in partly different ways (we see usage and matchups, they
see news and expected roles), and averaging cancels errors that aren't shared. Equal weights
are deliberate: fitted weights did no better on held-out seasons, and there's nothing to
overfit. See reports/benchmark.md.

A source that is missing (site down, player not matched) is left out of that average, so
with neither site available this is exactly our own model.

When we are far from the sites it is nearly always because they know something we can't (the
starting QB was just ruled out, the starters are resting in week 18), so our number counts as
at most MAX_GAP points from theirs. That was a little better in every season from 2023 to 2026.
"""

import numpy as np
import pandas as pd

from ffproj.config import SCORING_FORMATS

# Fewer rows than this for a week and position group means the site hasn't published it yet:
# then a player missing from it tells us nothing.
MIN_COVERAGE = 100
MAX_GAP = 4.0


def market_wide(market: pd.DataFrame, fmt: str) -> pd.DataFrame:
    """One row per player-week, one column per source, in scoring format `fmt`."""
    off = 1.0 - SCORING_FORMATS[fmt]
    m = market.assign(points=market["points"] - off * market["receptions"].fillna(0.0))
    return (m.pivot_table(index=["player_id", "season", "week"], columns="source",
                          values="points").reset_index().rename_axis(columns=None))


def blend(preds: pd.DataFrame, sources: pd.DataFrame, offense: pd.Series | None = None
          ) -> pd.DataFrame:
    """Blended copy of `preds` (columns mean, q0.05 ... q0.95).

    sources: the other sites' projected points for the same rows (same index, one column
    each, NaN = none). The mean becomes the average; the whole distribution moves with it.

    offense: marks QB/RB/WR/TE rows. When the sites have published the week and none of them
    projects such a player, he isn't expected to play (a healthy backup QB). Our model only
    knows what he'd score if he did, so the sites count as zero and his distribution shrinks.
    """
    out = preds.astype(float).copy()
    if sources.empty or not len(sources.columns):
        return out
    s = sources.reindex(out.index)
    theirs = s.mean(axis=1)
    own = out["mean"].clip((theirs - MAX_GAP).fillna(-np.inf), (theirs + MAX_GAP).fillna(np.inf))
    blended = pd.concat([own, s], axis=1).mean(axis=1)
    out = out.add(blended - out["mean"], axis=0)
    if offense is not None:
        published = [c for c in s if s.loc[offense, c].notna().sum() >= MIN_COVERAGE]
        if published:
            idle = offense & s.isna().all(axis=1)
            out.loc[idle] = preds.loc[idle].astype(float) / (1 + len(published))
    return out
