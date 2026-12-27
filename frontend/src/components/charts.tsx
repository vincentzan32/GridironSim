// Hand-built SVG charts following the dataviz mark specs: thin marks, 4px rounded data-ends,
// surface rings on dots, hairline recessive grid, hover + keyboard tooltips on every mark.

import type { GamePoints, Quantiles } from '../api'
import { pct, pts, useWidth, versus } from '../hooks'
import { ARROW, callTone, certainty, changeTone, fill, type Tone } from '../tones'
import { TipRow, useTipHandlers } from './Tooltip'

/** Show every nth week label, so they never run into each other. */
const labelStep = (band: number) => Math.max(1, Math.ceil(32 / Math.max(1, band)))

/** Clean tick values covering [min, max]. */
export function niceTicks(min: number, max: number, count = 5): number[] {
  const span = max - min || 1
  const raw = span / count
  const mag = 10 ** Math.floor(Math.log10(raw))
  const step = [1, 2, 5, 10].map((m) => m * mag).find((s) => s >= raw) ?? raw
  const ticks = []
  for (let v = Math.ceil(min / step) * step; v <= max + 1e-9; v += step) ticks.push(Number(v.toFixed(6)))
  return ticks
}

// ---------------------------------------------------------------- projection range

interface RangeProps {
  q: Quantiles
  mean: number
  domain: [number, number]
  width?: number
  label?: string
}

const INSET = 9 // room at both ends for the axis labels

/** Under the projection on the left (bust), over it on the right (boom). The band is the
 *  middle 80% of outcomes, the stronger part the middle 50%, the dot the mean. */
export function RangeBar({ q, mean, domain, width = 260, label }: RangeProps) {
  const h = 22
  const x = (v: number) => ((Math.max(domain[0], Math.min(domain[1], v)) - domain[0]) /
    (domain[1] - domain[0])) * (width - 2 * INSET) + INSET
  const tip = useTipHandlers(
    <div>
      {label && <div className="mb-1 font-semibold">{label}</div>}
      <TipRow label="projection (mean)" value={pts(mean)} />
      <TipRow label="median" value={pts(q['0.50'])} />
      <TipRow label="50% range" value={`${pts(q['0.25'])} – ${pts(q['0.75'])}`} />
      <TipRow label="80% range" value={`${pts(q['0.10'])} – ${pts(q['0.90'])}`} />
    </div>,
  )
  const band = (from: number, to: number, thick: number, confidence: number) => {
    const mid = Math.max(from, Math.min(to, mean))
    return ([['under', from, mid], ['over', mid, to]] as [Tone, number, number][]).map(([tone, a, b]) => b > a && (
      <rect key={`${tone}${thick}`} x={x(a)} y={(h - thick) / 2} width={Math.max(2, x(b) - x(a))} height={thick} rx={thick / 2 - 1}
        fill={fill(tone, confidence)} />
    ))
  }
  return (
    <svg width={width} height={h} role="img" aria-label={`${label ?? 'projection'}: mean ${pts(mean)}, 80% range ${pts(q['0.10'])} to ${pts(q['0.90'])}`} {...tip} className="block cursor-default">
      <rect x={0} y={0} width={width} height={h} fill="transparent" />
      {band(q['0.10'], q['0.90'], 6, 0)}
      {band(q['0.25'], q['0.75'], 10, 0.6)}
      <circle cx={x(mean)} cy={h / 2} r={5} fill="var(--text)" stroke="var(--surface)" strokeWidth={2} />
    </svg>
  )
}

/** Axis drawn once above a column of RangeBars. */
export function RangeAxis({ domain, width = 260 }: { domain: [number, number]; width?: number }) {
  const x = (v: number) => ((v - domain[0]) / (domain[1] - domain[0])) * (width - 2 * INSET) + INSET
  return (
    <svg width={width} height={16} aria-hidden className="block">
      {niceTicks(domain[0], domain[1], 5).map((t) => (
        <text key={t} x={x(t)} y={12} textAnchor="middle" fontSize={12} fill="var(--muted)" className="tabular">
          {t}
        </text>
      ))}
    </svg>
  )
}

/** Key for the range bars. */
export function RangeKey() {
  const swatch = (thick: number, confidence: number) => (
    <svg width={28} height={10} aria-hidden>
      <rect x={0} y={(10 - thick) / 2} width={14} height={thick} rx={2} fill={fill('under', confidence)} />
      <rect x={14} y={(10 - thick) / 2} width={14} height={thick} rx={2} fill={fill('over', confidence)} />
    </svg>
  )
  return (
    <div className="muted flex flex-wrap items-center gap-x-4 gap-y-1 text-xs">
      <span className="flex items-center gap-1.5">
        <svg width={10} height={10} aria-hidden><circle cx={5} cy={5} r={4} fill="var(--text)" /></svg>
        projection (mean)
      </span>
      <span className="flex items-center gap-1.5">{swatch(10, 0.6)} 50% of outcomes</span>
      <span className="flex items-center gap-1.5">{swatch(6, 0)} 80% of outcomes</span>
      <span>▼ under / ▲ over the projection</span>
    </div>
  )
}

// ---------------------------------------------------------------- recent games (columns)

export function GamesChart({ games, width = 420, height = 180 }: { games: GamePoints[]; width?: number; height?: number }) {
  const pad = { l: 30, r: 8, t: 20, b: 26 }
  const max = Math.max(10, ...games.map((g) => g.points))
  const min = Math.min(0, ...games.map((g) => g.points))
  const ticks = niceTicks(min, max, 4)
  const top = Math.max(max, ticks[ticks.length - 1]) // the best game can beat the last gridline
  const y = (v: number) => pad.t + (1 - (v - min) / (top - min)) * (height - pad.t - pad.b)
  const band = (width - pad.l - pad.r) / Math.max(1, games.length)
  const colW = Math.min(24, band * 0.6)
  const last = games.length - 1
  return (
    <svg width={width} height={height} role="img" aria-label="Fantasy points in recent games">
      {ticks.map((t) => (
        <g key={t}>
          <line x1={pad.l} x2={width - pad.r} y1={y(t)} y2={y(t)} stroke="var(--border)" strokeWidth={1} />
          <text x={pad.l - 6} y={y(t) + 3} textAnchor="end" fontSize={12} fill="var(--muted)" className="tabular">{t}</text>
        </g>
      ))}
      {games.map((g, i) => (
        <Column key={`${g.season}-${g.week}`} g={g} cx={pad.l + band * i + band / 2} w={colW} y={y} base={y(0)}
          showLabel={i === last} />
      ))}
      {games.map((g, i) => (
        (i % labelStep(band) === last % labelStep(band)) && <text key={`l${i}`} x={pad.l + band * i + band / 2} y={height - 8} textAnchor="middle" fontSize={12} fill="var(--muted)">
          {`W${g.week}`}
        </text>
      ))}
      <line x1={pad.l} x2={width - pad.r} y1={y(0)} y2={y(0)} stroke="var(--border)" strokeWidth={1} />
    </svg>
  )
}

function Column({ g, cx, w, y, base, showLabel }: { g: GamePoints; cx: number; w: number; y: (v: number) => number; base: number; showLabel: boolean }) {
  const tip = useTipHandlers(
    <div>
      <TipRow label={`${g.season} week ${g.week} ${versus(g)}`} value={`${pts(g.points)} pts`} />
    </div>,
  )
  const top = y(Math.max(0, g.points))
  const hgt = Math.max(1, Math.abs(base - y(g.points)))
  const r = Math.min(4, hgt)
  // Rounded data-end (top), square at the baseline.
  const d = g.points >= 0
    ? `M${cx - w / 2},${base} V${top + r} Q${cx - w / 2},${top} ${cx - w / 2 + r},${top} H${cx + w / 2 - r} Q${cx + w / 2},${top} ${cx + w / 2},${top + r} V${base} Z`
    : `M${cx - w / 2},${base} H${cx + w / 2} V${base + hgt} H${cx - w / 2} Z`
  return (
    <g {...tip} >
      <rect x={cx - w} y={0} width={w * 2} height={base + 30} fill="transparent" />
      <path d={d} fill="var(--neutral)" />
      {showLabel && (
        <text x={cx} y={top - 5} textAnchor="middle" fontSize={12} fill="var(--text)" className="tabular">{pts(g.points)}</text>
      )}
    </g>
  )
}

// ---------------------------------------------------------------- meter + heatmap

/** Thin probability meter: longer and stronger as it gets likelier; value as text beside it. */
export function Meter({ value, width = 120 }: { value: number; width?: number }) {
  return (
    <span className="inline-flex items-center gap-2">
      <svg width={width} height={8} aria-hidden className="hidden sm:block">
        <rect width={width} height={8} rx={4} fill="var(--border)" />
        {value > 0 && <rect width={Math.max(8, value * width)} height={8} rx={4} fill={fill('over', value)} />}
      </svg>
      <span className="tabular w-12 text-right">{pct(value, value > 0 && value < 0.01 ? 1 : 0)}</span>
    </span>
  )
}

/** Cell strengths, in steps. Mid-blues where neither light nor dark text is readable are skipped. */
const STEPS = [0.3, 0.36, 0.42, 0.48, 0.8, 0.9, 1]

/** Probability -> cell color (0 = transparent), with text that is readable on it. */
function seqStep(p: number): { fill: string; ink: string } {
  if (p < 0.005) return { fill: 'transparent', ink: 'var(--muted)' }
  const s = STEPS[Math.min(STEPS.length - 1, Math.floor(p * STEPS.length))]
  return { fill: `color-mix(in srgb, var(--over) ${s * 100}%, var(--surface))`, ink: s < 0.6 ? 'var(--text)' : 'var(--bg)' }
}

/** Seeds across, teams down. Always as wide as its card: cells shrink to fit, and the ones too
 * small for a number show it in the tooltip. */
export function SeedHeatmap({ rows, playoffTeams }: { rows: { name: string; dist: number[] }[]; playoffTeams: number }) {
  const [ref, avail] = useWidth()
  const n = Math.max(1, rows[0]?.dist.length ?? 0)
  const labelW = avail >= 640 ? 160 : 92
  const cell = Math.min(72, (avail - labelW - 2) / n)
  const rowH = Math.max(26, Math.min(32, Math.round(cell * 0.66)))
  const maxChars = avail >= 640 ? 20 : 12
  const every = Math.max(1, Math.ceil(20 / Math.max(1, cell)))
  return (
    <div ref={ref}>
      {avail > 0 && <svg width={avail} height={22 + rows.length * rowH} role="img" aria-label="Probability of each final seed by team" className="block">
        {Array.from({ length: n }, (_, s) => s % every === 0 && (
          <text key={s} x={labelW + s * cell + cell / 2} y={14} textAnchor="middle" fontSize={12} fill="var(--muted)">
            {cell < 32 ? s + 1 : `#${s + 1}`}
          </text>
        ))}
        <line x1={labelW + playoffTeams * cell} x2={labelW + playoffTeams * cell} y1={18}
          y2={22 + rows.length * rowH} stroke="var(--muted)" strokeWidth={1} />
        {rows.map((r, ri) => (
          <g key={r.name} transform={`translate(0, ${22 + ri * rowH})`}>
            <text x={0} y={rowH / 2 + 4} fontSize={12} fill="var(--text)">
              {r.name.length > maxChars ? `${r.name.slice(0, maxChars - 1)}…` : r.name}
            </text>
            {r.dist.map((p, s) => <HeatCell key={s} p={p} x={labelW + s * cell} w={cell} h={rowH} team={r.name} seed={s + 1} />)}
          </g>
        ))}
      </svg>}
    </div>
  )
}

function HeatCell({ p, x, w, h, team, seed }: { p: number; x: number; w: number; h: number; team: string; seed: number }) {
  const { fill, ink } = seqStep(p)
  const tip = useTipHandlers(<TipRow label={`${team} finishes #${seed}`} value={pct(p, 1)} />)
  return (
    <g {...tip} >
      <rect x={x + 1} y={1} width={w - 2} height={h - 2} rx={4} fill={fill}
        stroke={p < 0.005 ? 'var(--border)' : 'none'} strokeWidth={1} />
      {p >= 0.1 && w >= 24 && (
        <text x={x + w / 2} y={h / 2 + 4} textAnchor="middle" fontSize={12} fill={ink} className="tabular">
          {w < 36 ? Math.round(p * 100) : pct(p)}{/* narrow cells: the number without "%" */}
        </text>
      )}
    </g>
  )
}

// ---------------------------------------------------------------- win split

/** A two-part 100% bar: the favorite in over, the other in under, stronger the surer it is.
 *  A toss-up is neutral on both sides. */
export function WinBar({ a, label }: { a: number; label?: string }) {
  const part = (p: number) => ({ width: `${Math.max(0.5, Math.min(99.5, p * 100))}%`, background: fill(callTone(p), certainty(p)) })
  return (
    <div className="flex h-3 gap-0.5 overflow-hidden rounded-full" role={label ? 'img' : undefined} aria-label={label}>
      <span style={part(a)} />
      <span style={part(1 - a)} />
    </div>
  )
}

/** Share of simulations each player wins, with names and values above the bar. */
export function WinSplit({ a, b }: { a: { name: string; p: number }; b: { name: string; p: number } }) {
  const side = (s: { name: string; p: number }, right = false) => (
    <span className={`flex min-w-0 flex-col gap-x-2 ${right ? 'items-end text-right sm:flex-row-reverse' : 'sm:flex-row'} sm:items-baseline`}>
      <span className="max-w-full truncate font-medium">{s.name}</span>
      <span className="tabular text-lg font-bold whitespace-nowrap"><span aria-hidden>{ARROW[callTone(s.p)]}</span> <span>{pct(s.p)}</span></span>
    </span>
  )
  return (
    <div>
      <div className="mb-2 flex items-end justify-between gap-4 text-sm">{side(a)}{side(b, true)}</div>
      <WinBar a={a.p} label={`${a.name} outscores ${b.name} in ${pct(a.p, 1)} of simulations`} />
    </div>
  )
}

// ---------------------------------------------------------------- projections vs results

/** Ours is the brand color; the others are told apart by dash as well as shade. */
export const SOURCE_COLOR = { ours: 'var(--primary)', sleeper: 'var(--text)', espn: 'var(--muted)' }
const SOURCE_DASH = { ours: undefined, sleeper: '6 3', espn: '2 3' }
type Src = keyof typeof SOURCE_COLOR
const SRCS: Src[] = ['ours', 'sleeper', 'espn']

function LineKey({ labels }: { labels: Record<Src, string> }) {
  return (
    <div className="muted flex flex-wrap items-center gap-4 text-xs">
      {SRCS.map((s) => (
        <span key={s} className="flex items-center gap-1.5">
          <svg width={22} height={8} aria-hidden><line x1={0} x2={22} y1={4} y2={4} stroke={SOURCE_COLOR[s]} strokeWidth={2} strokeDasharray={SOURCE_DASH[s]} /></svg>
          {labels[s]}
        </span>
      ))}
    </div>
  )
}

const path = (pts: ([number, number] | null)[]) => pts.reduce((d, p, i) =>
  p ? `${d}${i > 0 && pts[i - 1] ? 'L' : 'M'}${p[0].toFixed(1)},${p[1].toFixed(1)}` : d, '')

/** One line per source by week. Color plus dash, so sources read without color. */
export function SourceLines({ rows, labels, height = 200 }: {
  rows: ({ week: number } & Record<Src, number>)[]; labels: Record<Src, string>; height?: number
}) {
  const [ref, width] = useWidth()
  const pad = { l: 32, r: 10, t: 10, b: 24 }
  const all = rows.flatMap((r) => SRCS.map((s) => r[s]))
  const lo = Math.floor(Math.min(...all)), hi = Math.ceil(Math.max(...all))
  const y = (v: number) => pad.t + (1 - (v - lo) / (hi - lo || 1)) * (height - pad.t - pad.b)
  const band = (width - pad.l - pad.r) / Math.max(1, rows.length)
  const x = (i: number) => pad.l + band * (i + 0.5)
  return (
    <div>
      <LineKey labels={labels} />
      <div ref={ref} className="mt-2">
        {width > 0 && <svg width={width} height={height} role="img" aria-label="Projection error by week for each source">
          {niceTicks(lo, hi, 4).map((t) => (
            <g key={t}>
              <line x1={pad.l} x2={width - pad.r} y1={y(t)} y2={y(t)} stroke="var(--border)" />
              <text x={pad.l - 6} y={y(t) + 3} textAnchor="end" fontSize={12} fill="var(--muted)" className="tabular">{t}</text>
            </g>
          ))}
          {[...SRCS].reverse().map((s) => (
            <path key={s} d={path(rows.map((r, i) => [x(i), y(r[s])]))} fill="none" stroke={SOURCE_COLOR[s]} strokeWidth={2}
              strokeDasharray={SOURCE_DASH[s]} strokeLinejoin="round" />
          ))}
          {rows.map((r, i) => (
            <WeekHit key={r.week} x={x(i) - band / 2} w={band} h={height} label={(rows.length - 1 - i) % labelStep(band) ? '' : `W${r.week}`} cx={x(i)}
              tip={<div><div className="mb-1 font-semibold">Week {r.week}</div>{SRCS.map((s) => <TipRow key={s} label={labels[s]} value={r[s].toFixed(2)} />)}</div>} />
          ))}
        </svg>}
      </div>
    </div>
  )
}

function WeekHit({ x, w, h, cx, label, tip }: { x: number; w: number; h: number; cx: number; label: string; tip: React.ReactNode }) {
  const handlers = useTipHandlers(tip)
  return (
    <g {...handlers} >
      <rect x={x} y={0} width={w} height={h} fill="transparent" />
      <text x={cx} y={h - 6} textAnchor="middle" fontSize={12} fill="var(--muted)">{label}</text>
    </g>
  )
}

/** A season of one player: what he scored (columns, colored by whether it beat our projection)
 *  and what we said (dot on an 80% band). */
export function ProjectionChart({ games, width, height = 210 }: {
  games: { week: number; opponent: string | null; away?: boolean | null; points: number; ours: number | null; low: number | null; high: number | null }[]
  width: number; height?: number
}) {
  const pad = { l: 30, r: 8, t: 12, b: 24 }
  const vals = games.flatMap((g) => [g.points, g.high ?? 0, g.low ?? 0])
  const ticks = niceTicks(Math.min(0, ...vals), Math.max(10, ...vals), 4)
  const lo = Math.min(0, ...vals), hi = Math.max(10, ...vals)
  const y = (v: number) => pad.t + (1 - (v - lo) / (hi - lo)) * (height - pad.t - pad.b)
  const band = (width - pad.l - pad.r) / Math.max(1, games.length)
  const bar = Math.min(18, band * 0.5)
  return (
    <svg width={width} height={height} role="img" aria-label="Points scored and projected, by week">
      {ticks.map((t) => (
        <g key={t}>
          <line x1={pad.l} x2={width - pad.r} y1={y(t)} y2={y(t)} stroke="var(--border)" />
          <text x={pad.l - 6} y={y(t) + 3} textAnchor="end" fontSize={12} fill="var(--muted)" className="tabular">{t}</text>
        </g>
      ))}
      {games.map((g, i) => {
        const cx = pad.l + band * (i + 0.5)
        return (
          <g key={g.week}>
            <rect x={cx - bar / 2} y={Math.min(y(g.points), y(0))} width={bar} height={Math.max(1, Math.abs(y(0) - y(g.points)))} rx={2}
              fill={fill(g.ours == null ? 'neutral' : changeTone(g.points - g.ours), 0.45)} />
            {g.ours != null && g.low != null && g.high != null && <>
              <line x1={cx} x2={cx} y1={y(g.high)} y2={y(g.low)} stroke="var(--muted)" strokeWidth={2} />
              <circle cx={cx} cy={y(g.ours)} r={4} fill="var(--text)" stroke="var(--surface)" strokeWidth={1.5} />
            </>}
            <WeekHit x={cx - band / 2} w={band} h={height} cx={cx} label={(games.length - 1 - i) % labelStep(band) ? '' : `W${g.week}`}
              tip={<div>
                <div className="mb-1 font-semibold">Week {g.week} {versus(g)}</div>
                <TipRow label="scored" value={`${pts(g.points)}${g.ours == null ? '' : g.points > g.ours ? ' ▲' : g.points < g.ours ? ' ▼' : ''}`} />
                {g.ours != null && <TipRow label="we projected" value={pts(g.ours)} />}
                {g.low != null && g.high != null && <TipRow label="80% range" value={`${pts(g.low)} – ${pts(g.high)}`} />}
              </div>} />
          </g>
        )
      })}
    </svg>
  )
}
