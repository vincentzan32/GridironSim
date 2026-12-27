"""Platform-agnostic league model. Sleeper/ESPN loaders (ffproj.ingest.league) build these."""

from dataclasses import dataclass, field

# Default starting lineup: 1 QB, 2 RB, 2 WR, 1 TE, 1 FLEX (RB/WR/TE), 1 K, 1 DST.
DEFAULT_SLOTS = {"QB": 1, "RB": 2, "WR": 2, "TE": 1, "FLEX": 1, "K": 1, "DEF": 1}

# Slot -> eligible positions.
SLOT_ELIGIBILITY = {
    "QB": {"QB"}, "RB": {"RB"}, "WR": {"WR"}, "TE": {"TE"},
    "FLEX": {"RB", "WR", "TE"}, "WRRB_FLEX": {"RB", "WR"}, "REC_FLEX": {"WR", "TE"},
    "SUPER_FLEX": {"QB", "RB", "WR", "TE"},
    "K": {"K"}, "DEF": {"DEF"},
}


@dataclass
class Team:
    team_id: str
    name: str
    player_ids: list[str]           # rostered players we can project (DEF ids are team codes)
    wins: int = 0
    losses: int = 0
    ties: int = 0
    points_for: float = 0.0
    owner: str = ""                 # platform display name of the manager
    owner_id: str = ""              # platform user id of the manager (to find "my" team)
    # Current lineup as set on the platform, one entry per starting slot in
    # League.starter_slots order (None = empty slot or a player we can't match).
    starters: list = field(default_factory=list)
    reserve: list = field(default_factory=list)  # players in IR slots (subset of player_ids)
    # Players counting against the active-roster limit (bench + starters, excluding IR and
    # taxi), including ones we can't match. None if the platform didn't say.
    roster_size: int | None = None
    division: str | None = None     # None if the league has no divisions


@dataclass
class Matchup:
    week: int
    team_a: str
    team_b: str


@dataclass
class League:
    name: str
    season: int
    current_week: int               # first fantasy week not yet completed
    regular_season_weeks: int       # last week of the fantasy regular season
    playoff_teams: int
    teams: list[Team]
    schedule: list[Matchup]         # full regular-season schedule (past weeks are ignored)
    slots: dict = field(default_factory=lambda: dict(DEFAULT_SLOTS))
    tiebreaker: str = "points_for"  # "points_for" or "head_to_head"
    # Players ruled out (OUT / IR) for the current week only; later weeks assume they play.
    unavailable_now: set = field(default_factory=set)
    notes: list = field(default_factory=list)  # warnings, e.g. non-standard scoring
    # Every fantasy playoff week, in order (empty = don't simulate the bracket).
    playoff_weeks: list = field(default_factory=list)
    # Weeks in each bracket round, e.g. [[15], [16, 17]] for a two-week final. Empty means
    # one week per round (each entry of playoff_weeks is a round). See `bracket_rounds`.
    playoff_rounds: list = field(default_factory=list)
    # Bracket pairings: False = fixed bracket (seed 1 meets the 4v5 winner), True = re-seed
    # every round (best remaining seed meets the worst).
    reseed: bool = False
    # "Median" scoring: each regular-season week every team also plays the league median,
    # an extra win for a top-half score.
    median_game: bool = False
    # Best ball: nobody sets a lineup; each week counts a team's best one after the games.
    best_ball: bool = False
    pickups_off: bool = False   # leagues can turn off adding free agents, or trading
    trades_off: bool = False
    # {team_id: seed} once the playoffs have started, if the platform says.
    playoff_seeds: dict = field(default_factory=dict)
    # Real scores for completed playoff weeks: {(team_id, week): points}.
    actual_scores: dict = field(default_factory=dict)
    # Points so far in the current week, {player_id: points} (Sleeper; empty if unknown).
    live_points: dict = field(default_factory=dict)
    # Roster rules (Sleeper). starter_slots keeps the platform's slot order.
    starter_slots: list = field(default_factory=list)
    bench_slots: int | None = None
    ir_slots: int = 0
    ir_rules: dict = field(default_factory=dict)  # e.g. {"reserve_allow_out": 1}
    # Finished regular-season games, when the platform sends them with the league (ESPN):
    # simulate.season.TeamWeek without lineups. Sleeper's are fetched when asked for.
    results: list = field(default_factory=list)
    trade_deadline: int | None = None   # last week trades are processed (None = unknown)
    # Which league this is ("sleeper:<id>", "espn:<id>", "demo") and the projection format
    # it uses ("ppr", "half", "std"; see config.SCORING_FORMATS).
    key: str = ""
    platform_id: str = ""  # its id there: next season's league, once a Sleeper one is renewed
    scoring_format: str = "ppr"

    @property
    def max_active(self) -> int | None:
        """Most players a team may hold outside IR (starters + bench)."""
        if self.bench_slots is None:
            return None
        return sum(self.slots.values()) + self.bench_slots

    @property
    def trades_open(self) -> bool:
        return not self.over and not self.trades_off and (
            self.trade_deadline is None
            or self.current_week <= self.trade_deadline)

    def trades_note(self) -> str | None:
        """Why the league can't trade now, or None if it can."""
        if self.trades_open:
            return None
        if self.trades_off:
            return "Trades are turned off in this league."
        return f"The trade deadline (week {self.trade_deadline}) has passed."

    def not_started(self, projected_season: int | None) -> bool:
        """Too early to simulate: nobody has been drafted, or our projections are still for an
        earlier season. (Every game would be 0-0, and the first team would win every tie.)"""
        return (not any(t.player_ids for t in self.teams)
                or bool(projected_season) and self.season > projected_season)

    @property
    def divisions(self) -> int:
        return len({t.division for t in self.teams} - {None})

    @property
    def over(self) -> bool:
        """The league's last game has been played."""
        return self.current_week > max([self.regular_season_weeks, *self.playoff_weeks])

    @property
    def bracket_rounds(self) -> list[list[int]]:
        """Weeks per bracket round: playoff_rounds, or one week per round."""
        return self.playoff_rounds or [[w] for w in self.playoff_weeks]

    def team(self, team_id: str) -> Team:
        return next(t for t in self.teams if t.team_id == team_id)

    @property
    def remaining_weeks(self) -> list[int]:
        """Regular-season weeks still to play."""
        return list(range(self.current_week, self.regular_season_weeks + 1))

    @property
    def sim_weeks(self) -> list[int]:
        """Every week the simulator needs scores for: remaining regular season + playoffs
        not yet completed."""
        done = {w for (_, w) in self.actual_scores}
        po = [w for w in self.playoff_weeks if w >= self.current_week and w not in done]
        return self.remaining_weeks + [w for w in po if w not in self.remaining_weeks]
