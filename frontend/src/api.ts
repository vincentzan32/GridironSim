// Typed client for the FastAPI backend. Types mirror src/ffproj/api/schemas.py.

const BASE = import.meta.env.VITE_API_URL || '/api'

export type Quantiles = Record<'0.05' | '0.10' | '0.25' | '0.50' | '0.75' | '0.90' | '0.95', number>

export interface RestOfSeason {
  season: number
  weeks: number[]
  /** `weeks` lines up with the list above; null = nothing left to play that week. */
  players: {
    player_id: string; name: string | null; position: string; team: string | null
    injury: string | null; total: number; per_game: number; weeks: (number | null)[]
  }[]
}

export interface Projection {
  player_id: string
  name: string | null
  position: string
  team: string | null
  opponent: string | null
  away?: boolean | null
  season: number
  week: number
  injury: string | null
  game: 'live' | 'final' | null // once his game has started
  wind: number | null // forecast in mph; outdoor games in the coming week
  mean: number
  quantiles: Quantiles
}

export interface GamePoints { season: number; week: number; opponent: string | null; away?: boolean | null; points: number }
export interface PlayerInfo { player_id: string; name: string | null; position: string | null; team: string | null; age: number | null }
export interface PlayerDetail { player: PlayerInfo | null; projection: Projection | null; upcoming: Projection[]; recent: GamePoints[] }
export interface PlayerHit { player_id: string; name: string; position: string; team: string | null }

/** Box-score numbers; which are filled in depends on the position. */
export type StatLine = Partial<Record<
  'completions' | 'attempts' | 'passing_yards' | 'passing_tds' | 'passing_interceptions' | 'carries' | 'rushing_yards'
  | 'rushing_tds' | 'targets' | 'receptions' | 'receiving_yards' | 'receiving_tds' | 'fg_made' | 'fg_att' | 'pat_made'
  | 'def_sacks' | 'def_interceptions' | 'def_points_allowed', number | null>>
export type SeasonTotals = StatLine & { season: number; games: number; points: number; ppg: number }
export type GameLogRow = StatLine & {
  week: number
  team: string | null
  opponent: string | null
  away?: boolean | null
  points: number
  ours: number | null // projections made before the game; null when none is stored
  low: number | null
  high: number | null
  sleeper: number | null
  espn: number | null
}
export interface PlayerStats { seasons: SeasonTotals[]; season: number; games: GameLogRow[] }

export type Source = 'ours' | 'sleeper' | 'espn'
export type SourceErrors = Record<Source, { mae: number; rmse: number }>
export interface Accuracy {
  season: number
  scoring: Scoring
  games: number
  overall: SourceErrors | null
  in_range: number | null
  start_sit: { calls: number; right: Record<Source, number> | null }
  by_position: (SourceErrors & { position: string; games: number })[]
  by_week: (SourceErrors & { week: number; games: number })[]
}

export interface DraftBoardPlayer {
  player_id: string
  sleeper_id: string | null
  name: string
  position: string
  team: string | null
  age: number | null
  adp: number
  points: number
  low: number
  high: number
  last_points: number | null
  last_games: number | null
}
export interface DraftBoard { season: number; updated: string; players: DraftBoardPlayer[] }

export interface Range { mean: number; p10: number; p50: number; p90: number }

export interface StartOptions {
  week: number
  players: { projection: Projection; p_top: number }[]
  n_sims: number
}
export interface StartSit {
  week: number
  a: Projection
  b: Projection
  p_a: number
  p_b: number
  a_range: Range
  b_range: Range
  margin: Range
  n_sims: number
}

export interface RosterPlayer {
  player_id: string
  name: string | null
  position: string | null
  team: string | null
  next_week_mean: number | null
  out_this_week: boolean
  game: 'live' | 'final' | null // his game this week, once it has kicked off
}

export interface LeagueTeam {
  team_id: string
  name: string
  owner: string | null
  owner_id: string | null
  wins: number
  losses: number
  ties: number
  points_for: number
  roster: RosterPlayer[]
}

/** ppr, half or std, plus a league's own rules if it has any: "ppr~pass_td:2". */
export type Scoring = string

export interface LeagueInfo {
  key: string
  platform: string
  scoring_format: Scoring
  scoring_label: string
  name: string
  season: number
  current_week: number
  regular_season_weeks: number
  playoff_teams: number
  slots: Record<string, number>
  bench_slots: number | null
  season_over: boolean
  not_started: boolean // nobody drafted yet, or no projections for the season
  trades_open: boolean
  teams: LeagueTeam[]
  unmatched_players: Record<string, string>[]
  notes: string[]
}

export interface TeamOdds {
  team_id: string
  name: string
  wins: number
  losses: number
  ties: number
  points_for: number
  playoff_prob: number
  first_seed_prob: number
  expected_wins: number
  expected_seed: number
  ros_points_mean: number
  seed_dist: number[]
  finals_prob: number | null
  champion_prob: number | null
}

export interface BracketGame {
  round: number
  weeks: number[]
  team_a: string | null // null: still to be decided
  team_b: string | null
  p_a: number | null
  score_a: number | null
  score_b: number | null
  final: boolean
}

export interface MatchupPlayer {
  slot: string
  player_id: string | null // null: empty slot
  name: string | null
  position: string | null
  team: string | null
  opponent: string | null
  away?: boolean | null
  injury: string | null
  projected: number // expected final points
  points: number | null // so far, once the game has started
  left: number | null // share of the game still to play; null: not playing
  swing?: Swing | null
}

export interface Swing {
  bad: number // his team's win chance if he scores bad_points or fewer
  good: number // ... if he scores good_points or more
  bad_points: number
  good_points: number
}

export interface MatchupSide {
  team_id: string
  name: string
  lineup_set: boolean
  points: number
  projected: number
  low: number
  high: number
  win_prob: number
  players: MatchupPlayer[]
}

export interface Matchups {
  league: string
  week: number
  playoffs: boolean
  season_over: boolean
  not_started: boolean // nobody drafted yet, or no projections for the season
  live: boolean
  has_live_points: boolean
  games: { a: MatchupSide; b: MatchupSide }[]
}

export interface ReviewWeek {
  week: number
  points: number
  opponent: string | null // team id; null: no game
  opponent_points: number | null
  result: number | null // 1 win, 0.5 tie, 0 loss
  all_play: number | null // share of the other teams this score would have beaten
  started: number | null // points from the lineup the manager set; null: unknown (ESPN)
  best: number | null
  ours: number | null
  win_prob: number | null
}

export interface ReviewTeam {
  team_id: string
  name: string
  wins: number
  losses: number
  ties: number
  points: number
  expected_wins: number
  luck: number
  lineup_weeks: number // weeks behind started / best / ours; 0: lineups unknown
  started: number
  best: number
  ours: number
  weeks: ReviewWeek[]
}

export interface SeasonReview {
  league: string
  season: number
  chances: { games: number; favorite_chance: number; favorite_won: number; brier: number } | null
  teams: ReviewTeam[]
}

export interface PlayoffOdds {
  league: string
  season: number
  weeks_remaining: number[]
  playoff_teams: number
  tiebreaker: string
  n_sims: number
  playoff_weeks: number[]
  median_game?: boolean
  divisions?: number
  reseed?: boolean
  current_week: number
  season_over: boolean
  not_started: boolean // nobody drafted yet, or no projections for the season
  bracket: BracketGame[]
  teams: TeamOdds[]
}

export interface TradeSide {
  team_id: string
  name: string
  ros_points_before: number
  ros_points_after: number
  ros_points_delta: number
  playoff_prob_before: number
  playoff_prob_after: number
  playoff_prob_delta: number
  champion_prob_before: number | null
  champion_prob_after: number | null
}
export interface TradeResult { team_a: TradeSide; team_b: TradeSide; weeks: number[]; n_sims: number }

export interface Meta {
  season: number
  next_week: number
  model_version: string | null
  projections_updated: string | null
  league_configured: boolean
  default_league: string | null
  scoring_formats: Scoring[]
}

export class ApiError extends Error {
  status: number
  constructor(status: number, message: string) {
    super(message)
    this.status = status
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${BASE}${path}`, {
    ...init,
    headers: { 'Content-Type': 'application/json', ...(init?.headers ?? {}) },
  })
  if (!res.ok) {
    let detail = res.statusText
    try {
      const body = await res.json()
      detail = typeof body.detail === 'string' ? body.detail : JSON.stringify(body.detail)
    } catch {
      /* non-JSON error body */
    }
    throw new ApiError(res.status, detail)
  }
  return res.json() as Promise<T>
}

const qs = (params: Record<string, string | number | null | undefined>) => {
  const p = new URLSearchParams()
  for (const [k, v] of Object.entries(params)) if (v != null && v !== '') p.set(k, String(v))
  const s = p.toString()
  return s ? `?${s}` : ''
}

// The league and scoring format every request uses, set by LeagueProvider (league.tsx).
// No league = the site's own league; the server picks its default.
let active: { league?: string; scoring?: Scoring } = {}
export function setActiveLeague(a: { league?: string; scoring?: Scoring }) {
  active = a
}
const L = () => active.league
const S = () => active.scoring

export interface OwnerTeam { team_id: string; name: string; owner: string | null; owner_id: string | null }
export interface Owners {
  league: string
  key: string
  platform: string
  scoring_format: Scoring
  my_team_id: string | null
  teams: OwnerTeam[]
  owners: Record<string, string> // player_id -> team_id; free agents are absent
}

export interface ConnectLeague {
  key: string
  league_id: string
  name: string
  season: number
  teams: number
  status: string | null
  scoring_format: Scoring
}
export interface SleeperLeagues {
  user: { user_id: string; display_name: string }
  season: number
  leagues: ConnectLeague[]
}

export const api = {
  meta: () => request<Meta>('/meta'),
  projections: (week?: number, position?: string, limit = 150) =>
    request<Projection[]>(`/projections${qs({ week, position, limit, scoring: S() })}`),
  restOfSeason: (position?: string, limit = 150) =>
    request<RestOfSeason>(`/projections/rest${qs({ position, limit, scoring: S() })}`),
  search: (q: string, week?: number) =>
    request<PlayerHit[]>(`/players/search${qs({ q, week, scoring: S() })}`),
  player: (id: string, week?: number) =>
    request<PlayerDetail>(`/players/${encodeURIComponent(id)}/projection${qs({ week, scoring: S() })}`),
  playerStats: (id: string, season?: number) =>
    request<PlayerStats>(`/players/${encodeURIComponent(id)}/stats${qs({ season, scoring: S() })}`),
  accuracy: (season?: number) => request<Accuracy>(`/accuracy${qs({ season, scoring: S() })}`),
  draftBoard: (scoring = S()) => request<DraftBoard>(`/draft/board${qs({ scoring })}`),
  startSit: (a: string, b: string, week?: number) =>
    request<StartSit>(`/startsit${qs({ a, b, week, scoring: S() })}`),
  /** Three or more players for one spot, highest projection first. */
  startOptions: (players: string[]) => request<StartOptions>(
    `/startsit/options${qs({ scoring: S() }) || '?'}${players.map((p) => `&players=${encodeURIComponent(p)}`).join('')}`),
  league: () => request<LeagueInfo>(`/league${qs({ league: L() })}`),
  /** Owners of the active league, or of `key` (to preview a league before connecting). */
  owners: (key?: string) => request<Owners>(`/league/owners${qs({ league: key ?? L() })}`),
  matchups: () => request<Matchups>(`/league/matchups${qs({ league: L() })}`),
  review: () => request<SeasonReview>(`/league/review${qs({ league: L() })}`),
  playoffOdds: (n_sims = 10000) =>
    request<PlayoffOdds>(`/league/playoff-odds${qs({ n_sims, league: L() })}`),
  trade: (body: { team_a: string; team_b: string; a_gives: string[]; b_gives: string[] }) =>
    request<TradeResult>('/trade/evaluate', { method: 'POST', body: JSON.stringify({ ...body, league: L() }) }),
  /** A Sleeper user's leagues this season (Sleeper's API is public: no login). */
  sleeperLeagues: (username: string) =>
    request<SleeperLeagues>(`/connect/sleeper/${encodeURIComponent(username)}`),
}

// ---------------------------------------------------------------- advisor

export interface AdvisorPlayer {
  player_id: string
  name: string
  position: string
  team: string | null
  injury_status: string | null
  proj: number | null
  opponent: string | null
  away?: boolean | null
  note: string | null
}
export interface TeamRef { team_id: string; name: string; owner: string | null }
export interface LineupSlot { slot: string; player: AdvisorPlayer | null }
export interface Swap { start: AdvisorPlayer; bench: AdvisorPlayer | null; slot: string; gain: number; win_prob_after: number | null }
export interface StartSitAdvice {
  week: number
  opponent: TeamRef | null
  current: LineupSlot[]
  best: LineupSlot[]
  swaps: Swap[]
  projected_current: number | null
  projected_best: number
  win_prob_current: number | null
  win_prob_best: number | null
  alerts: string[]
}
export interface OddsChange {
  playoff_prob_before: number | null
  playoff_prob_after: number | null
  playoff_prob_delta: number | null
  champion_prob_before: number | null
  champion_prob_after: number | null
  champion_prob_delta: number | null
}
export interface WaiverAdvice extends OddsChange {
  add: AdvisorPlayer
  add_ros_points: number
  drop: AdvisorPlayer | null
  move_to_ir: AdvisorPlayer | null
  uses_open_spot: boolean
  points_gain: number
  weekly: { week: number; add: number | null; drop: number | null; played: boolean }[]
}
export interface StreamAdvice {
  position: string
  add: AdvisorPlayer
  current: AdvisorPlayer | null
  drop: AdvisorPlayer | null
  move_to_ir: AdvisorPlayer | null
  uses_open_spot: boolean
  week_gain: number
  points_gain: number
  champion_prob_delta: number | null
  playoff_prob_delta: number | null
}
export interface StashAdvice {
  player: AdvisorPlayer
  status: string | null
  body_part: string | null
  notes: string | null
  form: { ppg: number; games: number; season: number; last_week: number } | null
  projection_source: string
  playoff_ppg_if_healthy: number
  drop_when_activated: AdvisorPlayer
  champion_prob_before: number | null
  champion_prob_if_returns: number | null
  champion_prob_delta_if_returns: number | null
  points_gain_if_returns: number
  assumption: string
}
export interface TradeImpact extends OddsChange { sim_points_delta: number }
export interface TwoTeamTrade {
  kind: string
  partner: TeamRef
  give: AdvisorPlayer[]
  get: AdvisorPlayer[]
  partner_drops: AdvisorPlayer[]
  me: TradeImpact
  them: TradeImpact
  win_win: boolean
  message: string
}
export interface ThreeWayTrade {
  kind: string
  teams: TeamRef[]
  moves: { player: AdvisorPlayer; from: TeamRef; to: TeamRef }[]
  give: AdvisorPlayer[]
  get: AdvisorPlayer[]
  me: TradeImpact
  others: Record<string, TradeImpact>
  win_win: boolean
  message: string
}
export interface AdvisorReport {
  best_ball?: boolean
  team: TeamRef
  season: number
  week: number
  weeks: number[]
  season_over: boolean
  not_started: boolean // nobody drafted yet, or no projections for the season
  n_sims: number
  seed: number
  odds: { playoff_prob: number | null; champion_prob: number | null; sim_points: number | null }
  roster: { active: number; max_active: number | null; open_spots: number | null; ir_slots: number; open_ir_slots: number }
  start_sit: StartSitAdvice
  waivers: WaiverAdvice[]
  streaming: StreamAdvice[]
  ir: { open_slots: number; move_to_ir: { player: AdvisorPlayer; status: string | null; reason: string }[]; stashes: StashAdvice[] }
  trades: { open: boolean; deadline: number | null; closed_note?: string | null; two_team: TwoTeamTrade[]; three_way: ThreeWayTrade[] }
  notes: string[]
  projection_version: string | null
  scoring_format: Scoring | null
  generated_at: string | null
  seconds: number | null
}
export interface AdvisorTeams { default_team_id: string; teams: TeamRef[] }
export interface ChatTurn { role: 'user' | 'assistant'; content: string }
export interface ChatResponse { reply: string; tools_used: { name: string; args: Record<string, unknown> }[]; provider: string; model: string }

export const advisorApi = {
  teams: () => request<AdvisorTeams>(`/advisor/teams${qs({ league: L() })}`),
  report: (teamId: string) =>
    request<AdvisorReport>(`/advisor/${encodeURIComponent(teamId)}${qs({ league: L() })}`),
  chat: (body: { team_id: string; message: string; history: ChatTurn[] }) =>
    request<ChatResponse>('/advisor/chat', { method: 'POST', body: JSON.stringify({ ...body, league: L() }) }),
}
