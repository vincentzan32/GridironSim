import { useState } from 'react'
import { api, type LeagueTeam, type TradeResult, type TradeSide } from '../api'
import { EmptyState, ErrorBox, Icon, Loading, NotStarted, PageTitle, PositionBadge, SeasonOver } from '../components/ui'
import { pct, pts, useAsync } from '../hooks'
import { useLeague } from '../league'

export default function Trade() {
  const league = useAsync(() => api.league(), [])
  const { myTeamId } = useLeague()
  const [picked, setTa] = useState<string>()  // team A, once chosen; until then it's yours
  const [tb, setTb] = useState('')
  const [give, setGive] = useState<Record<string, Set<string>>>({})
  const [result, setResult] = useState<TradeResult | null>(null)
  const [err, setErr] = useState<Error | null>(null)
  const [busy, setBusy] = useState(false)

  const title = <PageTitle title="Trade evaluator" />
  if (league.error) return <>{title}<ErrorBox error={league.error} /></>
  if (!league.data) return <>{title}<Loading label="Loading league rosters…" /></>
  const teams = league.data.teams
  const ta = picked ?? teams.find((t) => t.team_id === myTeamId)?.team_id ?? ''
  const teamA = teams.find((t) => t.team_id === ta)
  const teamB = teams.find((t) => t.team_id === tb)

  const toggle = (team: string, pid: string) => {
    setResult(null)
    setGive((g) => {
      const s = new Set(g[team] ?? [])
      if (s.has(pid)) s.delete(pid)
      else s.add(pid)
      return { ...g, [team]: s }
    })
  }
  const aGives = [...(give[ta] ?? [])]
  const bGives = [...(give[tb] ?? [])]
  const nameOf = (team: LeagueTeam | undefined, pid: string) => team?.roster.find((p) => p.player_id === pid)?.name ?? pid
  const ready = !!ta && !!tb && aGives.length > 0 && bGives.length > 0

  const evaluate = async () => {
    setBusy(true)
    setErr(null)
    try {
      setResult(await api.trade({ team_a: ta, team_b: tb, a_gives: aGives, b_gives: bGives }))
    } catch (e) {
      setErr(e as Error)
    } finally {
      setBusy(false)
    }
  }

  if (league.data.season_over || league.data.not_started) {
    return <div><PageTitle eyebrow={league.data.name} title="Trade evaluator" />{league.data.season_over ? <SeasonOver /> : <NotStarted />}</div>
  }
  return (
    <div>
      <PageTitle eyebrow={league.data.name} title="Trade evaluator"
        sub="Simulates the rest of the season, playoffs included, before and after the trade, with the same random draws in both worlds." />
      {league.data.notes.map((n) => (
        <p key={n} className="card mb-3 px-4 py-2.5 text-sm" role="note"><span className="muted">Note:</span> {n}</p>
      ))}
      {!league.data.trades_open && (
        <p className="card mb-3 px-4 py-2.5 text-sm" role="note"><span className="muted">Note:</span> your league's trade deadline has passed. You can still see what a trade would have done.</p>
      )}
      <div className="grid gap-5 md:grid-cols-2">
        <TeamPicker label="Team A" color="var(--series-1)" teams={teams} value={ta} exclude={tb}
          onChange={(v) => { setTa(v); setResult(null) }} team={teamA} selected={give[ta]} onToggle={(pid) => toggle(ta, pid)} />
        <TeamPicker label="Team B" color="var(--series-2)" teams={teams} value={tb} exclude={ta}
          onChange={(v) => { setTb(v); setResult(null) }} team={teamB} selected={give[tb]} onToggle={(pid) => toggle(tb, pid)} />
      </div>

      {/* Trade summary bar */}
      <div className="card sticky bottom-4 z-20 mt-5 flex flex-wrap items-center gap-4 px-5 py-3.5" style={{ boxShadow: 'var(--shadow-lg)' }}>
        <div className="min-w-0 flex-1 text-sm">
          {ta && tb && (aGives.length || bGives.length) ? (
            <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
              <span><strong>{teamA?.name}</strong> <span className="muted">gives</span> {aGives.map((p) => nameOf(teamA, p)).join(', ') || <span className="faint">nothing yet</span>}</span>
              <span className="faint"><Icon.swap /></span>
              <span><strong>{teamB?.name}</strong> <span className="muted">gives</span> {bGives.map((p) => nameOf(teamB, p)).join(', ') || <span className="faint">nothing yet</span>}</span>
            </div>
          ) : (
            <span className="muted">Pick two teams, then tick the players each one gives up.</span>
          )}
        </div>
        <button className="btn" disabled={!ready || busy} onClick={evaluate}>
          {busy ? 'Simulating…' : 'Evaluate trade'}
        </button>
      </div>

      {err && <div className="mt-5"><ErrorBox error={err} /></div>}
      {busy && !result && <div className="mt-5"><Loading label="Simulating the rest of the season, twice…" rows={3} /></div>}
      {result && (
        <div className="fade-up mt-6">
          <h2 className="mb-3 text-lg font-bold tracking-tight">Result</h2>
          <div className="grid gap-5 md:grid-cols-2">
            <SideResult side={result.team_a} color="var(--series-1)" />
            <SideResult side={result.team_b} color="var(--series-2)" />
          </div>
          <p className="muted mt-3 text-xs">
            {result.n_sims.toLocaleString()} simulations of week{result.weeks.length === 1 ? '' : 's'} {result.weeks.join(', ')}. Lineups are set by projection each week.
          </p>
        </div>
      )}
      {!ta && !tb && !result && (
        <div className="mt-6">
          <EmptyState icon={<Icon.swap />} title="Will this trade help you?">
            The evaluator plays out the rest of your league's season thousands of times with and without the trade, and shows how each
            team's points, playoff odds and title odds change.
          </EmptyState>
        </div>
      )}
    </div>
  )
}

function TeamPicker({ label, color, teams, value, exclude, onChange, team, selected, onToggle }: {
  label: string; color: string; teams: LeagueTeam[]; value: string; exclude: string; onChange: (v: string) => void
  team?: LeagueTeam; selected?: Set<string>; onToggle: (pid: string) => void
}) {
  return (
    <div className="card relative overflow-hidden">
      <div className="absolute inset-x-0 top-0 h-1" style={{ background: color }} aria-hidden />
      <div className="p-4 pb-3">
        <div className="eyebrow mb-2">{label}</div>
        <select className="input w-full font-medium" value={value} onChange={(e) => onChange(e.target.value)} aria-label={label}>
          <option value="">Choose a team…</option>
          {teams.filter((t) => t.team_id !== exclude).map((t) => (
            <option key={t.team_id} value={t.team_id}>{t.name} ({t.wins}-{t.losses}{t.ties ? `-${t.ties}` : ''})</option>
          ))}
        </select>
      </div>
      {team && (
        <ul className="max-h-[440px] overflow-auto px-2 pb-2 text-sm">
          {team.roster.map((p) => {
            const on = selected?.has(p.player_id) ?? false
            return (
              <li key={p.player_id}>
                <label className="flex cursor-pointer items-center gap-2.5 rounded-lg px-2.5 py-2 transition-colors hover:bg-[var(--hover)]"
                  style={on ? { background: `color-mix(in srgb, ${color} 13%, transparent)` } : undefined}>
                  <input type="checkbox" className="sr-only" checked={on} onChange={() => onToggle(p.player_id)} />
                  <span className="flex h-[18px] w-[18px] shrink-0 items-center justify-center rounded-md border text-white"
                    style={on ? { background: color, borderColor: color } : { borderColor: 'var(--border-strong)' }} aria-hidden>
                    {on && <svg width={12} height={12} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={3.5} strokeLinecap="round" strokeLinejoin="round"><path d="m5 12 5 5L20 7" /></svg>}
                  </span>
                  <PositionBadge pos={p.position} />
                  <span className="truncate font-medium">{p.name}</span>
                  {p.out_this_week && <span className="rounded px-1.5 py-px text-[10px] font-bold"
                    style={{ background: 'var(--critical-soft)', color: 'var(--critical)' }}>OUT</span>}
                  <span className="faint tabular ml-auto shrink-0 text-xs">{p.next_week_mean != null ? `${pts(p.next_week_mean)} proj` : 'no proj'}</span>
                </label>
              </li>
            )
          })}
        </ul>
      )}
    </div>
  )
}

function Delta({ value, fmt }: { value: number; fmt: (v: number) => string }) {
  const up = value > 0.0005
  const down = value < -0.0005
  return (
    <span className="tabular inline-flex items-center rounded-md px-1.5 py-px text-xs font-bold whitespace-nowrap"
      style={{
        color: up ? 'var(--good)' : down ? 'var(--critical)' : 'var(--text-secondary)',
        background: up ? 'var(--good-soft)' : down ? 'var(--critical-soft)' : 'var(--surface-2)',
      }}>
      {up ? '▲ +' : down ? '▼ −' : '±'}{fmt(Math.abs(value))}
    </span>
  )
}

function SideResult({ side, color }: { side: TradeSide; color: string }) {
  const stats = [
    side.champion_prob_after != null && side.champion_prob_before != null && {
      label: 'Title odds', after: pct(side.champion_prob_after, 1), before: pct(side.champion_prob_before, 1),
      delta: side.champion_prob_after - side.champion_prob_before, fmt: (v: number) => `${(v * 100).toFixed(1)} pts`,
    },
    {
      label: 'Playoff odds', after: pct(side.playoff_prob_after), before: pct(side.playoff_prob_before),
      delta: side.playoff_prob_delta, fmt: (v: number) => `${(v * 100).toFixed(1)} pts`,
    },
    {
      label: 'Points left', after: pts(side.ros_points_after), before: pts(side.ros_points_before),
      delta: side.ros_points_delta, fmt: pts,
    },
  ].filter(Boolean) as { label: string; after: string; before: string; delta: number; fmt: (v: number) => string }[]
  return (
    <div className="card relative overflow-hidden p-4 sm:p-5">
      <div className="absolute inset-x-0 top-0 h-1" style={{ background: color }} aria-hidden />
      <h3 className="font-semibold">{side.name}</h3>
      <dl className="mt-4 grid gap-2 sm:gap-3" style={{ gridTemplateColumns: `repeat(${stats.length}, minmax(0, 1fr))` }}>
        {stats.map((s) => (
          <div key={s.label} className="rounded-xl px-2.5 py-2.5 sm:px-3.5 sm:py-3" style={{ background: 'var(--surface-2)' }}>
            <dt className="eyebrow">{s.label}</dt>
            <dd className="tabular mt-1 text-xl font-bold tracking-tight sm:text-2xl">{s.after}</dd>
            <dd className="mt-1 flex flex-wrap items-center gap-1.5 text-xs"><Delta value={s.delta} fmt={s.fmt} /> <span className="faint">from {s.before}</span></dd>
          </div>
        ))}
      </dl>
    </div>
  )
}
