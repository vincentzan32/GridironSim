// Following a real draft on Sleeper (its own mock drafts included). Sleeper's draft data is
// public and readable from any page, so the browser asks Sleeper directly: no login, and
// nothing for our server to do.
import { SLOT_ELIGIBLE, starters, teamAt, type DraftConfig, type DraftPlayer } from './draft'

const API = 'https://api.sleeper.app/v1'

export interface SleeperDraft {
  draft_id: string
  season: string
  status: string // pre_draft | drafting | paused | complete
  type: string // snake | linear | auction
  settings: Record<string, number | undefined>
  metadata?: { name?: string } | null
  draft_order?: Record<string, number> | null // user id -> draft spot
  slot_to_roster_id?: Record<string, number> | null
}

export interface SleeperPick {
  pick_no: number
  draft_slot: number
  roster_id?: number | null
  player_id: string
  metadata?: { first_name?: string; last_name?: string; position?: string; team?: string } | null
}

/** Where a followed draft stands, in the draft room's terms. */
export interface Progress {
  picks: string[] // every pick so far, in order
  owners: number[] // the team (0-based) that made each one: a traded pick isn't the slot's own
  kept: { id: string; team: number }[] // keepers whose turn hasn't come yet
  extra: DraftPlayer[] // drafted players our board doesn't have
}

/** A draft's id from its link (sleeper.com/draft/nfl/<id>) or the bare id. */
export function parseDraftLink(text: string): string | null {
  const t = text.trim()
  return /sleeper\.(?:com|app)\/draft\/\w+\/(\d+)/i.exec(t)?.[1] ?? (/^\d{15,25}$/.test(t) ? t : null)
}

/** The draft's settings, or why the draft room can't follow it. */
export function configOf(d: SleeperDraft, mySlot: number): DraftConfig | string {
  if (d.type !== 'snake' || d.settings.reversal_round) {
    return `This is ${d.type === 'auction' ? 'an auction' : d.type === 'linear' ? 'a linear draft' : 'a draft with third-round reversal'}. The draft room only follows plain snake drafts.`
  }
  const slots: Record<string, number> = {}
  for (const s of Object.keys(SLOT_ELIGIBLE)) {
    const n = d.settings[`slots_${s.toLowerCase()}`]
    if (n) slots[s] = n
  }
  const c = { teams: d.settings.teams ?? 0, mySlot, slots, bench: 0 }
  if (c.teams < 2 || !starters(c)) return 'Sleeper didn’t send this draft’s settings.'
  // Everything that isn't a starting spot we know (bench, IDP) counts as bench.
  return { ...c, bench: Math.max(0, (d.settings.rounds ?? 0) - starters(c)) }
}

/** Turn Sleeper's picks into ours. `ours` maps a Sleeper player id to our board's player. */
export function progressOf(d: SleeperDraft, picks: SleeperPick[], ours: Map<string, DraftPlayer>): Progress {
  const teams = d.settings.teams ?? 1
  const slotOf = new Map(Object.entries(d.slot_to_roster_id ?? {}).map(([slot, r]) => [r, Number(slot)]))
  const out: Progress = { picks: [], owners: [], kept: [], extra: [] }
  for (const p of [...picks].sort((a, b) => a.pick_no - b.pick_no)) {
    const known = ours.get(p.player_id)
    const id = known?.player_id ?? `sleeper-${p.player_id}`
    if (!known) {
      const m = p.metadata ?? {}
      out.extra.push({
        player_id: id, name: `${m.first_name ?? ''} ${m.last_name ?? ''}`.trim() || 'Unlisted player',
        position: m.position ?? '?', team: m.team || null, adp: 999, points: 0,
      })
    }
    const team = ((p.roster_id != null && slotOf.get(p.roster_id)) || p.draft_slot || teamAt(p.pick_no - 1, teams) + 1) - 1
    // Keepers are listed at the pick they cost, which can be rounds away.
    if (p.pick_no === out.picks.length + 1) {
      out.picks.push(id)
      out.owners.push(team)
    } else out.kept.push({ id, team })
  }
  return out
}

async function get<T>(path: string): Promise<T | null> {
  // The changing parameter skips caches: a pick should show up within seconds.
  const res = await fetch(`${API}${path}?t=${Date.now()}`)
  if (res.status === 404) return null
  if (!res.ok) throw new Error('Sleeper isn’t answering right now.')
  return res.json() as Promise<T | null>
}
export const fetchDraft = (id: string) => get<SleeperDraft>(`/draft/${id}`)
export const fetchPicks = async (id: string) => (await get<SleeperPick[]>(`/draft/${id}/picks`)) ?? []
export const hasTradedPicks = async (id: string) => ((await get<unknown[]>(`/draft/${id}/traded_picks`)) ?? []).length > 0
/** A manager's drafts that aren't over, for a season. */
export const openDrafts = async (userId: string, season: number) =>
  ((await get<SleeperDraft[]>(`/user/${userId}/drafts/nfl/${season}`)) ?? []).filter((d) => d.status !== 'complete')
