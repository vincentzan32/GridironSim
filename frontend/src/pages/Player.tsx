import { Link, useNavigate, useParams } from 'react-router-dom'
import { api } from '../api'
import { GamesChart, RangeAxis, RangeBar, RangeKey } from '../components/charts'
import { PlayerStats } from '../components/PlayerStats'
import { OwnerTag } from '../components/owners'
import { EmptyState, ErrorBox, GameTag, Icon, InjuryTag, Loading, PageTitle, PlayerSearch, PositionBadge, StatTile, WindTag } from '../components/ui'
import { pts, useAsync, useWidth, versus } from '../hooks'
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
      {!id && <PageTitle title="Players" sub="Look anyone up to see what we expect from them, and how close we've been." />}
      <div className="mb-6"><PlayerSearch onSelect={(p) => nav(`/player/${p.player_id}`)} placeholder="Search any player…" /></div>
      {!id && (
        <EmptyState icon={<Icon.search />} title="Look up a player">
          See a player's projections and range of outcomes, season stats, and how close our past projections came.
          Or browse the <Link to="/" className="link">projections</Link>.
        </EmptyState>
      )}
      {detail.error && <ErrorBox error={detail.error} />}
      {id && !d && !detail.error && <Loading label="Loading player…" />}
      {d && who && (
        <PageTitle
          eyebrow={<span className="flex flex-wrap items-center gap-2"><PositionBadge pos={who.position} /><span>{who.team}</span>
            <InjuryTag status={head?.injury} />
            {d.player?.age != null && <span>Age {Math.floor(d.player.age)}</span>}
            {id && <OwnerTag owners={owners} playerId={id} long />}</span>}
          title={who.name ?? 'Player'} />
      )}
      {d && !head && (
        <p className="card pad mb-5 text-sm" role="note"><strong>No projection right now.</strong>{' '}
          <span className="muted">Injured, on a bye, off an active roster, or out of games. Stats are below.</span></p>
      )}
      {d && head && (
        <>
          <div className="grid grid-cols-1 gap-5 lg:grid-cols-5">
            <section className="card pad lg:col-span-3">
              <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-2">
                <h2 className="flex flex-wrap items-center gap-2 font-semibold">Week {head.week} <span className="muted font-normal">{versus(head)}</span> <GameTag game={head.game} /> <WindTag mph={head.wind} /></h2>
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
                  <RangeAxis domain={domain} width={rangeW} />
                  <RangeBar q={head.quantiles} mean={head.mean} domain={domain} width={rangeW} label={`Week ${head.week}`} />
                </>}
              </div>
              <p className="muted mt-2 text-xs">80% of simulated outcomes land between {pts(head.quantiles['0.10'])} and {pts(head.quantiles['0.90'])} points.</p>
            </section>
            <section className="card pad lg:col-span-2">
              <h2 className="font-semibold">Recent games</h2>
              <p className="muted mb-3 text-xs">{scoringLabel(scoring)} points, last {recent.length} games played</p>
              {recent.length
                ? <div ref={gamesRef}>{gamesW > 0 && <GamesChart games={recent} width={gamesW} />}</div>
                : <p className="muted text-sm">No games yet.</p>}
              <details className="mt-2 text-sm">
                <summary className="muted cursor-pointer text-xs">Show as table</summary>
                <table className="mt-2 w-full text-sm">
                  <tbody>
                    {recent.map((g) => (
                      <tr key={`${g.season}-${g.week}`}><td className="muted py-0.5">{g.season} W{g.week}</td><td>{versus(g)}</td><td className="tabular text-right">{pts(g.points)}</td></tr>
                    ))}
                  </tbody>
                </table>
              </details>
            </section>
            <section className="card overflow-hidden lg:col-span-5">
              <h2 className="pt-5 pb-3 font-semibold pad-x">Rest of season</h2>
              <div>
                <table className="data-table edge">
                  <thead>
                    <tr>
                      <th className="py-2.5 pr-2">Week</th><th className="px-2">Opp</th>
                      <th className="px-2 text-right">Proj</th><th className="px-2 text-right end-md"><span className="sm:hidden">Range</span><span className="max-sm:hidden">Floor–ceiling</span></th>
                      <th className="hidden py-1 pl-4 md:table-cell"><span className="sr-only">Range</span><RangeAxis domain={domain} width={340} /></th>
                    </tr>
                  </thead>
                  <tbody>
                    {d.upcoming.map((u) => (
                      <tr key={u.week}>
                        <td className="py-2 pr-2 font-semibold">{u.week}</td>
                        <td className="muted px-2 text-xs font-medium">{versus(u)} <WindTag mph={u.wind} /></td>
                        <td className="tabular px-2 text-right text-[15px] font-bold">{pts(u.mean)}</td>
                        <td className="muted tabular px-2 text-right text-xs end-md">{pts(u.quantiles['0.10'])}–{pts(u.quantiles['0.90'])}</td>
                        <td className="hidden pl-4 md:table-cell"><RangeBar q={u.quantiles} mean={u.mean} domain={domain} width={340} label={`Week ${u.week}`} /></td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <p className="muted py-3 text-xs pad-x">Weeks missing from this list are byes, or weeks the player isn't on an active roster.</p>
            </section>
          </div>
        </>
      )}
      {d && who && id && <div className="mt-5"><PlayerStats id={id} position={who.position ?? ''} /></div>}
    </div>
  )
}
