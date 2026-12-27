// Which league the app is showing: the site's own (configured on the server) or one the
// visitor connected. Saved in localStorage, so it sticks between visits on this browser.
import { createContext, useContext } from 'react'
import type { Owners, Scoring } from './api'

export interface SavedLeague {
  key: string // "sleeper:<id>", "espn:<id>" or "demo"
  name: string
  platform: string // sleeper | espn | demo
  scoring: Scoring
  myTeamId: string | null
}

const LABEL: Record<string, string> = { ppr: 'Full PPR', half: 'Half PPR', std: 'Standard' }
const ADJ: Record<string, string> = { ppr: 'full-PPR', half: 'half-PPR', std: 'standard-scoring' }
const parts = (s: Scoring) => s.split('~') as [string, string?]

/** "Half PPR", or "Half PPR + custom rules" for a league that scores other things its own way. */
export function scoringLabel(s: Scoring) {
  const [base, custom] = parts(s)
  return `${LABEL[base] ?? base}${custom ? ' + custom rules' : ''}`
}

/** For running text: "Projected half-PPR points", "Projected custom-scoring points". */
export function scoringAdj(s: Scoring) {
  const [base, custom] = parts(s)
  return custom ? 'custom-scoring' : ADJ[base] ?? base
}
const PLATFORM_NAME: Record<string, string> = { sleeper: 'Sleeper', espn: 'ESPN', demo: 'Demo' }
export const platformName = (p: string | undefined) => (p ? PLATFORM_NAME[p] ?? p : '')

const CURRENT = 'ffproj.league'
const RECENT = 'ffproj.recentLeagues'
const MAX_RECENT = 5

function read<T>(k: string, fallback: T): T {
  try {
    const v = localStorage.getItem(k)
    return v ? (JSON.parse(v) as T) : fallback
  } catch {
    return fallback // private mode or a corrupt value: start fresh
  }
}

export const storage = {
  current: () => read<SavedLeague | null>(CURRENT, null),
  recent: () => read<SavedLeague[]>(RECENT, []),
  save(l: SavedLeague | null) {
    if (l) localStorage.setItem(CURRENT, JSON.stringify(l))
    else localStorage.removeItem(CURRENT)
    if (l) {
      const rest = storage.recent().filter((r) => r.key !== l.key)
      localStorage.setItem(RECENT, JSON.stringify([l, ...rest].slice(0, MAX_RECENT)))
    }
  },
  forget(key: string) {
    localStorage.setItem(RECENT, JSON.stringify(storage.recent().filter((r) => r.key !== key)))
  },
}

export type LeagueInput =
  | { kind: 'league'; key: string }
  | { kind: 'user'; username: string }
  | { kind: 'error'; message: string }

/** What someone typed into "connect a league": a league ID or URL, or a Sleeper username.
 *  Sleeper: sleeper.com/leagues/<id>/..., or a bare ID (Sleeper IDs are 15+ digits).
 *  ESPN: a URL with leagueId=<id>, or a bare ID. */
export function parseLeagueInput(platform: 'sleeper' | 'espn', text: string): LeagueInput {
  const t = text.trim()
  if (!t) return { kind: 'error', message: 'Enter something first.' }
  if (platform === 'espn') {
    const id = /leagueId=(\d+)/i.exec(t)?.[1] ?? (/^\d{1,25}$/.test(t) ? t : undefined)
    return id ? { kind: 'league', key: `espn:${id}` }
      : { kind: 'error', message: 'Paste your ESPN league ID: the number after leagueId= in your league\'s URL.' }
  }
  const fromUrl = /sleeper\.(?:com|app)\/leagues?\/(\d+)/i.exec(t)?.[1]
  if (fromUrl) return { kind: 'league', key: `sleeper:${fromUrl}` }
  if (/^\d{15,25}$/.test(t)) return { kind: 'league', key: `sleeper:${t}` }
  if (/^[\w.-]{1,40}$/.test(t)) return { kind: 'user', username: t }
  return { kind: 'error', message: 'Enter a Sleeper username, league ID or league link.' }
}

export interface LeagueState {
  /** The connected league, or null for the site's own league. */
  league: SavedLeague | null
  /** Owners of the active league (my_team_id is the one you picked), once loaded. */
  owners: Owners | undefined
  ownersError: Error | undefined
  ownersLoading: boolean
  scoring: Scoring
  platform: string | undefined
  name: string | undefined
  myTeamId: string | null
  recent: SavedLeague[]
  connect: (l: SavedLeague) => void
  useSiteLeague: () => void
  setMyTeam: (teamId: string) => void
  forget: (key: string) => void
}

export const LeagueContext = createContext<LeagueState | null>(null)

export function useLeague(): LeagueState {
  const ctx = useContext(LeagueContext)
  if (!ctx) throw new Error('useLeague outside LeagueProvider')
  return ctx
}
