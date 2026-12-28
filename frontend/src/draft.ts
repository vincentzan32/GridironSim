// The draft room's engine: computer drafters, and advice for your picks. Pure functions, no
// React. It runs in the browser, so a mock draft costs the server nothing.
//
// For each player you could take, plan the rest of your draft: at every later pick, what will
// each position still offer (from ADP), and how much would it help this team? The best pick
// is the one whose plan ends best. There are no rules like "one quarterback" or "kickers
// last": a backup counts for as often as he would start, and a kicker waits because the same
// kicker will still be there. Weights and defaults live in draftConfig.json.
import config from './draftConfig.json' with { type: 'json' }

export interface DraftPlayer {
  player_id: string
  name: string
  position: string
  team: string | null
  adp: number
  points: number // projected season total
  low?: number // 80% range of that total
  high?: number
  age?: number | null
  last_games?: number | null // games played last season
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
export interface Weights {
  wait: number // weight of what your later picks can still bring (1 = a point is a point)
  bust: number // chance that a healthy starter disappoints enough to be benched
  upside: number // how much of a projection's uncertainty counts as a chance to hit
  risk: number // strength of the injury, role and age adjustment
}
export const WEIGHTS: Weights = config.weights
/** Settings to start from when no league is connected. */
export const DEFAULTS = config.league as { scoring: string; teams: number; slots: Record<string, number>; bench: number }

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

/** The one thing a draft must do: end with a legal lineup. False only when taking `pos` would
 *  leave a starting slot that can no longer be filled. `left` counts this pick. */
export function legal(pos: string, roster: DraftPlayer[], left: number, c: DraftConfig): boolean {
  const open = openSlots(roster, c.slots)
  return open.length < left || open.some((s) => SLOT_ELIGIBLE[s].includes(pos))
}

/** The players starting somewhere in the league, by projection: fixed slots, then flexes. */
function startersIn(pool: DraftPlayer[], c: DraftConfig): Set<DraftPlayer> {
  const sorted = [...pool].sort((a, b) => b.points - a.points)
  const used = new Set<DraftPlayer>()
  for (const slot of slotOrder(c.slots)) {
    let need = c.slots[slot] * c.teams
    for (const p of sorted) {
      if (need === 0) break
      if (!used.has(p) && SLOT_ELIGIBLE[slot].includes(p.position)) {
        used.add(p)
        need--
      }
    }
  }
  return used
}

/** Replacement level: points of the best player at each position who isn't a starter for
 *  anyone. Flex slots push it down wherever the best leftover players are. */
export function replacement(pool: DraftPlayer[], c: DraftConfig): Record<string, number> {
  const used = startersIn(pool, c)
  const out: Record<string, number> = {}
  for (const p of pool) out[p.position] = Math.max(out[p.position] ?? 0, used.has(p) ? 0 : p.points)
  return out
}

/** Starters per team at each position, flexes included: 2.4 running backs, say. */
export function demand(pool: DraftPlayer[], c: DraftConfig): Record<string, number> {
  const out: Record<string, number> = {}
  for (const p of pool) out[p.position] ??= 0
  for (const p of startersIn(pool, c)) out[p.position] += 1 / c.teams
  return out
}

/** Points of the best player at each position nobody will draft: your pickup when someone is
 *  hurt. Teams draft by ADP, but at least fill their lineups. */
export function waivers(pool: DraftPlayer[], c: DraftConfig): Record<string, number> {
  const starting = replacement(pool, c)
  const drafted = new Set([...pool].sort((a, b) => a.adp - b.adp).slice(0, totalPicks(c)).map((p) => p.player_id))
  const out: Record<string, number> = {}
  for (const pos of new Set(pool.map((p) => p.position))) {
    const left = pool.filter((p) => p.position === pos && !drafted.has(p.player_id)).map((p) => p.points)
    out[pos] = Math.min(starting[pos], Math.max(0, ...left))
  }
  return out
}

/** Share of his projection a player loses to missed games last season, an unproven role and
 *  age. Projections already include the usual missed time, so only more than that counts, and
 *  someone who never missed a game gains a little. `season` is the most games anyone played
 *  (fewer than 17 while last season is still going). */
export function riskOf(p: DraftPlayer, w: Weights = WEIGHTS, season = config.weeks): number {
  const r = config.risk
  const from = (r.ageFrom as Record<string, number>)[p.position]
  if (from == null || p.last_games === undefined) return 0 // kickers, defenses, or nothing known
  const record = p.last_games == null ? r.noRecord : r.missedGames * (Math.max(0, 1 - p.last_games / season) - r.usuallyMissed)
  return Math.min(0.9, Math.max(-0.5, w.risk * (record + r.age * Math.max(0, (p.age ?? from) - from))))
}

/** Chance that a player nobody has taken by pick `now` is still there at pick `next` (both
 *  0-based). Drafters stray from ADP by a percentage, so his pick is log-normal around it. */
export function lasts(adp: number, now: number, next: number): number {
  const after = (n: number) => 1 - normalCdf(Math.log((n + 0.5) / adp) / config.opponents.noise)
  const here = after(now + 1)
  return here < 1e-6 ? 0 : Math.min(1, after(next) / here)
}
function normalCdf(z: number): number { // Abramowitz & Stegun 26.2.17
  const t = 1 / (1 + 0.2316419 * Math.abs(z))
  const tail = Math.exp(-z * z / 2) * 0.3989423 * t
    * (0.3193815 + t * (-0.3565638 + t * (1.781478 + t * (-1.821256 + t * 1.330274))))
  return z > 0 ? 1 - tail : tail
}

/** Expected value of the best, second best... still there, from options (best first) that each
 *  last with some chance. */
export function expectedBest(options: { value: number; lasts: number }[], deep = 1): number[] {
  const out = new Array<number>(deep).fill(0)
  const better = [1, ...new Array<number>(deep - 1).fill(0)] // chance that exactly i better ones last
  for (const o of options) {
    for (let i = deep - 1; i >= 0; i--) {
      out[i] += better[i] * o.lasts * o.value
      better[i] = better[i] * (1 - o.lasts) + (i > 0 ? better[i - 1] * o.lasts : 0)
    }
  }
  return out
}

/** A computer drafter: the lowest noisy ADP, pushed back for positions where he already has
 *  more players than starting spots. `avail` is in ADP order. */
export function botPick(avail: DraftPlayer[], roster: DraftPlayer[], left: number, c: DraftConfig,
  rand: () => number, noise = config.opponents.noise): DraftPlayer {
  const push = new Map<string, number>()
  let best: DraftPlayer | null = null
  let bestScore = Infinity
  for (const p of avail) {
    // Four standard deviations of noise can't bring anyone further down the list to the top.
    if (p.adp * Math.exp(-4 * noise) > bestScore) break
    if (!push.has(p.position)) {
      const have = roster.filter((x) => x.position === p.position).length
      const spots = Object.entries(c.slots).reduce((n, [s, k]) => n + (SLOT_ELIGIBLE[s]?.includes(p.position) ? k : 0), 0)
      push.set(p.position, spots > 0 && legal(p.position, roster, left, c)
        ? (1 + config.opponents.crowding / Math.max(1, spots)) ** Math.max(0, have + 1 - spots) : Infinity)
    }
    const score = p.adp * push.get(p.position)! * Math.exp(noise * normal(rand))
    if (score < bestScore) [best, bestScore] = [p, score]
  }
  return best ?? avail[0]
}

// ---- advice

const healthy = (pos: string) => (config.healthy as Record<string, number>)[pos] ?? 1

/** Share of weeks the `depth`-th best player at a position starts, when a team starts `need`
 *  of them and each is healthy with chance `h`: whenever too few of the better ones are. */
export function startShare(depth: number, need: number, h: number): number {
  const fewerThan = (n: number) => { // P(fewer than n of the depth - 1 better ones are healthy)
    let [sum, term] = [0, (1 - h) ** (depth - 1)]
    for (let k = 0; k < n && k < depth; k++) {
      sum += term
      term *= ((depth - 1 - k) / (k + 1)) * (h / (1 - h))
    }
    return Math.min(1, sum)
  }
  const whole = Math.floor(need)
  return (1 - need + whole) * fewerThan(whole) + (need - whole) * fewerThan(whole + 1)
}

/** What a player brings over a waiver pickup if he starts. His season can turn out better or
 *  worse, and a bust gets benched, so uncertainty is worth something: E[max(0, X - pickup)]. */
export function gain(p: DraftPlayer, points: number, pickup: number, upside: number): number {
  const m = points - healthy(p.position) * pickup // the pickup also covers weeks he misses
  const sd = upside * ((p.high ?? p.points) - (p.low ?? p.points)) / 2.56
  if (sd <= 0) return Math.max(0, m)
  return m * normalCdf(m / sd) + sd * Math.exp(-((m / sd) ** 2) / 2) * 0.3989423
}

export interface Advice {
  player: DraftPlayer
  score: number // points over waiver pickups from him and the rest of the plan
  behind: number // points behind the best option (0 for the best)
  vor: number // risk-adjusted points over the best player who isn't a starter in this league
  starts: number // roster need: share of weeks he'd start for you
  wait: number // cost of waiting: what you'd lose at his position by picking there next time
  risk: number // points taken off for injuries, role and age
  nextTurn: number | null // chance he's still there at your next pick
  reason: string
}

const LOOK = 40 // players per position considered for later picks
const TRY = 4 // players per position tried for this one
const MOST = 9 // nobody plans more than this many players at one position

/** Rank your options at overall pick `n`, best first. */
export function advise(pool: DraftPlayer[], rosters: DraftPlayer[][], n: number, c: DraftConfig,
  opts: { weights?: Partial<Weights> } = {}): Advice[] {
  const w = { ...WEIGHTS, ...opts.weights }
  const me = teamAt(n, c.teams)
  const mine = rosters[me]
  const left = rounds(c) - mine.length
  const taken = new Set(rosters.flat().map((p) => p.player_id))
  const turns: number[] = [] // my later picks
  for (let t = nextPick(n + 1, me, c); t != null && turns.length < left - 1; t = nextPick(t + 1, me, c)) turns.push(t)

  const season = Math.max(1, ...pool.map((p) => p.last_games ?? 0))
  const adjust = (p: DraftPlayer) => p.points * (1 - riskOf(p, w, season))
  const valued = pool.map((p) => ({ ...p, points: adjust(p) }))
  const [repl, pickup, need] = [replacement(valued, c), waivers(valued, c), demand(valued, c)]
  const positions = Object.keys(need)
  const worth = (p: DraftPlayer) => gain(p, adjust(p), pickup[p.position] ?? 0, w.upside)

  // Share of weeks started by depth at each position: a backup plays when a starter can't or shouldn't.
  const ready = (pos: string) => healthy(pos) * (1 - w.bust)
  const share = Object.fromEntries(positions.map((pos) => [pos, Array.from({ length: rounds(c) + 1 }, (_, i) =>
    startShare(i + 1, need[pos], ready(pos)))]))
  const have = Object.fromEntries(positions.map((pos) => [pos, mine.filter((p) => p.position === pos).map(worth)]))
  const total = (pos: string, values: number[]) => [...values].sort((a, b) => b - a).reduce((s, v, i) => s + v * share[pos][i], 0)

  const free = Object.fromEntries(positions.map((pos) => [pos, pool
    .filter((p) => p.position === pos && !taken.has(p.player_id))
    .map((player) => ({ player, value: worth(player) }))
    .sort((a, b) => b.value - a.value || a.player.adp - b.player.adp).slice(0, LOOK)]))
  // offers[pos][turn][k]: the (k+1)-th best player expected to be left there
  const stays = Object.fromEntries(positions.map((pos) => [pos, turns.map((t) => free[pos].map((o) => (
    { player: o.player, value: o.value, lasts: lasts(o.player.adp, n, t) })))]))
  const offersOf = (pos: string, without?: DraftPlayer) =>
    stays[pos].map((list) => expectedBest(without ? list.filter((o) => o.player !== without) : list, MOST))
  const offers = Object.fromEntries(positions.map((pos) => [pos, offersOf(pos)]))

  const options = positions.flatMap((pos) => (legal(pos, mine, left, c) ? free[pos].slice(0, TRY) : []).map(({ player, value }) => {
    const roster = [...mine, player]
    const now = total(pos, [...have[pos], value]) - total(pos, have[pos])
    const rest = plan(turns.length, positions, share, roster, { ...offers, [pos]: offersOf(pos, player) }, c)
    const depth = have[pos].filter((v) => v > value).length
    const next = turns.length ? offers[pos][0][0] : 0
    return {
      player, score: now + w.wait * rest, vor: adjust(player) - repl[pos], starts: share[pos][depth],
      wait: share[pos][have[pos].length] * Math.max(0, free[pos][0].value - next), risk: player.points - adjust(player),
      nextTurn: turns.length ? lasts(player.adp, n, turns[0]) : null,
    }
  })).sort((a, b) => b.score - a.score || a.player.adp - b.player.adp)
  const open = openSlots(mine, c.slots)
  return options.map((o) => ({
    ...o, behind: options[0].score - o.score,
    reason: reasonFor(o, open.some((s) => SLOT_ELIGIBLE[s].includes(o.player.position)), open.length >= left),
  }))
}

/** The most the remaining picks can add, ending with a legal lineup. Works forward one pick at
 *  a time, keeping the best way to reach each count of players per position. */
function plan(picks: number, positions: string[], share: Record<string, number[]>, roster: DraftPlayer[],
  offers: Record<string, number[][]>, c: DraftConfig): number {
  const start = positions.map((pos) => roster.filter((p) => p.position === pos).length)
  // Skip depths that would hardly ever play, unless the roster couldn't be filled without them.
  let rare = 0.02
  const caps = () => positions.map((pos, i) => {
    const deep = share[pos].findIndex((x, d) => d >= start[i] && x < rare)
    return Math.min(MOST, deep < 0 ? MOST : deep - start[i])
  })
  while (rare > 1e-6 && caps().reduce((a, b) => a + b, 0) < picks) rare /= 4
  const most = rare > 1e-6 ? caps() : positions.map(() => MOST)
  let states = new Map<number, number>([[0, 0]]) // digits: players added per position
  const digit = positions.map((_, i) => 10 ** i)
  const added = (key: number, i: number) => Math.floor(key / digit[i]) % 10
  for (let t = 0; t < picks; t++) {
    const next = new Map<number, number>()
    for (const [key, value] of states) {
      for (let i = 0; i < positions.length; i++) {
        const k = added(key, i)
        if (k >= most[i]) continue
        const v = value + share[positions[i]][start[i] + k] * offers[positions[i]][t][k]
        const to = key + digit[i]
        if (v > (next.get(to) ?? -Infinity)) next.set(to, v)
      }
    }
    states = next
  }
  let best = -Infinity
  for (const [key, value] of states) {
    if (value > best && fills(positions.map((_, i) => start[i] + added(key, i)), positions, c)) best = value
  }
  return best === -Infinity ? 0 : best
}

/** Whether these numbers of players per position can field a full lineup. */
function fills(counts: number[], positions: string[], c: DraftConfig): boolean {
  const left = [...counts]
  for (const slot of slotOrder(c.slots)) {
    let need = c.slots[slot]
    positions.forEach((pos, i) => {
      if (!SLOT_ELIGIBLE[slot].includes(pos)) return
      const use = Math.min(need, left[i])
      left[i] -= use
      need -= use
    })
    if (need > 0) return false
  }
  return true
}

function reasonFor(a: Omit<Advice, 'reason' | 'behind'>, open: boolean, forced: boolean): string {
  const pos = a.player.position
  if (forced) return `You still need a ${pos} to field a full lineup.`
  const role = open ? `Fills an open ${pos} spot` : `Would start about ${Math.round(a.starts * config.weeks)} of ${config.weeks} weeks for you`
  if (a.nextTurn == null) return `${role}. This is your last pick.`
  return a.wait >= 3 ? `${role}, and waiting costs about ${Math.round(a.wait)} points at ${pos}.`
    : `${role}. You lose little at ${pos} by waiting, but nothing else helps more now.`
}

/** Every team's projected starting-lineup points, best first, for the end-of-draft summary. */
export function standings(rosters: DraftPlayer[][], c: DraftConfig) {
  return rosters.map((r, team) => ({
    team, points: lineup(r, c.slots).starting.reduce((s, x) => s + (x.player?.points ?? 0), 0),
  })).sort((a, b) => b.points - a.points)
}
