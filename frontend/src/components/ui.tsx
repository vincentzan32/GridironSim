import { useEffect, useRef, useState, type ReactNode } from 'react'
import { Link } from 'react-router-dom'
import { api, ApiError, type PlayerHit } from '../api'
import { useAsync, useDebounced } from '../hooks'
import { ARROW, type Tone } from '../tones'

// ---------------------------------------------------------------- layout

/** A page's heading. An `eyebrow` that is still loading keeps its line, so the page doesn't jump. */
export function PageTitle(props: { title: ReactNode; sub?: ReactNode; eyebrow?: ReactNode; actions?: ReactNode }) {
  const { title, sub, eyebrow, actions } = props
  useEffect(() => {
    if (typeof title === 'string') document.title = `${title} · GridironSim`
  }, [title])
  return (
    <div className="mb-6 flex flex-wrap items-end justify-between gap-x-8 gap-y-5">
      <div className="min-w-0 flex-1 basis-[26rem] max-sm:basis-full">
        {'eyebrow' in props && <div className="eyebrow mb-1.5">{eyebrow ?? '\u00a0'}</div>}
        <h1 className="text-[28px] leading-tight font-bold tracking-tight">{title}</h1>
        {sub && <div className="muted mt-1.5 max-w-2xl text-sm">{sub}</div>}
      </div>
      {actions && <div className="flex flex-wrap items-center gap-4 max-sm:w-full max-sm:gap-3">{actions}</div>}
    </div>
  )
}

export function Logo({ size = 28 }: { size?: number }) {
  return <img src="/favicon.svg" width={size} height={size} alt="" className="rounded-lg" />
}

/** Segmented control for a small set of mutually exclusive options. */
export function Segmented<T extends string>({ options, value, onChange, label }: {
  options: readonly T[]; value: T; onChange: (v: T) => void; label: string
}) {
  return (
    <div className="segmented" role="tablist" aria-label={label}>
      {options.map((o) => (
        <button key={o} role="tab" aria-selected={value === o} onClick={() => onChange(o)}>{o}</button>
      ))}
    </div>
  )
}

/** A labelled headline number, optionally with a secondary line. */
export function StatTile({ label, value, sub }: { label: string; value: ReactNode; sub?: ReactNode }) {
  return (
    <div className="rounded-xl px-4 py-3" style={{ background: 'var(--raised)' }}>
      <div className="eyebrow">{label}</div>
      <div className="tabular mt-1 text-2xl font-bold tracking-tight">{value}</div>
      {sub && <div className="muted mt-0.5 text-xs">{sub}</div>}
    </div>
  )
}

export function EmptyState({ icon, title, children }: { icon: ReactNode; title: string; children?: ReactNode }) {
  return (
    <div className="card flex flex-col items-center px-6 py-14 text-center">
      <div className="mb-4 flex h-12 w-12 items-center justify-center rounded-2xl"
        style={{ background: 'var(--primary-soft)', color: 'var(--primary)' }} aria-hidden>
        {icon}
      </div>
      <h2 className="font-semibold">{title}</h2>
      {children && <div className="muted mt-1 max-w-sm text-sm">{children}</div>}
    </div>
  )
}

/** Shown in place of weekly tools before a league can be simulated. */
export function NotStarted() {
  return (
    <EmptyState icon={<Icon.trophy />} title="The season hasn't started">
      This page opens once your league has drafted and there are projections for week 1. Until then, practice in
      the <Link className="link" to="/draft">draft room</Link>.
    </EmptyState>
  )
}

/** Shown in place of weekly tools once a league has played its last game. */
export function SeasonOver() {
  return (
    <EmptyState icon={<Icon.trophy />} title="The season is over">
      Your league has played its last game. Look back at the <Link className="link" to="/playoffs">final bracket</Link> and
      the <Link className="link" to="/playoffs/review">season review</Link>, or get ready for
      next year in the <Link className="link" to="/draft">draft room</Link>.
    </EmptyState>
  )
}

// ---------------------------------------------------------------- feedback

export function ErrorBox({ error }: { error: Error }) {
  const status = error instanceof ApiError ? error.status : 0
  const notConfigured = status === 503
  // 429: a rate limit (api/ratelimit.py). The server's message says how long to wait.
  const title = notConfigured ? 'League not connected' : status === 429 ? 'Too many requests' : 'Error: something went wrong'
  return (
    <div className="card alert pad flex gap-3 text-sm" role="alert">
      <span aria-hidden className="mt-0.5" style={{ color: 'var(--danger)' }}><Icon.alert /></span>
      <div>
        <strong>{title}</strong>
        <p className="mt-1">{error.message}</p>
        {notConfigured && (
          <p className="muted mt-1">Connect your league with the league button at the top of the page.</p>
        )}
      </div>
    </div>
  )
}

/** Placeholder rows shaped like the content that is loading. */
export function Loading({ label = 'Loading…', rows = 6 }: { label?: string; rows?: number }) {
  return (
    <div className="card pad" role="status" aria-live="polite">
      <div className="muted mb-4 text-xs">{label}</div>
      <div className="pulse space-y-3">
        {Array.from({ length: rows }, (_, i) => (
          <div key={i} className="flex items-center gap-3">
            <div className="skeleton h-5 w-8" />
            <div className="skeleton h-5" style={{ width: `${38 - (i % 3) * 7}%` }} />
            <div className="skeleton ml-auto h-5 w-1/4" />
          </div>
        ))}
      </div>
    </div>
  )
}

const POS_COLOR: Record<string, string> = {
  QB: 'var(--qb)', RB: 'var(--rb)', WR: 'var(--wr)', TE: 'var(--te)', K: 'var(--k)', DEF: 'var(--dst)',
}
export const posColor = (pos: string | null | undefined) => POS_COLOR[pos ?? ''] ?? 'var(--muted)'

export function PositionBadge({ pos }: { pos: string | null }) {
  const color = posColor(pos)
  return (
    <span className="inline-flex h-5 min-w-9 shrink-0 items-center justify-center rounded-md px-1 text-xs font-bold"
      style={{ background: `color-mix(in srgb, ${color} 16%, var(--surface))`, color }}>
      {pos ?? '–'}
    </span>
  )
}

/** The arrow that goes with every over/under color. */
export function Arrow({ tone }: { tone: Tone }) {
  return tone === 'neutral' ? null : <span className="text-[0.7em]" aria-hidden>{ARROW[tone]}</span>
}

const OUT = new Set(['Out', 'IR', 'PUP', 'NFI', 'Sus', 'NA', 'DNR', 'COV', 'Doubtful'])

/** Marks a player whose game has started: his projection is the one from before kickoff. */
export function GameTag({ game }: { game: 'live' | 'final' | null | undefined }) {
  if (!game) return null
  return (
    <span title="The projection shown is from before kickoff" className={`tag ${game === 'live' ? 'tag-strong' : ''}`}>
      {game === 'live' ? 'Live' : 'Final'}
    </span>
  )
}

const WINDY = 12 // mph from which a forecast is worth a mention

/** A windy forecast for an outdoor game. The projection already allows for it. */
export function WindTag({ mph }: { mph: number | null | undefined }) {
  if (mph == null || mph < WINDY) return null
  return <span title="Wind forecast. The projection already allows for it." className="tag">Wind {mph} mph</span>
}

/** A player's injury status in words: red when he isn't expected to play, yellow when he might not. */
export function InjuryTag({ status }: { status: string | null | undefined }) {
  if (!status) return null
  const kind = OUT.has(status) ? 'tag-danger' : status === 'Questionable' ? 'tag-warning' : ''
  return <span title={`Injury status: ${status}`} className={`tag ${kind}`}>{status}</span>
}

// ---------------------------------------------------------------- icons (inline, 18px)

const svg = (d: ReactNode) => () => (
  <svg width={18} height={18} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={2}
    strokeLinecap="round" strokeLinejoin="round" aria-hidden>{d}</svg>
)
export const Icon = {
  search: svg(<><circle cx="11" cy="11" r="7" /><path d="m20 20-3.5-3.5" /></>),
  swap: svg(<><path d="M7 4 3 8l4 4" /><path d="M3 8h14" /><path d="m17 20 4-4-4-4" /><path d="M21 16H7" /></>),
  compare: svg(<><path d="M12 3v18" /><path d="M5 8h4M5 12h4M15 8h4M15 12h4M15 16h4M5 16h4" /></>),
  trophy: svg(<><path d="M8 21h8M12 17v4" /><path d="M7 4h10v5a5 5 0 0 1-10 0z" /><path d="M17 5h3a3 3 0 0 1-3 4M7 5H4a3 3 0 0 0 3 4" /></>),
  alert: svg(<><circle cx="12" cy="12" r="9" /><path d="M12 8v5M12 16h.01" /></>),
  x: svg(<path d="M18 6 6 18M6 6l12 12" />),
  menu: svg(<path d="M4 7h16M4 12h16M4 17h16" />),
  check: svg(<path d="m5 12 5 5L20 7" />),
}

// ---------------------------------------------------------------- player search

/**
 * Player search combobox.
 *
 * Selection happens on pointer-down with preventDefault, so the input never loses focus
 * mid-click (the old blur-timer approach could close the list before the click landed).
 * Arrow keys + Enter work too. The chosen player shows as a chip right away.
 */
export function PlayerSearch({ onSelect, onClear, placeholder = 'Search players…', value, week }: {
  onSelect: (p: PlayerHit) => void
  onClear?: () => void
  placeholder?: string
  value?: PlayerHit | null
  week?: number
}) {
  const [q, setQ] = useState('')
  const [open, setOpen] = useState(false)
  const [active, setActive] = useState(0)
  const inputRef = useRef<HTMLInputElement>(null)
  const dq = useDebounced(q.trim(), 150)
  const hits = useAsync(
    () => (dq.length >= 2 ? api.search(dq, week) : Promise.resolve([] as PlayerHit[])), [dq, week])
  const list = dq.length >= 2 ? hits.data ?? [] : []
  const showChip = !!value && !open && !q

  const choose = (h: PlayerHit) => {
    onSelect(h)
    setQ('')
    setOpen(false)
    inputRef.current?.blur()
  }
  const onKeyDown = (e: React.KeyboardEvent) => {
    if (e.key === 'ArrowDown') { e.preventDefault(); setOpen(true); setActive((i) => Math.min(i + 1, list.length - 1)) }
    else if (e.key === 'ArrowUp') { e.preventDefault(); setActive((i) => Math.max(i - 1, 0)) }
    else if (e.key === 'Enter' && list[active]) { e.preventDefault(); choose(list[active]) }
    else if (e.key === 'Escape') { setOpen(false) }
  }

  return (
    <div className="relative w-full">
      {showChip && value && (
        <div className="input flex w-full items-center gap-2.5">
          <PositionBadge pos={value.position} />
          <button className="truncate text-left font-semibold"
            onClick={() => { setOpen(true); setTimeout(() => inputRef.current?.focus()) }}>
            {value.name}
          </button>
          <span className="muted text-xs font-medium">{value.team}</span>
          {onClear && (
            <button className="muted ml-auto rounded-md p-0.5 hover:bg-[var(--hover)] hover:text-[var(--text)]"
              aria-label={`Clear ${value.name}`} onClick={onClear}><Icon.x /></button>
          )}
        </div>
      )}
      <div className={`relative ${showChip ? 'sr-only' : ''}`}>
        <span className="muted pointer-events-none absolute top-1/2 left-3 -translate-y-1/2"><Icon.search /></span>
        <input ref={inputRef} className="input w-full pl-10"
          placeholder={value ? `Change ${value.name}…` : placeholder}
          value={q} onChange={(e) => { setQ(e.target.value); setOpen(true); setActive(0) }}
          onFocus={() => setOpen(true)} onBlur={() => setOpen(false)} onKeyDown={onKeyDown}
          role="combobox" aria-expanded={open} aria-autocomplete="list" aria-label={placeholder} />
      </div>
      {open && dq.length >= 2 && (
        <ul className="card modal absolute z-30 mt-1.5 max-h-80 w-full overflow-y-auto p-1.5 text-sm" role="listbox">
          {list.map((h, i) => (
            <li key={h.player_id} role="option" aria-selected={i === active}
              className="flex cursor-pointer items-center gap-2.5 rounded-lg px-2.5 py-2"
              style={i === active ? { background: 'var(--hover)' } : undefined}
              onPointerDown={(e) => { e.preventDefault(); choose(h) }}
              onPointerEnter={() => setActive(i)}>
              <PositionBadge pos={h.position} />
              <span className="min-w-0 truncate font-medium">{h.name}</span>
              <span className="muted ml-auto text-xs font-medium">{h.team}</span>
            </li>
          ))}
          {list.length === 0 && (
            <li className="muted px-2.5 py-2">{hits.loading ? 'Searching…' : week ? `No players with a week ${week} game match` : 'No players match'}</li>
          )}
        </ul>
      )}
    </div>
  )
}
