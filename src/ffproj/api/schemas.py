"""Pydantic request/response models (these also drive the OpenAPI docs at /docs)."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class Range(BaseModel):
    mean: float
    p10: float
    p50: float
    p90: float


class Projection(BaseModel):
    wind: int | None = None        # forecast in mph, outdoor games this week only
    player_id: str
    name: str | None
    position: str
    team: str | None
    opponent: str | None
    away: bool | None = None
    season: int
    week: int
    injury: str | None = None  # Sleeper's status at the last refresh ("Questionable"...)
    game: str | None = None    # "live" or "final" once his game has started
    mean: float
    quantiles: dict[str, float]  # "0.05" ... "0.95"


class RestPlayer(BaseModel):
    player_id: str
    name: str | None
    position: str
    team: str | None
    injury: str | None = None
    total: float
    per_game: float
    weeks: list[float | None]  # one per week in RestOfSeason.weeks; None = nothing to play


class RestOfSeason(BaseModel):
    season: int
    weeks: list[int]
    players: list[RestPlayer]


class GamePoints(BaseModel):
    season: int
    week: int
    opponent: str | None
    away: bool | None = None
    points: float


class PlayerInfo(BaseModel):
    player_id: str
    name: str | None
    position: str | None
    team: str | None
    age: float | None = None


class PlayerDetail(BaseModel):
    player: PlayerInfo | None = None  # None: projected, but no stats yet
    projection: Projection | None
    upcoming: list[Projection]
    recent: list[GamePoints]


class StatLine(BaseModel):
    """Box-score numbers; a player's position decides which are filled in."""
    completions: float | None = None
    attempts: float | None = None
    passing_yards: float | None = None
    passing_tds: float | None = None
    passing_interceptions: float | None = None
    carries: float | None = None
    rushing_yards: float | None = None
    rushing_tds: float | None = None
    targets: float | None = None
    receptions: float | None = None
    receiving_yards: float | None = None
    receiving_tds: float | None = None
    fg_made: float | None = None
    fg_att: float | None = None
    pat_made: float | None = None
    def_sacks: float | None = None
    def_interceptions: float | None = None
    def_points_allowed: float | None = None


class SeasonTotals(StatLine):
    season: int
    games: int
    points: float
    ppg: float


class GameLogRow(StatLine):
    week: int
    team: str | None
    opponent: str | None
    away: bool | None = None
    points: float
    ours: float | None = None      # projections made before the game (None: none stored)
    low: float | None = None       # our 80% range
    high: float | None = None
    sleeper: float | None = None
    espn: float | None = None


class PlayerStats(BaseModel):
    seasons: list[SeasonTotals]
    season: int
    games: list[GameLogRow]


class SourceError(BaseModel):
    mae: float
    rmse: float


class SourceErrors(BaseModel):
    ours: SourceError
    sleeper: SourceError
    espn: SourceError


class PositionErrors(SourceErrors):
    position: str
    games: int


class WeekErrors(SourceErrors):
    week: int
    games: int


class RightCalls(BaseModel):
    ours: float
    sleeper: float
    espn: float


class StartSitRecord(BaseModel):
    calls: int                     # close calls: same position and week, projections within 3
    right: RightCalls | None       # share where the higher projection scored more


class Accuracy(BaseModel):
    season: int
    scoring: str
    games: int
    overall: SourceErrors | None
    in_range: float | None         # share of results inside our 80% range
    start_sit: StartSitRecord
    by_position: list[PositionErrors]
    by_week: list[WeekErrors]


class DraftBoardPlayer(BaseModel):
    player_id: str
    sleeper_id: str | None         # to follow a draft on Sleeper
    name: str
    position: str
    team: str | None
    age: float | None
    adp: float
    points: float                  # projected season total
    low: float
    high: float
    last_points: float | None
    last_games: int | None


class DraftBoard(BaseModel):
    season: int
    updated: str
    players: list[DraftBoardPlayer]


class PlayerHit(BaseModel):
    player_id: str
    name: str
    position: str
    team: str | None


class StartSit(BaseModel):
    week: int
    a: Projection
    b: Projection
    p_a: float
    p_b: float
    a_range: Range
    b_range: Range
    margin: Range
    n_sims: int


class StartOption(BaseModel):
    projection: Projection
    p_top: float                   # chance he outscores all the others


class StartOptions(BaseModel):
    week: int
    players: list[StartOption]     # highest projection first
    n_sims: int


# "sleeper:<id>", "espn:<id>" or "demo"; omitted = the site's own league.
LEAGUE_KEY_DOC = "League key: sleeper:<id>, espn:<id> or demo (default: the site's league)"


class TradeRequest(BaseModel):
    league: str | None = Field(None, max_length=40, description=LEAGUE_KEY_DOC)
    team_a: str
    team_b: str
    a_gives: list[str] = Field(min_length=1)
    b_gives: list[str] = Field(min_length=1)
    n_sims: int = Field(default=5000, ge=500, le=20000)


class TradeSide(BaseModel):
    team_id: str
    name: str
    ros_points_before: float
    ros_points_after: float
    ros_points_delta: float
    playoff_prob_before: float
    playoff_prob_after: float
    playoff_prob_delta: float
    champion_prob_before: float | None = None
    champion_prob_after: float | None = None


class TradeResult(BaseModel):
    team_a: TradeSide
    team_b: TradeSide
    weeks: list[int]
    n_sims: int


class TeamOdds(BaseModel):
    team_id: str
    name: str
    wins: int
    losses: int
    ties: int
    points_for: float
    playoff_prob: float
    first_seed_prob: float
    expected_wins: float
    expected_seed: float
    ros_points_mean: float
    seed_dist: list[float]
    finals_prob: float | None = None
    champion_prob: float | None = None


class BracketGame(BaseModel):
    round: int
    weeks: list[int]
    team_a: str | None             # None: still to be decided
    team_b: str | None
    p_a: float | None              # chance team A wins, once both sides are known
    score_a: float | None = None   # real points (finished rounds)
    score_b: float | None = None
    final: bool = False


class PlayoffOdds(BaseModel):
    league: str
    season: int
    weeks_remaining: list[int]
    playoff_teams: int
    tiebreaker: str
    n_sims: int
    playoff_weeks: list[int] = []
    median_game: bool = False   # every team also plays the league median each week
    divisions: int = 0          # division winners get the top seeds (0 = no divisions)
    reseed: bool = False        # playoff bracket re-seeds each round
    current_week: int = 0
    season_over: bool = False   # the league's last game has been played
    not_started: bool = False      # nobody drafted yet, or no projections for the season
    bracket: list[BracketGame] = []
    teams: list[TeamOdds]


class Swing(BaseModel):
    """A team's win chance if a player has a bad day (his lowest quarter of simulated scores)
    or a good one (his highest quarter)."""
    bad: float
    good: float
    bad_points: float              # a bad day is this many points or fewer
    good_points: float             # a good one is this many or more


class MatchupPlayer(BaseModel):
    slot: str
    player_id: str | None          # None: empty slot, or a player we can't match
    name: str | None = None
    position: str | None = None
    team: str | None = None
    opponent: str | None = None
    away: bool | None = None
    injury: str | None = None
    projected: float               # expected final points
    points: float | None = None    # points so far, once the player's game has started
    left: float | None = None      # share of the game still to play; None = not playing
    swing: Swing | None = None     # None once his game is over


class MatchupSide(BaseModel):
    team_id: str
    name: str
    lineup_set: bool               # False: no lineup from the platform, so our best guess
    points: float                  # so far
    projected: float               # expected final score
    low: float                     # 80% of simulated finals land between low and high
    high: float
    win_prob: float
    players: list[MatchupPlayer]


class MatchupGame(BaseModel):
    a: MatchupSide
    b: MatchupSide


class Matchups(BaseModel):
    league: str
    week: int
    playoffs: bool
    season_over: bool
    not_started: bool = False      # nobody drafted yet, or no projections for the season
    live: bool                     # an NFL game is being played right now
    has_live_points: bool          # the platform gives points during games (Sleeper)
    games: list[MatchupGame]


class ReviewWeek(BaseModel):
    week: int
    points: float
    opponent: str | None           # team id; None = no game
    opponent_points: float | None
    result: float | None           # 1 win, 0.5 tie, 0 loss
    all_play: float | None         # share of the other teams this score would have beaten
    started: float | None          # points from the lineup the manager set (None: unknown)
    best: float | None             # ... from the best possible lineup, in hindsight
    ours: float | None             # ... from the lineup our projections would have picked
    win_prob: float | None         # our chance of winning, before kickoff


class ReviewTeam(BaseModel):
    team_id: str
    name: str
    wins: int
    losses: int
    ties: int
    points: float
    expected_wins: float           # wins against an average opponent each week
    luck: float                    # wins minus expected wins
    lineup_weeks: int              # weeks behind the next three totals (0: no lineups known)
    started: float
    best: float
    ours: float
    weeks: list[ReviewWeek]


class ReviewChances(BaseModel):
    """How often the team we favored won."""
    games: int
    favorite_chance: float         # average chance we gave the favorite
    favorite_won: float
    brier: float                   # mean squared error; always saying 50% scores 0.25


class SeasonReview(BaseModel):
    league: str
    season: int
    chances: ReviewChances | None
    teams: list[ReviewTeam]        # best record first; empty before week 1 is over


class RosterPlayer(BaseModel):
    player_id: str
    name: str | None
    position: str | None
    team: str | None
    next_week_mean: float | None
    out_this_week: bool
    game: str | None = None        # "live" or "final" once this week's game has started


class LeagueTeam(BaseModel):
    team_id: str
    name: str
    owner: str | None = None       # manager's display name
    owner_id: str | None = None    # platform user id (to find "my team" after connecting)
    wins: int
    losses: int
    ties: int
    points_for: float
    roster: list[RosterPlayer]


class LeagueInfo(BaseModel):
    key: str                       # e.g. "sleeper:1402335382120476672"
    platform: str                  # sleeper | espn | demo
    scoring_format: str            # ppr | half | std: which projections this league uses
    scoring_label: str             # "full PPR", "half PPR", "standard"
    name: str
    season: int
    current_week: int
    regular_season_weeks: int
    playoff_teams: int
    slots: dict[str, int]
    teams: list[LeagueTeam]
    unmatched_players: list[dict]
    notes: list[str] = []
    bench_slots: int | None = None
    season_over: bool = False
    not_started: bool = False      # nobody drafted yet, or no projections for the season
    trades_open: bool = True


class OwnerTeam(BaseModel):
    team_id: str
    name: str
    owner: str | None = None
    owner_id: str | None = None


class Owners(BaseModel):
    """Who rosters whom, for labelling players across the app."""
    league: str
    key: str
    platform: str                 # sleeper | espn | demo
    scoring_format: str           # ppr | half | std
    my_team_id: str | None        # the team MY_TEAM names (first team if unset)
    teams: list[OwnerTeam]
    owners: dict[str, str]        # player_id -> team_id (free agents are absent)


class Meta(BaseModel):
    season: int
    next_week: int
    model_version: str | None
    projections_updated: str | None
    league_configured: bool
    default_league: str | None = None   # the site's own league key, if one is configured
    scoring_formats: list[str] = []     # formats with stored projections (ppr, half, std)


# --------------------------------------------------------------------------- advisor
class AdvisorPlayer(BaseModel):
    player_id: str
    name: str
    position: str
    team: str | None = None
    injury_status: str | None = None
    proj: float | None = None          # projection for the week in question, if any
    opponent: str | None = None
    away: bool | None = None
    note: str | None = None            # why there's no projection (bye, Out, ...)


class TeamRef(BaseModel):
    team_id: str
    name: str
    owner: str | None = None


class LineupSlot(BaseModel):
    slot: str
    player: AdvisorPlayer | None


class Swap(BaseModel):
    start: AdvisorPlayer
    bench: AdvisorPlayer | None
    slot: str
    gain: float
    win_prob_after: float | None


class StartSitAdvice(BaseModel):
    week: int
    opponent: TeamRef | None
    current: list[LineupSlot]
    best: list[LineupSlot]
    swaps: list[Swap]
    projected_current: float | None
    projected_best: float
    win_prob_current: float | None
    win_prob_best: float | None
    alerts: list[str]


class WeekPoints(BaseModel):
    week: int
    add: float | None
    drop: float | None
    played: bool = False


class WaiverAdvice(BaseModel):
    add: AdvisorPlayer
    add_ros_points: float
    drop: AdvisorPlayer | None
    move_to_ir: AdvisorPlayer | None
    uses_open_spot: bool
    points_gain: float
    playoff_prob_before: float | None
    playoff_prob_after: float | None
    playoff_prob_delta: float | None
    champion_prob_before: float | None
    champion_prob_after: float | None
    champion_prob_delta: float | None
    weekly: list[WeekPoints]


class StreamAdvice(BaseModel):
    position: str
    add: AdvisorPlayer
    current: AdvisorPlayer | None
    drop: AdvisorPlayer | None
    move_to_ir: AdvisorPlayer | None
    uses_open_spot: bool
    week_gain: float
    points_gain: float
    champion_prob_delta: float | None
    playoff_prob_delta: float | None


class PlayerForm(BaseModel):
    ppg: float
    games: int
    season: int
    last_week: int


class StashAdvice(BaseModel):
    player: AdvisorPlayer
    status: str | None
    body_part: str | None
    notes: str | None
    form: PlayerForm | None
    projection_source: str
    playoff_ppg_if_healthy: float
    drop_when_activated: AdvisorPlayer
    champion_prob_before: float | None
    champion_prob_if_returns: float | None
    champion_prob_delta_if_returns: float | None
    points_gain_if_returns: float
    assumption: str


class MoveToIR(BaseModel):
    player: AdvisorPlayer
    status: str | None
    reason: str


class IRAdvice(BaseModel):
    open_slots: int
    move_to_ir: list[MoveToIR]
    stashes: list[StashAdvice]


class TradeImpact(BaseModel):
    sim_points_delta: float
    playoff_prob_before: float | None
    playoff_prob_after: float | None
    playoff_prob_delta: float | None
    champion_prob_before: float | None
    champion_prob_after: float | None
    champion_prob_delta: float | None


class TradeMove(BaseModel):
    model_config = ConfigDict(populate_by_name=True)
    player: AdvisorPlayer
    from_team: TeamRef = Field(alias="from")
    to: TeamRef


class TwoTeamTrade(BaseModel):
    kind: str
    partner: TeamRef
    give: list[AdvisorPlayer]
    get: list[AdvisorPlayer]
    partner_drops: list[AdvisorPlayer]
    me: TradeImpact
    them: TradeImpact
    win_win: bool
    message: str


class ThreeWayTrade(BaseModel):
    kind: str
    teams: list[TeamRef]
    moves: list[TradeMove]
    give: list[AdvisorPlayer]
    get: list[AdvisorPlayer]
    me: TradeImpact
    others: dict[str, TradeImpact]
    win_win: bool
    message: str


class TradeAdvice(BaseModel):
    open: bool
    deadline: int | None
    closed_note: str | None = None  # why trading is closed
    two_team: list[TwoTeamTrade]
    three_way: list[ThreeWayTrade]


class AdvisorOdds(BaseModel):
    playoff_prob: float | None
    champion_prob: float | None
    sim_points: float | None


class RosterStatus(BaseModel):
    active: int
    max_active: int | None
    open_spots: int | None
    ir_slots: int
    open_ir_slots: int


class AdvisorReport(BaseModel):
    team: TeamRef
    best_ball: bool = False  # nobody sets lineups, so there's no start/sit advice
    season: int
    week: int
    weeks: list[int]
    season_over: bool = False      # nothing left to advise on
    not_started: bool = False      # nobody drafted yet, or no projections for the season
    n_sims: int
    seed: int
    odds: AdvisorOdds
    roster: RosterStatus
    start_sit: StartSitAdvice
    waivers: list[WaiverAdvice]
    streaming: list[StreamAdvice]
    ir: IRAdvice
    trades: TradeAdvice
    notes: list[str]
    projection_version: str | None = None
    scoring_format: str | None = None  # which projections (ppr | half | std) it used
    generated_at: str | None = None
    seconds: float | None = None       # time it took to compute (before caching)


class AdvisorTeams(BaseModel):
    default_team_id: str
    teams: list[TeamRef]


class ChatTurn(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(max_length=4000)


class ChatRequest(BaseModel):
    league: str | None = Field(None, max_length=40, description=LEAGUE_KEY_DOC)
    team_id: str
    message: str = Field(min_length=1, max_length=1000)
    history: list[ChatTurn] = Field(default_factory=list, max_length=20)


class ToolUse(BaseModel):
    name: str
    args: dict


class ChatResponse(BaseModel):
    reply: str
    tools_used: list[ToolUse]
    provider: str
    model: str


# --------------------------------------------------------------------------- connect
class SleeperUser(BaseModel):
    user_id: str
    display_name: str


class ConnectLeague(BaseModel):
    key: str
    league_id: str
    name: str
    season: int
    teams: int
    status: str | None = None
    scoring_format: str


class SleeperLeagues(BaseModel):
    """A Sleeper user's NFL leagues, so the UI can offer them before loading one."""
    user: SleeperUser
    season: int
    leagues: list[ConnectLeague]
