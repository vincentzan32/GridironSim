import { useState } from 'react'
import { Link } from 'react-router-dom'
import { api, type ReviewTeam, type SeasonReview } from '../api'
import { EmptyState, ErrorBox, Icon, Loading, PageTitle, StatTile } from '../components/ui'
import { pct, pts, useAsync } from '../hooks'
import { useOwners } from '../owners'

const signed = (x: number, digits = 1) => `${x > 0.05 ? '+' : x < -0.05 ? '−' : ''}${Math.abs(x).toFixed(digits)}`
const record = (t: ReviewTeam) => `${t.wins}-${t.losses}${t.ties ? `-${t.ties}` : ''}`
/** Green or red, but only for a difference worth noticing. */
const tone = (x: number) => (Math.abs(x) < 0.5 ? undefined : { color: x > 0 ? 'var(--good)' : 'var(--critical)' })
/** Points per week, over the weeks we know lineups for. */
const perWeek = (t: ReviewTeam, x: number) => x / Math.max(1, t.lineup_weeks)

/** The regular season so far: luck, lineup decisions, and how our own calls did. */
export default function Review() {
  const res = useAsync(() => api.review(), [])
  const d = res.data
  return (
    <div>
      <PageTitle eyebrow={d ? `${d.league} · ${d.season}` : undefined} title="Season review"
        sub="Who was lucky, who left points on the bench, and whether our lineups would have done better."
        actions={<Link to="/playoffs" className="btn text-sm">Playoff odds</Link>} />
      {res.error && <ErrorBox error={res.error} />}
      {!d && !res.error && <Loading label="Going back over every week…" rows={8} />}
      {d && d.teams.length === 0 && (
        <EmptyState icon={<Icon.trophy />} title="Nothing to review yet">This page fills in once your league has finished a week.</EmptyState>
      )}
      {d && d.teams.length > 0 && <Results d={d} />}
    </div>
  )
}

function Results({ d }: { d: SeasonReview }) {
  const mine = useOwners().data?.my_team_id
  const [picked, setPicked] = useState<string>()
  const team = d.teams.find((t) => t.team_id === (picked ?? mine)) ?? d.teams[0]
  const lineups = d.teams.some((t) => t.lineup_weeks > 0)
  const names = Object.fromEntries(d.teams.map((t) => [t.team_id, t.name]))
  return (
    <div className="space-y-5">
      <section className="card p-5 sm:p-6" aria-label="Team review">
        <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
          <h2 className="font-semibold">{team.name}</h2>
          <select className="input text-sm font-medium" aria-label="Team" value={team.team_id} onChange={(e) => setPicked(e.target.value)}>
            {d.teams.map((t) => <option key={t.team_id} value={t.team_id}>{t.name}</option>)}
          </select>
        </div>
        <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
          <StatTile label="Record" value={record(team)} sub={`${team.expected_wins.toFixed(1)} wins expected from the scores`} />
          <StatTile label="Schedule luck" value={<span style={tone(team.luck)}>{signed(team.luck)}</span>}
            sub={Math.abs(team.luck) < 0.75 ? 'wins: about what the scores earned' : team.luck > 0 ? 'wins from facing teams on their bad weeks' : 'wins lost to teams having big weeks'} />
          {team.lineup_weeks > 0 && <>
            <StatTile label="Left on the bench" value={perWeek(team, team.best - team.started).toFixed(1)} sub="points a week, against a perfect lineup" />
            <StatTile label="With our lineups" value={<span style={tone(perWeek(team, team.ours - team.started))}>{signed(perWeek(team, team.ours - team.started))}</span>}
              sub="points a week, against the lineups set" />
          </>}
        </div>
        <div className="mt-5 overflow-x-auto">
          <table className="data-table">
            <thead><tr>
              <th className="py-2.5 pr-2">Week</th>
              <th className="px-2">Result</th>
              <th className="hidden px-2 sm:table-cell">Opponent</th>
              {lineups && <th className="px-2 text-right">Our chance</th>}
              {lineups && <th className="px-2 text-right">Our lineup</th>}
              {lineups && <th className="hidden px-2 text-right sm:table-cell">Perfect</th>}
            </tr></thead>
            <tbody>
              {team.weeks.map((w) => (
                <tr key={w.week}>
                  <td className="tabular py-2 pr-2 font-medium">{w.week}</td>
                  <td className="tabular px-2 whitespace-nowrap">
                    <strong style={w.result == null || w.result === 0.5 ? undefined : { color: w.result ? 'var(--good)' : 'var(--critical)' }}>
                      {w.result == null ? '–' : w.result === 1 ? 'W' : w.result === 0 ? 'L' : 'T'}
                    </strong>{' '}
                    {pts(w.points)}{w.opponent_points != null && <span className="muted">–{pts(w.opponent_points)}</span>}
                  </td>
                  <td className="muted hidden max-w-48 truncate px-2 sm:table-cell">{w.opponent ? names[w.opponent] : 'No game'}</td>
                  {lineups && <td className="muted tabular px-2 text-right">{w.win_prob == null ? '–' : pct(w.win_prob)}</td>}
                  {lineups && <td className="tabular px-2 text-right">{w.ours == null || w.started == null ? '–' : <span style={tone(w.ours - w.started)}>{Math.abs(w.ours - w.started) < 0.05 ? 'same' : signed(w.ours - w.started)}</span>}</td>}
                  {lineups && <td className="muted tabular hidden px-2 text-right sm:table-cell">{w.best == null ? '–' : pts(w.best)}</td>}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      <section className="card overflow-hidden" aria-label="Every team">
        <h2 className="px-5 pt-5 pb-3 font-semibold sm:px-6">Every team</h2>
        <div className="overflow-x-auto">
          <table className="data-table">
            <thead><tr>
              <th className="py-2.5 pr-2 pl-5 sm:pl-6">Team</th>
              <th className="px-2">Record</th>
              <th className="hidden px-2 text-right sm:table-cell">Expected wins</th>
              <th className="px-2 text-right">Luck</th>
              {lineups && <th className="hidden px-2 text-right sm:table-cell">Bench pts/wk</th>}
              {lineups && <th className="py-2.5 pr-5 pl-2 text-right">Our lineups</th>}
            </tr></thead>
            <tbody>
              {d.teams.map((t) => (
                <tr key={t.team_id}>
                  <td className="max-w-36 truncate py-2.5 pr-2 pl-5 font-semibold sm:max-w-none sm:pl-6">{t.name}</td>
                  <td className="tabular px-2 whitespace-nowrap">{record(t)}</td>
                  <td className="muted tabular hidden px-2 text-right sm:table-cell">{t.expected_wins.toFixed(1)}</td>
                  <td className="tabular px-2 text-right font-medium" style={tone(t.luck)}>{signed(t.luck)}</td>
                  {lineups && <td className="muted tabular hidden px-2 text-right sm:table-cell">{t.lineup_weeks ? perWeek(t, t.best - t.started).toFixed(1) : '–'}</td>}
                  {lineups && <td className="tabular py-2.5 pr-5 pl-2 text-right font-medium" style={tone(perWeek(t, t.ours - t.started))}>{t.lineup_weeks ? signed(perWeek(t, t.ours - t.started)) : '–'}</td>}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
      <HowItWorks d={d} lineups={lineups} />
    </div>
  )
}

function HowItWorks({ d, lineups }: { d: SeasonReview; lineups: boolean }) {
  const weeks = d.teams.reduce((s, t) => s + t.lineup_weeks, 0)
  const gain = d.teams.reduce((s, t) => s + t.ours - t.started, 0) / Math.max(1, weeks)
  return (
    <section className="card muted space-y-2 p-5 text-sm sm:p-6">
      <h2 className="font-semibold text-[var(--text-primary)]">How this works</h2>
      <p>Expected wins compare each week’s score with every other team’s. Beat five of seven and that week is worth 0.71 wins, whoever you played.</p>
      {lineups && <p>
        Our lineup starts the players we projected highest before each game. Across the league it would have scored {signed(gain)} points a week
        against the lineups managers set. If a manager started someone who didn’t play, we count the same mistake.
        {Math.abs(gain) < 2 && ' A gap that small can be luck.'}
      </p>}
      {d.chances && <p>
        We gave the favorite a {pct(d.chances.favorite_chance)} chance on average, and favorites won {pct(d.chances.favorite_won)} of {d.chances.games} games.
      </p>}
      {lineups && <p>Weeks before this version of the app went live are replayed by a model trained only on earlier seasons.</p>}
    </section>
  )
}
