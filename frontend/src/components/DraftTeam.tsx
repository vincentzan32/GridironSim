import { lineup, type DraftConfig, type DraftPlayer } from '../draft'
import { slotLabel } from './slots'

export function MyTeam({ roster, c }: { roster: DraftPlayer[]; c: DraftConfig }) {
  const { starting, bench } = lineup(roster, c.slots)
  const total = starting.reduce((s, x) => s + (x.player?.points ?? 0), 0)
  return (
    <section className="card p-5" aria-label="Your team">
      <div className="mb-3 flex items-baseline justify-between"><h2 className="font-semibold">Your team</h2>
        <span className="muted tabular text-xs">{Math.round(total)} starter points</span></div>
      <ul className="space-y-1.5 text-sm">
        {starting.map((s, i) => (
          <li key={i} className="flex items-center gap-3">
            <span className="faint w-16 shrink-0 text-xs font-semibold">{slotLabel(s.slot)}</span>
            {s.player ? <><span className="truncate font-medium">{s.player.name}</span><span className="muted tabular ml-auto">{Math.round(s.player.points)}</span></>
              : <span className="faint">Empty</span>}
          </li>
        ))}
        {bench.map((p) => (
          <li key={p.player_id} className="flex items-center gap-3">
            <span className="faint w-16 shrink-0 text-xs font-semibold">Bench</span>
            <span className="muted truncate">{p.name} <span className="faint text-xs">{p.position}</span></span>
            <span className="faint tabular ml-auto">{Math.round(p.points)}</span>
          </li>
        ))}
      </ul>
    </section>
  )
}
