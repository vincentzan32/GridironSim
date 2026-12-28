// Replays past drafts. One seat uses the new advice, the old advice, or plain ADP; everyone
// else drafts by ADP with noise. Teams are scored by what players REALLY did each week.
// Input (settings, pools, weekly points) comes from scripts/draft_backtest.py.
// Usage: node scripts/draft-backtest.ts <input.json> <shard> <shards>
import { readFileSync } from 'node:fs'
import { advise, botPick, lineup, rng, rounds, teamAt, totalPicks, type DraftConfig, type DraftPlayer, type Weights } from '../src/draft.ts'
import { advise as adviseOld } from './draft-old.ts'

interface Input {
  slots: Record<string, number>; bench: number; teams: number[]; repeats: number; modes: string[]; weights: Partial<Weights>
  seasons: Record<string, { pool: DraftPlayer[]; weeks: Record<string, (number | null)[]> }> // null = didn't play
}
const input = JSON.parse(readFileSync(process.argv[2], 'utf8')) as Input
const [shard, shards] = process.argv.slice(3).map(Number)
const OLD_SIMS = 12

/** Season points of the best lineup each week. `streamed` also lets a slot nobody could fill
 *  (byes, injuries) use the best undrafted player by draft position who played that week. */
function score(roster: DraftPlayer[], undrafted: DraftPlayer[], weeks: Record<string, (number | null)[]>, c: DraftConfig) {
  let [strict, streamed] = [0, 0]
  for (let w = 0; w < 17; w++) {
    const active = roster.flatMap((p) => { const x = weeks[p.player_id]?.[w]; return x == null ? [] : [{ ...p, points: x }] })
    const { starting } = lineup(active, c.slots)
    const pts = starting.reduce((s, x) => s + (x.player?.points ?? 0), 0)
    strict += pts
    streamed += pts
    const used = new Set<string>()
    for (const { slot } of starting.filter((x) => !x.player)) {
      const p = undrafted.find((u) => !used.has(u.player_id) && lineup([u], { [slot]: 1 }).starting[0]?.player && weeks[u.player_id]?.[w] != null)
      if (p) { used.add(p.player_id); streamed += weeks[p.player_id][w]! }
    }
  }
  return { strict, streamed }
}

let job = 0
for (const [season, { pool, weeks }] of Object.entries(input.seasons)) for (const teams of input.teams) {
  const board = [...pool].sort((a, b) => a.adp - b.adp)
  for (let slot = 1; slot <= teams; slot++) for (let rep = 0; rep < input.repeats; rep++) {
    if (job++ % shards !== shard) continue
    const c: DraftConfig = { teams, mySlot: slot, slots: input.slots, bench: input.bench }
    for (const mode of input.modes) {
      const rosters: DraftPlayer[][] = Array.from({ length: teams }, () => [])
      let avail = board
      for (let n = 0; n < totalPicks(c); n++) {
        const t = teamAt(n, teams)
        const left = rounds(c) - rosters[t].length
        // The same seed for the same pick in every mode, so opponents behave alike.
        const p = t !== slot - 1 ? botPick(avail, rosters[t], left, c, rng(rep * 100003 + slot * 1009 + n * 101))
          : mode === 'new' ? advise(pool, rosters, n, c, { weights: input.weights })[0].player
            : mode === 'old' ? adviseOld(pool, rosters, n, c, { sims: OLD_SIMS, seed: rep + 1 })[0].player
              : botPick(avail, rosters[t], left, c, rng(0), 0)
        rosters[t].push(p)
        avail = avail.filter((x) => x.player_id !== p.player_id)
      }
      const all = rosters.map((r) => score(r, avail, weeks, c))
      const mine = all[slot - 1]
      const at = (pos: string) => rosters[slot - 1].filter((p) => p.position === pos).length
      console.log(JSON.stringify({ season: Number(season), teams, slot, rep, mode, ...mine,
        rank: 1 + all.filter((x) => x.strict > mine.strict).length,
        QB: at('QB'), RB: at('RB'), WR: at('WR'), TE: at('TE'), K: at('K'), DEF: at('DEF') }))
    }
  }
}
