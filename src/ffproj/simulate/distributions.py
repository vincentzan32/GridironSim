"""Turn quantile projections into samples (inverse-transform sampling).

Each player has a mean projection and 7 calibrated quantiles (q05 ... q95). Together they
define a piecewise-linear inverse CDF Q(u). Drawing u ~ Uniform(0, 1) and evaluating Q(u)
gives a sample from that distribution.

Tails: below q05 and above q95 we extend the outermost segment's slope to u=0 and u=1, so
samples are bounded but can go somewhat past the 5th/95th percentiles.

Mean matching: the mean of this piecewise distribution isn't exactly the mean model's
projection (the quantile and mean models are trained separately). We shift each player's
distribution so its mean equals the mean projection; that keeps simulated expected points
consistent with the number the app displays.
"""

import numpy as np

QUANTILE_LEVELS = np.array([0.05, 0.10, 0.25, 0.50, 0.75, 0.90, 0.95])


def _knots(q: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Extend the quantile grid to u=0 and u=1. q: (n_players, 7) sorted ascending."""
    lo_slope = (q[:, 1] - q[:, 0]) / (QUANTILE_LEVELS[1] - QUANTILE_LEVELS[0])
    hi_slope = (q[:, -1] - q[:, -2]) / (QUANTILE_LEVELS[-1] - QUANTILE_LEVELS[-2])
    q0 = q[:, 0] - lo_slope * QUANTILE_LEVELS[0]
    q1 = q[:, -1] + hi_slope * (1 - QUANTILE_LEVELS[-1])
    levels = np.concatenate([[0.0], QUANTILE_LEVELS, [1.0]])
    values = np.column_stack([q0, q, q1])
    return levels, values


def implied_mean(q: np.ndarray) -> np.ndarray:
    """Mean of the piecewise-linear distribution = integral of Q(u) du (trapezoid rule, exact)."""
    levels, values = _knots(np.atleast_2d(q))
    widths = np.diff(levels)
    return ((values[:, 1:] + values[:, :-1]) / 2 * widths).sum(axis=1)


def sample(q: np.ndarray, mean: np.ndarray | None, n_sims: int,
           rng: np.random.Generator) -> np.ndarray:
    """Draw (n_players, n_sims) independent outcomes."""
    return at_quantiles(q, mean, rng.random((np.atleast_2d(q).shape[0], n_sims)))


def at_quantiles(q: np.ndarray, mean: np.ndarray | None, u: np.ndarray) -> np.ndarray:
    """Points at quantile levels u, shape (n_players, n_sims). Rows of zeros for players with
    NaN projections."""
    q = np.atleast_2d(np.asarray(q, dtype=float))
    out = np.zeros(u.shape)
    ok = ~np.isnan(q).any(axis=1)
    if not ok.any():
        return out
    u = u[ok]
    levels, values = _knots(np.sort(q[ok], axis=1))
    # For each u find its segment, then interpolate linearly within it.
    idx = np.clip(np.searchsorted(levels, u, side="right") - 1, 0, len(levels) - 2)
    left_u, right_u = levels[idx], levels[idx + 1]
    left_v = np.take_along_axis(values, idx, axis=1)
    right_v = np.take_along_axis(values, idx + 1, axis=1)
    draws = left_v + (u - left_u) / (right_u - left_u) * (right_v - left_v)
    if mean is not None:
        m = np.asarray(mean, dtype=float)[ok]
        draws += (m - implied_mean(values[:, 1:-1]))[:, None]
    out[ok] = draws
    return out
