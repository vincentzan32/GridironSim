// Hand-built SVG charts following the dataviz mark specs: thin marks, 4px rounded data-ends,
// surface rings on dots, hairline recessive grid, hover + keyboard tooltips on every mark.

import type { GamePoints, Quantiles } from '../api'
import { pct, pts, useWidth, versus } from '../hooks'
import { TipRow, useTipHandlers } from './Tooltip'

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
  color?: string
  label?: string
}

/** q10-q90 thin band, q25-q75 thicker band, mean as a ringed dot. Shared domain across rows. */
export function RangeBar({ q, mean, domain, width = 260, color, label }: RangeProps) {
  const h = 22
  const x = (v: number) => ((Math.max(domain[0], Math.min(domain[1], v)) - domain[0]) /
    (domain[1] - domain[0])) * (width - 12) + 6
  const tip = useTipHandlers(
    <div>
      {label && <div className="mb-1 font-semibold">{label}</div>}
      <TipRow label="projection (mean)" value={pts(mean)} />
      <TipRow label="median" value={pts(q['0.50'])} />
      <TipRow label="50% range" value={`${pts(q['0.25'])} – ${pts(q['0.75'])}`} />
      <TipRow label="80% range" value={`${pts(q['0.10'])} – ${pts(q['0.90'])}`} />
    </div>,
  )
  const outer = color ? color : 'var(--range-outer)'
  const inner = color ? color : 'var(--range-inner)'
  return (
    <svg width={width} height={h} role="img" aria-label={`${label ?? 'projection'}: mean ${pts(mean)}, 80% range ${pts(q['0.10'])} to ${pts(q['0.90'])}`} {...tip} className="cursor-default outline-none">
      <rect x={0} y={0} width={width} height={h} fill="transparent" />
      <rect x={x(q['0.10'])} y={h / 2 - 3} width={Math.max(2, x(q['0.90']) - x(q['0.10']))} height={6} rx={3}
        fill={outer} opacity={color ? 0.3 : 1} />
      <rect x={x(q['0.25'])} y={h / 2 - 5} width={Math.max(2, x(q['0.75']) - x(q['0.25']))} height={10} rx={4}
        fill={inner} opacity={color ? 0.65 : 1} />
      <circle cx={x(mean)} cy={h / 2} r={5} fill={color ?? 'var(--series-1)'} stroke="var(--surface-1)" strokeWidth={2} />
    </svg>
  )
}

/** Axis drawn once above a column of RangeBars. */
export function RangeAxis({ domain, width = 260 }: { domain: [number, number]; width?: number }) {
  const x = (v: number) => ((v - domain[0]) / (domain[1] - domain[0])) * (width - 12) + 6
  return (
    <svg width={width} height={16} aria-hidden>
      {niceTicks(domain[0], domain[1], 5).map((t) => (
        <text key={t} x={x(t)} y={12} textAnchor="middle" fontSize={10} fill="var(--text-secondary)" className="tabular">
          {t}
        </text>
      ))}
    </svg>
  )
}

/** Key for the range encoding (one series, so a key rather than a legend). */
export function RangeKey() {
  return (
    <div className="muted flex flex-wrap items-center gap-4 text-xs">
      <span className="flex items-center gap-1.5">
        <svg width={10} height={10}><circle cx={5} cy={5} r={4} fill="var(--series-1)" /></svg>
        projection (mean)
      </span>
      <span className="flex items-center gap-1.5">
        <svg width={22} height={10}><rect y={0} width={22} height={10} rx={4} fill="var(--range-inner)" /></svg>
        50% of outcomes
      </span>
      <span className="flex items-center gap-1.5">
        <svg width={22} height={10}><rect y={2} width={22} height={6} rx={3} fill="var(--range-outer)" /></svg>
        80% of outcomes
      </span>
    </div>
  )
}

// ---------------------------------------------------------------- recent games (columns)

export function GamesChart({ games, width = 420, height = 180 }: { games: GamePoints[]; width?: number; height?: number }) {
  const pad = { l: 30, r: 8, t: 18, b: 26 }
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
          <line x1={pad.l} x2={width - pad.r} y1={y(t)} y2={y(t)} stroke="var(--grid)" strokeWidth={1} />
          <text x={pad.l - 6} y={y(t) + 3} textAnchor="end" fontSize={10} fill="var(--text-secondary)" className="tabular">{t}</text>
        </g>
      ))}
      {games.map((g, i) => (
        <Column key={`${g.season}-${g.week}`} g={g} cx={pad.l + band * i + band / 2} w={colW} y={y} base={y(0)}
          showLabel={i === last} />
      ))}
      {games.map((g, i) => (
        <text key={`l${i}`} x={pad.l + band * i + band / 2} y={height - 8} textAnchor="middle" fontSize={10} fill="var(--text-secondary)">
          {`W${g.week}`}
        </text>
      ))}
      <line x1={pad.l} x2={width - pad.r} y1={y(0)} y2={y(0)} stroke="var(--axis)" strokeWidth={1} />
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
    <g {...tip} className="outline-none">
      <rect x={cx - w} y={0} width={w * 2} height={base + 30} fill="transparent" />
      <path d={d} fill="var(--series-1)" />
      {showLabel && (
        <text x={cx} y={top - 5} textAnchor="middle" fontSize={11} fill="var(--text-primary)" className="tabular">{pts(g.points)}</text>
      )}
    </g>
  )
}

// ---------------------------------------------------------------- meter + heatmap

/** Thin probability meter: fill on a lighter track of the same ramp; value as text beside it. */
export function Meter({ value, width = 120 }: { value: number; width?: number }) {
  return (
    <span className="inline-flex items-center gap-2">
      <svg width={width} height={8} aria-hidden className="hidden sm:block">
        <rect width={width} height={8} rx={4} fill="var(--seq-100)" opacity={0.6} />
        {value > 0 && <rect width={Math.max(8, value * width)} height={8} rx={4} fill="var(--series-1)" />}
      </svg>
      <span className="tabular w-12 text-right">{pct(value, value > 0 && value < 0.01 ? 1 : 0)}</span>
    </span>
  )
}

const SEQ = ['--seq-100', '--seq-200', '--seq-300', '--seq-400', '--seq-500', '--seq-600', '--seq-700']

/** Probability -> sequential step (0 = transparent). Light steps get dark ink, dark steps white. */
function seqStep(p: number): { fill: string; ink: string } {
  if (p < 0.005) return { fill: 'transparent', ink: 'var(--text-secondary)' }
  const i = Math.min(SEQ.length - 1, Math.floor(p * SEQ.length))
  return { fill: `var(${SEQ[i]})`, ink: `var(--seq-ink-${i})` }
}

/** Seeds across, teams down. Shrinks to fit a narrow card (a phone) down to 26px cells,
 * and scrolls sideways past that (a big league on a small phone). */
export function SeedHeatmap({ rows, playoffTeams }: { rows: { name: string; dist: number[] }[]; playoffTeams: number }) {
  const [ref, avail] = useWidth()
  const n = rows[0]?.dist.length ?? 0
  const fits = avail >= 150 + n * 44 + 4
  const labelW = fits ? 150 : 96
  const cell = fits ? 44 : Math.max(26, Math.floor((avail - labelW - 4) / Math.max(1, n)))
  const rowH = Math.max(24, Math.round(cell * 0.66))
  const maxChars = fits ? 20 : 13
  return (
    <div className="overflow-x-auto" ref={ref}>
      {avail > 0 && <svg width={labelW + n * cell + 4} height={22 + rows.length * rowH} role="img" aria-label="Probability of each final seed by team">
        {Array.from({ length: n }, (_, s) => (
          <text key={s} x={labelW + s * cell + cell / 2} y={14} textAnchor="middle" fontSize={11}
            fill="var(--text-secondary)" fontWeight={s < playoffTeams ? 600 : 400}>
            {`#${s + 1}`}
          </text>
        ))}
        <line x1={labelW + playoffTeams * cell + 1} x2={labelW + playoffTeams * cell + 1} y1={18}
          y2={22 + rows.length * rowH} stroke="var(--axis)" strokeWidth={1} />
        {rows.map((r, ri) => (
          <g key={r.name} transform={`translate(0, ${22 + ri * rowH})`}>
            <text x={labelW - 8} y={rowH / 2 + 4} textAnchor="end" fontSize={fits ? 12 : 11} fill="var(--text-primary)">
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
    <g {...tip} className="outline-none">
      <rect x={x + 1} y={1} width={w - 2} height={h - 2} rx={4} fill={fill}
        stroke={p < 0.005 ? 'var(--grid)' : 'none'} strokeWidth={1} />
      {p >= 0.1 && (
        <text x={x + w / 2} y={h / 2 + 4} textAnchor="middle" fontSize={w < 36 ? 10 : 11} fill={ink} className="tabular">
          {w < 36 ? Math.round(p * 100) : pct(p)}{/* narrow cells: the number without "%" */}
        </text>
      )}
    </g>
  )
}

// ---------------------------------------------------------------- win split

/**
 * Two-part 100% bar: share of simulations each player wins. Segments are separated by a
 * 2px surface gap; names and values sit outside the bar in text ink (identity by the dot).
 */
export function WinSplit({ a, b }: {
  a: { name: string; p: number; color: string }
  b: { name: string; p: number; color: string }
}) {
  const tipA = useTipHandlers(<TipRow label={`${a.name} scores more`} value={pct(a.p, 1)} />)
  const tipB = useTipHandlers(<TipRow label={`${b.name} scores more`} value={pct(b.p, 1)} />)
  const wa = Math.max(0.5, Math.min(99.5, a.p * 100))
  return (
    <div>
      <div className="mb-2 flex items-end justify-between gap-4 text-sm">
        <span className="flex min-w-0 flex-col gap-x-2 sm:flex-row sm:items-center">
          <span className="flex min-w-0 items-center gap-2">
            <span className="h-2.5 w-2.5 shrink-0 rounded-full" style={{ background: a.color }} aria-hidden />
            <span className="truncate font-medium">{a.name}</span>
          </span>
          <span className="tabular text-lg font-bold">{pct(a.p)}</span>
        </span>
        <span className="flex min-w-0 flex-col items-end gap-x-2 sm:flex-row-reverse sm:items-center">
          <span className="flex min-w-0 items-center gap-2">
            <span className="truncate font-medium">{b.name}</span>
            <span className="h-2.5 w-2.5 shrink-0 rounded-full" style={{ background: b.color }} aria-hidden />
          </span>
          <span className="tabular text-lg font-bold">{pct(b.p)}</span>
        </span>
      </div>
      <div className="flex h-3 w-full gap-[2px]" role="img"
        aria-label={`${a.name} outscores ${b.name} in ${pct(a.p, 1)} of simulations`}>
        <div {...tipA} className="h-full rounded-l-full outline-none" style={{ width: `${wa}%`, background: a.color }} />
        <div {...tipB} className="h-full flex-1 rounded-r-full outline-none" style={{ background: b.color }} />
      </div>
    </div>
  )
}

// ---------------------------------------------------------------- projections vs results

export const SOURCE_COLOR = { ours: 'var(--series-1)', sleeper: 'var(--series-2)', espn: 'var(--text-tertiary)' }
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
              <line x1={pad.l} x2={width - pad.r} y1={y(t)} y2={y(t)} stroke="var(--grid)" />
              <text x={pad.l - 6} y={y(t) + 3} textAnchor="end" fontSize={10} fill="var(--text-secondary)" className="tabular">{t}</text>
            </g>
          ))}
          {[...SRCS].reverse().map((s) => (
            <path key={s} d={path(rows.map((r, i) => [x(i), y(r[s])]))} fill="none" stroke={SOURCE_COLOR[s]} strokeWidth={2}
              strokeDasharray={SOURCE_DASH[s]} strokeLinejoin="round" />
          ))}
          {rows.map((r, i) => (
            <WeekHit key={r.week} x={x(i) - band / 2} w={band} h={height} label={`W${r.week}`} cx={x(i)}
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
    <g {...handlers} className="outline-none">
      <rect x={x} y={0} width={w} height={h} fill="transparent" />
      <text x={cx} y={h - 6} textAnchor="middle" fontSize={10} fill="var(--text-secondary)">{label}</text>
    </g>
  )
}

/** A season of one player: what he scored (columns) over what we said (dot on an 80% band). */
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
          <line x1={pad.l} x2={width - pad.r} y1={y(t)} y2={y(t)} stroke="var(--grid)" />
          <text x={pad.l - 6} y={y(t) + 3} textAnchor="end" fontSize={10} fill="var(--text-secondary)" className="tabular">{t}</text>
        </g>
      ))}
      {games.map((g, i) => {
        const cx = pad.l + band * (i + 0.5)
        return (
          <g key={g.week}>
            <rect x={cx - bar / 2} y={Math.min(y(g.points), y(0))} width={bar} height={Math.max(1, Math.abs(y(0) - y(g.points)))} rx={2} fill="var(--series-1)" />
            {g.ours != null && g.low != null && g.high != null && <>
              <line x1={cx} x2={cx} y1={y(g.high)} y2={y(g.low)} stroke="var(--series-2)" strokeWidth={2} opacity={0.55} />
              <circle cx={cx} cy={y(g.ours)} r={4} fill="var(--series-2)" stroke="var(--surface-1)" strokeWidth={1.5} />
            </>}
            <WeekHit x={cx - band / 2} w={band} h={height} cx={cx} label={`W${g.week}`}
              tip={<div>
                <div className="mb-1 font-semibold">Week {g.week} {versus(g)}</div>
                <TipRow label="scored" value={pts(g.points)} />
                {g.ours != null && <TipRow label="we projected" value={pts(g.ours)} />}
                {g.low != null && g.high != null && <TipRow label="80% range" value={`${pts(g.low)} – ${pts(g.high)}`} />}
              </div>} />
          </g>
        )
      })}
    </svg>
  )
}
