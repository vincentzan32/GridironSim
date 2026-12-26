// Does the draft advice work? Replays past drafts: one team follows the advice, the rest draft
// by ADP, and every roster is scored with the points players REALLY scored that season.
// Projections for a season come from earlier seasons only. Input: scripts/draft_backtest.py.
import { readFileSync } from 'node:fs'
import { advise, botPick, lineup, rng, rounds, teamAt, totalPicks, type DraftConfig, type DraftPlayer } from '../src/draft.ts'

type P = DraftPlayer & { actual: number }
const data = JSON.parse(readFileSync(process.argv[2], 'utf8')) as Record<string, P[]>
const [teams, repeats, shard, shards] = process.argv.slice(3).map(Number)
const slots = { QB: 1, RB: 2, WR: 2, TE: 1, FLEX: 1, K: 1, DEF: 1 }
const real = (r: DraftPlayer[], c: DraftConfig) =>
  lineup(r.map((p) => ({ ...p, points: (p as P).actual })), c.slots).starting.reduce((s, x) => s + (x.player?.points ?? 0), 0)
let job = 0
for (const [season, pool] of Object.entries(data)) {
  for (let slot = 1; slot <= teams; slot++) for (let rep = 0; rep < repeats; rep++) {
    if (job++ % shards !== shard) continue
    const c: DraftConfig = { teams, mySlot: slot, slots, bench: 6 }
    for (const mode of ['advice', 'adp']) {
      const rand = rng(1000 * rep + slot)
      const rosters: DraftPlayer[][] = Array.from({ length: teams }, () => [])
      let avail = [...pool].sort((a, b) => a.adp - b.adp)
      for (let n = 0; n < totalPicks(c); n++) {
        const t = teamAt(n, teams)
        const p = t === slot - 1 && mode === 'advice'
          ? advise(pool, rosters, n, c, { sims: 12, seed: rep + 1 })[0].player
          : botPick(avail, rosters[t], rounds(c) - rosters[t].length, c, rand)
        rosters[t].push(p)
        avail = avail.filter((x) => x.player_id !== p.player_id)
      }
      const scores = rosters.map((r) => real(r, c))
      const mine = scores[slot - 1]
      const others = scores.filter((_, i) => i !== slot - 1)
      console.log(JSON.stringify({ season, slot, rep, mode, mine, others: others.reduce((a, b) => a + b) / others.length,
        rank: 1 + others.filter((x) => x > mine).length }))
    }
  }
}
