// The draft room's engine: computer drafters, and advice for your picks. Pure functions, no
// React. It runs in the browser, so a mock draft costs the server nothing.
//
// Advice is a small Monte Carlo search. For each sensible candidate, take him, then play the
// rest of the draft many times (opponents pick by ADP with noise and roster needs; you pick
// by value over replacement) and score the roster you end up with. The candidate whose
// drafts end best is the pick. That captures what a ranking can't: whether a position is
// about to dry up, and who will still be there at your next turn.

export interface DraftPlayer {
  player_id: string
  name: string
  position: string
  team: string | null
  adp: number
  points: number // projected season total
}

export interface DraftConfig {
  teams: number
  mySlot: number // 1-based draft position
  slots: Record<string, number> // starting lineup, e.g. { QB: 1, RB: 2, FLEX: 1 }
  bench: number
}

export const SLOT_ELIGIBLE: Record<string, string[]> = {
  QB: ['QB'], RB: ['RB'], WR: ['WR'], TE: ['TE'], K: ['K'], DEF: ['DEF'],
  WRRB_FLEX: ['RB', 'WR'], REC_FLEX: ['WR', 'TE'], FLEX: ['RB', 'WR', 'TE'],
  SUPER_FLEX: ['QB', 'RB', 'WR', 'TE'],
}
const SPECIAL = new Set(['K', 'DEF'])
const BENCH_WEIGHT = 0.2 // a bench player starts some weeks (byes, injuries), not most
const NOISE = 0.18 // how far drafters stray from ADP: about 2 picks early on, 15 by pick 90

export const starters = (c: DraftConfig) => Object.values(c.slots).reduce((a, b) => a + b, 0)
export const rounds = (c: DraftConfig) => starters(c) + c.bench
export const totalPicks = (c: DraftConfig) => c.teams * rounds(c)

/** Team index (0-based) on the clock at overall pick `n` (0-based), snake order. */
export function teamAt(n: number, teams: number): number {
  const round = Math.floor(n / teams)
  const i = n % teams
  return round % 2 === 0 ? i : teams - 1 - i
}

/** The next pick at or after `from` that belongs to `team`, or null when none is left. */
export function nextPick(from: number, team: number, c: DraftConfig): number | null {
  for (let n = from; n < totalPicks(c); n++) if (teamAt(n, c.teams) === team) return n
  return null
}

/** Small seeded generator (mulberry32), so the same draft always gets the same advice. */
export function rng(seed: number): () => number {
  let a = seed >>> 0
  return () => {
    a = (a + 0x6d2b79f5) >>> 0
    let t = a
    t = Math.imul(t ^ (t >>> 15), t | 1)
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61)
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296
  }
}
const normal = (r: () => number) => Math.sqrt(-2 * Math.log(1 - r())) * Math.cos(2 * Math.PI * r())

const slotOrder = (slots: Record<string, number>) => Object.keys(slots)
  .filter((s) => SLOT_ELIGIBLE[s]).sort((a, b) => SLOT_ELIGIBLE[a].length - SLOT_ELIGIBLE[b].length)

/** Best lineup from a roster: fixed slots first, then flexes. */
export function lineup(roster: DraftPlayer[], slots: Record<string, number>) {
  const left = [...roster].sort((a, b) => b.points - a.points)
  const starting: { slot: string; player: DraftPlayer | null }[] = []
  for (const slot of slotOrder(slots)) {
    for (let k = 0; k < slots[slot]; k++) {
      const i = left.findIndex((p) => SLOT_ELIGIBLE[slot].includes(p.position))
      starting.push({ slot, player: i < 0 ? null : left.splice(i, 1)[0] })
    }
  }
  return { starting, bench: left }
}

/** Starting slots a team can't fill yet with its current roster. */
export const openSlots = (roster: DraftPlayer[], slots: Record<string, number>) =>
  lineup(roster, slots).starting.filter((s) => !s.player).map((s) => s.slot)

/** Whether taking `pos` now is sensible for a roster with `left` picks to go (this one
 *  included): never so many that a starting slot goes unfilled, one kicker and defense and
 *  only at the end, at most one spare QB or TE. */
export function allowed(pos: string, roster: DraftPlayer[], left: number, c: DraftConfig): boolean {
  const open = openSlots(roster, c.slots)
  const fills = open.some((s) => SLOT_ELIGIBLE[s].includes(pos))
  if (open.length >= left) return fills
  const special = (c.slots.K ?? 0) + (c.slots.DEF ?? 0)
  if (SPECIAL.has(pos)) return fills && left <= special + 1
  if (fills) return true
  const have = roster.filter((p) => p.position === pos).length
  const startable = Object.entries(c.slots)
    .reduce((n, [s, k]) => n + (SLOT_ELIGIBLE[s]?.includes(pos) && s !== 'FLEX' && s !== 'REC_FLEX' ? k : 0), 0)
  if (pos === 'QB' || pos === 'TE') return have < startable + 1
  return true
}

/** Points of the last starter-quality player at each position: what you could get for free.
 *  League-wide demand is the fixed slots plus flex slots, filled by the best players left. */
export function replacement(pool: DraftPlayer[], c: DraftConfig): Record<string, number> {
  const sorted = [...pool].sort((a, b) => b.points - a.points)
  const used = new Set<string>()
  for (const slot of slotOrder(c.slots)) {
    let need = c.slots[slot] * c.teams
    for (const p of sorted) {
      if (need === 0) break
      if (!used.has(p.player_id) && SLOT_ELIGIBLE[slot].includes(p.position)) {
        used.add(p.player_id)
        need--
      }
    }
  }
  const out: Record<string, number> = {}
  for (const p of sorted) if (!used.has(p.player_id) && !(p.position in out)) out[p.position] = p.points
  for (const p of sorted) if (!(p.position in out)) out[p.position] = 0
  return out
}

/** What a finished roster is worth: the starting lineup's points, plus a fraction of what
 *  each bench player adds over a free pickup. */
export function rosterValue(roster: DraftPlayer[], c: DraftConfig, repl: Record<string, number>): number {
  const { starting, bench } = lineup(roster, c.slots)
  return starting.reduce((s, x) => s + (x.player?.points ?? 0), 0)
    + BENCH_WEIGHT * bench.reduce((s, p) => s + Math.max(0, p.points - (repl[p.position] ?? 0)), 0)
}

/** A computer drafter: the lowest noisy ADP among players its roster can use. `avail` is in
 *  ADP order. */
export function botPick(avail: DraftPlayer[], roster: DraftPlayer[], left: number, c: DraftConfig,
  rand: () => number): DraftPlayer {
  const ok = new Map<string, boolean>()
  let best: DraftPlayer | null = null
  let bestScore = Infinity
  let seen = 0
  for (const p of avail) {
    if (!ok.has(p.position)) ok.set(p.position, allowed(p.position, roster, left, c))
    if (!ok.get(p.position)) continue
    const score = p.adp * Math.exp(NOISE * normal(rand))
    if (score < bestScore) [best, bestScore] = [p, score]
    if (++seen >= 25) break // nobody reaches further than this
  }
  return best ?? avail[0]
}

/** Your stand-in during simulations: most value over replacement, bench value discounted. */
export function valuePick(avail: DraftPlayer[], roster: DraftPlayer[], left: number, c: DraftConfig,
  repl: Record<string, number>): DraftPlayer {
  const open = openSlots(roster, c.slots)
  let best: DraftPlayer | null = null
  let bestScore = -Infinity
  const done = new Set<string>()
  // Points come from ADP rank, so the first player seen at each position is its best.
  for (const p of avail) {
    if (done.has(p.position)) continue // only the best player at each position matters
    done.add(p.position)
    if (!allowed(p.position, roster, left, c)) continue
    const fills = open.some((s) => SLOT_ELIGIBLE[s].includes(p.position))
    const score = (p.points - (repl[p.position] ?? 0)) * (fills ? 1 : BENCH_WEIGHT)
    if (score > bestScore) [best, bestScore] = [p, score]
  }
  return best ?? avail[0]
}

export interface Advice {
  player: DraftPlayer
  value: number // average final roster value after taking him
  cost: number // how much worse than the best candidate (0 for the best)
  nextTurn: number | null // chance he's still there at your next pick
}

/** Rank your options at overall pick `n`, best first. */
export function advise(pool: DraftPlayer[], rosters: DraftPlayer[][], n: number, c: DraftConfig,
  opts: { sims?: number; seed?: number; perPosition?: number } = {}): Advice[] {
  const { sims = 40, seed = 1, perPosition = 2 } = opts
  const me = teamAt(n, c.teams)
  const taken = new Set(rosters.flat().map((p) => p.player_id))
  const avail = pool.filter((p) => !taken.has(p.player_id)).sort((a, b) => a.adp - b.adp)
  const repl = replacement(pool, c)
  const left = rounds(c) - rosters[me].length
  const counts: Record<string, number> = {}
  const cands = avail.filter((p) => allowed(p.position, rosters[me], left, c)
    && (counts[p.position] = (counts[p.position] ?? 0) + 1) <= perPosition)
  const next = nextPick(n + 1, me, c)

  const gone = new Map<string, number>() // simulations in which he's taken before your next pick
  const totals = cands.map(() => 0)
  for (let s = 0; s < sims; s++) {
    // The same random numbers for every candidate, so differences come from the pick.
    cands.forEach((cand, i) => {
      const rand = rng(seed * 7919 + s)
      const teams = rosters.map((r) => [...r])
      let rest = avail.filter((p) => p !== cand)
      teams[me].push(cand)
      for (let k = n + 1; k < totalPicks(c) && rest.length; k++) {
        const t = teamAt(k, c.teams)
        const togo = rounds(c) - teams[t].length
        const p = t === me ? valuePick(rest, teams[t], togo, c, repl) : botPick(rest, teams[t], togo, c, rand)
        teams[t].push(p)
        rest = rest.filter((x) => x !== p)
        if (next != null && k < next) gone.set(`${i}|${p.player_id}`, (gone.get(`${i}|${p.player_id}`) ?? 0) + 1)
      }
      totals[i] += rosterValue(teams[me], c, repl)
    })
  }
  // Chance he lasts: how often he went before your next pick when you took someone else.
  const lasts = (p: DraftPlayer) => {
    const others = cands.map((_, i) => i).filter((i) => cands[i] !== p)
    if (next == null || !others.length) return null
    const g = others.reduce((sum, i) => sum + (gone.get(`${i}|${p.player_id}`) ?? 0), 0)
    return 1 - g / (others.length * sims)
  }
  const best = Math.max(...totals)
  return cands.map((player, i) => ({
    player, value: totals[i] / sims, cost: (best - totals[i]) / sims, nextTurn: lasts(player),
  })).sort((a, b) => a.cost - b.cost)
}

/** Every team's projected starting-lineup points, best first, for the end-of-draft summary. */
export function standings(rosters: DraftPlayer[][], c: DraftConfig) {
  return rosters.map((r, team) => ({
    team, points: lineup(r, c.slots).starting.reduce((s, x) => s + (x.player?.points ?? 0), 0),
  })).sort((a, b) => b.points - a.points)
}
