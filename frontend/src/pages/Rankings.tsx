import { useMemo, useState, type ReactNode } from 'react'
import { Link } from 'react-router-dom'
import { api } from '../api'
import { RangeAxis, RangeBar, RangeKey } from '../components/charts'
import { OwnerFilterSelect, OwnerTag } from '../components/owners'
import { ErrorBox, GameTag, InjuryTag, Loading, PageTitle, PositionBadge, Segmented, WindTag } from '../components/ui'
import { pts, useAsync, useCanHover, useMediaQuery, usePhone, versus } from '../hooks'
import { scoringAdj, useLeague } from '../league'
import { matchesOwner, useOwners, type OwnerFilter } from '../owners'

const POSITIONS = ['ALL', 'QB', 'RB', 'WR', 'TE', 'K', 'DEF'] as const
const BAR_W = 300

export default function Rankings() {
  const [rest, setRest] = useState(false)
  const [pos, setPos] = useState<(typeof POSITIONS)[number]>('ALL')
  const meta = useAsync(() => api.meta(), [])
  const [week, setWeek] = useState<number | undefined>()
  const [show, setShow] = useState<OwnerFilter>('all')
  const { data: owners, loading: ownersLoading } = useOwners()
  const { scoring } = useLeague()
  // Filtering by owner happens here, so fetch deeper when it's on: the top 150 overall
  // might hold only a handful of free agents.
  const limit = show === 'all' ? 150 : 500
  const position = pos === 'ALL' ? undefined : pos
  const proj = useAsync(() => api.projections(week, position, limit), [week, position, limit])
  const weeks = useMemo(() => {
    const first = meta.data?.next_week ?? 0
    return first ? Array.from({ length: 19 - first }, (_, i) => first + i) : []
  }, [meta.data])

  const rows = (proj.data ?? []).filter((r) => matchesOwner(owners, r.player_id, show)).slice(0, 150)
  const domain: [number, number] = [
    Math.min(0, ...rows.map((r) => r.quantiles['0.10'])),
    Math.max(10, ...rows.map((r) => r.quantiles['0.90'])),
  ]
  const shownWeek = rows[0]?.week ?? meta.data?.next_week
  // Phones get three columns (#, player, points): team, opponent and manager move under
  // the name, and the 80% range under the points. Range bars show from 1024px up.
  const phone = usePhone()
  const bars = useMediaQuery('(min-width: 1024px)')
  const canHover = useCanHover()

  const controls = (
    <>
      <Segmented label="Position" options={POSITIONS} value={pos} onChange={setPos} />
      <OwnerFilterSelect owners={owners} loading={ownersLoading} value={show} onChange={setShow} />
      <select className="input w-40 text-sm font-medium max-sm:min-w-0 max-sm:flex-1" value={rest ? 'rest' : shownWeek ?? ''} aria-label="Week"
        onChange={(e) => {
          setRest(e.target.value === 'rest')
          if (e.target.value !== 'rest') setWeek(Number(e.target.value))
        }}>
        {!weeks.length && <option value="">This week</option>}
        {weeks.map((w) => <option key={w} value={w}>Week {w}</option>)}
        {weeks.length > 1 && <option value="rest">Rest of season</option>}
      </select>
    </>
  )
  if (rest) return <RestOfSeason position={position} limit={limit} show={show} controls={controls} />

  return (
    <div>
      <PageTitle
        eyebrow={meta.data ? `${meta.data.season} season` : undefined}
        title={shownWeek ? `Week ${shownWeek} projections` : 'Weekly projections'}
        sub={`Projected ${scoringAdj(scoring)} points with the range of likely outcomes.${bars ? ` ${canHover ? 'Hover' : 'Tap'} a bar for details.` : ''}`}
        actions={controls} />
      {proj.error && <ErrorBox error={proj.error} />}
      {!proj.data && !proj.error && <Loading label="Loading projections…" rows={10} />}
      {proj.data && (
        <div className="card overflow-hidden refreshing" data-loading={proj.loading}>
          <div className="flex flex-wrap items-center justify-between gap-3 border-b py-3 pad-x" style={{ borderColor: 'var(--border)' }}>
            <span className="muted text-sm"><strong className="text-[var(--text)]">{rows.length}</strong> players</span>
            {bars && <RangeKey />}
          </div>
          <div className="sm:max-h-[70vh] sm:overflow-y-auto">
            <table className="data-table edge">
              <thead>
                <tr>
                  <th className="w-10 py-2.5 pr-2 sm:w-14">#</th>
                  <th className="px-2 py-2.5">Player</th>
                  {owners && !phone && <th className="px-2 py-2.5">Manager</th>}
                  {!phone && <th className="px-2 py-2.5">Opp</th>}
                  <th className="py-2.5 pl-2 text-right end-sm sm:pr-2">Proj</th>
                  <th className="hidden py-2.5 pl-2 text-right sm:table-cell end-lg lg:pr-2">Floor–ceiling</th>
                  <th className="hidden py-1 pl-4 lg:table-cell"><span className="sr-only">Range</span><RangeAxis domain={domain} width={BAR_W} /></th>
                </tr>
              </thead>
              <tbody>
                {rows.map((r, i) => (
                  <tr key={r.player_id}>
                    <td className="muted tabular py-2 pr-2 text-xs font-semibold">{i + 1}</td>
                    <td className="px-2 py-2">
                      <span className="flex items-center gap-2.5">
                        <PositionBadge pos={r.position} />
                        {phone ? (
                          <span className="min-w-0">
                            <Link to={`/player/${r.player_id}`} className="font-semibold hover:text-[var(--primary)] hover:underline">{r.name}</Link> <InjuryTag status={r.injury} /> <GameTag game={r.game} /> <WindTag mph={r.wind} />
                            <span className="mt-0.5 flex min-h-[18px] flex-wrap items-center gap-x-2 gap-y-1">
                              <span className="muted text-xs font-medium">{r.team}{r.opponent ? ` ${versus(r)}` : ''}</span>
                              {owners && <OwnerTag owners={owners} playerId={r.player_id} />}
                            </span>
                          </span>
                        ) : (
                          <>
                            <Link to={`/player/${r.player_id}`} className="font-semibold hover:text-[var(--primary)] hover:underline">{r.name}</Link> <InjuryTag status={r.injury} /> <GameTag game={r.game} /> <WindTag mph={r.wind} />
                            <span className="muted text-xs font-medium">{r.team}</span>
                          </>
                        )}
                      </span>
                    </td>
                    {owners && !phone && <td className="px-2 py-2"><OwnerTag owners={owners} playerId={r.player_id} /></td>}
                    {!phone && <td className="muted px-2 py-2 text-xs font-medium whitespace-nowrap">{r.opponent ? versus(r) : '–'}</td>}
                    <td className="tabular py-2 pl-2 text-right text-[15px] font-bold end-sm sm:pr-2">
                      {pts(r.mean)}
                      {phone && (
                        <span className="muted block text-xs font-medium whitespace-nowrap" title="80% of outcomes">
                          {pts(r.quantiles['0.10'])}–{pts(r.quantiles['0.90'])}
                        </span>
                      )}
                    </td>
                    <td className="muted tabular hidden py-2 pl-2 text-right text-xs whitespace-nowrap sm:table-cell end-lg lg:pr-2">
                      {pts(r.quantiles['0.10'])}–{pts(r.quantiles['0.90'])}
                    </td>
                    <td className="hidden py-1 pl-4 lg:table-cell">
                      <RangeBar q={r.quantiles} mean={r.mean} domain={domain} width={BAR_W} label={r.name ?? undefined} />
                    </td>
                  </tr>
                ))}
                {rows.length === 0 && (
                  <tr><td colSpan={7} className="muted px-5 py-8 text-center text-sm">No projected players match this filter.</td></tr>
                )}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  )
}

/** Points added up over the games left: who to pick up or trade for, not who to start. */
function RestOfSeason({ position, limit, show, controls }: {
  position?: string; limit: number; show: OwnerFilter; controls: ReactNode
}) {
  const { data, error, loading } = useAsync(() => api.restOfSeason(position, limit), [position, limit])
  const owners = useOwners().data
  const { scoring } = useLeague()
  const phone = usePhone()
  const rows = (data?.players ?? []).filter((r) => matchesOwner(owners, r.player_id, show)).slice(0, 150)
  // Early in the season there are too many weeks for columns; the average still shows.
  const weekly = !phone && data != null && data.weeks.length <= 6
  const last = data?.weeks.at(-1)
  return (
    <div>
      <PageTitle eyebrow={data ? `${data.season} season` : undefined} title="Rest of season"
        sub={`Projected ${scoringAdj(scoring)} points added up over the games left${last ? ` through week ${last}` : ''}. Games already started don't count.`}
        actions={controls} />
      {error && <ErrorBox error={error} />}
      {!data && !error && <Loading label="Loading projections…" rows={10} />}
      {data && (
        <div className="card overflow-hidden refreshing" data-loading={loading}>
          <div className="sm:max-h-[70vh] sm:overflow-y-auto">
            <table className="data-table edge">
              <thead>
                <tr>
                  <th className="w-10 py-2.5 pr-2 sm:w-14">#</th>
                  <th className="px-2 py-2.5">Player</th>
                  {owners && !phone && <th className="px-2 py-2.5">Manager</th>}
                  {weekly && data.weeks.map((w) => <th key={w} className="px-2 py-2.5 text-right">Wk {w}</th>)}
                  <th className="px-2 py-2.5 text-right max-[374px]:hidden">Per game</th>
                  <th className="py-2.5 pl-2 text-right">Total</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((r, i) => (
                  <tr key={r.player_id}>
                    <td className="muted tabular py-2 pr-2 text-xs font-semibold">{i + 1}</td>
                    <td className="px-2 py-2">
                      <span className="flex items-center gap-2.5">
                        <PositionBadge pos={r.position} />
                        <span className="min-w-0">
                          <Link to={`/player/${r.player_id}`} className="font-semibold hover:text-[var(--primary)] hover:underline">{r.name}</Link> <InjuryTag status={r.injury} /> <span className="muted text-xs font-medium">{r.team}</span>
                          {phone && owners && <span className="mt-0.5 block"><OwnerTag owners={owners} playerId={r.player_id} /></span>}
                        </span>
                      </span>
                    </td>
                    {owners && !phone && <td className="px-2 py-2"><OwnerTag owners={owners} playerId={r.player_id} /></td>}
                    {weekly && r.weeks.map((p, j) => (
                      <td key={data.weeks[j]} className="muted tabular px-2 py-2 text-right text-sm">{p == null ? '–' : pts(p)}</td>
                    ))}
                    <td className="muted tabular px-2 py-2 text-right text-sm max-[374px]:hidden">{pts(r.per_game)}</td>
                    <td className="tabular py-2 pl-2 text-right text-[15px] font-bold">{pts(r.total)}</td>
                  </tr>
                ))}
                {rows.length === 0 && (
                  <tr><td colSpan={12} className="muted px-5 py-8 text-center text-sm">No projected players match this filter.</td></tr>
                )}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  )
}
