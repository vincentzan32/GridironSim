import { Link, useNavigate, useParams } from 'react-router-dom'
import { api } from '../api'
import { GamesChart, RangeAxis, RangeBar, RangeKey } from '../components/charts'
import { PlayerStats } from '../components/PlayerStats'
import { OwnerTag } from '../components/owners'
import { EmptyState, ErrorBox, GameTag, Icon, InjuryTag, Loading, PageTitle, PlayerSearch, PositionBadge, StatTile, WindTag } from '../components/ui'
import { pts, useAsync, useWidth } from '../hooks'
import { scoringLabel, useLeague } from '../league'
import { useOwners } from '../owners'

export default function Player() {
  const { id } = useParams()
  const nav = useNavigate()
  const detail = useAsync(() => (id ? api.player(id) : Promise.resolve(undefined)), [id])
  const owners = useOwners().data
  const { scoring } = useLeague()
  const d = detail.data
  const head = d?.projection ?? d?.upcoming[0]
  const who = d?.player ?? head  // injured and retired players have stats but no projection
  const domain: [number, number] = [
    Math.min(0, ...(d?.upcoming ?? []).map((u) => u.quantiles['0.10'])),
    Math.max(10, ...(d?.upcoming ?? []).map((u) => u.quantiles['0.90'])),
  ]
  const recent = d?.recent ?? []
  const last3 = recent.slice(-3)
  const avg3 = last3.length ? last3.reduce((s, g) => s + g.points, 0) / last3.length : null
  // The charts draw at the width their card has (narrower on a phone).
  const [rangeRef, rangeW] = useWidth()
  const [gamesRef, gamesW] = useWidth()

  return (
    <div>
      <div className="mb-6 max-w-md"><PlayerSearch onSelect={(p) => nav(`/player/${p.player_id}`)} placeholder="Search any player…" /></div>
      {!id && (
        <EmptyState icon={<Icon.search />} title="Look up a player">
          See a player's projections and range of outcomes, season stats, and how close our past projections came.
          Or browse the <Link to="/" className="font-medium text-[var(--accent)]">projections</Link>.
        </EmptyState>
      )}
      {detail.error && <ErrorBox error={detail.error} />}
      {id && !d && !detail.error && <Loading label="Loading player…" />}
      {d && who && (
        <PageTitle
          eyebrow={<span className="flex items-center gap-2"><PositionBadge pos={who.position} /><span>{who.team}</span>
            <InjuryTag status={head?.injury} />
            {d.player?.age != null && <span>Age {Math.floor(d.player.age)}</span>}
            {id && <OwnerTag owners={owners} playerId={id} long />}</span>}
          title={who.name ?? 'Player'} />
      )}
      {d && !head && (
        <p className="card mb-5 px-5 py-4 text-sm" role="note"><strong>No projection right now.</strong>{' '}
          <span className="muted">Injured, on a bye, off an active roster, or out of games. Stats are below.</span></p>
      )}
      {d && head && (
        <>
          <div className="grid grid-cols-1 gap-5 lg:grid-cols-5">
            <section className="card p-5 sm:p-6 lg:col-span-3">
              <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-2">
                <h2 className="font-semibold">Week {head.week} <span className="muted font-normal">vs {head.opponent}</span> <GameTag game={head.game} /> <WindTag mph={head.wind} /></h2>
                <RangeKey />
              </div>
              <div className="mt-5 grid grid-cols-2 gap-3 sm:grid-cols-4">
                <StatTile label="Projected" value={pts(head.mean)} sub="mean points" />
                <StatTile label="Floor" value={pts(head.quantiles['0.10'])} sub="10th percentile" />
                <StatTile label="Ceiling" value={pts(head.quantiles['0.90'])} sub="90th percentile" />
                <StatTile label="Last 3" value={avg3 != null ? pts(avg3) : '–'} sub="avg points" />
              </div>
              <div className="mt-6" ref={rangeRef}>
                {rangeW > 0 && <>
                  <RangeAxis domain={domain} width={Math.min(460, rangeW)} />
                  <RangeBar q={head.quantiles} mean={head.mean} domain={domain} width={Math.min(460, rangeW)} label={`Week ${head.week}`} />
                </>}
              </div>
              <p className="muted mt-2 text-xs">80% of simulated outcomes land between {pts(head.quantiles['0.10'])} and {pts(head.quantiles['0.90'])} points.</p>
            </section>
            <section className="card p-5 sm:p-6 lg:col-span-2">
              <h2 className="font-semibold">Recent games</h2>
              <p className="muted mb-3 text-xs">{scoringLabel(scoring)} points, last {recent.length} games played</p>
              {recent.length
                ? <div ref={gamesRef}>{gamesW > 0 && <GamesChart games={recent} width={Math.min(420, gamesW)} />}</div>
                : <p className="muted text-sm">No games yet.</p>}
              <details className="mt-2 text-sm">
                <summary className="muted cursor-pointer text-xs">Show as table</summary>
                <table className="mt-2 w-full text-sm">
                  <tbody>
                    {recent.map((g) => (
                      <tr key={`${g.season}-${g.week}`}><td className="muted py-0.5">{g.season} W{g.week}</td><td>vs {g.opponent}</td><td className="tabular text-right">{pts(g.points)}</td></tr>
                    ))}
                  </tbody>
                </table>
              </details>
            </section>
            <section className="card overflow-hidden lg:col-span-5">
              <h2 className="px-6 pt-5 pb-3 font-semibold">Rest of season</h2>
              <div className="overflow-x-auto">
                <table className="data-table">
                  <thead>
                    <tr>
                      <th className="py-2.5 pr-2 pl-6">Week</th><th className="px-2">Opp</th>
                      <th className="px-2 text-right">Proj</th><th className="px-2 text-right">Floor–ceiling</th>
                      <th className="hidden px-6 py-1 md:table-cell"><span className="sr-only">Range</span><RangeAxis domain={domain} width={340} /></th>
                    </tr>
                  </thead>
                  <tbody>
                    {d.upcoming.map((u) => (
                      <tr key={u.week}>
                        <td className="py-2 pr-2 pl-6 font-semibold">{u.week}</td>
                        <td className="muted px-2 text-xs font-medium">vs {u.opponent} <WindTag mph={u.wind} /></td>
                        <td className="tabular px-2 text-right text-[15px] font-bold">{pts(u.mean)}</td>
                        <td className="muted tabular px-2 text-right text-xs">{pts(u.quantiles['0.10'])}–{pts(u.quantiles['0.90'])}</td>
                        <td className="hidden px-6 md:table-cell"><RangeBar q={u.quantiles} mean={u.mean} domain={domain} width={340} label={`Week ${u.week}`} /></td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <p className="muted px-6 py-3 text-xs">Weeks missing from this list are byes, or weeks the player isn't on an active roster.</p>
            </section>
          </div>
        </>
      )}
      {d && who && id && <div className="mt-5"><PlayerStats id={id} position={who.position ?? ''} /></div>}
    </div>
  )
}
