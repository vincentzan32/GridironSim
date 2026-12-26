import { useEffect, useMemo, useRef, useState } from 'react'
import { api, type DraftBoard, type DraftBoardPlayer, type LeagueInfo } from '../api'
import { EmptyState, ErrorBox, Icon, Loading, PageTitle, PositionBadge, Segmented, StatTile } from '../components/ui'
import {
  botPick, lineup, nextPick, rng, rounds, SLOT_ELIGIBLE, standings, teamAt, totalPicks,
  type Advice, type DraftConfig, type DraftPlayer,
} from '../draft'
import { pct, useAsync } from '../hooks'
import { useLeague } from '../league'

const MODES = ['Mock draft', 'Real draft'] as const
type Mode = (typeof MODES)[number]
const SLOTS = Object.keys(SLOT_ELIGIBLE)
const SLOT_LABEL: Record<string, string> = { WRRB_FLEX: 'RB/WR', REC_FLEX: 'WR/TE', FLEX: 'Flex', SUPER_FLEX: 'Superflex' }
const slotLabel = (s: string) => SLOT_LABEL[s] ?? s
const STANDARD: DraftConfig = { teams: 12, mySlot: 1, slots: { QB: 1, RB: 2, WR: 2, TE: 1, FLEX: 1, K: 1, DEF: 1 }, bench: 6 }
const ADVICE_SIMS = 40

interface Saved { season: number; mode: Mode; config: DraftConfig; picks: string[]; seed: number }

const storageKey = (league: string) => `ffproj.draft.${league}`
function load(key: string, season: number): Saved | null {
  try {
    const d = JSON.parse(localStorage.getItem(key) ?? 'null') as Saved | null
    return d?.season === season ? d : null // last year's draft: start fresh
  } catch {
    return null
  }
}
function store(key: string, d: Saved | null) {
  try {
    if (d) localStorage.setItem(key, JSON.stringify(d))
    else localStorage.removeItem(key)
  } catch {
    /* private mode: the draft still works, it just isn't saved */
  }
}

/** Your league's shape as draft settings. */
function configFor(lg: LeagueInfo | undefined): DraftConfig {
  if (!lg) return STANDARD
  const slots = Object.fromEntries(Object.entries(lg.slots).filter(([s, n]) => SLOT_ELIGIBLE[s] && n > 0))
  return { teams: lg.teams.length, mySlot: 1, slots, bench: lg.bench_slots ?? STANDARD.bench }
}

export default function Draft() {
  const lg = useLeague()
  const board = useAsync(() => api.draftBoard(), [])
  // The league only prefills the settings, so a failure to load it isn't an error here.
  const league = useAsync(() => api.league().catch(() => undefined), [])
  const title = (sub: string) => <PageTitle eyebrow={board.data ? `${board.data.season} season` : undefined} title="Draft room" sub={sub} />
  const intro = 'Practice against computer drafters, or get advice live during your real draft.'
  if (board.error) return <>{title(intro)}<ErrorBox error={board.error} /></>
  if (!board.data || league.loading) return <>{title(intro)}<Loading label="Loading the draft board…" /></>
  return (
    <>
      {title(intro)}
      <Room board={board.data} preset={configFor(league.data)} leagueName={league.data?.name}
        storage={storageKey(`${lg.league?.key ?? 'site'}.${lg.scoring}`)} />
    </>
  )
}

function Room({ board, preset, leagueName, storage }: {
  board: DraftBoard; preset: DraftConfig; leagueName?: string; storage: string
}) {
  const [draft, setDraft] = useState<Saved | null>(() => load(storage, board.season))
  const update = (d: Saved | null) => { setDraft(d); store(storage, d) }
  if (!draft) {
    return <Setup preset={preset} leagueName={leagueName} poolSize={board.players.length}
      onStart={(mode, config) => update(advanceBots(board.players, { season: board.season, mode, config, picks: [], seed: Date.now() % 1e6 }))} />
  }
  return <Live key={draft.seed} board={board} draft={draft} update={update} />
}

/** In a mock draft, let the computer pick until it's your turn (or the draft is over). */
function advanceBots(players: DraftBoardPlayer[], d: Saved): Saved {
  if (d.mode !== 'Mock draft') return d
  const me = d.config.mySlot - 1
  const byId = new Map(players.map((p) => [p.player_id, p]))
  const picks = [...d.picks]
  const rosters = rostersOf(picks, byId, d.config)
  const taken = new Set(picks)
  while (picks.length < totalPicks(d.config) && teamAt(picks.length, d.config.teams) !== me) {
    const team = teamAt(picks.length, d.config.teams)
    const avail = players.filter((p) => !taken.has(p.player_id)) // the board is in ADP order
    if (!avail.length) break
    const p = botPick(avail, rosters[team], rounds(d.config) - rosters[team].length, d.config, rng(d.seed + picks.length * 101))
    picks.push(p.player_id)
    taken.add(p.player_id)
    rosters[team].push(p)
  }
  return { ...d, picks }
}

function rostersOf(picks: string[], byId: Map<string, DraftBoardPlayer>, c: DraftConfig): DraftPlayer[][] {
  const out: DraftPlayer[][] = Array.from({ length: c.teams }, () => [])
  picks.forEach((id, n) => {
    const p = byId.get(id)
    if (p) out[teamAt(n, c.teams)].push(p)
  })
  return out
}

// ---------------------------------------------------------------- setup

function Setup({ preset, leagueName, poolSize, onStart }: {
  preset: DraftConfig; leagueName?: string; poolSize: number; onStart: (m: Mode, c: DraftConfig) => void
}) {
  const [mode, setMode] = useState<Mode>('Mock draft')
  const [c, setC] = useState(preset)
  const set = (patch: Partial<DraftConfig>) => setC((o) => {
    const next = { ...o, ...patch }
    return { ...next, mySlot: Math.min(next.mySlot, next.teams) }
  })
  const setSlot = (s: string, n: number) => set({ slots: { ...c.slots, [s]: n } })
  const tooMany = totalPicks(c) > poolSize
  const empty = rounds(c) === 0
  return (
    <div className="card max-w-3xl p-5 sm:p-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 className="font-semibold">Set up your draft</h2>
        <Segmented label="Draft type" options={MODES} value={mode} onChange={setMode} />
      </div>
      <p className="muted mt-2 text-sm">
        {mode === 'Mock draft'
          ? 'The computer drafts for the other teams. You get advice on every pick.'
          : 'Enter each pick as it happens in your real draft, and get advice when you’re up.'}
        {leagueName && <> Settings start from {leagueName}.</>}
      </p>
      <div className="mt-5 grid grid-cols-2 gap-4 sm:grid-cols-3">
        <Num label="Teams" value={c.teams} min={2} max={20} onChange={(teams) => set({ teams })} />
        <Num label="Your draft spot" value={c.mySlot} min={1} max={c.teams} onChange={(mySlot) => set({ mySlot })} />
        <Num label="Bench spots" value={c.bench} min={0} max={15} onChange={(bench) => set({ bench })} />
      </div>
      <h3 className="mt-6 mb-3 text-sm font-semibold">Starting lineup</h3>
      <div className="grid grid-cols-3 gap-3 sm:grid-cols-5">
        {SLOTS.map((s) => <Num key={s} label={slotLabel(s)} value={c.slots[s] ?? 0} min={0} max={5} onChange={(n) => setSlot(s, n)} />)}
      </div>
      {tooMany && <p className="mt-4 text-sm" style={{ color: 'var(--critical)' }}>That’s {totalPicks(c)} picks, but the board has {poolSize} players. Use fewer teams or bench spots.</p>}
      <button className="btn mt-6" disabled={tooMany || empty} onClick={() => onStart(mode, c)}>Start drafting</button>
    </div>
  )
}

function Num({ label, value, min, max, onChange }: { label: string; value: number; min: number; max: number; onChange: (n: number) => void }) {
  return (
    <label className="text-sm">
      <span className="muted mb-1 block text-xs font-medium">{label}</span>
      <select className="input w-full font-medium" value={value} onChange={(e) => onChange(Number(e.target.value))}>
        {Array.from({ length: max - min + 1 }, (_, i) => min + i).map((n) => <option key={n} value={n}>{n}</option>)}
      </select>
    </label>
  )
}

// ---------------------------------------------------------------- the draft

/** Advice for the pick on the clock, computed in a worker. Undefined while it thinks. */
function useAdvice(pool: DraftPlayer[], rosters: DraftPlayer[][], pick: number, config: DraftConfig, on: boolean) {
  const [result, setResult] = useState<{ id: number; advice: Advice[] } | null>(null)
  const worker = useRef<Worker | null>(null)
  useEffect(() => {
    const w = new Worker(new URL('../draft.worker.ts', import.meta.url), { type: 'module' })
    w.onmessage = (e: MessageEvent<{ id: number; advice: Advice[] }>) => setResult(e.data)
    worker.current = w
    return () => w.terminate()
  }, [])
  useEffect(() => {
    if (on) worker.current?.postMessage({ id: pick, pool, rosters, pick, config, sims: ADVICE_SIMS })
  }, [on, pool, rosters, pick, config])
  return on && result?.id === pick ? result.advice : undefined
}

const FILTERS = ['All', 'QB', 'RB', 'WR', 'TE', 'K', 'DEF'] as const

function Live({ board, draft, update }: { board: DraftBoard; draft: Saved; update: (d: Saved | null) => void }) {
  const { config: c, picks, mode } = draft
  const players = board.players
  const byId = useMemo(() => new Map(players.map((p) => [p.player_id, p])), [players])
  const rosters = useMemo(() => rostersOf(picks, byId, c), [picks, byId, c])
  const me = c.mySlot - 1
  const n = picks.length
  const over = n >= totalPicks(c)
  const onClock = over ? null : teamAt(n, c.teams)
  const myTurn = onClock === me
  const advice = useAdvice(players, rosters, n, c, myTurn)
  const taken = useMemo(() => new Set(picks), [picks])
  const upNext = nextPick(n, me, c)

  const pick = (id: string) => update(advanceBots(players, { ...draft, picks: [...picks, id] }))
  const undo = () => {
    let k = picks.length - 1
    if (mode === 'Mock draft') while (k >= 0 && teamAt(k, c.teams) !== me) k-- // back to your last pick
    if (k >= 0) update({ ...draft, picks: picks.slice(0, k) })
  }
  const canUndo = mode === 'Mock draft' ? picks.some((_, k) => teamAt(k, c.teams) === me) : n > 0

  return (
    <div className="space-y-5">
      <div className="card flex flex-wrap items-center gap-x-5 gap-y-3 px-5 py-4" data-testid="draft-status">
        <div className="min-w-0 flex-1">
          <div className="eyebrow">{over ? 'Draft complete' : `Round ${Math.floor(n / c.teams) + 1} of ${rounds(c)} · pick ${n + 1}`}</div>
          <div className="mt-1 text-lg font-bold tracking-tight">
            {over ? 'Here’s how it turned out' : myTurn ? 'You’re on the clock' : `Team ${(onClock ?? 0) + 1} is picking`}
          </div>
          {!over && !myTurn && upNext != null && <div className="muted text-xs">You’re up in {upNext - n} pick{upNext - n === 1 ? '' : 's'}. Tap the player Team {(onClock ?? 0) + 1} takes.</div>}
        </div>
        <button className="input text-sm font-medium disabled:opacity-45" disabled={!canUndo} onClick={undo}>Undo</button>
        <button className="input text-sm font-medium" onClick={() => update(null)}>New draft</button>
      </div>

      {over && <Summary rosters={rosters} c={c} me={me} />}
      {myTurn && <AdvicePanel advice={advice} pool={byId} onPick={pick} />}

      <div className="grid grid-cols-1 items-start gap-5 lg:grid-cols-5">
        {!over && <div className="min-w-0 lg:col-span-3"><Available players={players} taken={taken} onPick={pick} mine={myTurn} /></div>}
        <div className={over ? 'lg:col-span-5' : 'lg:col-span-2'}><MyTeam roster={rosters[me]} c={c} /></div>
      </div>
      <PickGrid picks={picks} byId={byId} c={c} me={me} />
      <p className="muted text-xs">
        Projected season points come from average draft position: across past seasons, how many points the 5th running back
        drafted (say) went on to score. Until next season’s drafts start in the summer, the order is early and will move a lot.
      </p>
    </div>
  )
}

function AdvicePanel({ advice, pool, onPick }: {
  advice: Advice[] | undefined; pool: Map<string, DraftBoardPlayer>; onPick: (id: string) => void
}) {
  return (
    <section className="card p-5 sm:p-6" aria-label="Advice">
      <h2 className="font-semibold">Best picks for you</h2>
      <p className="muted mb-4 text-xs">Each option is tried in {ADVICE_SIMS} simulated finishes of this draft. “Cost” is the season points you give up compared with the top choice.</p>
      {!advice ? <div className="space-y-3" role="status" aria-label="Working out your best pick">
        {[0, 1, 2].map((i) => <div key={i} className="skeleton h-14" />)}
      </div> : (
        <ol className="grid gap-3 md:grid-cols-3">
          {advice.slice(0, 3).map((a, i) => (
            <li key={a.player.player_id} className="flex flex-col rounded-xl p-4"
              style={{ background: i === 0 ? 'var(--accent-soft)' : 'var(--surface-2)' }} data-testid="advice">
              <div className="flex items-center gap-2">
                <PositionBadge pos={a.player.position} />
                <span className="truncate font-semibold">{a.player.name}</span>
              </div>
              <div className="muted mt-2 mb-3 flex-1 space-y-0.5 text-xs">
                <div>{i === 0 ? 'Top choice' : `Cost: ${a.cost < 0.5 ? 'about even' : `${a.cost.toFixed(0)} pts`}`}</div>
                <div>{Math.round(a.player.points)} projected points · ADP {pool.get(a.player.player_id)?.adp.toFixed(1)}</div>
                {a.nextTurn != null && <div>{pct(a.nextTurn)} chance to last until your next pick</div>}
              </div>
              <button className="btn justify-center" onClick={() => onPick(a.player.player_id)}>Draft</button>
            </li>
          ))}
        </ol>
      )}
    </section>
  )
}

function Available({ players, taken, onPick, mine }: {
  players: DraftBoardPlayer[]; taken: Set<string>; onPick: (id: string) => void; mine: boolean
}) {
  const [pos, setPos] = useState<(typeof FILTERS)[number]>('All')
  const [q, setQ] = useState('')
  const clean = (s: string) => s.toLowerCase().replace(/[^a-z0-9]/g, '')
  const list = players.filter((p) => !taken.has(p.player_id) && (pos === 'All' || p.position === pos) && clean(p.name).includes(clean(q)))
  return (
    <section className="card overflow-hidden" aria-label="Available players">
      <div className="space-y-3 p-4">
        <input className="input w-full" placeholder="Find a player…" aria-label="Find a player" value={q} onChange={(e) => setQ(e.target.value)} />
        <div className="overflow-x-auto"><Segmented label="Position" options={FILTERS} value={pos} onChange={setPos} /></div>
      </div>
      <div className="max-h-[520px] overflow-auto">
        <table className="data-table">
          <thead><tr>
            <th className="py-2.5 pr-2 pl-4">Player</th><th className="px-2 text-right">ADP</th>
            <th className="px-2 text-right">Proj</th><th className="hidden px-2 text-right sm:table-cell" title="Points last season">Last yr</th><th className="pr-4 pl-2" />
          </tr></thead>
          <tbody>
            {list.slice(0, 80).map((p) => (
              <tr key={p.player_id}>
                <td className="max-w-44 py-2 pr-2 pl-4">
                  <span className="flex items-center gap-2"><PositionBadge pos={p.position} />
                    <span className="min-w-0"><span className="block truncate font-medium">{p.name}</span>
                      <span className="faint text-[11px]">{p.team ?? 'No team'}{p.age != null && ` · ${Math.floor(p.age)}`}</span></span></span>
                </td>
                <td className="muted tabular px-2 text-right">{p.adp.toFixed(1)}</td>
                <td className="tabular px-2 text-right font-bold" title={`Likely range ${Math.round(p.low)}–${Math.round(p.high)}`}>{Math.round(p.points)}</td>
                <td className="muted tabular hidden px-2 text-right sm:table-cell">{p.last_points == null ? '–' : Math.round(p.last_points)}</td>
                <td className="py-1.5 pr-4 pl-2 text-right">
                  <button className="rounded-lg px-3 py-1.5 text-xs font-semibold" style={{ background: 'var(--accent-soft)', color: 'var(--accent-ink)' }}
                    aria-label={`${mine ? 'Draft' : 'Mark taken'} ${p.name}`} onClick={() => { onPick(p.player_id); setQ('') }}>{mine ? 'Draft' : 'Taken'}</button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        {!list.length && <p className="muted p-4 text-sm">No players match.</p>}
      </div>
    </section>
  )
}

function MyTeam({ roster, c }: { roster: DraftPlayer[]; c: DraftConfig }) {
  const { starting, bench } = lineup(roster, c.slots)
  const total = starting.reduce((s, x) => s + (x.player?.points ?? 0), 0)
  return (
    <section className="card p-5" aria-label="Your team">
      <div className="mb-3 flex items-baseline justify-between"><h2 className="font-semibold">Your team</h2>
        <span className="muted tabular text-xs">{Math.round(total)} starter points</span></div>
      <ul className="space-y-1.5 text-sm">
        {starting.map((s, i) => (
          <li key={i} className="flex items-center gap-3">
            <span className="faint w-16 shrink-0 text-xs font-semibold">{slotLabel(s.slot)}</span>
            {s.player ? <><span className="truncate font-medium">{s.player.name}</span><span className="muted tabular ml-auto">{Math.round(s.player.points)}</span></>
              : <span className="faint">Empty</span>}
          </li>
        ))}
        {bench.map((p) => (
          <li key={p.player_id} className="flex items-center gap-3">
            <span className="faint w-16 shrink-0 text-xs font-semibold">Bench</span>
            <span className="muted truncate">{p.name} <span className="faint text-xs">{p.position}</span></span>
            <span className="faint tabular ml-auto">{Math.round(p.points)}</span>
          </li>
        ))}
      </ul>
    </section>
  )
}

function Summary({ rosters, c, me }: { rosters: DraftPlayer[][]; c: DraftConfig; me: number }) {
  const table = standings(rosters, c)
  const rank = table.findIndex((t) => t.team === me) + 1
  const mine = table[rank - 1].points
  const avg = table.reduce((s, t) => s + t.points, 0) / table.length
  return (
    <section className="grid gap-4 sm:grid-cols-3" aria-label="Draft summary">
      <StatTile label="Projected rank" value={`${rank} of ${c.teams}`} sub="by starting lineup" />
      <StatTile label="Starter points" value={Math.round(mine)} sub="over the season" />
      <StatTile label="Against average" value={`${mine >= avg ? '+' : '−'}${Math.abs(Math.round(mine - avg))}`} sub="points vs. the average team" />
    </section>
  )
}

/** Every pick so far: rounds down, teams across. */
function PickGrid({ picks, byId, c, me }: { picks: string[]; byId: Map<string, DraftBoardPlayer>; c: DraftConfig; me: number }) {
  if (!picks.length) return <EmptyState icon={<Icon.trophy />} title="No picks yet">The draft board fills in here.</EmptyState>
  const done = Math.ceil(picks.length / c.teams)
  const at = (round: number, team: number) => {
    const i = round * c.teams + (round % 2 === 0 ? team : c.teams - 1 - team)
    return i < picks.length ? byId.get(picks[i]) : undefined
  }
  return (
    <section className="card overflow-hidden" aria-label="Draft board">
      <h2 className="px-5 pt-5 pb-3 font-semibold">Draft board</h2>
      <div className="overflow-x-auto px-3 pb-4">
        <table className="w-full border-separate border-spacing-1 text-xs">
          <thead><tr><th />{Array.from({ length: c.teams }, (_, t) => (
            <th key={t} className="px-1 pb-1 font-semibold" style={{ color: t === me ? 'var(--accent)' : 'var(--text-tertiary)' }}>{t === me ? 'You' : `Team ${t + 1}`}</th>
          ))}</tr></thead>
          <tbody>
            {Array.from({ length: done }, (_, r) => (
              <tr key={r}>
                <td className="faint tabular pr-1 text-right">{r + 1}</td>
                {Array.from({ length: c.teams }, (_, t) => {
                  const p = at(r, t)
                  const key = p?.position.toLowerCase()
                  return <td key={t} className="h-11 min-w-24 rounded-lg px-2 py-1 align-top"
                    style={p ? { background: `var(--pos-${key}-bg)`, outline: t === me ? '2px solid var(--accent)' : undefined } : { background: 'var(--surface-2)' }}>
                    {p && <><span className="line-clamp-2 font-semibold">{p.name}</span><span style={{ color: `var(--pos-${key}-fg)` }}>{p.position}</span></>}
                  </td>
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  )
}
