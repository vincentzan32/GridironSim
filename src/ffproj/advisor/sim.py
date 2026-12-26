"""Scenario simulation for the advisor: many roster changes, one set of random numbers.

The advisor compares dozens of "what if" rosters (add this free agent, make this trade).
`Evaluator` makes that cheap and fair:

* Common random numbers. Each player's simulated outcomes are drawn from a generator
  seeded by (seed, player, week), so a player scores exactly the same in every scenario,
  and adding a free agent to the pool doesn't shift anyone else's draws. Differences between
  scenarios come from the roster change, not from simulation noise.
* Caching. A team's simulated scores depend only on its roster, so they're cached by the
  set of player ids; a trade re-scores just the teams it touches.
* `season_odds` (the same standings/bracket code as the Playoff Odds page) turns team
  scores into playoff and title odds.
"""

import zlib

import numpy as np
import pandas as pd

from ffproj.simulate.distributions import sample
from ffproj.simulate.engine import QCOLS, lineup_from_lookup, season_odds, week_lookup
from ffproj.simulate.league import League


def player_seed(seed: int, player_id: str, week: int) -> list[int]:
    """Per-player, per-week seed material. crc32 is stable across runs (hash() isn't)."""
    return [seed, zlib.crc32(player_id.encode()), week]


class Evaluator:
    def __init__(self, league: League, book: dict[int, pd.DataFrame], n_sims: int = 20000,
                 seed: int = 0):
        self.league = league
        self.book = book
        self.n_sims = n_sims
        self.seed = seed
        self.weeks = list(league.sim_weeks)
        self.lookups = {w: week_lookup(book[w]) if w in book else {} for w in self.weeks}
        self.base = {t.team_id: list(t.player_ids) for t in league.teams}
        self._draws: dict[tuple[str, int], np.ndarray] = {}
        self._scores: dict[frozenset, np.ndarray] = {}
        self._odds: dict[tuple, pd.DataFrame] = {}

    # ------------------------------------------------------------------ building blocks
    def draw(self, player_id: str, week: int) -> np.ndarray:
        """Simulated points for one player-week (zeros if he has no projection)."""
        key = (player_id, week)
        if key not in self._draws:
            proj = self.book.get(week)
            if proj is None or player_id not in proj.index:
                self._draws[key] = np.zeros(self.n_sims)
            else:
                row = proj.loc[player_id]
                rng = np.random.default_rng(player_seed(self.seed, player_id, week))
                q = row[QCOLS].to_numpy(dtype=float)[None, :]
                self._draws[key] = sample(q, np.array([float(row["mean"])]), self.n_sims,
                                          rng)[0]
        return self._draws[key]

    def lineup(self, roster: list[str], week: int) -> list[str]:
        return lineup_from_lookup(roster, self.lookups.get(week, {}), self.league.slots)

    def expected_points(self, roster: list[str], weeks: list[int] | None = None,
                        weights: dict[int, float] | None = None) -> float:
        """Sum of projected means of the best lineup each week (optionally weighted by
        week): the fast screen used to shortlist candidates before simulating them."""
        total = 0.0
        for w in weeks or self.weeks:
            lk = self.lookups.get(w, {})
            wt = 1.0 if weights is None else weights.get(w, 1.0)
            if wt:
                total += wt * sum(lk[p][1] for p in self.lineup(roster, w))
        return total

    def screen_weights(self, team_id: str) -> dict[int, float]:
        """How much each remaining week can matter to a team, from the baseline simulation.

        A playoff week counts in proportion to the chance the team plays a game that week
        (zero for a first-round bye or once it's likely out). A regular-season week counts
        in proportion to how unsettled its final seed is (1 - the chance of its most likely
        seed), with a floor so a settled seed still breaks ties. Used only to screen
        candidates; the final numbers always come from the full simulation.
        """
        row = self.odds().loc[team_id]
        unsettled = max(0.1, 1.0 - max(row["seed_dist"]))
        plays = row.get("round_play_prob")
        po = {w: plays[r] for r, weeks in enumerate(self.league.bracket_rounds)
              for w in weeks if isinstance(plays, list) and r < len(plays)}
        reg = set(self.league.remaining_weeks)
        return {w: unsettled if w in reg else po.get(w, 1.0) for w in self.weeks}

    def lineup_scores(self, starters: list[str], week: int) -> np.ndarray:
        out = np.zeros(self.n_sims)
        for pid in starters:
            out = out + self.draw(pid, week)
        return out

    def scores(self, roster: list[str]) -> np.ndarray:
        """Simulated points of a roster's best lineup: array (len(weeks), n_sims)."""
        key = frozenset(roster)
        if key not in self._scores:
            self._scores[key] = np.array(
                [self.lineup_scores(self.lineup(roster, w), w) for w in self.weeks]
            ).reshape(len(self.weeks), self.n_sims)
        return self._scores[key]

    def with_projections(self, extra: dict[int, pd.DataFrame]) -> "Evaluator":
        """A copy whose book also has `extra` rows (e.g. an injured player "if he returns").

        Draws and team scores that don't involve those players carry over, so the copy's
        baseline is identical to this one's and nothing is recomputed.
        """
        changed = set().union(*(set(df.index) for df in extra.values())) if extra else set()
        book = {}
        for w in sorted(set(self.book) | set(extra)):
            parts = [df for df in (self.book.get(w), extra.get(w)) if df is not None]
            base = parts[0][~parts[0].index.isin(changed)]
            book[w] = pd.concat([base, *parts[1:]]) if len(parts) > 1 else base
        ev = Evaluator(self.league, book, self.n_sims, self.seed)
        ev._draws = {k: v for k, v in self._draws.items() if k[0] not in changed}
        ev._scores = {k: v for k, v in self._scores.items() if not (k & changed)}
        ev._odds = {k: v for k, v in self._odds.items()
                    if not any(r & changed for _, r in k)}
        return ev

    # ------------------------------------------------------------------ odds
    def odds(self, rosters: dict[str, list[str]] | None = None) -> pd.DataFrame:
        """season_odds for a full set of rosters (default: the current ones), by team_id."""
        rosters = rosters or self.base
        key = tuple(sorted((t, frozenset(r)) for t, r in rosters.items()))
        if key not in self._odds:
            scores = {t: self.scores(r) for t, r in rosters.items()}
            odds = season_odds(self.league, scores)
            df = odds.set_index("team_id")
            df.attrs["bracket"] = odds.attrs["bracket"]
            df["sim_points"] = [float(scores[t].sum(axis=0).mean()) for t in df.index]
            self._odds[key] = df
        return self._odds[key]

    def compare(self, changes: dict[str, list[str]], teams: list[str] | None = None) -> dict:
        """Before/after for the teams in `changes` (or `teams`): new rosters for some teams,
        everyone else unchanged.

        Per team: sim_points (expected points over every remaining week, playoffs
        included), playoff_prob and champion_prob, each with _before, _after and _delta.
        """
        after = {**self.base, **changes}
        b, a = self.odds(), self.odds(after)
        out = {}
        for t in teams or sorted(changes):
            row = {"team_id": t, "name": b.at[t, "name"]}
            for col in ("sim_points", "playoff_prob", "champion_prob"):
                before, now = _num(b.at[t, col]), _num(a.at[t, col])
                row[f"{col}_before"], row[f"{col}_after"] = before, now
                row[f"{col}_delta"] = None if before is None or now is None else now - before
            out[t] = row
        return out

    def win_prob(self, mine: list[str], theirs: list[str], week: int) -> float:
        """P(lineup `mine` outscores lineup `theirs` in `week`); ties count half."""
        a, b = self.lineup_scores(mine, week), self.lineup_scores(theirs, week)
        return float(np.mean(a > b) + 0.5 * np.mean(a == b))


def _num(v):
    return None if v is None or pd.isna(v) else float(v)
