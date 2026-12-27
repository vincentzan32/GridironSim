"""Random numbers behind each simulated game: seeded per player, and correlated in-game.

A player's luck in a week is a uniform number u: 0.5 is a typical game for that player, 0.95 a
great one. `distributions.at_quantiles` turns it into points.

* Common random numbers. u is seeded by (seed, player, week), so a player's luck is the same in
  every scenario, whoever else is being simulated.
* Teammates and opponents. A quarterback's good game is mostly the receivers' good game, and a
  defense does well when the other offense doesn't. So a QB's luck is a weighted sum of the
  luck of the players he throws to plus some of his own, and a defense's of the opposing QB's
  and top back's. This is a Gaussian copula written as a regression: it moves players together
  without changing any single player's range.

The weights come from regressing how far each QB and defense landed above or below its
projection on the same for the players listed (scripts/correlation.py; reports/correlation.md).
Receivers on one team turned out unrelated to each other, so they stay independent.

* A player's own weeks. When we're wrong about a player, we tend to stay wrong: his role has
  changed, or he is better than we think. So a small part of his luck (LASTING) is the same in
  every week. One week's range is unchanged; the range of his season total gets wider.
"""

import zlib
from statistics import NormalDist

import numpy as np
import pandas as pd

# {role: weight} by whose luck it is. "WR1" is the team's top-projected receiver that week.
QB_WEIGHTS = {"WR1": 0.33, "WR2": 0.30, "WR3": 0.19, "TE1": 0.21, "RB1": 0.11}
DEF_WEIGHTS = {"QB1": -0.38, "RB1": -0.22}  # the opposing offense

# Correlation between one player's luck in any two weeks (scripts/season_check.py).
LASTING = 0.12
ALL_SEASON = 99  # the "week" that seeds a player's season-long luck

# Tables for converting between uniform and normal numbers (scipy is too big for the API).
_Z = np.linspace(-4.5, 4.5, 1801)
_PHI = np.array([NormalDist().cdf(z) for z in _Z])


def player_seed(seed: int, player_id: str, week: int) -> list[int]:
    """Per-player, per-week seed material. crc32 is stable across runs (hash() isn't)."""
    return [seed, zlib.crc32(player_id.encode()), int(week)]


def links(week_proj: pd.DataFrame | None) -> dict[str, dict[str, float]]:
    """{player: {player his luck depends on: weight}} for the QBs and defenses of one week.

    Only a team's top-projected QB is linked: a backup plays when the starter doesn't.
    Projections without team and opponent columns give no links (everyone independent).
    """
    if week_proj is None or week_proj.empty or not {"team", "opponent"} <= set(week_proj):
        return {}
    p = week_proj.assign(position=week_proj["position"].astype(str))
    p = p[p["team"].notna()].sort_values("mean", ascending=False, kind="stable")
    rank = p.groupby(["team", "position"]).cumcount() + 1
    who = {(t, f"{pos}{r}"): pid for pid, t, pos, r in
           zip(p.index, p["team"], p["position"], rank, strict=True)}
    opponent = dict(zip(p["team"], p["opponent"], strict=True))
    out = {}
    for (team, role), pid in who.items():
        weights, side = ((QB_WEIGHTS, team) if role == "QB1" else
                         (DEF_WEIGHTS, opponent.get(team)) if role == "DEF1" else ({}, None))
        found = {who[(side, r)]: w for r, w in weights.items() if (side, r) in who}
        if found:
            out[pid] = found
    return out


class Noise:
    """Uniform numbers for (player, week), cached so linked players share them."""

    def __init__(self, book: dict[int, pd.DataFrame], n_sims: int, seed: int = 0):
        self.book, self.n_sims, self.seed = book, n_sims, seed
        self._links: dict[int, dict] = {}
        self._u: dict[tuple[str, int], np.ndarray] = {}
        self._season: dict[str, np.ndarray] = {}  # normal scale

    def __call__(self, player_id: str, week: int) -> np.ndarray:
        key = (player_id, week)
        if key not in self._u:
            if week not in self._links:
                self._links[week] = links(self.book.get(week))
            u = self._lasting(player_id, week)
            parents = self._links[week].get(player_id)
            if parents:
                own = np.sqrt(1 - self._explained(parents, week))
                z = own * np.interp(u, _PHI, _Z)
                for pid, w in parents.items():
                    z += w * np.interp(self(pid, week), _PHI, _Z)
                u = np.interp(z, _Z, _PHI)
            self._u[key] = u
        return self._u[key]

    def _lasting(self, player_id: str, week: int) -> np.ndarray:
        """His luck this week: partly his season's (the same draw every week), mostly new."""
        def z(w: int) -> np.ndarray:
            rng = np.random.default_rng(player_seed(self.seed, player_id, w))
            return np.interp(rng.random(self.n_sims), _PHI, _Z)
        if player_id not in self._season:
            self._season[player_id] = z(ALL_SEASON)
        return np.interp(np.sqrt(LASTING) * self._season[player_id]
                         + np.sqrt(1 - LASTING) * z(week), _Z, _PHI)

    def _explained(self, parents: dict[str, float], week: int) -> float:
        """Variance of the weighted sum of the parents' luck, so the total stays 1. Parents
        are independent, except a QB with his own top back (a defense's two parents)."""
        var = sum(w * w for w in parents.values())
        for a, wa in parents.items():
            var += sum(2 * wa * parents[b] * w for b, w in
                       self._links[week].get(a, {}).items() if b in parents)
        return var
