"""Start/sit as a test: of two startable players at a position in the same week, who scored more?

It's the question managers actually ask, and it can be checked against every past week:
* how often each source's higher projection was the right call (`right_calls`);
* whether our percentages mean what they say, so that "70%" happens 70% of the time
  (`calibration`).
"""

import numpy as np
import pandas as pd

from ffproj.simulate.distributions import at_quantiles

CLOSE = 3.0  # points between two projections: above this nobody needs help choosing
BANDS = [0.5, 0.55, 0.6, 0.65, 0.7, 0.75, 0.8, 0.85, 0.9, 1.0]


def week_pairs(d: pd.DataFrame) -> tuple[np.ndarray, np.ndarray]:
    """Row positions (i, j) of every pair of players at one position in one week."""
    keys = [k for k in ("season", "week", "position") if k in d]
    i, j = [], []
    for rows in d.groupby(keys, observed=True).indices.values():
        a, b = np.triu_indices(len(rows), 1)
        i.append(rows[a])
        j.append(rows[b])
    empty = np.array([], dtype=int)
    return np.concatenate([empty, *i]), np.concatenate([empty, *j])


def right_calls(d: pd.DataFrame, sources: list[str] | tuple[str, ...], points: str = "points"
                ) -> dict:
    """How often each source's higher projection outscored the lower one, on the close calls:
    pairs whose projections, averaged over the sources, are within CLOSE points. Every source
    is judged on the same pairs. Equal projections or equal scores count as half right."""
    i, j = week_pairs(d)
    consensus = d[list(sources)].mean(axis=1).to_numpy(float)
    close = np.abs(consensus[i] - consensus[j]) < CLOSE
    i, j = i[close], j[close]
    if not len(i):
        return {"calls": 0, "right": None}
    y = d[points].to_numpy(float)
    won = np.sign(y[i] - y[j])
    out = {}
    for s in sources:
        p = d[s].to_numpy(float)
        out[s] = float((1 + won * np.sign(p[i] - p[j])).mean() / 2)
    return {"calls": len(i), "right": out}


def calibration(d: pd.DataFrame, points: str = "fantasy_points", n_sims: int = 2000,
                seed: int = 0) -> pd.DataFrame:
    """Our win percentages against what happened, one row per band of percentages: what we
    said on average (`said`), how often it came true (`did`), and the number of pairs.

    Needs columns mean and q0.05 ... q0.95. The favorite's percentage is used, so 50% is the
    lowest. Pairs share players, so they are far fewer independent tests than `pairs` says."""
    i, j = week_pairs(d)
    q = d[[c for c in d if c.startswith("q0.")]].to_numpy(float)
    u = np.random.default_rng(seed).random((len(d), n_sims))
    sims = at_quantiles(q, d["mean"].to_numpy(float), u).astype(np.float32)
    y = d[points].to_numpy(float)
    p = np.concatenate([_beats(sims[i[k:k + 5000]], sims[j[k:k + 5000]])
                        for k in range(0, len(i), 5000)] or [np.array([])])
    won = (1 + np.sign(y[i] - y[j])) / 2
    favorite = np.where(p >= 0.5, p, 1 - p)
    came_true = np.where(p >= 0.5, won, 1 - won)
    band = pd.cut(favorite, BANDS, include_lowest=True, labels=BANDS[:-1])
    out = (pd.DataFrame({"band": band, "said": favorite, "did": came_true})
           .groupby("band", observed=True)
           .agg(said=("said", "mean"), did=("did", "mean"), pairs=("did", "size")))
    return out.reset_index().astype({"band": float})


def _beats(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    return (1 + np.sign(a - b)).mean(axis=1) / 2
