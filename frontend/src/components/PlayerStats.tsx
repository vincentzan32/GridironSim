import { useState } from 'react'
import { api, ApiError, type GameLogRow, type StatLine } from '../api'
import { ErrorBox, Loading, StatTile } from './ui'
import { ProjectionChart } from './charts'
import { pts, useAsync, useWidth, versus } from '../hooks'

type Col = { label: string; title: string; get: (s: StatLine) => string }
const n = (k: keyof StatLine) => (s: StatLine) => (s[k] == null ? '–' : String(Math.round(s[k] as number)))
const col = (label: string, title: string, k: keyof StatLine): Col => ({ label, title, get: n(k) })
const RUSH = [col('Car', 'Carries', 'carries'), col('RuYd', 'Rushing yards', 'rushing_yards'), col('RuTD', 'Rushing touchdowns', 'rushing_tds')]
const CATCH = [col('Tgt', 'Targets', 'targets'), col('Rec', 'Receptions', 'receptions'), col('ReYd', 'Receiving yards', 'receiving_yards'), col('ReTD', 'Receiving touchdowns', 'receiving_tds')]

/** Box-score columns worth showing for a position. */
export const STAT_COLUMNS: Record<string, Col[]> = {
  QB: [
    { label: 'Cmp/Att', title: 'Completions / attempts', get: (s) => `${n('completions')(s)}/${n('attempts')(s)}` },
    col('PaYd', 'Passing yards', 'passing_yards'), col('PaTD', 'Passing touchdowns', 'passing_tds'),
    col('Int', 'Interceptions', 'passing_interceptions'), ...RUSH],
  RB: [...RUSH, ...CATCH],
  WR: [...CATCH, col('RuYd', 'Rushing yards', 'rushing_yards')],
  TE: CATCH,
  K: [{ label: 'FG', title: 'Field goals made / tried', get: (s) => `${n('fg_made')(s)}/${n('fg_att')(s)}` }, col('XP', 'Extra points made', 'pat_made')],
  DEF: [col('Sacks', 'Sacks', 'def_sacks'), col('Int', 'Interceptions', 'def_interceptions'), col('PA', 'Points allowed', 'def_points_allowed')],
}

const miss = (games: GameLogRow[], k: 'ours' | 'sleeper' | 'espn') => {
  const g = games.filter((x) => x.ours != null && x.sleeper != null && x.espn != null)
  return g.length ? g.reduce((s, x) => s + Math.abs((x[k] as number) - x.points), 0) / g.length : null
}

/** Season totals, and a season's game log next to what each source projected. */
export function PlayerStats({ id, position }: { id: string; position: string }) {
  const [season, setSeason] = useState<number | undefined>()
  const res = useAsync(() => api.playerStats(id, season), [id, season])
  const [ref, width] = useWidth()
  if (res.error instanceof ApiError && res.error.status === 404) return <p className="card muted px-5 py-4 text-sm">No regular-season stats yet.</p>
  if (res.error) return <ErrorBox error={res.error} />
  const d = res.data
  if (!d) return <Loading label="Loading stats…" rows={4} />
  const cols = STAT_COLUMNS[position] ?? CATCH
  const now = d.seasons.find((s) => s.season === d.season)
  const compared = d.games.some((g) => g.ours != null)
  const misses = { ours: miss(d.games, 'ours'), sleeper: miss(d.games, 'sleeper'), espn: miss(d.games, 'espn') }
  const ranged = d.games.filter((g) => g.low != null && g.high != null)
  const inside = ranged.filter((g) => g.points >= (g.low as number) && g.points <= (g.high as number)).length

  return (
    <div className="space-y-5" style={{ opacity: res.loading ? 0.55 : 1 }}>
      <section className="card p-5 sm:p-6" aria-label="Season stats">
        <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
          <h2 className="font-semibold">{d.season} season</h2>
          <select className="input text-sm font-medium" aria-label="Stats season" value={season ?? d.season} onChange={(e) => setSeason(Number(e.target.value))}>
            {d.seasons.map((s) => <option key={s.season} value={s.season}>{s.season}</option>)}
          </select>
        </div>
        {now && <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
          <StatTile label="Total points" value={pts(now.points)} />
          <StatTile label="Per game" value={pts(now.ppg)} sub={`${now.games} game${now.games === 1 ? '' : 's'}`} />
          <StatTile label="Best game" value={pts(Math.max(...d.games.map((g) => g.points)))} />
          <StatTile label="Our typical miss" value={misses.ours == null ? '–' : pts(misses.ours)}
            sub={misses.sleeper != null && misses.espn != null ? `Sleeper ${pts(misses.sleeper)} · ESPN ${pts(misses.espn)}` : 'no projections stored'} />
        </div>}
        {compared && <>
          <h3 className="mt-6 text-sm font-semibold">Projected vs. scored</h3>
          <p className="muted mb-2 text-xs">Bars are points scored. Dots are our projections, with the 80% range.
            {ranged.length > 0 && <> The result landed inside it in {inside} of {ranged.length} games.</>}</p>
          <div ref={ref}>{width > 0 && <ProjectionChart games={d.games} width={width} />}</div>
        </>}
      </section>
      <section className="card overflow-hidden" aria-label="Game log">
        <h2 className="px-5 pt-5 pb-3 font-semibold sm:px-6">Game log</h2>
        <div className="overflow-x-auto">
          <table className="data-table text-sm whitespace-nowrap">
            <thead><tr>
              <th className="py-2.5 pr-2 pl-5 sm:pl-6">Week</th><th className="px-2">Opp</th>
              <th className="px-2 text-right">Points</th>
              {compared && <><th className="px-2 text-right">Ours</th><th className="px-2 text-right">Sleeper</th><th className="px-2 text-right">ESPN</th></>}
              {cols.map((c) => <th key={c.label} className="px-2 text-right last:pr-5" title={c.title}>{c.label}</th>)}
            </tr></thead>
            <tbody>
              {[...d.games].reverse().map((g) => {
                const closest = Math.min(...[g.ours, g.sleeper, g.espn].filter((v) => v != null).map((v) => Math.abs(v - g.points)))
                const proj = (v: number | null, key: string) => (
                  <td key={key} className="tabular px-2 text-right" style={v != null && Math.abs(v - g.points) === closest ? { color: 'var(--good)', fontWeight: 600 } : undefined}>
                    {v == null ? '–' : pts(v)}
                  </td>)
                return (
                  <tr key={g.week}>
                    <td className="py-2 pr-2 pl-5 font-semibold sm:pl-6">{g.week}</td>
                    <td className="muted px-2 text-xs font-medium">{versus(g)}</td>
                    <td className="tabular px-2 text-right font-bold">{pts(g.points)}</td>
                    {compared && [proj(g.ours, 'o'), proj(g.sleeper, 's'), proj(g.espn, 'e')]}
                    {cols.map((c) => <td key={c.label} className="muted tabular px-2 text-right last:pr-5">{c.get(g)}</td>)}
                  </tr>)
              })}
            </tbody>
          </table>
        </div>
        {compared && <p className="muted px-5 py-3 text-xs sm:px-6">Green marks the closest projection.</p>}
      </section>
      <section className="card overflow-hidden" aria-label="Career by season">
        <h2 className="px-5 pt-5 pb-3 font-semibold sm:px-6">By season</h2>
        <div className="overflow-x-auto">
          <table className="data-table text-sm whitespace-nowrap">
            <thead><tr>
              <th className="py-2.5 pr-2 pl-5 sm:pl-6">Season</th><th className="px-2 text-right">Games</th>
              <th className="px-2 text-right">Points</th><th className="px-2 text-right">Per game</th>
              {cols.map((c) => <th key={c.label} className="px-2 text-right last:pr-5" title={c.title}>{c.label}</th>)}
            </tr></thead>
            <tbody>{d.seasons.map((s) => (
              <tr key={s.season}>
                <td className="py-2 pr-2 pl-5 font-semibold sm:pl-6">{s.season}</td>
                <td className="muted tabular px-2 text-right">{s.games}</td>
                <td className="tabular px-2 text-right font-bold">{pts(s.points)}</td>
                <td className="tabular px-2 text-right">{pts(s.ppg)}</td>
                {cols.map((c) => <td key={c.label} className="muted tabular px-2 text-right last:pr-5">{c.get(s)}</td>)}
              </tr>))}</tbody>
          </table>
        </div>
      </section>
    </div>
  )
}
