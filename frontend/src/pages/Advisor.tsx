import { useEffect, useRef, useState, type ReactNode } from 'react'
import { useSearchParams } from 'react-router-dom'
import {
  advisorApi, ApiError, type AdvisorPlayer, type AdvisorReport, type ChatTurn, type StashAdvice,
  type StreamAdvice, type ThreeWayTrade, type TwoTeamTrade, type WaiverAdvice,
} from '../api'
import { EmptyState, ErrorBox, Icon, InjuryTag, Loading, NotStarted, PageTitle, PositionBadge, SeasonOver, StatTile } from '../components/ui'
import { pct, pts, useAsync } from '../hooks'
import { platformName, SCORING_LABEL, useLeague } from '../league'

// ---------------------------------------------------------------- formatting

// One decimal with an explicit sign; anything that rounds to 0.0 gets no sign ("+0.0" reads as a gain).
const signed = (x: number) => (Math.abs(x) < 0.05 ? '0.0' : `${x > 0 ? '+' : '−'}${Math.abs(x).toFixed(1)}`)
const pp = (d: number | null | undefined) => (d == null ? '–' : `${signed(d * 100)} pp`)
const oddsPct = (p: number | null | undefined) => (p == null ? '–' : pct(p))

/** Green for a real gain, red for a real loss, neutral for noise (|Δ| < 0.1 pp). */
function Delta({ d, unit = 'pp' }: { d: number | null | undefined; unit?: 'pp' | 'pts' }) {
  if (d == null) return <span className="faint">–</span>
  const v = unit === 'pp' ? d * 100 : d
  const color = v > 0.1 ? 'var(--good)' : v < -0.1 ? 'var(--critical)' : 'var(--text-secondary)'
  return <span className="tabular font-semibold" style={{ color }}>
    {unit === 'pp' ? pp(d) : `${signed(d)} pts`}
  </span>
}

function PlayerLine({ p, proj = true }: { p: AdvisorPlayer; proj?: boolean }) {
  return (
    <span className="inline-flex min-w-0 flex-wrap items-center gap-x-2 gap-y-0.5">
      <span className="inline-flex min-w-0 items-center gap-2">
        <PositionBadge pos={p.position} />
        <span className="font-semibold">{p.name}</span>
      </span>
      <span className="faint text-xs font-medium">
        {p.team}{p.opponent ? ` vs ${p.opponent}` : ''}
      </span>
      <InjuryTag status={p.injury_status} />
      {proj && p.proj != null && <span className="tabular muted text-xs">{pts(p.proj)} proj</span>}
      {proj && p.proj == null && p.note && <span className="text-xs" style={{ color: 'var(--critical)' }}>{p.note}</span>}
    </span>
  )
}

function Room({ r }: { r: { drop: AdvisorPlayer | null; move_to_ir: AdvisorPlayer | null; uses_open_spot: boolean } }) {
  if (r.drop) return <><span className="muted text-xs font-medium uppercase">Drop</span> <PlayerLine p={r.drop} proj={false} /></>
  if (r.move_to_ir) return <><span className="muted text-xs font-medium uppercase">Move to IR</span> <PlayerLine p={r.move_to_ir} proj={false} /></>
  return <span className="muted text-sm">Uses an open bench spot</span>
}

function Section({ title, sub, count, children, id }: { title: string; sub?: ReactNode; count?: number; children: ReactNode; id: string }) {
  return (
    <section className="mb-8" aria-labelledby={id}>
      <div className="mb-3 flex items-baseline gap-2">
        <h2 id={id} className="text-lg font-bold tracking-tight">{title}</h2>
        {count != null && <span className="faint text-sm">{count}</span>}
      </div>
      {sub && <p className="muted -mt-2 mb-3 text-sm">{sub}</p>}
      {children}
    </section>
  )
}

function Nothing({ children }: { children: ReactNode }) {
  return <div className="card muted flex items-center gap-2 px-4 py-3 text-sm"><span style={{ color: 'var(--good)' }}><Icon.check /></span>{children}</div>
}

// ---------------------------------------------------------------- copy

function CopyButton({ text, label = 'Copy message' }: { text: string; label?: string }) {
  const [copied, setCopied] = useState(false)
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(text)
    } catch {
      // Clipboard API blocked (e.g. no permission): fall back to a hidden textarea.
      const ta = document.createElement('textarea')
      ta.value = text
      document.body.appendChild(ta)
      ta.select()
      document.execCommand('copy')
      ta.remove()
    }
    setCopied(true)
    setTimeout(() => setCopied(false), 2000)
  }
  return (
    <button onClick={copy} className="inline-flex items-center gap-1.5 rounded-lg border px-2.5 py-1 text-xs font-semibold transition-colors hover:bg-[var(--hover)]"
      style={{ borderColor: 'var(--border-strong)', color: copied ? 'var(--good)' : 'var(--text-primary)' }}
      aria-live="polite">
      {copied ? <><Icon.check /> Copied</> : label}
    </button>
  )
}

function Message({ text }: { text: string }) {
  return (
    <div className="mt-3 rounded-lg p-3 text-sm" style={{ background: 'var(--surface-2)' }} data-testid="drafted-message">
      <div className="mb-2 flex items-center justify-between gap-2">
        <span className="eyebrow">Drafted message (not sent)</span>
        <CopyButton text={text} />
      </div>
      <p className="whitespace-pre-wrap">{text}</p>
    </div>
  )
}

// ---------------------------------------------------------------- sections

function StartSitCard({ r }: { r: AdvisorReport }) {
  const ss = r.start_sit
  const where = platformName(useLeague().platform)
  const sub = <>
    Week {ss.week}{ss.opponent ? <> vs <strong>{ss.opponent.name}</strong></> : null}. Your lineup as set
    {where && where !== 'Demo' ? ` on ${where}` : ''} vs the best one by projection.
  </>
  return (
    <Section id="adv-startsit" title="Start / Sit" sub={sub}>
      {ss.alerts.length > 0 && (
        <ul className="mb-3 space-y-1.5">
          {ss.alerts.map((a) => (
            <li key={a} className="card flex gap-2 px-4 py-2.5 text-sm" role="note"
              style={{ borderColor: 'var(--critical)', background: 'var(--critical-soft)' }}>
              <span style={{ color: 'var(--critical)' }}><Icon.alert /></span>{a}
            </li>
          ))}
        </ul>
      )}
      {ss.swaps.length === 0 ? (
        <Nothing>Your lineup is already the best one by projection.</Nothing>
      ) : (
        <div className="card divide-y divide-[var(--border)]">
          {ss.swaps.map((s) => (
            <div key={s.start.player_id} className="flex flex-wrap items-center gap-x-4 gap-y-2 px-4 py-3" style={{ borderColor: 'var(--border)' }}
              data-testid="swap">
              <div className="flex min-w-0 flex-1 flex-col gap-1.5">
                <div className="flex items-center gap-2"><span className="w-12 text-xs font-bold uppercase" style={{ color: 'var(--good)' }}>Start</span><PlayerLine p={s.start} /></div>
                <div className="flex items-center gap-2"><span className="muted w-12 text-xs font-bold uppercase">Bench</span>
                  {s.bench ? <PlayerLine p={s.bench} /> : <span className="muted text-sm">empty {s.slot} slot</span>}</div>
              </div>
              <div className="text-right">
                <Delta d={s.gain} unit="pts" />
                {s.win_prob_after != null && <div className="muted text-xs">win chance {pct(s.win_prob_after)}</div>}
              </div>
            </div>
          ))}
        </div>
      )}
      <p className="muted mt-2 text-xs">
        Projected {ss.projected_current != null ? <>{pts(ss.projected_current)} → </> : null}{pts(ss.projected_best)} pts
        {ss.win_prob_current != null && ss.win_prob_best != null && <> · win chance {pct(ss.win_prob_current)} → {pct(ss.win_prob_best)}</>}
        {ss.opponent && <> (their best lineup)</>}
      </p>
    </Section>
  )
}

function WaiverCard({ w, weeks }: { w: WaiverAdvice; weeks: number[] }) {
  return (
    <div className="card p-4" data-testid="waiver">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0 space-y-1.5">
          <div className="flex items-center gap-2"><span className="w-12 text-xs font-bold uppercase" style={{ color: 'var(--good)' }}>Add</span><PlayerLine p={w.add} proj={false} /></div>
          <div className="flex items-center gap-2"><span className="w-12" /><Room r={w} /></div>
        </div>
        <div className="text-right text-sm">
          <div>Title <Delta d={w.champion_prob_delta} /></div>
          <div className="muted text-xs">{oddsPct(w.champion_prob_before)} → {oddsPct(w.champion_prob_after)}</div>
        </div>
      </div>
      <div className="faint mt-2 flex flex-wrap gap-x-4 text-xs">
        <span><Delta d={w.points_gain} unit="pts" /> over {weeks.length > 1 ? `weeks ${weeks[0]}–${weeks[weeks.length - 1]}` : `week ${weeks[0]}`}</span>
        {w.playoff_prob_delta != null && Math.abs(w.playoff_prob_delta) >= 0.001 && <span>Playoffs <Delta d={w.playoff_prob_delta} /></span>}
        <span className="tabular">By week: {w.weekly.map((x) => `${x.week}: ${x.add == null ? 'bye/out' : pts(x.add)}`).join(' · ')}</span>
      </div>
    </div>
  )
}

function StreamRow({ s }: { s: StreamAdvice }) {
  return (
    <div className="flex flex-wrap items-center gap-x-4 gap-y-1.5 px-4 py-3" data-testid="stream">
      <div className="min-w-0 flex-1 space-y-1">
        <PlayerLine p={s.add} />
        <div className="muted text-xs">instead of {s.current ? `${s.current.name} (${s.current.proj != null ? pts(s.current.proj) : '–'})` : 'nobody'} · {s.drop ? `drop ${s.drop.name}` : s.move_to_ir ? `move ${s.move_to_ir.name} to IR` : 'open spot'}</div>
      </div>
      <div className="text-right text-sm"><Delta d={s.week_gain} unit="pts" /><div className="muted text-xs">title <Delta d={s.champion_prob_delta} /></div></div>
    </div>
  )
}

function StashCard({ s }: { s: StashAdvice }) {
  return (
    <div className="card p-4" data-testid="stash">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0 space-y-1">
          <PlayerLine p={s.player} proj={false} />
          <div className="muted text-xs">
            {[s.status, s.body_part, s.notes].filter(Boolean).join(' · ')}
            {s.form && <> · {pts(s.form.ppg)} pts/game in {s.form.games} games ({s.form.season}), last played week {s.form.last_week}</>}
          </div>
        </div>
        <div className="text-right text-sm">
          <div>Title if he returns <Delta d={s.champion_prob_delta_if_returns} /></div>
          <div className="muted text-xs">{oddsPct(s.champion_prob_before)} → {oddsPct(s.champion_prob_if_returns)}</div>
        </div>
      </div>
      <p className="mt-2 rounded-lg px-3 py-2 text-xs" style={{ background: 'var(--surface-2)' }}>
        <strong>Unknown return date.</strong> {s.assumption} When activated, drop {s.drop_when_activated.name}.
      </p>
    </div>
  )
}

function Names({ ps }: { ps: AdvisorPlayer[] }) {
  return <span className="flex flex-col gap-1">{ps.map((p) => <PlayerLine key={p.player_id} p={p} proj={false} />)}</span>
}

function TradeCard({ t }: { t: TwoTeamTrade }) {
  return (
    <div className="card p-4" data-testid="trade">
      <div className="mb-3 flex flex-wrap items-center gap-2">
        <span className="font-semibold">with {t.partner.name}</span>
        {t.partner.owner && t.partner.owner !== t.partner.name && <span className="faint text-xs">({t.partner.owner})</span>}
        {t.win_win && <span className="rounded-full px-2 py-0.5 text-[11px] font-bold" style={{ background: 'var(--good-soft)', color: 'var(--good)' }}>Win-win</span>}
      </div>
      <div className="grid gap-3 sm:grid-cols-2">
        <div><div className="eyebrow mb-1.5">You give</div><Names ps={t.give} /></div>
        <div><div className="eyebrow mb-1.5">You get</div><Names ps={t.get} /></div>
      </div>
      <div className="mt-3 flex flex-wrap gap-x-5 gap-y-1 text-sm">
        <span>Your title odds <Delta d={t.me.champion_prob_delta} /> <span className="muted text-xs">({oddsPct(t.me.champion_prob_before)} → {oddsPct(t.me.champion_prob_after)})</span></span>
        <span>Theirs <Delta d={t.them.champion_prob_delta} /></span>
        <span className="muted">Their lineup <Delta d={t.them.sim_points_delta} unit="pts" /></span>
      </div>
      {t.partner_drops.length > 0 && <p className="faint mt-1 text-xs">They'd need to drop {t.partner_drops.map((p) => p.name).join(', ')}.</p>}
      <Message text={t.message} />
    </div>
  )
}

function ThreeWayCard({ t }: { t: ThreeWayTrade }) {
  return (
    <div className="card p-4" data-testid="three-way">
      <div className="mb-3 flex flex-wrap items-center gap-2">
        <span className="font-semibold">3-way with {t.teams.map((x) => x.name).join(' and ')}</span>
        {t.win_win && <span className="rounded-full px-2 py-0.5 text-[11px] font-bold" style={{ background: 'var(--good-soft)', color: 'var(--good)' }}>Everyone gains</span>}
      </div>
      <ol className="space-y-1.5 text-sm">
        {t.moves.map((m) => (
          <li key={m.player.player_id} className="flex flex-col gap-0.5 sm:flex-row sm:flex-wrap sm:items-center sm:gap-2">
            <span className="muted text-xs font-medium sm:w-28 sm:truncate">{m.from.name} →<span className="sm:hidden"> {m.to.name}</span></span>
            <PlayerLine p={m.player} proj={false} />
            <span className="muted hidden text-xs sm:inline">→ {m.to.name}</span>
          </li>
        ))}
      </ol>
      <div className="mt-3 text-sm">Your title odds <Delta d={t.me.champion_prob_delta} /> <span className="muted text-xs">({oddsPct(t.me.champion_prob_before)} → {oddsPct(t.me.champion_prob_after)})</span></div>
      <Message text={t.message} />
    </div>
  )
}

// ---------------------------------------------------------------- chat

interface ChatMsg extends ChatTurn { tools?: string[]; error?: boolean }

const SUGGESTIONS = ['Who should I start this week?', 'Best waiver pickup?', 'Should I stash anyone on IR?', 'Any trade ideas?']

function ChatPanel({ teamId }: { teamId: string }) {
  const [msgs, setMsgs] = useState<ChatMsg[]>([])
  const [text, setText] = useState('')
  const [sending, setSending] = useState(false)
  const logRef = useRef<HTMLDivElement>(null)
  useEffect(() => { logRef.current?.scrollTo({ top: logRef.current.scrollHeight }) }, [msgs, sending])

  const send = async (q: string) => {
    const message = q.trim()
    if (!message || sending) return
    // The server reads only the last 10 turns (and rejects more than 20), so send just those.
    const history: ChatTurn[] = msgs.filter((m) => !m.error).slice(-10).map(({ role, content }) => ({ role, content }))
    setMsgs((m) => [...m, { role: 'user', content: message }])
    setText('')
    setSending(true)
    try {
      const r = await advisorApi.chat({ team_id: teamId, message, history })
      setMsgs((m) => [...m, { role: 'assistant', content: r.reply, tools: r.tools_used.map((t) => t.name) }])
    } catch (e) {
      const err = e as Error
      const content = err instanceof ApiError && (err.status === 429 || err.status === 503)
        ? err.message : `Something went wrong: ${err.message}`
      setMsgs((m) => [...m, { role: 'assistant', content, error: true }])
    } finally {
      setSending(false)
    }
  }

  return (
    <aside id="advisor-chat" className="card flex scroll-mt-20 flex-col lg:sticky lg:top-20" style={{ maxHeight: 'calc(100vh - 7rem)' }} aria-label="Ask the Advisor">
      <div className="border-b px-4 py-3" style={{ borderColor: 'var(--border)' }}>
        <h2 className="font-bold tracking-tight">Ask the Advisor</h2>
        <p className="faint text-xs">An AI explains the numbers on this page. It can't change your team or send anything.</p>
      </div>
      <div ref={logRef} className="min-h-48 flex-1 space-y-3 overflow-y-auto px-4 py-3" role="log" aria-live="polite">
        {msgs.length === 0 && (
          <div className="space-y-2">
            <p className="muted text-sm">Try one of these:</p>
            <div className="flex flex-wrap gap-1.5">
              {SUGGESTIONS.map((s) => (
                <button key={s} onClick={() => send(s)}
                  className="rounded-full border px-3 py-1 text-xs font-medium transition-colors hover:bg-[var(--hover)]"
                  style={{ borderColor: 'var(--border-strong)' }}>{s}</button>
              ))}
            </div>
          </div>
        )}
        {msgs.map((m, i) => (
          <div key={i} className={`flex ${m.role === 'user' ? 'justify-end' : 'justify-start'}`}>
            <div className="max-w-[90%] rounded-2xl px-3.5 py-2 text-sm whitespace-pre-wrap"
              data-testid={m.role === 'user' ? 'chat-user' : 'chat-reply'}
              style={m.role === 'user'
                ? { background: 'var(--accent)', color: '#fff' }
                : m.error
                  ? { background: 'var(--critical-soft)', color: 'var(--critical)' }
                  : { background: 'var(--surface-2)' }}>
              {m.content}
              {m.tools && m.tools.length > 0 && <div className="faint mt-1 text-[11px]">Checked: {m.tools.join(', ')}</div>}
            </div>
          </div>
        ))}
        {sending && <div className="muted text-sm" role="status">Thinking…</div>}
      </div>
      <form className="flex gap-2 border-t p-3" style={{ borderColor: 'var(--border)' }}
        onSubmit={(e) => { e.preventDefault(); send(text) }}>
        <input className="input min-w-0 flex-1" value={text} maxLength={1000} onChange={(e) => setText(e.target.value)}
          placeholder="e.g. Gibbs or Cook this week?" aria-label="Message the Advisor" />
        <button className="btn" disabled={sending || !text.trim()}>Send</button>
      </form>
    </aside>
  )
}

// ---------------------------------------------------------------- page

export default function Advisor() {
  const teams = useAsync(() => advisorApi.teams(), [])
  const lg = useLeague()
  const [params, setParams] = useSearchParams()
  const mine = lg.myTeamId && teams.data?.teams.some((t) => t.team_id === lg.myTeamId) ? lg.myTeamId : undefined
  const teamId = params.get('team') ?? mine ?? teams.data?.default_team_id ?? ''
  const where = platformName(lg.platform)
  const report = useAsync(() => (teamId ? advisorApi.report(teamId) : Promise.resolve(undefined)), [teamId])

  const picker = teams.data && (
    <select className="input font-medium" value={teamId} aria-label="Team"
      onChange={(e) => setParams({ team: e.target.value })}>
      {teams.data.teams.map((t) => (
        <option key={t.team_id} value={t.team_id}>{t.name}{t.owner && t.owner !== t.name ? ` (${t.owner})` : ''}</option>
      ))}
    </select>
  )
  const toChat = (
    <button type="button" className="rounded-lg border px-3 py-2 text-sm font-medium transition-colors hover:bg-[var(--hover)] lg:hidden"
      style={{ borderColor: 'var(--border-strong)' }}
      onClick={() => document.getElementById('advisor-chat')?.scrollIntoView({ behavior: 'smooth', block: 'start' })}>
      Ask the Advisor ↓
    </button>
  )
  const title = <PageTitle eyebrow="Advisor" title="What should I do this week?" actions={<>{picker}{teamId && toChat}</>}
    sub={<>Every number comes from our {SCORING_LABEL[lg.scoring].toLowerCase()} projections and simulating the rest of the
      season. Nothing is changed or sent{where && where !== 'Demo' ? ` on ${where}` : ''}.</>} />

  if (teams.error) return <>{title}<ErrorBox error={teams.error} /></>
  if (!teams.data) return <>{title}<Loading label="Loading league…" /></>
  const r = report.data && report.data.team.team_id === teamId ? report.data : undefined

  if (r?.season_over) return <div data-testid="advisor-report"><PageTitle eyebrow="Advisor" title="See you next season" /><SeasonOver /></div>

  if (r?.not_started) return <div data-testid="advisor-report">{title}<NotStarted /></div>

  return (
    <div>
      {title}
      <div className="grid items-start gap-6 lg:grid-cols-[minmax(0,1fr)_360px]">
        <div className="min-w-0">
          {report.error && <ErrorBox error={report.error} />}
          {!r && !report.error && <Loading label="Simulating thousands of seasons for every option (the first load takes about 10 seconds)…" rows={8} />}
          {r && <ReportView r={r} />}
        </div>
        {teamId && <ChatPanel key={teamId} teamId={teamId} />}
      </div>
    </div>
  )
}

function ReportView({ r }: { r: AdvisorReport }) {
  const ss = r.start_sit
  return (
    <div className="fade-up" data-testid="advisor-report">
      <div className="mb-6 grid grid-cols-2 gap-3 sm:grid-cols-4">
        <StatTile label="Playoff odds" value={oddsPct(r.odds.playoff_prob)} />
        <StatTile label="Title odds" value={oddsPct(r.odds.champion_prob)} />
        <StatTile label={`Win chance wk ${ss.week}`}
          value={ss.win_prob_best != null ? pct(ss.win_prob_best) : '–'}
          sub={ss.win_prob_current != null && ss.win_prob_best != null && ss.win_prob_best - ss.win_prob_current > 0.001
            ? `${pct(ss.win_prob_current)} as set now` : ss.opponent ? `vs ${ss.opponent.name}` : undefined} />
        <StatTile label="Roster" value={r.roster.max_active != null ? `${r.roster.active}/${r.roster.max_active}` : r.roster.active}
          sub={`${r.roster.open_ir_slots} of ${r.roster.ir_slots} IR open`} />
      </div>
      {r.notes.map((n) => (
        <p key={n} className="card mb-3 px-4 py-2.5 text-sm" role="note"><span className="muted">Note:</span> {n}</p>
      ))}

      <StartSitCard r={r} />

      <Section id="adv-waivers" title="Waiver adds" count={r.waivers.length}
        sub="Ranked by title odds, each with the best way to make room. Positional needs and byes are built in.">
        {r.waivers.length === 0 ? <Nothing>No free agent improves your team right now.</Nothing>
          : <div className="space-y-3">{r.waivers.map((w) => <WaiverCard key={w.add.player_id} w={w} weeks={r.weeks} />)}</div>}
      </Section>

      <Section id="adv-stream" title={`K / DEF streaming · week ${r.week}`} count={r.streaming.length}>
        {r.streaming.length === 0 ? <Nothing>Your kicker and defense are the best available for next week.</Nothing>
          : <div className="card divide-y divide-[var(--border)]">{r.streaming.map((s) => <StreamRow key={s.add.player_id} s={s} />)}</div>}
      </Section>

      <Section id="adv-ir" title="IR" sub={`${r.ir.open_slots} open IR slot${r.ir.open_slots === 1 ? '' : 's'}.`}>
        {r.ir.move_to_ir.map((m) => (
          <div key={m.player.player_id} className="card mb-3 flex flex-wrap items-center gap-3 p-4">
            <PlayerLine p={m.player} proj={false} /><span className="muted text-sm">{m.reason}</span>
          </div>
        ))}
        {r.ir.stashes.length > 0
          ? <div className="space-y-3">{r.ir.stashes.map((s) => <StashCard key={s.player.player_id} s={s} />)}</div>
          : r.ir.move_to_ir.length === 0 && <Nothing>{r.ir.open_slots ? 'No injured player is worth stashing for the playoffs.' : 'No open IR slot.'}</Nothing>}
      </Section>

      <Section id="adv-trades" title="Trade ideas" count={r.trades.two_team.length + r.trades.three_way.length}
        sub="Ideas that raise your title odds without costing the other manager much (win-win first). Drafted messages are never sent for you.">
        {!r.trades.open && (
          <div className="card mb-3 flex gap-2 px-4 py-2.5 text-sm" role="note" style={{ borderColor: 'var(--series-2)', background: 'var(--series-2-soft)' }}>
            <span style={{ color: 'var(--series-2)' }}><Icon.alert /></span>
            The trade deadline (week {r.trades.deadline}) has passed. These ideas can't be processed this season.
          </div>
        )}
        {r.trades.two_team.length === 0 && r.trades.three_way.length === 0
          ? <EmptyState icon={<Icon.swap />} title="No trade ideas">No realistic trade improves your title odds right now.</EmptyState>
          : <div className="space-y-3">
            {r.trades.two_team.map((t, i) => <TradeCard key={i} t={t} />)}
            {r.trades.three_way.map((t, i) => <ThreeWayCard key={`3-${i}`} t={t} />)}
          </div>}
      </Section>

      <p className="faint text-xs">
        {r.n_sims.toLocaleString()} simulations of week{r.weeks.length === 1 ? '' : 's'} {r.weeks.join(', ')}, seed {r.seed}
        {r.generated_at && <> · computed {new Date(r.generated_at).toLocaleString()}</>}
        {r.projection_version && <> · model {r.projection_version}</>}.
      </p>
    </div>
  )
}
