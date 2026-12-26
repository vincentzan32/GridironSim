import { describe, expect, it } from 'vitest'
import {
  advise, allowed, botPick, lineup, nextPick, openSlots, replacement, rng, rosterValue, rounds, standings, teamAt,
  totalPicks, valuePick, type DraftConfig, type DraftPlayer,
} from './draft'

const c: DraftConfig = { teams: 4, mySlot: 2, slots: { QB: 1, RB: 2, WR: 2, TE: 1, FLEX: 1, K: 1, DEF: 1 }, bench: 3 }
let adp = 0
const p = (position: string, points: number): DraftPlayer =>
  ({ player_id: `${position}${points}`, name: `${position} ${points}`, position, team: null, adp: ++adp, points })

/** A board where every position falls off with rank, in ADP order. */
const pool: DraftPlayer[] = ['RB', 'WR', 'QB', 'TE', 'K', 'DEF']
  .flatMap((pos, i) => Array.from({ length: i < 2 ? 24 : 10 }, (_, r) => ({
    player_id: `${pos}${r}`, name: `${pos} ${r}`, position: pos, team: null,
    points: [300, 290, 340, 220, 130, 120][i] - r * [9, 6, 5, 11, 1, 1][i], adp: 0,
  })))
  .sort((a, b) => (b.points - (b.position === 'QB' ? 150 : 0)) - (a.points - (a.position === 'QB' ? 150 : 0)))
  .map((x, i) => ({ ...x, adp: i + 1 }))

describe('draft order', () => {
  it('snakes', () => {
    expect([0, 1, 2, 3, 4, 5, 6, 7, 8].map((n) => teamAt(n, 4))).toEqual([0, 1, 2, 3, 3, 2, 1, 0, 0])
    expect(rounds(c)).toBe(12)
    expect(totalPicks(c)).toBe(48)
  })
  it('finds the next pick of a team', () => {
    expect(nextPick(0, 1, c)).toBe(1)
    expect(nextPick(2, 1, c)).toBe(6)
    expect(nextPick(47, 1, c)).toBeNull()
  })
  it('has repeatable randomness between 0 and 1', () => {
    const [a, b] = [rng(5), rng(5)]
    const xs = Array.from({ length: 100 }, a)
    expect(xs).toEqual(Array.from({ length: 100 }, b))
    expect(Math.min(...xs)).toBeGreaterThanOrEqual(0)
    expect(Math.max(...xs)).toBeLessThan(1)
  })
})

describe('lineups', () => {
  it('fills fixed slots before the flex', () => {
    const roster = [p('RB', 200), p('RB', 180), p('RB', 150), p('RB', 90), p('TE', 100)]
    const { starting, bench } = lineup(roster, c.slots)
    expect(starting.find((s) => s.slot === 'FLEX')?.player?.points).toBe(150)
    expect(bench.map((x) => x.points)).toEqual([90])
    expect(openSlots(roster, c.slots).sort()).toEqual(['DEF', 'K', 'QB', 'WR', 'WR'])
  })
  it('lets a superflex take a second quarterback', () => {
    const { starting } = lineup([p('QB', 300), p('QB', 250)], { QB: 1, SUPER_FLEX: 1 })
    expect(starting.every((s) => s.player)).toBe(true)
  })
})

describe('what a roster may take', () => {
  it('leaves kickers and defenses for the end, one each', () => {
    expect(allowed('K', [], 12, c)).toBe(false)
    expect(allowed('K', [], 3, c)).toBe(true)
    expect(allowed('K', [p('K', 100)], 3, c)).toBe(false)
  })
  it('allows one spare quarterback', () => {
    expect(allowed('QB', [p('QB', 300)], 10, c)).toBe(true)
    expect(allowed('QB', [p('QB', 300), p('QB', 290)], 10, c)).toBe(false)
  })
  it('forces open starting slots when picks run out', () => {
    const roster = [p('QB', 300), p('RB', 200), p('RB', 190), p('RB', 180), p('WR', 170), p('WR', 160), p('K', 1), p('DEF', 1)]
    expect(allowed('WR', roster, 1, c)).toBe(false) // only the tight end is missing
    expect(allowed('TE', roster, 1, c)).toBe(true)
  })
})

describe('value', () => {
  it('replacement level counts league-wide demand, flex included', () => {
    const r = replacement(pool, c)
    expect(r.QB).toBe(340 - 4 * 5) // four starters, so the fifth is free
    expect(r.RB).toBeLessThan(300 - 8 * 9 + 1)
    expect(Object.keys(r).sort()).toEqual(['DEF', 'K', 'QB', 'RB', 'TE', 'WR'])
    expect(replacement([p('K', 5)], { ...c, teams: 2 }).K).toBe(0) // nobody left over
  })
  it('counts starters fully and the bench a little', () => {
    const repl = { RB: 100 }
    const three = [p('RB', 200), p('RB', 200), p('RB', 200)]
    expect(rosterValue(three, c, repl)).toBe(600)
    expect(rosterValue([...three, p('RB', 150)], c, repl)).toBeCloseTo(610)
    expect(rosterValue([...three, p('RB', 50)], c, repl)).toBe(600) // worse than a free pickup
  })
  it('takes the best value it can use', () => {
    const repl = replacement(pool, c)
    expect(valuePick(pool, [], 12, c, repl).position).not.toBe('K')
    const only = [p('K', 100)]
    expect(valuePick(only, [], 12, c, {})).toBe(only[0]) // nothing sensible left: take anyone
  })
})

/** Everyone drafts; team `me` follows `pick`. */
function play(me: number, pick: (avail: DraftPlayer[], rosters: DraftPlayer[][], n: number) => DraftPlayer) {
  const rand = rng(3)
  const rosters: DraftPlayer[][] = Array.from({ length: c.teams }, () => [])
  let avail = pool
  for (let n = 0; n < totalPicks(c); n++) {
    const t = teamAt(n, c.teams)
    const x = t === me ? pick(avail, rosters, n) : botPick(avail, rosters[t], rounds(c) - rosters[t].length, c, rand)
    rosters[t].push(x)
    avail = avail.filter((y) => y !== x)
  }
  return rosters
}

describe('advice', () => {
  it('is repeatable, ranks by cost, and says who will last', () => {
    const empty: DraftPlayer[][] = [[], [], [], []]
    const a = advise(pool, empty, 0, c, { sims: 8 })
    expect(a).toEqual(advise(pool, empty, 0, c, { sims: 8 }))
    expect(a[0].cost).toBe(0)
    expect(a.map((x) => x.cost)).toEqual([...a.map((x) => x.cost)].sort((x, y) => x - y))
    expect(a.every((x) => x.nextTurn != null && x.nextTurn >= 0 && x.nextTurn <= 1)).toBe(true)
    expect(a.some((x) => x.player.position === 'K')).toBe(false)
  })
  it('never suggests a drafted player, and has no "next turn" on the last pick', () => {
    const rosters = play(1, (avail, r) => botPick(avail, r[1], rounds(c) - r[1].length, c, rng(1)))
    const last = nextPick(44, 0, c)! // team 1 picks last in an even round
    const before = rosters.map((r, t) => (t === 0 ? r.slice(0, -1) : r))
    const taken = new Set(before.flat().map((x) => x.player_id))
    const a = advise(pool, before, last, c, { sims: 2 })
    expect(a.length).toBeGreaterThan(0)
    expect(a.every((x) => !taken.has(x.player.player_id) && x.nextTurn === null)).toBe(true)
  })
  it('drafts a full, legal team that beats the computer teams on paper', () => {
    const rosters = play(1, (_, r, n) => advise(pool, r, n, c, { sims: 6 })[0].player)
    for (const r of rosters) {
      expect(r).toHaveLength(rounds(c))
      expect(openSlots(r, c.slots)).toEqual([])
    }
    expect(new Set(rosters.flat().map((x) => x.player_id)).size).toBe(totalPicks(c))
    expect(standings(rosters, c)[0].team).toBe(1)
  })
})
