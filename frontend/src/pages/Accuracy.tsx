import { useState } from 'react'
import { api, type Accuracy as AccuracyData, type SourceErrors } from '../api'
import calibration from '../calibration.json'
import odds from '../odds.json'
import { SourceLines } from '../components/charts'
import { EmptyState, ErrorBox, Icon, Loading, PageTitle, PositionBadge, Segmented, StatTile } from '../components/ui'
import { pct, useAsync, usePhone } from '../hooks'
import { fill } from '../tones'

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
  const phone = usePhone()
  return (
    <div className="space-y-5">
      <div className="grid grid-cols-2 gap-4 sm:grid-cols-4">
        {SOURCES.map((s) => (
          <StatTile key={s} label={LABEL[s]} value={overall[s][k].toFixed(2)} sub={note(overall, s, k)} />
        ))}
        {d.in_range != null && <StatTile label="In our range" value={pct(d.in_range)} sub="of results (target: 80%)" />}
      </div>
      <section className="card pad">
        <h2 className="font-semibold">Week by week</h2>
        <p className="muted mb-3 text-xs">Average points off per player each week.</p>
        <SourceLines rows={d.by_week.map((w) => ({ week: w.week, ours: w.ours[k], sleeper: w.sleeper[k], espn: w.espn[k] }))}
          labels={LABEL} />
      </section>
      <div className="grid gap-5 md:grid-cols-2 lg:grid-cols-3">
        {d.start_sit.right && <RightCalls right={d.start_sit.right} calls={d.start_sit.calls} season={d.season} />}
        <StartSitCalibration />
        <OddsCalibration />
      </div>
      <section className="card overflow-hidden">
        <div className="pt-5 pb-3 pad-x"><h2 className="font-semibold">By position</h2>
          <p className="muted text-xs">The closest is in bold white.</p></div>
        <div>
          <table className="data-table edge">
            <thead><tr>
              <th className="py-2.5 pr-2">{phone ? 'Pos' : 'Position'}</th>
              {SOURCES.map((s) => <th key={s} className="px-2 text-right">{s === 'ours' && phone ? 'Ours' : LABEL[s]}</th>)}
              <th className="py-2.5 pl-2 text-right">Games</th>
            </tr></thead>
            <tbody>
              {d.by_position.map((r) => {
                const best = Math.min(...SOURCES.map((s) => r[s][k]))
                return (
                  <tr key={r.position}>
                    <td className="py-2 pr-2"><PositionBadge pos={r.position} /></td>
                    {SOURCES.map((s) => (
                      <td key={s} className="tabular px-2 text-right" style={r[s][k] === best ? { fontWeight: 700 } : { color: 'var(--muted)' }}>{r[s][k].toFixed(2)}</td>
                    ))}
                    <td className="muted tabular py-2 pl-2 text-right">{r.games}</td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
      </section>
      <section className="card pad muted space-y-2 text-sm">
        <h2 className="font-semibold text-[var(--text)]">How this works</h2>
        <p>Our projection is the average of our own model, Sleeper and ESPN. Each makes different mistakes, so some of them cancel out.</p>
        <p>Scored on {d.games.toLocaleString()} player-games that all three projected, for players averaging 8 or more projected points. Everyone is scored with the same rules.</p>
        <p>Weeks before this version went live are replayed by a model trained only on earlier seasons. The differences are small: weekly fantasy scoring is mostly luck.</p>
      </section>
    </div>
  )
}

function RightCalls({ right, calls, season }: { right: Record<(typeof SOURCES)[number], number>; calls: number; season: number }) {
  return (
    <section className="card pad" data-testid="right-calls">
      <h2 className="font-semibold">Close start/sit calls</h2>
      <p className="muted mb-4 text-xs">How often the player projected higher really scored more. A coin flip gets 50%.</p>
      <dl className="space-y-3">
        {SOURCES.map((s) => (
          <div key={s} className="flex items-baseline justify-between">
            <dt className="text-sm">{LABEL[s]}</dt>
            <dd className={`tabular font-bold ${s === 'ours' ? 'text-2xl' : 'text-lg'}`}>{pct(right[s], 1)}</dd>
          </div>
        ))}
      </dl>
      <p className="muted mt-4 text-xs">{calls.toLocaleString()} pairs in {season}: same position, same week, projections within 3 points.</p>
    </section>
  )
}

/** From scripts/benchmark.py: past seasons replayed, each by a model that hadn't seen it. */
function StartSitCalibration() {
  const { bands, seasons } = calibration
  return (
    <Calibration id="calibration" title="Do our percentages come true?" bands={bands}
      sub="When Start / Sit says a player wins this often, he really does this often."
      note={`${seasons[0]}–${seasons[seasons.length - 1]}, startable players, same position and week. The line marks what we said.`} />
  )
}

/** From scripts/season_check.py. */
function OddsCalibration() {
  const { bands, seasons, leagues } = odds
  return (
    <Calibration id="odds-calibration" title="Do our playoff odds come true?" bands={bands}
      sub="When a team's playoff chance is this high, it really makes it this often."
      note={`${leagues} made-up leagues, played out with real results from ${seasons[0]}–${seasons[seasons.length - 1]}. The simulator was tuned on the same seasons.`} />
  )
}

function Calibration({ id, title, sub, note, bands }: {
  id: string; title: string; sub: string; note: string; bands: { band: string | number; said: number; did: number }[]
}) {
  return (
    <section className="card pad" data-testid={id}>
      <h2 className="font-semibold">{title}</h2>
      <p className="muted mb-3 text-xs">{sub}</p>
      <table className="w-full text-sm">
        <thead><tr className="eyebrow text-left"><th className="pb-1 font-semibold whitespace-nowrap">We said</th><th className="w-full px-3"><span className="sr-only">Chart</span></th><th className="pb-1 text-right font-semibold whitespace-nowrap">It happened</th></tr></thead>
        <tbody>
          {bands.map((b) => (
            <tr key={b.band}>
              <td className="tabular py-0.5">{pct(b.said)}</td>
              <td className="px-3"><div className="relative h-2 rounded-full" style={{ background: 'var(--raised)' }} aria-hidden>
                <div className="h-2 rounded-full" style={{ width: `${b.did * 100}%`, background: fill('over', b.did) }} />
                <div className="absolute -top-0.5 h-3 w-0.5" style={{ left: `${b.said * 100}%`, background: 'var(--text)' }} />
              </div></td>
              <td className="tabular py-0.5 text-right font-semibold">{pct(b.did)}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <p className="muted mt-3 text-xs">{note}</p>
    </section>
  )
}

function note(o: SourceErrors, s: (typeof SOURCES)[number], k: 'mae' | 'rmse') {
  const gap = o[s][k] - o.ours[k]
  if (s === 'ours') return 'points off, on average'
  if (Math.abs(gap) < 0.005) return 'same as ours'
  return `${Math.abs(gap).toFixed(2)} ${gap > 0 ? 'worse' : 'better'} than ours`
}
