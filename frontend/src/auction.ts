// Auction drafts: what each player should cost in your league. Pure functions, no React.
//
// Every dollar in the room gets spent, so prices are shares of it. Each roster spot costs at
// least $1; the rest is split by value over replacement (how many more points he scores than
// someone you could get for $1).
import { openSlots, replacement, rounds, SLOT_ELIGIBLE, type DraftConfig, type DraftPlayer } from './draft'

export interface Sale { id: string; price: number; mine: boolean }

export interface Price {
  player: DraftPlayer
  worth: number // to you: his value now, less if he'd only sit on your bench
  going: number // what the room will likely pay
  fills: boolean // whether he'd fill an open spot in your lineup
}

const DOLLAR_POSITIONS = new Set(['K', 'DEF']) // interchangeable: never pay more than $1
/** "Replacement" is mostly the best player outside the starting lineups, partly the best one
 *  nobody rosters. Only the first makes stars too dear, only the second makes them too cheap;
 *  this mix came closest to ESPN's suggested prices for 2025 and 2026. */
const STARTER_SHARE = 0.7
const BENCH_WORTH = 0.35 // a bench player only starts some weeks

/** Fair price of every player before the auction starts. */
export function fairPrices(pool: DraftPlayer[], c: DraftConfig, budget: number): Map<string, number> {
  const spots = rounds(c) * c.teams
  const starter = replacement(pool, c)
  const undrafted: Record<string, number> = {}
  for (const p of [...pool].sort((a, b) => a.adp - b.adp).slice(spots)) {
    undrafted[p.position] = Math.max(undrafted[p.position] ?? 0, p.points)
  }
  const over = pool.map((p) => DOLLAR_POSITIONS.has(p.position) ? 0
    : Math.max(0, p.points - STARTER_SHARE * (starter[p.position] ?? 0) - (1 - STARTER_SHARE) * (undrafted[p.position] ?? 0)))
  const total = over.reduce((a, b) => a + b, 0)
  const spare = Math.max(0, c.teams * budget - spots)
  return new Map(pool.map((p, i) => [p.player_id, 1 + (total ? (spare * over[i]) / total : 0)]))
}

/** What the room usually pays: the k-th player by draft position goes for the k-th highest
 *  price. (Within $3 of ESPN's suggested prices on average, in 2025 and 2026.) */
export function goingRates(pool: DraftPlayer[], fair: Map<string, number>): Map<string, number> {
  const byAdp = pool.filter((p) => !DOLLAR_POSITIONS.has(p.position)).sort((a, b) => a.adp - b.adp)
  const prices = byAdp.map((p) => fair.get(p.player_id) ?? 1).sort((a, b) => b - a)
  return new Map(byAdp.map((p, i) => [p.player_id, prices[i]]))
}

export interface AuctionState {
  prices: Price[] // everyone still available, most valuable to you first
  money: number // what you have left
  spots: number // roster spots you still have to fill
  maxBid: number // the most you can bid and still fill your roster at $1 each
  inflation: number // 0.1 = what's left costs 10% more than before the auction, -0.1 = less
}

/** Prices now, given who has been sold and for how much. */
export function auctionState(pool: DraftPlayer[], c: DraftConfig, budget: number, sales: Sale[]): AuctionState {
  const fair = fairPrices(pool, c, budget)
  const going = goingRates(pool, fair)
  const sold = new Set(sales.map((s) => s.id))
  const rest = pool.filter((p) => !sold.has(p.player_id))
  const byId = new Map(pool.map((p) => [p.player_id, p]))
  const mine = sales.filter((s) => s.mine)
  const roster = mine.flatMap((s) => byId.get(s.id) ?? [])
  const spots = Math.max(0, rounds(c) - mine.length)
  const money = budget - mine.reduce((a, s) => a + s.price, 0)

  // Money left in the room beyond $1 a spot, against the value left to spend it on.
  const spare = c.teams * budget - sales.reduce((a, s) => a + s.price, 0) - (rounds(c) * c.teams - sales.length)
  const value = rest.reduce((a, p) => a + (fair.get(p.player_id) ?? 1) - 1, 0)
  const rate = value > 0 ? Math.max(0, spare) / value : 1
  const open = openSlots(roster, c.slots)
  const maxBid = spots ? Math.max(0, money - (spots - 1)) : 0

  const prices = rest.map((player) => {
    const fills = open.some((s) => SLOT_ELIGIBLE[s].includes(player.position))
    const now = 1 + ((fair.get(player.player_id) ?? 1) - 1) * rate
    const worth = fills ? now : DOLLAR_POSITIONS.has(player.position) ? 0 : 1 + (now - 1) * BENCH_WORTH
    return {
      player, fills, worth: Math.min(maxBid, Math.round(worth)),
      going: Math.round(1 + ((going.get(player.player_id) ?? 1) - 1) * rate),
    }
  }).sort((a, b) => b.worth - a.worth || a.player.adp - b.player.adp)
  return { prices, money, spots, maxBid, inflation: rate - 1 }
}
