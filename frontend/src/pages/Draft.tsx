import { useEffect, useMemo, useRef, useState } from 'react'
import { api, type DraftBoard, type DraftBoardPlayer, type LeagueInfo } from '../api'
import type { Sale } from '../auction'
import { AuctionRoom } from '../components/AuctionRoom'
import { MyTeam } from '../components/DraftTeam'
import { slotLabel } from '../components/slots'
import { EmptyState, ErrorBox, Icon, Loading, PageTitle, posColor, PositionBadge, Segmented, StatTile } from '../components/ui'
import {
  botPick, DEFAULTS, nextPick, rng, rounds, SLOT_ELIGIBLE, standings, teamAt, totalPicks,
  type Advice, type DraftConfig, type DraftPlayer,
} from '../draft'
import { pct, useAsync, useWidth } from '../hooks'
import { scoringLabel, useLeague } from '../league'
import {
  configOf, fetchDraft, fetchPicks, hasTradedPicks, openDrafts, parseDraftLink, progressOf, type Progress, type SleeperDraft,
} from '../sleeperDraft'

const MODES = ['Mock draft', 'Real draft', 'Auction'] as const
type Mode = (typeof MODES)[number]
const SLOTS = Object.keys(SLOT_ELIGIBLE)
const FORMATS = ['ppr', 'half', 'std']
const POLL_MS = 4000 // how often a followed draft is checked for new picks

interface Saved extends Partial<Omit<Progress, 'picks'>> {
  season: number; mode: Mode; config: DraftConfig; picks: string[]; seed: number
  auction?: { budget: number; sales: Sale[] }
  follow?: { draft: SleeperDraft; traded: boolean } // a draft on Sleeper that fills in the picks
}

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
/** A draft's settings come from the connected league; without one, from draftConfig.json. */
function configFor(lg: LeagueInfo | undefined): DraftConfig {
  if (!lg) return { ...DEFAULTS, mySlot: 1 }
  const slots = Object.fromEntries(Object.entries(lg.slots).filter(([s, n]) => SLOT_ELIGIBLE[s] && n > 0))
  return { teams: lg.teams.length, mySlot: 1, slots, bench: lg.bench_slots ?? DEFAULTS.bench }
}

export default function Draft() {
  const lg = useLeague()
  // Scoring follows the league until you pick another one here; the choice survives a reload.
  const scoringKey = `ffproj.draftScoring.${lg.league?.key ?? 'site'}`
  const [picked, setPicked] = useState(() => localStorage.getItem(scoringKey))
  const scoring = picked ?? lg.scoring
  const pickScoring = (s: string) => {
    if (s === lg.scoring) localStorage.removeItem(scoringKey)
    else localStorage.setItem(scoringKey, s)
    setPicked(s === lg.scoring ? null : s)
  }
  const board = useAsync(() => api.draftBoard(scoring), [scoring])
  // The league only prefills the settings, so a failure to load it isn't an error here.
  const league = useAsync(() => api.league().catch(() => undefined), [])
  const title = (sub: string) => <PageTitle eyebrow={board.data ? `${board.data.season} season` : undefined} title="Draft room" sub={sub} />
  const intro = 'Practice against computer drafters, or get advice live during your real draft or auction.'
  if (board.error) return <>{title(intro)}<ErrorBox error={board.error} /></>
  if (!board.data || league.loading) return <>{title(intro)}<Loading label="Loading the draft board…" /></>
  return (
    <>
      {title(intro)}
      <Room board={board.data} preset={configFor(league.data)} leagueName={league.data?.name}
        storage={storageKey(`${lg.league?.key ?? 'site'}.${scoring}`)}
        scoring={{ value: scoring, options: [...new Set([lg.scoring, ...FORMATS])], loading: board.loading, onChange: pickScoring }}
        myUserId={lg.platform === 'sleeper' ? lg.owners?.teams.find((t) => t.team_id === lg.myTeamId)?.owner_id ?? undefined : undefined} />
    </>
  )
}

interface ScoringChoice { value: string; options: string[]; loading: boolean; onChange: (s: string) => void }

function Room({ board, preset, leagueName, storage, scoring, myUserId }: {
  scoring: ScoringChoice; board: DraftBoard; preset: DraftConfig; leagueName?: string; storage: string; myUserId?: string
}) {
  const [draft, setDraft] = useState<Saved | null>(() => load(storage, board.season))
  // Another scoring format can have its own draft in progress: open it instead of overwriting it.
  const [shown, setShown] = useState(storage)
  if (shown !== storage) {
    setShown(storage)
    setDraft(load(storage, board.season))
  }
  const update = (d: Saved | null) => { setDraft(d); store(storage, d) }
  if (!draft) {
    return <Setup scoring={scoring} preset={preset} leagueName={leagueName} poolSize={board.players.length} season={board.season} myUserId={myUserId}
      onFollow={(draft, config, traded) => update({ season: board.season, mode: 'Real draft', config, picks: [], seed: Date.now() % 1e6, follow: { draft, traded } })}
      onAuction={(config, budget) => update({ season: board.season, mode: 'Auction', config, picks: [], seed: Date.now() % 1e6, auction: { budget, sales: [] } })}
      onStart={(mode, config) => update(advanceBots(board.players, { season: board.season, mode, config, picks: [], seed: Date.now() % 1e6 }))} />
  }
  if (draft.auction) {
    const { budget, sales } = draft.auction
    return <AuctionRoom players={board.players} config={draft.config} budget={budget} sales={sales}
      onSales={(sales) => update({ ...draft, auction: { budget, sales } })} onNew={() => update(null)} />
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

function rostersOf(picks: string[], byId: Map<string, DraftPlayer>, c: DraftConfig, d: Partial<Progress> = {}): DraftPlayer[][] {
  const out: DraftPlayer[][] = Array.from({ length: c.teams }, () => [])
  const give = (id: string, team: number) => out[team]?.push(byId.get(id) ?? unlisted(id))
  picks.forEach((id, n) => give(id, d.owners?.[n] ?? teamAt(n, c.teams)))
  d.kept?.forEach((k) => give(k.id, k.team))
  return out
}

/** Someone drafted who isn't on our board: he takes a roster spot, and that's all we know. */
const UNLISTED = 'unlisted-'
const unlisted = (id: string): DraftPlayer => ({ player_id: id, name: 'Unlisted player', position: '?', team: null, adp: 999, points: 0 })

// ---------------------------------------------------------------- setup

function Setup({ scoring, preset, leagueName, poolSize, season, myUserId, onStart, onFollow, onAuction }: {
  scoring: ScoringChoice; preset: DraftConfig; leagueName?: string; poolSize: number; season: number; myUserId?: string
  onAuction: (c: DraftConfig, budget: number) => void
  onStart: (m: Mode, c: DraftConfig) => void; onFollow: (d: SleeperDraft, c: DraftConfig, traded: boolean) => void
}) {
  const [mode, setMode] = useState<Mode>('Mock draft')
  const [c, setC] = useState(preset)
  const [budgetText, setBudget] = useState('200')
  const budget = /^\d{1,5}$/.test(budgetText) ? Number(budgetText) : 0
  const auction = mode === 'Auction'
  const set = (patch: Partial<DraftConfig>) => setC((o) => {
    const next = { ...o, ...patch }
    return { ...next, mySlot: Math.min(next.mySlot, next.teams) }
  })
  const setSlot = (s: string, n: number) => set({ slots: { ...c.slots, [s]: n } })
  const tooMany = totalPicks(c) > poolSize
  const empty = rounds(c) === 0
  return (
    <div className="card pad">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 className="font-semibold">Set up your draft</h2>
        <Segmented label="Draft type" options={MODES} value={mode} onChange={setMode} />
      </div>
      <p className="muted mt-2 text-sm">
        {mode === 'Mock draft'
          ? 'The computer drafts for the other teams. You get advice on every pick.'
          : auction ? 'Enter each sale and see what every player left is worth to you, as the money in the room runs down.'
          : 'Follow a draft on Sleeper, or enter each pick yourself, and get advice when you’re up.'}
        {leagueName && <> Settings start from {leagueName}.</>}
      </p>
      {mode === 'Real draft' && <Follow season={season} myUserId={myUserId} onFollow={onFollow} />}
      <div className="mt-5 grid grid-cols-2 gap-4 sm:grid-cols-4">
        <Num label="Teams" value={c.teams} min={2} max={20} onChange={(teams) => set({ teams })} />
        {auction ? (
          <label className="text-sm"><span className="muted mb-1 block text-xs font-medium">Budget per team ($)</span>
            <input className="input w-full font-medium" inputMode="numeric" value={budgetText} onChange={(e) => setBudget(e.target.value.trim())} /></label>
        ) : <Num label="Your draft spot" value={c.mySlot} min={1} max={c.teams} onChange={(mySlot) => set({ mySlot })} />}
        <Num label="Bench spots" value={c.bench} min={0} max={15} onChange={(bench) => set({ bench })} />
        <label className="text-sm">
          <span className="muted mb-1 block text-xs font-medium">Scoring</span>
          <select className="input w-full font-medium" value={scoring.value} onChange={(e) => scoring.onChange(e.target.value)}>
            {scoring.options.map((s) => <option key={s} value={s}>{scoringLabel(s)}</option>)}
          </select>
        </label>
      </div>
      <h3 className="mt-6 mb-3 text-sm font-semibold">Starting lineup</h3>
      <div className="grid grid-cols-3 gap-3 sm:grid-cols-5">
        {SLOTS.map((s) => <Num key={s} label={slotLabel(s)} value={c.slots[s] ?? 0} min={0} max={5} onChange={(n) => setSlot(s, n)} />)}
      </div>
      {tooMany && <p className="mt-4 text-sm" role="alert"><strong>Too many picks.</strong> That’s {totalPicks(c)} picks, but the board has {poolSize} players. Use fewer teams or bench spots.</p>}
      {auction && !empty && budget < rounds(c) && <p className="mt-4 text-sm" role="alert"><strong>Budget too small.</strong> Each team needs at least $1 for each of its {rounds(c)} roster spots.</p>}
      <button className="btn mt-6" disabled={scoring.loading || tooMany || empty || (auction && budget < rounds(c))}
        onClick={() => (auction ? onAuction(c, budget) : onStart(mode, c))}>{auction ? 'Start auction' : 'Start drafting'}</button>
    </div>
  )
}

/** Pick a Sleeper draft to follow: one of yours, or any draft's link. */
function Follow({ season, myUserId, onFollow }: {
  season: number; myUserId?: string; onFollow: (d: SleeperDraft, c: DraftConfig, traded: boolean) => void
}) {
  // Only a shortcut to paste less, so it stays quiet if Sleeper doesn't answer.
  const mine = useAsync(() => (myUserId ? openDrafts(myUserId, season).catch(() => []) : Promise.resolve([])), [myUserId, season])
  const [link, setLink] = useState('')
  const [draft, setDraft] = useState<SleeperDraft | null>(null)
  const [slot, setSlot] = useState(1)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const attempt = async (work: () => Promise<void>) => {
    setBusy(true)
    setError('')
    try {
      await work()
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Something went wrong.')
    }
    setBusy(false)
  }
  const find = (text: string) => attempt(async () => {
    const id = parseDraftLink(text)
    if (!id) throw new Error('Paste the link to a Sleeper draft: sleeper.com/draft/nfl/…')
    const d = await fetchDraft(id)
    if (!d) throw new Error('Sleeper has no draft with that ID.')
    const c = configOf(d, 1)
    if (typeof c === 'string') throw new Error(c)
    setSlot((myUserId && d.draft_order?.[myUserId]) || 1)
    setDraft(d)
  })
  const start = (d: SleeperDraft) => attempt(async () => {
    const c = configOf(d, slot)
    if (typeof c !== 'string') onFollow(d, c, await hasTradedPicks(d.draft_id))
  })
  return (
    <section className="mt-5 rounded-xl p-4" style={{ background: 'var(--raised)' }} aria-label="Follow a Sleeper draft">
      <h3 className="text-sm font-semibold">Drafting on Sleeper?</h3>
      {draft ? (
        <div className="mt-3 flex flex-wrap items-end gap-3">
          <p className="min-w-40 flex-1 text-sm"><strong>{draft.metadata?.name || 'Sleeper draft'}</strong>{' '}
            <span className="muted">· {draft.settings.teams} teams, {draft.settings.rounds} rounds</span></p>
          <Num label="You pick from spot" value={slot} min={1} max={draft.settings.teams ?? 1} onChange={setSlot} />
          <button className="btn" disabled={busy} onClick={() => start(draft)}>Follow draft</button>
          <button className="btn-quiet" onClick={() => setDraft(null)}>Back</button>
        </div>
      ) : <>
        <p className="muted mt-1 text-xs">Every pick fills in by itself. Sleeper’s mock drafts work too.</p>
        <form className="mt-3 flex gap-2" onSubmit={(e) => { e.preventDefault(); find(link) }}>
          <input className="input min-w-0 flex-1" placeholder="Paste the draft’s link" aria-label="Sleeper draft link" value={link} onChange={(e) => setLink(e.target.value)} />
          <button className="btn" disabled={busy || !link.trim()}>{busy ? 'Looking…' : 'Find'}</button>
        </form>
        {mine.data?.map((d) => (
          <button key={d.draft_id} className="btn-quiet mt-2 mr-2" disabled={busy} onClick={() => find(d.draft_id)}>{d.metadata?.name || 'Your draft'}</button>
        ))}
      </>}
      {error && <p className="mt-2 text-sm" role="alert"><strong>Error:</strong> {error}</p>}
    </section>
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
    if (on) worker.current?.postMessage({ id: pick, pool, rosters, pick, config })
  }, [on, pool, rosters, pick, config])
  return on && result?.id === pick ? result.advice : undefined
}

/** Keep a followed draft up to date. Returns whether Sleeper has stopped answering. */
function useFollow(draft: Saved, players: DraftBoardPlayer[], update: (d: Saved) => void) {
  const [lost, setLost] = useState(false)
  const latest = useRef({ draft, update })
  useEffect(() => { latest.current = { draft, update } })
  const id = draft.follow?.draft.draft_id
  const live = !!id && (draft.follow?.draft.status !== 'complete' || !draft.owners) // a finished one is read once
  useEffect(() => {
    if (!id || !live) return
    const ours = new Map(players.flatMap((p) => (p.sleeper_id ? [[p.sleeper_id, p] as const] : [])))
    let stop = false
    let timer: ReturnType<typeof setTimeout>
    const check = async () => {
      try {
        // The status first: once it says "complete", the picks read after it are all of them.
        const d = await fetchDraft(id)
        const picks = await fetchPicks(id)
        if (stop) return
        setLost(false)
        const { draft: old, update: save } = latest.current
        if (d && old.follow) {
          const now = progressOf(d, picks, ours)
          const changed = now.picks.join() !== old.picks.join() || JSON.stringify(now.kept) !== JSON.stringify(old.kept ?? [])
          if (changed || d.status !== old.follow.draft.status) save({ ...old, ...now, follow: { ...old.follow, draft: d } })
        }
      } catch {
        if (!stop) setLost(true) // keep trying: a dropped connection usually comes back
      }
      if (!stop) timer = setTimeout(check, POLL_MS)
    }
    check()
    return () => { stop = true; clearTimeout(timer) }
  }, [id, live, players])
  return lost
}

const FILTERS = ['All', 'QB', 'RB', 'WR', 'TE', 'K', 'DEF'] as const

function Live({ board, draft, update }: { board: DraftBoard; draft: Saved; update: (d: Saved | null) => void }) {
  const { config: c, picks, mode } = draft
  const players = board.players
  const lost = useFollow(draft, players, update)
  const { follow, owners, kept, extra } = draft
  const byId = useMemo(() => new Map<string, DraftPlayer>([...(extra ?? []), ...players].map((p) => [p.player_id, p])), [players, extra])
  const rosters = useMemo(() => rostersOf(picks, byId, c, { owners, kept }), [picks, byId, c, owners, kept])
  const me = c.mySlot - 1
  const n = picks.length
  const over = n >= totalPicks(c)
  const onClock = over ? null : teamAt(n, c.teams)
  const myTurn = onClock === me
  const advice = useAdvice(players, rosters, n, c, myTurn)
  const taken = useMemo(() => new Set([...picks, ...(kept ?? []).map((k) => k.id)]), [picks, kept])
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
      <div className="card flex flex-wrap items-center gap-x-5 gap-y-3 py-4 pad-x" data-testid="draft-status">
        <div className="min-w-56 flex-1">
          <div className="eyebrow">{over ? 'Draft complete' : `Round ${Math.floor(n / c.teams) + 1} of ${rounds(c)} · pick ${n + 1}`}</div>
          <div className="mt-1 text-lg font-bold tracking-tight">
            {over ? 'Here’s how it turned out' : myTurn ? 'You’re on the clock' : `Team ${(onClock ?? 0) + 1} is picking`}
          </div>
          {!over && !myTurn && upNext != null && <div className="muted text-xs">You’re up in {upNext - n} pick{upNext - n === 1 ? '' : 's'}.{!follow && ` Tap the player Team ${(onClock ?? 0) + 1} takes.`}</div>}
          {follow && !over && <div className="muted mt-1 text-xs" role="status">{lost ? 'Sleeper isn’t answering. Trying again…'
            : follow.draft.status === 'drafting' ? 'Following on Sleeper. Make your picks there.'
              : follow.draft.status === 'paused' ? 'The draft is paused on Sleeper.' : 'Waiting for the draft to start on Sleeper.'}
            {follow.traded && ' Picks still to come are shown with their original team, even if traded.'}</div>}
        </div>
        {!follow && <button className="btn-quiet" disabled={!canUndo} onClick={undo}>Undo</button>}
        <button className="btn-quiet" onClick={() => update(null)}>New draft</button>
      </div>

      {follow && Number(follow.draft.season) !== board.season && (
        <p className="card pad text-sm" role="note">This is a {follow.draft.season} draft. <span className="muted">The points and ADP shown are for {board.season}.</span></p>
      )}
      {over && <Summary rosters={rosters} c={c} me={me} />}
      {myTurn && <AdvicePanel advice={advice} teams={c.teams} onPick={follow ? undefined : pick} />}

      <div className="grid grid-cols-1 items-start gap-5 lg:grid-cols-5">
        {!over && <div className="min-w-0 lg:col-span-3"><Available players={players} taken={taken} onPick={follow ? undefined : pick} mine={myTurn}
          onUnlisted={mode === 'Real draft' && !follow ? () => pick(`${UNLISTED}${n}`) : undefined} /></div>}
        <div className={over ? 'lg:col-span-5' : 'lg:col-span-2'}><MyTeam roster={rosters[me]} c={c} /></div>
      </div>
      <PickGrid picks={picks} owners={owners} byId={byId} c={c} me={me} />
      <p className="muted text-xs">
        Projected season points come from average draft position: across past seasons, how many points the 5th running back
        drafted (say) went on to score. Until next season’s drafts start in the summer, the order is early and will move a lot.
      </p>
    </div>
  )
}

const signed = (x: number) => `${Math.round(x) > 0 ? '+' : Math.round(x) < 0 ? '−' : ''}${Math.abs(Math.round(x))}`

function AdvicePanel({ advice, teams, onPick }: {
  advice: Advice[] | undefined; teams: number; onPick?: (id: string) => void
}) {
  return (
    <section className="card pad" aria-label="Advice">
      <h2 className="font-semibold">Best picks for you</h2>
      <p className="muted mb-4 text-xs">For each player, the rest of your draft is planned from who should still be left at each of your picks. The best pick is the one whose plan ends with the most points.</p>
      {!advice ? <div className="space-y-3" role="status" aria-label="Working out your best pick">
        {[0, 1, 2].map((i) => <div key={i} className="skeleton pulse h-14" />)}
      </div> : (
        <ol className="grid gap-3 md:grid-cols-3">
          {advice.slice(0, 3).map((a, i) => (
            <li key={a.player.player_id} className="flex flex-col rounded-xl p-4"
              style={{ background: 'var(--raised)' }} data-testid="advice">
              <div className="flex items-center gap-2">
                <PositionBadge pos={a.player.position} />
                <span className="truncate font-semibold">{a.player.name}</span>
              </div>
              <div className="mt-2 mb-3 flex-1 text-xs">
                <div>{i === 0 ? <span className="font-bold" style={{ color: 'var(--accent)' }}>★ Top choice</span>
                  : <span className="muted">{a.behind < 0.5 ? 'About even with the top choice' : `${a.behind.toFixed(0)} points behind the top choice`}</span>}</div>
                <p className="mt-1.5">{a.reason}</p>
                <dl className="muted mt-2 grid grid-cols-[1fr_auto] gap-x-3 gap-y-0.5 [&>dd]:text-right">
                  <dt>Value over replacement</dt><dd className="tabular">{signed(a.vor)} pts</dd>
                  <dt>Cost of waiting</dt><dd className="tabular">{Math.round(a.wait)} pts</dd>
                  <dt>Would start for you</dt><dd className="tabular">{pct(a.starts)}</dd>
                  <dt>Risk adjustment</dt><dd className="tabular">{signed(-a.risk)} pts</dd>
                  {a.nextTurn != null && <><dt>Lasts to your next pick</dt><dd className="tabular">{pct(a.nextTurn)}</dd></>}
                  <dt>ADP</dt><dd className="tabular">{a.player.adp.toFixed(1)} (round {Math.ceil(a.player.adp / teams)})</dd>
                </dl>
              </div>
              {onPick && <button className="btn justify-center" onClick={() => onPick(a.player.player_id)}>Draft</button>}
            </li>
          ))}
        </ol>
      )}
    </section>
  )
}

function Available({ players, taken, onPick, mine, onUnlisted }: {
  players: DraftBoardPlayer[]; taken: Set<string>; onPick?: (id: string) => void; mine: boolean; onUnlisted?: () => void
}) {
  const [pos, setPos] = useState<(typeof FILTERS)[number]>('All')
  const [q, setQ] = useState('')
  const clean = (s: string) => s.toLowerCase().replace(/[^a-z0-9]/g, '')
  const list = players.filter((p) => !taken.has(p.player_id) && (pos === 'All' || p.position === pos) && clean(p.name).includes(clean(q)))
  return (
    <section className="card overflow-hidden" aria-label="Available players">
      <div className="space-y-3 pt-5 pb-4 pad-x">
        <input className="input w-full" placeholder="Find a player…" aria-label="Find a player" value={q} onChange={(e) => setQ(e.target.value)} />
        <div><Segmented label="Position" options={FILTERS} value={pos} onChange={setPos} /></div>
      </div>
      <div className="max-h-[520px] overflow-y-auto">
        <table className="data-table edge">
          <thead><tr>
            <th className="py-2.5 pr-2">Player</th><th className="px-2 text-right">ADP</th>
            <th className="px-2 text-right">Proj</th><th className="hidden px-2 text-right sm:table-cell" title="Points last season">Last yr</th><th className="pl-2"><span className="sr-only">Pick</span></th>
          </tr></thead>
          <tbody>
            {list.slice(0, 80).map((p) => (
              <tr key={p.player_id}>
                <td className="w-full max-w-0 py-2 pr-2">
                  <span className="flex items-center gap-2"><PositionBadge pos={p.position} />
                    <span className="min-w-0"><span className="block truncate font-medium">{p.name}</span>
                      <span className="muted text-xs">{p.team ?? 'No team'}{p.age != null && ` · ${Math.floor(p.age)}`}</span></span></span>
                </td>
                <td className="muted tabular px-2 text-right">{p.adp.toFixed(1)}</td>
                <td className="tabular px-2 text-right font-bold" title={`Likely range ${Math.round(p.low)}–${Math.round(p.high)}`}>{Math.round(p.points)}</td>
                <td className="muted tabular hidden px-2 text-right sm:table-cell">{p.last_points == null ? '–' : Math.round(p.last_points)}</td>
                <td className="py-1.5 pl-2 text-right">
                  {onPick && <button className="btn-quiet btn-sm"
                    aria-label={`${mine ? 'Draft' : 'Mark taken'} ${p.name}`} onClick={() => { onPick(p.player_id); setQ('') }}>{mine ? 'Draft' : 'Taken'}</button>}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        {!list.length && <p className="muted py-4 text-sm pad-x">No players match.</p>}
        {!list.length && onUnlisted && <button className="btn-quiet mx-5 mb-5 sm:mx-6" onClick={() => { onUnlisted(); setQ('') }}>Enter as an unlisted player</button>}
      </div>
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

const MIN_CELL = 84 // px a team's column needs for a name to be readable

/** Every pick so far: rounds down, teams across. */
function PickGrid({ picks, owners, byId, c, me }: { picks: string[]; owners?: number[]; byId: Map<string, DraftPlayer>; c: DraftConfig; me: number }) {
  const [ref, width] = useWidth()
  if (!picks.length) return <EmptyState icon={<Icon.trophy />} title="No picks yet">The draft board fills in here.</EmptyState>
  const done = Math.ceil(picks.length / c.teams)
  const at = (round: number, team: number) => {
    const i = round * c.teams + (round % 2 === 0 ? team : c.teams - 1 - team)
    if (i >= picks.length) return undefined
    return { ...(byId.get(picks[i]) ?? unlisted(picks[i])), mine: (owners?.[i] ?? team) === me }
  }
  type Pick = NonNullable<ReturnType<typeof at>>
  const inside = (p: Pick, by?: string) => <>
    <span className="line-clamp-2 font-semibold [overflow-wrap:anywhere]">{p.name}</span>
    <span style={{ color: posColor(p.position) }}>{p.position}</span>{by && <span className="muted"> · {by}</span>}
  </>
  // The position is a thin left border; your own picks get a light outline.
  const look = (p?: Pick) => ({
    background: 'var(--raised)', borderLeft: `3px solid ${p ? posColor(p.position) : 'transparent'}`,
    boxShadow: p?.mine ? 'inset 0 0 0 2px var(--text)' : undefined,
  })
  const cell = 'h-12 rounded-md px-1.5 py-1 align-top'
  return (
    <section className="card pad" aria-label="Draft board">
      <h2 className="mb-3 font-semibold">Draft board</h2>
      <div ref={ref} className="text-xs">
        {width > 0 && (width / c.teams >= MIN_CELL ? (
          <table className="w-full table-fixed border-separate border-spacing-1">
            <thead><tr><th className="w-6"><span className="sr-only">Round</span></th>{Array.from({ length: c.teams }, (_, t) => (
              <th key={t} className={`px-1 pb-1 font-semibold ${t === me ? '' : 'muted'}`}>{t === me ? 'You' : `Team ${t + 1}`}</th>
            ))}</tr></thead>
            <tbody>
              {Array.from({ length: done }, (_, r) => (
                <tr key={r}>
                  <td className="muted tabular pr-1 text-right">{r + 1}</td>
                  {Array.from({ length: c.teams }, (_, t) => {
                    const p = at(r, t)
                    return <td key={t} className={cell} style={look(p)}>{p && inside(p)}</td>
                  })}
                </tr>
              ))}
            </tbody>
          </table>
        ) : (
          // Too narrow for a column per team: each round's picks in order, wrapped.
          <ol className="space-y-4">
            {Array.from({ length: done }, (_, r) => (
              <li key={r}>
                <h3 className="muted mb-1.5 font-semibold">Round {r + 1}</h3>
                <ul className="grid grid-cols-[repeat(auto-fill,minmax(96px,1fr))] gap-1.5">
                  {Array.from({ length: c.teams }, (_, k) => (r % 2 === 0 ? k : c.teams - 1 - k)).map((t) => {
                    const p = at(r, t)
                    return p && <li key={t} className={cell} style={look(p)}>{inside(p, p.mine ? 'You' : `Team ${t + 1}`)}</li>
                  })}
                </ul>
              </li>
            ))}
          </ol>
        ))}
      </div>
    </section>
  )
}
