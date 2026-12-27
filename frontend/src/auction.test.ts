import { describe, expect, it } from 'vitest'
import { auctionState, fairPrices, goingRates, type Sale } from './auction'
import type { DraftConfig, DraftPlayer } from './draft'

const c: DraftConfig = { teams: 4, mySlot: 1, slots: { QB: 1, RB: 2, WR: 2, TE: 1, FLEX: 1, K: 1 }, bench: 3 }
const BUDGET = 200
const SPOTS = 4 * 11
const pool: DraftPlayer[] = ['RB', 'WR', 'QB', 'TE', 'K']
  .flatMap((position, i) => Array.from({ length: i < 2 ? 26 : 12 }, (_, r) => ({
    player_id: `${position}${r}`, name: `${position} ${r}`, position, team: null, adp: 0,
    points: [300, 290, 340, 220, 130][i] - r * [9, 8, 5, 11, 1][i],
  })))
  .sort((a, b) => (b.points - (b.position === 'QB' ? 150 : 0)) - (a.points - (a.position === 'QB' ? 150 : 0)))
  .map((p, i) => ({ ...p, adp: i + 1 }))
const byId = (id: string) => pool.find((p) => p.player_id === id)!
const sum = (xs: Iterable<number>) => [...xs].reduce((a, b) => a + b, 0)

describe('prices', () => {
  const fair = fairPrices(pool, c, BUDGET)
  it('share out all the money in the room, at $1 or more each', () => {
    expect(sum([...fair.values()].map((x) => x - 1))).toBeCloseTo(4 * BUDGET - SPOTS)
    expect(Math.min(...fair.values())).toBe(1)
  })
  it('follow value over replacement, and kickers are $1', () => {
    expect(fair.get('RB0')!).toBeGreaterThan(fair.get('RB5')!)
    expect(fair.get('RB0')!).toBeGreaterThan(fair.get('QB0')!) // more points, but easy to replace
    expect(fair.get('K0')).toBe(1)
  })
  it('put the going rate in draft order', () => {
    const going = goingRates(pool, fair)
    const order = pool.filter((p) => p.position !== 'K').map((p) => going.get(p.player_id)!)
    expect(order).toEqual([...order].sort((a, b) => b - a))
    expect(order[0]).toBe(Math.max(...fair.values()))
  })
})

describe('during the auction', () => {
  const start = auctionState(pool, c, BUDGET, [])
  const price = (s: ReturnType<typeof auctionState>, id: string) => s.prices.find((p) => p.player.player_id === id)!
  it('starts with a full wallet and no inflation', () => {
    expect([start.money, start.spots, start.maxBid]).toEqual([200, 11, 190])
    expect(start.inflation).toBeCloseTo(0)
  })
  it('makes the rest dearer after a bargain and cheaper after an overpay', () => {
    const sold = (p: number): Sale[] => [{ id: 'RB0', price: p, mine: false }]
    expect(auctionState(pool, c, BUDGET, sold(5)).inflation).toBeGreaterThan(0.05)
    expect(auctionState(pool, c, BUDGET, sold(150)).inflation).toBeLessThan(-0.05)
    expect(price(auctionState(pool, c, BUDGET, sold(5)), 'WR0').worth).toBeGreaterThan(price(start, 'WR0').worth)
  })
  it('tracks your money and never suggests more than you can spend', () => {
    const s = auctionState(pool, c, BUDGET, [{ id: 'RB0', price: 100, mine: true }, { id: 'WR0', price: 85, mine: true }])
    expect([s.money, s.spots, s.maxBid]).toEqual([15, 9, 7])
    expect(Math.max(...s.prices.map((p) => p.worth))).toBeLessThanOrEqual(7)
    expect(s.prices.some((p) => p.player.player_id === 'RB0')).toBe(false)
  })
  it('values a second quarterback as a backup', () => {
    const s = auctionState(pool, c, BUDGET, [{ id: 'QB0', price: Math.round(fairPrices(pool, c, BUDGET).get('QB0')!), mine: true }])
    expect(price(s, 'QB1').fills).toBe(false)
    expect(price(s, 'QB1').worth).toBeLessThan(price(start, 'QB1').worth / 2)
    expect(price(s, 'K0').worth).toBe(1)
  })
  it('stops when your roster is full', () => {
    const mine = pool.slice(0, 11).map((p) => ({ id: p.player_id, price: 1, mine: true }))
    expect(auctionState(pool, c, BUDGET, mine)).toMatchObject({ spots: 0, maxBid: 0 })
  })
  it('ignores a player we do not know', () => {
    expect(auctionState(pool, c, BUDGET, [{ id: 'nobody', price: 10, mine: true }]).money).toBe(190)
    expect(byId('RB0').points).toBe(300)
  })
})
