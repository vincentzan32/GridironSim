import { describe, expect, it } from 'vitest'
import {
  advise, botPick, DEFAULTS, demand, expectedBest, gain, lasts, legal, lineup, nextPick, openSlots, replacement, riskOf,
  rng, rounds, standings, startShare, teamAt, totalPicks, WEIGHTS, type DraftConfig, type DraftPlayer,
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

describe('legal lineups', () => {
  it('only restricts a pick when a starting slot would go unfilled', () => {
    expect(legal('K', [], 12, c)).toBe(true) // allowed, just not worth it
    const roster = [p('QB', 300), p('RB', 200), p('RB', 190), p('RB', 180), p('WR', 170), p('WR', 160), p('K', 1), p('DEF', 1)]
    expect(legal('WR', roster, 2, c)).toBe(true)
    expect(legal('WR', roster, 1, c)).toBe(false) // only the tight end is missing
    expect(legal('TE', roster, 1, c)).toBe(true)
  })
})

/** A deep, realistic board: points fall with rank, quarterbacks score most but fall slowly. */
const SHAPE: Record<string, [number, number, number]> = { // points of the best, drop per rank, players
  QB: [350, 5, 40], RB: [300, 4, 80], WR: [300, 3.5, 90], TE: [220, 6, 35], K: [140, 1, 32], DEF: [130, 1, 32],
}
const rankAdp: Record<string, (r: number) => number> = {
  QB: (r) => 26 + r * 8, RB: (r) => 1.5 + r * 2.6, WR: (r) => 2 + r * 2.5, TE: (r) => 16 + r * 11, K: (r) => 125 + r * 4, DEF: (r) => 122 + r * 4,
}
const board: DraftPlayer[] = Object.entries(SHAPE).flatMap(([position, [top, drop, n]]) =>
  Array.from({ length: n }, (_, r) => {
    const points = Math.max(5, top - drop * r)
    return { player_id: `${position}${r + 1}`, name: `${position}${r + 1}`, position, team: null, points, adp: rankAdp[position](r), low: points * 0.5, high: points * 1.5 }
  })).sort((a, b) => a.adp - b.adp)
const by = (id: string) => board.find((x) => x.player_id === id)!
const league = (teams: number, mySlot = 1, patch: Partial<DraftConfig> = {}): DraftConfig => ({ teams, mySlot, slots: DEFAULTS.slots, bench: DEFAULTS.bench, ...patch })

describe.each([8, 10, 12, 14])('%i teams', (teams) => {
  it('sets replacement level by league-wide demand, flexes included', () => {
    const r = replacement(board, league(teams))
    const pts = (pos: string, starters: number) => by(`${pos}${starters + 1}`).points
    for (const pos of ['QB', 'TE', 'K', 'DEF']) expect(r[pos]).toBe(pts(pos, teams))
    // The flex spots go to the best RBs, WRs and TEs left once two of each (one TE) start everywhere.
    const rest = [['RB', 2], ['WR', 2], ['TE', 1]].flatMap(([pos, n]) => board.filter((x) => x.position === pos).slice((n as number) * teams))
    const flex = rest.sort((a, b) => b.points - a.points).slice(0, teams)
    for (const pos of ['RB', 'WR']) expect(r[pos]).toBe(pts(pos, 2 * teams + flex.filter((x) => x.position === pos).length))
    const need = demand(board, league(teams))
    expect(need.QB).toBeCloseTo(1)
    expect(need.RB + need.WR + need.TE).toBeCloseTo(6)
  })
  it('knows the gap to the next pick from the first, middle and last spot', () => {
    for (const slot of [1, teams / 2, teams]) {
      const conf = league(teams, slot)
      const first = nextPick(0, slot - 1, conf)!
      const second = nextPick(first + 1, slot - 1, conf)!
      const third = nextPick(second + 1, slot - 1, conf)!
      expect(first).toBe(slot - 1)
      expect(second - first).toBe(2 * (teams - slot) + 1) // round 2 runs backwards
      expect(third - second).toBe(2 * slot - 1)
    }
  })
  it('ends every draft with a legal lineup, from the first, middle and last spot', () => {
    for (const slot of [1, teams / 2, teams]) {
      const conf = league(teams, slot)
      for (const r of mock(conf)) {
        expect(r).toHaveLength(rounds(conf))
        expect(openSlots(r, conf.slots)).toEqual([])
      }
    }
  }, 60_000)
})

describe('replacement level', () => {
  it('drops at every position when the league grows', () => {
    const [small, big] = [replacement(board, league(8)), replacement(board, league(12))]
    for (const pos of Object.keys(small)) expect(big[pos]).toBeLessThan(small[pos])
  })
  it('counts superflex spots as quarterbacks when they score most', () => {
    const slots = { QB: 1, RB: 2, WR: 2, TE: 1, FLEX: 1, SUPER_FLEX: 1, K: 1, DEF: 1 }
    const r = replacement(board, league(8, 1, { slots }))
    expect(r.QB).toBe(by('QB17').points) // two a team
    expect(r.RB).toBe(replacement(board, league(8)).RB)
    expect(replacement([p('K', 5)], league(2)).K).toBe(0) // nobody left over
  })
  it('works for any league shape', () => {
    for (const conf of [league(6, 6), league(9, 5, { bench: 3 }), league(16, 1, { bench: 2, slots: { QB: 1, RB: 1, WR: 3, TE: 1, SUPER_FLEX: 1 } })]) {
      for (const r of mock(conf)) expect(openSlots(r, conf.slots)).toEqual([])
    }
  }, 60_000)
})

describe('leagues without some positions', () => {
  it('has nobody draft a kicker or defense that nobody can start', () => {
    const conf = league(8, 3, { slots: { QB: 1, RB: 2, WR: 2, TE: 1, FLEX: 1 } })
    expect(mock(conf).flat().some((x) => ['K', 'DEF'].includes(x.position))).toBe(false)
  })
})

describe('waiting', () => {
  it('turns ADP into odds of lasting', () => {
    expect(lasts(5, 0, 20)).toBeLessThan(0.01)
    expect(lasts(80, 0, 20)).toBeGreaterThan(0.99)
    expect(lasts(20, 10, 19)).toBeGreaterThan(0.3)
    expect(lasts(20, 10, 19)).toBeLessThan(0.7)
    expect(lasts(30, 10, 25)).toBeGreaterThan(lasts(30, 10, 30))
    expect(lasts(10, 60, 70)).toBeLessThan(0.2) // long overdue: he won't last much longer
  })
  it('expects the best player left, allowing for each one going', () => {
    const [best, second] = expectedBest([{ value: 100, lasts: 0.5 }, { value: 80, lasts: 1 }, { value: 60, lasts: 1 }], 2)
    expect(best).toBeCloseTo(90) // half the time 100, else 80
    expect(second).toBeCloseTo(70)
  })
})

describe('need and risk', () => {
  it('counts a backup for as often as he would start', () => {
    expect(startShare(1, 1, 0.8)).toBe(1)
    expect(startShare(2, 1, 0.8)).toBeCloseTo(0.2)
    expect(startShare(3, 2, 0.8)).toBeCloseTo(0.36) // either of two is out
    expect(startShare(3, 2.5, 0.8)).toBeCloseTo(0.68) // half a flex spot is his anyway
  })
  it('values uncertainty, since a bust can be benched', () => {
    const x = { ...p('RB', 100), low: 50, high: 150 }
    expect(gain(x, 100, 0, 0)).toBe(100)
    expect(gain(x, 50, 100, 0)).toBe(0)
    expect(gain(x, 50, 100, 1)).toBeGreaterThan(0)
  })
  it('discounts missed games without writing anyone off', () => {
    const at = (last_games: number | null | undefined) => riskOf({ ...p('RB', 200), age: 24, last_games }, WEIGHTS)
    expect(at(5)).toBeGreaterThan(at(17))
    expect(at(5)).toBeLessThan(0.5)
    expect(at(17)).toBeLessThan(0) // durable
    expect(at(undefined)).toBe(0)
    expect(riskOf({ ...p('RB', 200), age: 24, last_games: 15 }, WEIGHTS, 15)).toBe(at(17)) // season not over
  })
})

/** Everyone drafts from the realistic board; spot `mySlot` follows the advice. */
function mock(conf: DraftConfig): DraftPlayer[][] {
  const rosters: DraftPlayer[][] = Array.from({ length: conf.teams }, () => [])
  let avail = board
  for (let n = 0; n < totalPicks(conf); n++) {
    const t = teamAt(n, conf.teams)
    const x = t === conf.mySlot - 1 ? advise(board, rosters, n, conf)[0].player
      : botPick(avail, rosters[t], rounds(conf) - rosters[t].length, conf, rng(n))
    rosters[t].push(x)
    avail = avail.filter((y) => y !== x)
  }
  return rosters
}

describe('strategy comes out of the score', () => {
  const conf = league(8)
  /** The board at my turn in round `round`, with everyone up to that ADP gone except `keep`. */
  const at = (round: number, mine: string[], keep: string[] = []) => {
    const n = nextPick(8 * (round - 1), 0, conf)!
    const others = board.filter((x) => !mine.includes(x.player_id) && !keep.includes(x.player_id)).slice(0, n - mine.length)
    const rosters: DraftPlayer[][] = Array.from({ length: 8 }, () => [])
    rosters[0] = mine.map(by)
    others.forEach((x, i) => rosters[1 + (i % 7)].push(x))
    return advise(board, rosters, n, conf)
  }
  it('puts a second quarterback far below running backs and receivers when those are thin', () => {
    const a = at(7, ['QB2', 'RB3', 'RB12', 'WR4', 'WR14', 'TE2'])
    const best = (pos: string) => a.find((x) => x.player.position === pos)!
    expect(['RB', 'WR']).toContain(a[0].player.position)
    expect(best('QB').behind).toBeGreaterThan(10)
    expect(best('QB').starts).toBeLessThan(best('RB').starts)
  })
  it('still takes an elite quarterback who falls far enough', () => {
    const a = at(7, ['RB3', 'RB12', 'WR4', 'WR14', 'WR20', 'TE2'], ['QB1']) // the next pick is 15 away
    expect(a[0].player.player_id).toBe('QB1')
  })
  it('explains every option', () => {
    const a = at(3, ['RB3', 'WR8'])
    expect(a.every((x) => x.reason.length > 10 && Number.isFinite(x.vor + x.wait + x.risk + x.starts))).toBe(true)
    expect(a[0].reason).toContain('Fills an open')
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
  it('is repeatable, ranks by score, and says who will last', () => {
    const empty: DraftPlayer[][] = [[], [], [], []]
    const a = advise(pool, empty, 0, c)
    expect(a).toEqual(advise(pool, empty, 0, c))
    expect(a[0].behind).toBe(0)
    expect(a.map((x) => x.behind)).toEqual([...a.map((x) => x.behind)].sort((x, y) => x - y))
    expect(a.every((x) => x.nextTurn != null && x.nextTurn >= 0 && x.nextTurn <= 1)).toBe(true)
    expect(['K', 'DEF']).not.toContain(a[0].player.position)
  })
  it('never suggests a drafted player, and has no "next turn" on the last pick', () => {
    const rosters = play(1, (avail, r) => botPick(avail, r[1], rounds(c) - r[1].length, c, rng(1)))
    const last = nextPick(44, 0, c)! // team 1 picks last in an even round
    const before = rosters.map((r, t) => (t === 0 ? r.slice(0, -1) : r))
    const taken = new Set(before.flat().map((x) => x.player_id))
    const a = advise(pool, before, last, c)
    expect(a.length).toBeGreaterThan(0)
    expect(a.every((x) => !taken.has(x.player.player_id) && x.nextTurn === null)).toBe(true)
  })
  it('drafts a full, legal team that beats the computer teams on paper', () => {
    const rosters = play(1, (_, r, n) => advise(pool, r, n, c)[0].player)
    for (const r of rosters) {
      expect(r).toHaveLength(rounds(c))
      expect(openSlots(r, c.slots)).toEqual([])
    }
    expect(new Set(rosters.flat().map((x) => x.player_id)).size).toBe(totalPicks(c))
    expect(standings(rosters, c)[0].team).toBe(1)
  })
})
