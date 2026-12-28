// Mock drafts following the advice, printed pick by pick.
// Usage: node scripts/sample-drafts.ts <board.json> <teams> <slot> [slot...]
import { readFileSync } from 'node:fs'
import { advise, botPick, DEFAULTS, rng, rounds, teamAt, totalPicks, type DraftConfig, type DraftPlayer } from '../src/draft.ts'

const pool = JSON.parse(readFileSync(process.argv[2], 'utf8')).players as DraftPlayer[]
const [teams, ...seats] = process.argv.slice(3).map(Number)
for (const mySlot of seats) {
  const c: DraftConfig = { ...DEFAULTS, teams, mySlot }
  const rosters: DraftPlayer[][] = Array.from({ length: teams }, () => [])
  let avail = [...pool].sort((a, b) => a.adp - b.adp)
  console.log(`\n${teams} teams, draft spot ${mySlot}`)
  for (let n = 0; n < totalPicks(c); n++) {
    const t = teamAt(n, teams)
    let p: DraftPlayer
    if (t === mySlot - 1) {
      const a = advise(pool, rosters, n, c)[0]
      p = a.player
      console.log(`${String(rosters[t].length + 1).padStart(2)}. ${p.position.padEnd(3)} ${p.name.padEnd(22)} ADP ${p.adp.toFixed(0).padStart(3)}`
        + `  VOR ${a.vor.toFixed(0).padStart(4)}  starts ${Math.round(a.starts * 100)}%  wait ${a.wait.toFixed(0).padStart(3)}  risk ${a.risk.toFixed(0)}  ${a.reason}`)
    } else p = botPick(avail, rosters[t], rounds(c) - rosters[t].length, c, rng(mySlot + n * 101))
    rosters[t].push(p)
    avail = avail.filter((x) => x !== p)
  }
}
