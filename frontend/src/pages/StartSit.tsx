import { useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { api, type PlayerHit, type Projection, type StartOptions } from '../api'
import calibration from '../calibration.json'
import { RangeAxis, RangeBar, RangeKey, WinSplit } from '../components/charts'
import { Arrow, EmptyState, ErrorBox, GameTag, Icon, InjuryTag, Loading, PageTitle, PlayerSearch, PositionBadge, WindTag } from '../components/ui'
import { pct, pts, useAsync, useWidth, versus } from '../hooks'
import { useLeague } from '../league'
import { callTone, certainty, fill } from '../tones'

const LABEL_W = 160 // the name column beside the bars (w-40); on narrow cards names go above
const SLOTS = ['a', 'b', 'c', 'd', 'e'] as const
type SlotKey = (typeof SLOTS)[number]

export default function StartSit() {
  // Selected players live in the URL (?a=&b=, up to e) so a comparison can be shared as a link.
  const [params, setParams] = useSearchParams()
  const a = params.get('a')
  const b = params.get('b')
  // Names of players picked in this session, so a pick shows immediately (before both are
  // chosen). Players arriving via a shared link are resolved from the API below.
  const [picked, setPicked] = useState<Record<string, PlayerHit>>({})
  const meta = useAsync(() => api.meta(), [])
  const extras = SLOTS.slice(2).filter((k) => params.get(k))
  const chosen = SLOTS.map((k) => params.get(k)).filter((id): id is string => !!id)
  const many = new Set(chosen).size > 2
  const [adding, setAdding] = useState(false)
  const setSlot = (key: SlotKey, p: PlayerHit | null) => {
    if (p) setPicked((m) => ({ ...m, [p.player_id]: p }))
    const next = new URLSearchParams(params)
    if (p) next.set(key, p.player_id)
    else next.delete(key)
    if (!p && extras.length) { // close the gap, so the first two are always filled
      const left = SLOTS.map((k) => next.get(k)).filter((id): id is string => !!id)
      SLOTS.forEach((k, i) => (left[i] ? next.set(k, left[i]) : next.delete(k)))
    }
    setAdding(false)
    setParams(next)
  }
  const free = SLOTS.find((k) => !params.get(k))
  const res = useAsync(() => (a && b && !many ? api.startSit(a, b) : Promise.resolve(undefined)), [a, b, many])
  const options = useAsync(() => (many ? api.startOptions(chosen) : Promise.resolve(undefined)), [many, chosen.join()])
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
  const barW = stacked ? rangesW : rangesW - LABEL_W

  return (
    <div>
      <PageTitle eyebrow={meta.data ? `Week ${meta.data.next_week}` : undefined} title="Start / Sit"
        sub="Who scores more this week? Each player's projected outcome range is simulated 10,000 times, head to head." />
      <div className="card pad mb-5">
      <div className="grid items-end gap-4 sm:grid-cols-[1fr_auto_1fr]">
        <Slot label="Player A">
          <PlayerSearch value={hitA} onSelect={(p) => setSlot('a', p)} onClear={() => setSlot('a', null)}
            week={meta.data?.next_week} placeholder="Search a player…" />
        </Slot>
        <span className="muted hidden pb-2.5 text-xs font-bold sm:block">VS</span>
        <Slot label="Player B">
          <PlayerSearch value={hitB} onSelect={(p) => setSlot('b', p)} onClear={() => setSlot('b', null)}
            week={meta.data?.next_week} placeholder="Search a player…" />
        </Slot>
      </div>
      {(extras.length > 0 || adding) && (
        <div className="mt-4 grid gap-4 sm:grid-cols-3">
          {extras.map((k) => <ExtraSlot key={k} id={params.get(k)!} picked={picked} week={meta.data?.next_week}
            onSelect={(p) => setSlot(k, p)} onClear={() => setSlot(k, null)} />)}
          {adding && free && (
            <Slot label="Another player">
              <PlayerSearch value={null} onSelect={(p) => setSlot(free, p)} week={meta.data?.next_week} placeholder="Search a player…" />
            </Slot>
          )}
        </div>
      )}
      {a && b && free && !adding && (
        <button type="button" className="link mt-4 text-sm"
          onClick={() => setAdding(true)}>+ Add another player</button>
      )}
      {free && <MyPlayers taken={chosen} onPick={(p) => setSlot(free, p)} />}
      </div>
      {options.error && <ErrorBox error={options.error} />}
      {many && !options.data && !options.error && <Loading label="Simulating 10,000 games…" rows={3} />}
      {many && options.data && <Options o={options.data} loading={options.loading} />}
      {res.error && <ErrorBox error={res.error} />}
      {a && b && !many && !r && !res.error && <Loading label="Simulating 10,000 games…" rows={3} />}
      {(!a || !b) && (
        <EmptyState icon={<Icon.compare />} title={!a && !b ? 'Pick two players to compare' : 'Pick one more player'}>
          Search by any part of a name: “jsn”, “amonra” and “chase” all work. Only players with a game this week are listed.
        </EmptyState>
      )}
      {!many && r && pick && other && (
        <div className="space-y-5 refreshing" data-loading={res.loading}>
          <section className="card pad">
            <div className="eyebrow">{pick.game ? 'Projected higher, but already kicked off' : 'Start'}</div>
            <h2 className="mt-1 flex flex-wrap items-center gap-3 text-3xl font-bold tracking-tight">
              {pick.name}
              <span className={`tag tracking-normal ${edge >= 0.8 ? 'tag-accent' : ''}`}>{edge >= 0.8 && '★ '}{confidence}</span>
            </h2>
            <p className="muted mt-1.5 text-sm">
              Outscores {other.name} in <strong className="text-[var(--text)]">{pct(edge, 1)}</strong> of
              simulations, by {pts(Math.abs(r.margin.mean))} points on average.
            </p>
            <div className="mt-6">
              <WinSplit a={{ name: r.a.name ?? 'A', p: r.p_a }}
                b={{ name: r.b.name ?? 'B', p: r.p_b }} />
            </div>
            <TrackRecord p={edge} />
          </section>

          {(r.a.game || r.b.game) && (
            <p className="card pad text-sm" role="note"><strong>{r.a.game && r.b.game ? 'Both games have started.' : 'Too late for one of these.'}</strong>{' '}
              <span className="muted">{[r.a, r.b].filter((p) => p.game).map((p) => p.name).join(' and ')} already kicked off. These are the numbers from before kickoff.</span></p>
          )}
          <div className="grid gap-5 md:grid-cols-2">
            <PlayerCard p={r.a} prob={r.p_a} winner={aWins} />
            <PlayerCard p={r.b} prob={r.p_b} winner={!aWins} />
          </div>

          <section className="card pad">
            <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
              <h3 className="font-semibold">Outcome ranges</h3>
              <RangeKey />
            </div>
            <div ref={rangesRef}>
              {rangesW > 0 && <>
                <div className={stacked ? '' : 'ml-40'}><RangeAxis domain={domain} width={barW} /></div>
                {[r.a, r.b].map((p) => (
                  <div key={p.player_id} className={stacked ? 'mt-2' : 'flex items-center'}>
                    <span className={`block truncate text-sm font-medium ${stacked ? '' : 'w-40 shrink-0 pr-3'}`}>{p.name}</span>
                    <RangeBar q={p.quantiles} mean={p.mean} domain={domain} width={barW} label={p.name ?? undefined} />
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

/** Three or more players for one spot: who to start, and how often each would be the best. */
function Options({ o, loading }: { o: StartOptions; loading: boolean }) {
  const [ref, width] = useWidth()
  // Someone who has kicked off can't be picked any more, so he is listed but never advised.
  const open = o.players.map((x) => x.projection).filter((p) => !p.game)
  const [best, next] = open
  const all = o.players.map((x) => x.projection)
  const domain: [number, number] = [Math.min(0, ...all.map((p) => p.quantiles['0.10'])), Math.max(...all.map((p) => p.quantiles['0.90'])) * 1.05]
  return (
    <div className="space-y-5 refreshing" data-loading={loading} data-testid="start-options">
      <section className="card pad">
        <div className="eyebrow">Start</div>
        <h2 className="mt-1 text-3xl font-bold tracking-tight">{best?.name ?? 'Too late'}</h2>
        <p className="muted mt-1.5 text-sm">
          {!best ? 'All of these games have started.'
            : !next ? `The only one whose game hasn't started, projected for ${pts(best.mean)} points.`
              : <>Highest projection{open.length < all.length && ' of those yet to play'}: {pts(best.mean)} points, {best.mean - next.mean < 0.05 ? 'level with' : `${pts(best.mean - next.mean)} more than`} {next.name}.
                {best.mean - next.mean < 1 && ' That is close enough to go with your gut.'}</>}
        </p>
      </section>
      <section className="card pad">
        <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
          <h3 className="font-semibold">By projection</h3>
          <RangeKey />
        </div>
        <ol ref={ref} className="divide-y divide-[var(--border)]">
          {width > 0 && o.players.map(({ projection: p, p_top }, i) => (
            <li key={p.player_id} className="py-3 first:pt-0 last:pb-0">
              <div className="flex flex-wrap items-center gap-x-2.5 gap-y-1">
                <span className="muted tabular w-4 text-sm font-semibold">{i + 1}</span>
                <PositionBadge pos={p.position} />
                <span className="font-semibold">{p.name}</span>
                <span className="muted text-xs font-medium">{p.team} {versus(p)}</span>
                <InjuryTag status={p.injury} />
                <GameTag game={p.game} />
                <WindTag mph={p.wind} />
                <span className="tabular ml-auto text-sm"><strong>{pts(p.mean)}</strong> <span className="muted">proj · best of these {pct(p_top)}</span></span>
              </div>
              <RangeBar q={p.quantiles} mean={p.mean} domain={domain} width={width} label={p.name ?? undefined} />
            </li>
          ))}
        </ol>
        {width > 0 && <RangeAxis domain={domain} width={width} />}
      </section>
      {all.some((p) => p.game) && (
        <p className="card pad text-sm" role="note"><span className="muted">{all.filter((p) => p.game).map((p) => p.name).join(' and ')} already kicked off. These are the numbers from before kickoff.</span></p>
      )}
    </div>
  )
}

/** How often calls this confident came true in past seasons (see the Accuracy page). */
function TrackRecord({ p }: { p: number }) {
  const band = calibration.bands.findLast((b) => p >= b.band)
  if (!band) return null
  return (
    <p className="muted mt-4 text-xs">In past seasons, calls about this confident were right {pct(band.did)} of the time. <Link to="/accuracy" className="link">How we check</Link></p>
  )
}

/** Your own roster as one-tap choices, best projection first. The box is the same height
 *  before, during and after loading, so nothing under it moves. */
function MyPlayers({ taken, onPick }: { taken: string[]; onPick: (p: PlayerHit) => void }) {
  const { myTeamId, ownersLoading, ownersError } = useLeague()
  const league = useAsync(() => (myTeamId ? api.league() : Promise.resolve(undefined)), [myTeamId])
  if (ownersError || league.error) return null // the league button in the header says what's wrong
  const loading = ownersLoading || (!!myTeamId && !league.data)
  const mine = league.data?.teams.find((t) => t.team_id === myTeamId)?.roster
    .filter((p) => p.next_week_mean != null && !p.out_this_week && !p.game && !taken.includes(p.player_id)) ?? []
  return (
    <div className="mt-5" data-testid="my-players">
      <div className="eyebrow mb-2">Your team</div>
      <div className="inset-focus flex h-[6.5rem] flex-wrap content-start items-center gap-2 overflow-y-auto sm:h-[4.25rem]">
        {loading ? <span className="muted text-sm">Loading your players…</span>
          : !mine.length && <span className="muted text-sm">{myTeamId ? 'None of your players are still to play this week.' : 'Choose your team with the league button at the top, and your players show up here.'}</span>}
        {mine.map((p) => (
          <button key={p.player_id} type="button" className="flex items-center gap-1.5 rounded-full border py-1 pr-3 pl-1.5 text-xs font-semibold transition-colors hover:bg-[var(--hover)]"
            style={{ borderColor: 'var(--border)' }}
            onClick={() => onPick({ player_id: p.player_id, name: p.name ?? p.player_id, position: p.position ?? '', team: p.team })}>
            <PositionBadge pos={p.position ?? ''} />{p.name}
          </button>
        ))}
      </div>
    </div>
  )
}

function ExtraSlot({ id, picked, week, onSelect, onClear }: {
  id: string; picked: Record<string, PlayerHit>; week?: number; onSelect: (p: PlayerHit) => void; onClear: () => void
}) {
  return (
    <Slot label="Also considering">
      <PlayerSearch value={useHit(id, picked)} onSelect={onSelect} onClear={onClear} week={week} placeholder="Search a player…" />
    </Slot>
  )
}

function PlayerCard({ p, prob, winner }: { p: Projection; prob: number; winner: boolean }) {
  return (
    <section className="card pad relative overflow-hidden">
      <div className="absolute inset-x-0 top-0 h-1" style={{ background: fill(callTone(prob), certainty(prob)) }} aria-hidden />
      <div className="flex flex-wrap items-center gap-x-2.5 gap-y-1">
        <PositionBadge pos={p.position} />
        <span className="font-semibold">{p.name}</span>
        <span className="muted text-xs font-medium">{p.team} {versus(p)}</span>
        <InjuryTag status={p.injury} />
        <GameTag game={p.game} />
        <WindTag mph={p.wind} />
        {winner && !p.game && <span className="tag tag-over ml-auto"><Arrow tone="over" /> Start</span>}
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

function Slot({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="min-w-0">
      <div className="eyebrow mb-2">{label}</div>
      {children}
    </div>
  )
}
