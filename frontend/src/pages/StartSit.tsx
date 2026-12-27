import { useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { api, type PlayerHit, type Projection } from '../api'
import { RangeAxis, RangeBar, RangeKey, WinSplit } from '../components/charts'
import { EmptyState, ErrorBox, GameTag, Icon, InjuryTag, Loading, PageTitle, PlayerSearch, PositionBadge } from '../components/ui'
import { pct, pts, useAsync, useWidth } from '../hooks'

const BAR_W = 380
const LABEL_W = 160 // the name column beside the bars (w-40); on narrow cards names go above

export default function StartSit() {
  // Selected players live in the URL (?a=&b=) so a comparison can be shared as a link.
  const [params, setParams] = useSearchParams()
  const a = params.get('a')
  const b = params.get('b')
  // Names of players picked in this session, so a pick shows immediately (before both are
  // chosen). Players arriving via a shared link are resolved from the API below.
  const [picked, setPicked] = useState<Record<string, PlayerHit>>({})
  const meta = useAsync(() => api.meta(), [])
  const setSlot = (key: 'a' | 'b', p: PlayerHit | null) => {
    if (p) setPicked((m) => ({ ...m, [p.player_id]: p }))
    const next = new URLSearchParams(params)
    if (p) next.set(key, p.player_id)
    else next.delete(key)
    setParams(next)
  }
  const res = useAsync(() => (a && b ? api.startSit(a, b) : Promise.resolve(undefined)), [a, b])
  const r = res.data
  const hitA = useHit(a, picked)
  const hitB = useHit(b, picked)
  const domain: [number, number] = r
    ? [Math.min(0, r.a.quantiles['0.10'], r.b.quantiles['0.10']), Math.max(r.a.quantiles['0.90'], r.b.quantiles['0.90']) * 1.05]
    : [0, 30]
  const aWins = r ? r.p_a >= r.p_b : true
  const pick = r && (aWins ? r.a : r.b)
  const other = r && (aWins ? r.b : r.a)
  const edge = r ? Math.max(r.p_a, r.p_b) : 0
  const confidence = edge < 0.55 ? 'Coin flip' : edge < 0.65 ? 'Slight edge' : edge < 0.8 ? 'Clear edge' : 'Easy call'
  const [rangesRef, rangesW] = useWidth()
  const stacked = rangesW < LABEL_W + 300
  const barW = stacked ? rangesW : Math.min(BAR_W, rangesW - LABEL_W)

  return (
    <div>
      <PageTitle eyebrow={meta.data ? `Week ${meta.data.next_week}` : undefined} title="Start / Sit"
        sub="Who scores more this week? Each player's projected outcome range is simulated 10,000 times, head to head." />
      <div className="card mb-6 grid items-end gap-4 p-5 sm:grid-cols-[1fr_auto_1fr]">
        <Slot color="var(--series-1)" label="Player A">
          <PlayerSearch value={hitA} onSelect={(p) => setSlot('a', p)} onClear={() => setSlot('a', null)}
            week={meta.data?.next_week} placeholder="Search a player…" accent={hitA ? 'var(--series-1)' : undefined} />
        </Slot>
        <span className="faint hidden pb-2.5 text-xs font-bold sm:block">VS</span>
        <Slot color="var(--series-2)" label="Player B">
          <PlayerSearch value={hitB} onSelect={(p) => setSlot('b', p)} onClear={() => setSlot('b', null)}
            week={meta.data?.next_week} placeholder="Search a player…" accent={hitB ? 'var(--series-2)' : undefined} />
        </Slot>
      </div>
      {res.error && <ErrorBox error={res.error} />}
      {a && b && !r && !res.error && <Loading label="Simulating 10,000 games…" rows={3} />}
      {(!a || !b) && (
        <EmptyState icon={<Icon.compare />} title={!a && !b ? 'Pick two players to compare' : 'Pick one more player'}>
          Search by any part of a name: "jsn", "amonra" and "chase" all work. Only players with a game this week are listed.
        </EmptyState>
      )}
      {r && pick && other && (
        <div className="space-y-5 transition-opacity" style={{ opacity: res.loading ? 0.55 : 1 }}>
          <section className="card p-5 sm:p-6">
            <div className="eyebrow">Start</div>
            <h2 className="mt-1 flex flex-wrap items-center gap-3 text-3xl font-bold tracking-tight">
              {pick.name}
              <span className="rounded-full px-2.5 py-0.5 text-xs font-semibold tracking-normal"
                style={{ background: 'var(--surface-2)', color: 'var(--text-secondary)' }}>{confidence}</span>
            </h2>
            <p className="muted mt-1.5 text-sm">
              Outscores {other.name} in <strong className="text-[var(--text-primary)]">{pct(edge, 1)}</strong> of
              simulations, by {pts(Math.abs(r.margin.mean))} points on average.
            </p>
            <div className="mt-6">
              <WinSplit a={{ name: r.a.name ?? 'A', p: r.p_a, color: 'var(--series-1)' }}
                b={{ name: r.b.name ?? 'B', p: r.p_b, color: 'var(--series-2)' }} />
            </div>
          </section>

          {(r.a.game || r.b.game) && (
            <p className="card px-5 py-4 text-sm" role="note"><strong>{r.a.game && r.b.game ? 'Both games have started.' : 'Too late for one of these.'}</strong>{' '}
              <span className="muted">{[r.a, r.b].filter((p) => p.game).map((p) => p.name).join(' and ')} already kicked off. These are the numbers from before kickoff.</span></p>
          )}
          <div className="grid gap-5 md:grid-cols-2">
            <PlayerCard p={r.a} prob={r.p_a} color="var(--series-1)" winner={aWins} />
            <PlayerCard p={r.b} prob={r.p_b} color="var(--series-2)" winner={!aWins} />
          </div>

          <section className="card p-5 sm:p-6">
            <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
              <h3 className="font-semibold">Outcome ranges</h3>
              <RangeKey />
            </div>
            <div ref={rangesRef}>
              {rangesW > 0 && <>
                <div className={stacked ? '' : 'ml-40'}><RangeAxis domain={domain} width={barW} /></div>
                {[{ p: r.a, color: 'var(--series-1)' }, { p: r.b, color: 'var(--series-2)' }].map(({ p, color }) => (
                  <div key={p.player_id} className={stacked ? 'mt-2' : 'flex items-center'}>
                    <span className={`flex min-w-0 items-center gap-2 text-sm ${stacked ? '' : 'w-40 shrink-0'}`}>
                      <span className="h-2.5 w-2.5 shrink-0 rounded-full" style={{ background: color }} aria-hidden />
                      <span className="truncate font-medium">{p.name}</span>
                    </span>
                    <RangeBar q={p.quantiles} mean={p.mean} domain={domain} width={barW} color={color} label={p.name ?? undefined} />
                  </div>
                ))}
              </>}
            </div>
          </section>
        </div>
      )}
    </div>
  )
}

function PlayerCard({ p, prob, color, winner }: { p: Projection; prob: number; color: string; winner: boolean }) {
  return (
    <section className="card relative overflow-hidden p-5">
      <div className="absolute inset-x-0 top-0 h-1" style={{ background: color }} aria-hidden />
      <div className="flex items-center gap-2.5">
        <PositionBadge pos={p.position} />
        <span className="font-semibold">{p.name}</span>
        <span className="faint text-xs font-medium">{p.team} vs {p.opponent}</span>
        <InjuryTag status={p.injury} />
        <GameTag game={p.game} />
        {winner && <span className="ml-auto rounded-full px-2 py-0.5 text-[11px] font-bold"
          style={{ background: 'var(--good-soft)', color: 'var(--good)' }}>START</span>}
      </div>
      <div className="mt-4 grid grid-cols-3 gap-3">
        <Stat label="Projected" value={pts(p.mean)} />
        <Stat label="Floor" value={pts(p.quantiles['0.10'])} />
        <Stat label="Ceiling" value={pts(p.quantiles['0.90'])} />
      </div>
      <p className="muted mt-3 text-xs">Wins the matchup in {pct(prob, 1)} of simulations. Floor and ceiling are the 10th and 90th percentiles.</p>
    </section>
  )
}

function Stat({ label, value }: { label: string; value: string }) {
  return (
    <div>
      <div className="eyebrow">{label}</div>
      <div className="tabular mt-0.5 text-xl font-bold">{value}</div>
    </div>
  )
}

/** PlayerHit for an id: from this session's picks, else looked up (shared links). */
function useHit(id: string | null, picked: Record<string, PlayerHit>): PlayerHit | null {
  const known = id ? picked[id] : undefined
  const fetched = useAsync(async () => {
    if (!id || known) return null
    const d = await api.player(id)
    const p = d.projection ?? d.upcoming[0]
    return p ? { player_id: id, name: p.name ?? id, position: p.position, team: p.team } : null
  }, [id, !!known])
  return known ?? fetched.data ?? null
}

function Slot({ color, label, children }: { color: string; label: string; children: React.ReactNode }) {
  return (
    <div className="min-w-0">
      <div className="eyebrow mb-2 flex items-center gap-1.5">
        <span className="h-2 w-2 rounded-full" style={{ background: color }} aria-hidden />{label}
      </div>
      {children}
    </div>
  )
}
