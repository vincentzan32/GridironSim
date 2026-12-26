import { useState } from 'react'
import { api, type Accuracy as AccuracyData, type SourceErrors } from '../api'
import { SourceLines } from '../components/charts'
import { EmptyState, ErrorBox, Icon, Loading, PageTitle, PositionBadge, Segmented, StatTile } from '../components/ui'
import { pct, useAsync } from '../hooks'

const SOURCES = ['ours', 'sleeper', 'espn'] as const
const LABEL = { ours: 'GridironSim', sleeper: 'Sleeper', espn: 'ESPN' }
const METRICS = ['Typical miss', 'Big misses'] as const // MAE, RMSE

export default function Accuracy() {
  const meta = useAsync(() => api.meta(), [])
  const [season, setSeason] = useState<number | undefined>()
  const [metric, setMetric] = useState<(typeof METRICS)[number]>('Typical miss')
  const res = useAsync(() => api.accuracy(season), [season])
  const d = res.data
  const key = metric === 'Typical miss' ? 'mae' : 'rmse'
  const seasons = meta.data ? [meta.data.season, meta.data.season - 1] : []

  return (
    <div>
      <PageTitle eyebrow={d ? `${d.season} season` : undefined} title="Projection accuracy"
        sub="Our projections against Sleeper's and ESPN's, on the same players and games. Lower is better."
        actions={<>
          <Segmented label="Error measure" options={METRICS} value={metric} onChange={setMetric} />
          <select className="input text-sm font-medium" aria-label="Season" value={season ?? d?.season ?? ''}
            onChange={(e) => setSeason(Number(e.target.value))}>
            {seasons.map((s) => <option key={s} value={s}>{s}</option>)}
          </select>
        </>} />
      {res.error && <ErrorBox error={res.error} />}
      {!d && !res.error && <Loading label="Scoring every projection…" rows={6} />}
      {d && !d.overall && <EmptyState icon={<Icon.compare />} title="Nothing to compare yet">Results show up once games have been played.</EmptyState>}
      {d?.overall && <Results d={d} overall={d.overall} k={key} />}
    </div>
  )
}

function Results({ d, overall, k }: { d: AccuracyData; overall: SourceErrors; k: 'mae' | 'rmse' }) {
  return (
    <div className="space-y-5">
      <div className="grid gap-4 sm:grid-cols-4">
        {SOURCES.map((s) => (
          <StatTile key={s} label={LABEL[s]} value={overall[s][k].toFixed(2)} sub={note(overall, s, k)} />
        ))}
        {d.in_range != null && <StatTile label="In our range" value={pct(d.in_range)} sub="of results (target: 80%)" />}
      </div>
      <section className="card p-5 sm:p-6">
        <h2 className="font-semibold">Week by week</h2>
        <p className="muted mb-3 text-xs">Average points off per player each week.</p>
        <SourceLines rows={d.by_week.map((w) => ({ week: w.week, ours: w.ours[k], sleeper: w.sleeper[k], espn: w.espn[k] }))}
          labels={LABEL} />
      </section>
      <section className="card overflow-hidden">
        <h2 className="px-5 pt-5 pb-3 font-semibold sm:px-6">By position</h2>
        <div className="overflow-x-auto">
          <table className="data-table">
            <thead><tr>
              <th className="py-2.5 pr-2 pl-5 sm:pl-6">Position</th>
              {SOURCES.map((s) => <th key={s} className="px-2 text-right">{LABEL[s]}</th>)}
              <th className="py-2.5 pr-5 pl-2 text-right">Games</th>
            </tr></thead>
            <tbody>
              {d.by_position.map((r) => {
                const best = Math.min(...SOURCES.map((s) => r[s][k]))
                return (
                  <tr key={r.position}>
                    <td className="py-2 pr-2 pl-5 sm:pl-6"><PositionBadge pos={r.position} /></td>
                    {SOURCES.map((s) => (
                      <td key={s} className="tabular px-2 text-right" style={r[s][k] === best ? { color: 'var(--good)', fontWeight: 700 } : undefined}>{r[s][k].toFixed(2)}</td>
                    ))}
                    <td className="muted tabular py-2 pr-5 pl-2 text-right">{r.games}</td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
      </section>
      <section className="card muted space-y-2 p-5 text-sm sm:p-6">
        <h2 className="font-semibold text-[var(--text-primary)]">How this works</h2>
        <p>Our projection is the average of our own model, Sleeper and ESPN. Each makes different mistakes, so some of them cancel out.</p>
        <p>Scored on {d.games.toLocaleString()} player-games that all three projected, for players averaging 8 or more projected points. Everyone is scored with the same rules.</p>
        <p>Weeks before this version went live are replayed by a model trained only on earlier seasons. The differences are small: weekly fantasy scoring is mostly luck.</p>
      </section>
    </div>
  )
}

function note(o: SourceErrors, s: (typeof SOURCES)[number], k: 'mae' | 'rmse') {
  const gap = o[s][k] - o.ours[k]
  if (s === 'ours') return 'points off, on average'
  if (Math.abs(gap) < 0.005) return 'same as ours'
  return `${Math.abs(gap).toFixed(2)} ${gap > 0 ? 'worse' : 'better'} than ours`
}
