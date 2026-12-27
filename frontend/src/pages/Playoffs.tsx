import { Link } from 'react-router-dom'
import { api } from '../api'
import { Bracket } from '../components/Bracket'
import { Meter, SeedHeatmap } from '../components/charts'
import { ErrorBox, Loading, NotStarted, PageTitle } from '../components/ui'
import { pct, pts, useAsync, useCanHover, usePhone } from '../hooks'

export default function Playoffs() {
  const odds = useAsync(() => api.playoffOdds(10000), [])
  const o = odds.data
  const bracket = !!o && o.playoff_weeks.length > 0 && o.teams.some((t) => t.champion_prob != null)
  const favorite = bracket && o ? o.teams[0] : null
  const done = !!o && o.weeks_remaining.length === 0 // the regular season is over: seeds are set
  const champion = o?.season_over && bracket ? o.teams.find((t) => t.champion_prob === 1) : undefined
  const alive = o?.teams.filter((t) => (t.champion_prob ?? 0) > 0).length ?? 0
  const canHover = useCanHover()
  const phone = usePhone()
  if (o?.not_started) return <div><PageTitle eyebrow={o.league} title="Playoff odds" /><NotStarted /></div>
  return (
    <div>
      <PageTitle eyebrow={o?.league} title={champion ? 'Playoff results' : 'Playoff odds'}
        sub={o ? <>
          {!o.season_over && <>{o.n_sims.toLocaleString()} simulated seasons · </>}regular season {!done
            ? `week${o.weeks_remaining.length > 1 ? 's' : ''} ${o.weeks_remaining.join(', ')} left` : 'complete'} · {o.playoff_teams
            ? <>top {o.playoff_teams} make it</> : 'no playoffs, best record wins'} (tiebreak: {o.tiebreaker.replace('_', ' ')}){(o.divisions ?? 0) > 1 && <> · division winners get the top seeds</>}{o.median_game && <> · plus a weekly game vs the median</>}
          {bracket && <> · playoffs weeks {o.playoff_weeks.join(', ')}{o.reseed && ' (re-seeded each round)'}</>}
        </> : 'Playing out the rest of the season 10,000 times, then the playoffs, with your league’s own seeding and tiebreak rules…'}
        actions={<Link to="/playoffs/review" className="btn">Season review</Link>} />
      {odds.error && <ErrorBox error={odds.error} />}
      {!o && !odds.error && <Loading label="Simulating 10,000 seasons…" rows={8} />}
      {o && (
        <div className="space-y-5">
          {champion && (
            <div className="grid gap-4 sm:grid-cols-3">
              <Highlight label="Champion" value={champion.name} sub={`${champion.wins}-${champion.losses} in the regular season`} />
            </div>
          )}
          {!champion && favorite && favorite.champion_prob != null && (
            <div className="grid gap-4 sm:grid-cols-3">
              <Highlight label="Title favorite" value={favorite.name} sub={`${pct(favorite.champion_prob)} to win it all`} />
              {done ? <>
                <Highlight label="Still alive" value={String(alive)} sub={`of ${o.playoff_teams} playoff teams`} />
                <Highlight label="Now playing" value={`Week ${o.current_week}`} sub="finished games count at their real scores" />
              </> : <>
              <Highlight label="Clinched playoffs" value={String(o.teams.filter((t) => t.playoff_prob >= 0.9995).length)}
                sub={`of ${o.playoff_teams} spots`} />
              <Highlight label="Bubble teams" value={String(o.teams.filter((t) => t.playoff_prob > 0.0005 && t.playoff_prob < 0.9995).length)}
                sub="still fighting for a spot" />
              </>}
            </div>
          )}
          {done && o.bracket.length > 0 && (
            <section className="card pad" aria-label="Playoff bracket">
              <h2 className="mb-4 font-semibold">Playoff bracket</h2>
              <Bracket games={o.bracket} teams={o.teams} week={o.current_week} />
            </section>
          )}
          <div className="card overflow-hidden">
            <div>
              <table className="data-table edge">
                <thead>
                  <tr>
                    <th className="py-2.5 pr-2">Team</th>
                    <th className="hidden px-2 sm:table-cell">Record</th>
                    <th className="hidden px-2 text-right sm:table-cell">PF</th>
                    {done ? <th className="px-2 max-sm:text-right">Seed</th> : <th className="px-2 max-sm:text-right">{phone ? 'Playoffs' : 'Make playoffs'}</th>}
                    {bracket && <th className="px-2 end-sm max-sm:text-right">{phone ? 'Title' : 'Win title'}</th>}
                    {bracket && <th className="hidden px-2 text-right sm:table-cell">Reach final</th>}
                    {!done && <th className="hidden px-2 text-right md:table-cell">#1 seed</th>}
                    {!done && <th className="hidden px-2 text-right md:table-cell">Proj. wins</th>}
                    {!o.season_over && <th className="hidden pl-2 text-right sm:table-cell">Pts left</th>}
                  </tr>
                </thead>
                <tbody>
                  {o.teams.map((t, i) => (
                    <tr key={t.team_id}>
                      <td className="py-2.5 pr-2">
                        <span className="flex items-center gap-2 sm:gap-3">
                          <span className="muted tabular w-4 shrink-0 text-xs font-semibold">{i + 1}</span>
                          <span className="min-w-0"><span className="font-semibold [overflow-wrap:anywhere]">{t.name}</span>
                            <span className="muted tabular block text-xs sm:hidden">{t.wins}-{t.losses}{t.ties ? `-${t.ties}` : ''} · {Math.round(t.points_for)} PF</span></span>
                        </span>
                      </td>
                      <td className="tabular hidden px-2 font-medium whitespace-nowrap sm:table-cell">{t.wins}-{t.losses}{t.ties ? `-${t.ties}` : ''}</td>
                      <td className="muted tabular hidden px-2 text-right sm:table-cell">{pts(t.points_for)}</td>
                      {done
                        ? <td className="tabular px-2 whitespace-nowrap max-sm:text-right">{Math.round(t.expected_seed)}{t.playoff_prob < 0.5 && <span className="muted text-xs"> · missed</span>}</td>
                        : <td className="px-2 max-sm:text-right"><Meter value={t.playoff_prob} width={90} /></td>}
                      {bracket && <td className="px-2 end-sm max-sm:text-right"><Meter value={t.champion_prob ?? 0} width={90} /></td>}
                      {bracket && <td className="muted tabular hidden px-2 text-right sm:table-cell">{pct(t.finals_prob ?? 0)}</td>}
                      {!done && <td className="muted tabular hidden px-2 text-right md:table-cell">{pct(t.first_seed_prob)}</td>}
                      {!done && <td className="muted tabular hidden px-2 text-right md:table-cell">{t.expected_wins.toFixed(1)}</td>}
                      {!o.season_over && <td className="muted tabular hidden pl-2 text-right sm:table-cell" title="Projected points over the rest of the season, playoffs included">{pts(t.ros_points_mean)}</td>}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
          {!done && <div className="card pad">
            <h2 className="font-semibold">Final seed distribution</h2>
            <p className="muted mb-4 text-xs">Share of simulations each team finishes in each seed. Seeds left of the line make the playoffs. {canHover ? 'Hover' : 'Tap'} a cell for its exact value.</p>
            <SeedHeatmap rows={o.teams.map((t) => ({ name: t.name, dist: t.seed_dist }))} playoffTeams={o.playoff_teams} />
          </div>}
        </div>
      )}
    </div>
  )
}

function Highlight({ label, value, sub }: { label: string; value: string; sub: string }) {
  return (
    <div className="card pad">
      <div className="eyebrow">{label}</div>
      <div className="mt-1 truncate text-xl font-bold tracking-tight">{value}</div>
      <div className="muted text-xs">{sub}</div>
    </div>
  )
}
