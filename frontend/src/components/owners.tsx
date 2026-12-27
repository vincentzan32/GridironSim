import type { Owners } from '../api'
import { ownerOf, type OwnerFilter } from '../owners'

/** A small pill: "You" for your players, the manager's name for others, "FA" for free agents.
 * `long` spells it out ("Your team", "Owned by …", "Free agent") where there's room. */
export function OwnerTag({ owners, playerId, long = false }: { owners: Owners | undefined; playerId: string; long?: boolean }) {
  const o = ownerOf(owners, playerId)
  if (!o) return null
  const base = 'tag !block w-fit shrink-0 truncate ' + (long ? 'max-w-60 tracking-normal normal-case' : 'max-w-28 max-[374px]:max-w-16 sm:max-w-40')
  if (!o.teamId) {
    return <span className={base} style={{ background: 'transparent', boxShadow: 'inset 0 0 0 1px var(--border)' }}
      title="Free agent: not on any roster in your league" data-testid="owner-tag">{long ? 'Free agent' : 'FA'}</span>
  }
  const manager = o.team?.owner || o.team?.name || 'another team'
  const label = o.mine ? (long ? 'Your team' : 'You') : (long ? `Owned by ${manager}` : manager)
  return (
    <span className={`${base} ${o.mine ? 'tag-strong' : ''}`} data-testid="owner-tag"
      title={o.team ? `${o.team.name}${o.team.owner && o.team.owner !== o.team.name ? ` (${o.team.owner})` : ''}` : undefined}>
      {label}
    </span>
  )
}

/** "Show: all / free agents / my team / one team" picker. Hidden until owners load. */
export function OwnerFilterSelect({ owners, loading, value, onChange }: {
  owners: Owners | undefined; loading?: boolean; value: OwnerFilter; onChange: (f: OwnerFilter) => void
}) {
  // Until the league loads (or without one), keep the space, so nothing jumps when it arrives.
  if (!owners) return loading ? <select className="input w-44 text-sm font-medium max-sm:min-w-0 max-sm:flex-1" disabled aria-label="Show players"><option>All players</option></select> : null
  return (
    <select className="input w-44 text-sm font-medium max-sm:min-w-0 max-sm:flex-1" value={value} aria-label="Show players"
      onChange={(e) => onChange(e.target.value as OwnerFilter)}>
      <option value="all">All players</option>
      <option value="available">Free agents</option>
      {owners.my_team_id && <option value="mine">My team</option>}
      <optgroup label="By team">
        {owners.teams.map((t) => (
          <option key={t.team_id} value={`team:${t.team_id}`}>
            {t.name}{t.owner && t.owner !== t.name ? ` (${t.owner})` : ''}
          </option>
        ))}
      </optgroup>
    </select>
  )
}
