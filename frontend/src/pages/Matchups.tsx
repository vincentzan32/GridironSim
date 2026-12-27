import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { api, type MatchupPlayer, type MatchupSide } from '../api'
import { EmptyState, ErrorBox, Icon, InjuryTag, Loading, NotStarted, PageTitle, PositionBadge, SeasonOver } from '../components/ui'
import { pct, pts, useAsync, versus } from '../hooks'
import { useOwners } from '../owners'

const REFRESH_MS = 60_000

/** This week's games in the league: lineups, live points and win chances. */
export default function Matchups() {
  const [tick, setTick] = useState(0)
  const res = useAsync(() => api.matchups(), [tick])
  const mine = useOwners().data?.my_team_id
  const d = res.data
  const live = d?.live ?? false
  // While NFL games are on, keep up with them (but not from a background tab).
  useEffect(() => {
    if (!live) return
    const t = setInterval(() => !document.hidden && setTick((n) => n + 1), REFRESH_MS)
    return () => clearInterval(t)
  }, [live])

  const isMine = (g: { a: MatchupSide; b: MatchupSide }) => g.a.team_id === mine || g.b.team_id === mine
  // Your game first and open; the rest closest first. You're always on the left.
  const games = [...(d?.not_started ? [] : d?.games ?? [])].sort((x, y) => Number(isMine(y)) - Number(isMine(x)))
    .map((g) => (g.b.team_id === mine ? { a: g.b, b: g.a } : g))
  const guessed = games.some((g) => !g.a.lineup_set || !g.b.lineup_set)
  return (
    <div>
      <PageTitle eyebrow={d?.league} title={d && !d.season_over && !d.not_started ? `Week ${d.week} matchups` : 'Matchups'}
        sub={!d ? 'Simulating this week’s games…' : d.season_over || d.not_started ? undefined : <>
          {d.playoffs ? 'Playoff games. ' : ''}Win chances from 10,000 simulations of the lineups {guessed ? 'we expect' : 'as they’re set'}
          {d.has_live_points && ', counting points already scored'}.
          {live && d.has_live_points && ' Updates by itself.'}
        </>}
        actions={live && (
          <span className="flex items-center gap-2 rounded-full px-3 py-1 text-xs font-bold" style={{ background: 'var(--critical-soft)', color: 'var(--critical)' }}>
            <span className="h-1.5 w-1.5 rounded-full" style={{ background: 'var(--critical)' }} aria-hidden /> NFL games on now
          </span>
        )} />
      {res.error && <ErrorBox error={res.error} />}
      {!d && !res.error && <Loading label="Simulating this week’s games…" rows={8} />}
      {d?.season_over && <SeasonOver />}
      {d?.not_started && <NotStarted />}
      {d && !d.season_over && !d.not_started && games.length === 0 && (
        <EmptyState icon={<Icon.trophy />} title="No games this week">Your league has no matchups in week {d.week}.</EmptyState>
      )}
      <div className="space-y-5">
        {games.map((g, i) => <Game key={`${g.a.team_id}-${g.b.team_id}`} {...g} open={i === 0} />)}
      </div>
    </div>
  )
}

function Game({ a, b, open }: { a: MatchupSide; b: MatchupSide; open: boolean }) {
  const n = Math.max(a.players.length, b.players.length)
  return (
    <section className="card p-5 sm:p-6" aria-label={`${a.name} vs ${b.name}`} data-testid="matchup">
      <div className="grid grid-cols-2 gap-4">
        <Score side={a} />
        <Score side={b} right />
      </div>
      <div className="mt-4 flex h-2.5 gap-0.5 overflow-hidden rounded-full" role="img"
        aria-label={`${a.name} ${pct(a.win_prob)}, ${b.name} ${pct(b.win_prob)}`}>
        <span style={{ width: `${a.win_prob * 100}%`, background: 'var(--series-1)' }} />
        <span style={{ width: `${b.win_prob * 100}%`, background: 'var(--series-2)' }} />
      </div>
      <Swings a={a} b={b} />
      <details className="mt-4" open={open}>
        <summary className="muted cursor-pointer text-sm font-medium">Lineups</summary>
        <ul className="mt-2 divide-y divide-[var(--grid)]">
          {Array.from({ length: n }, (_, i) => (
            <li key={i} className="grid grid-cols-[1fr_auto_1fr] items-center gap-2 py-2 sm:gap-4">
              <Starter p={a.players[i]} />
              <PositionBadge pos={slotLabel(a.players[i]?.slot ?? b.players[i]?.slot)} />
              <Starter p={b.players[i]} right />
            </li>
          ))}
        </ul>
      </details>
    </section>
  )
}

const TOP_SWINGS = 4
const MIN_SWING = 0.05 // less than this between a good and a bad day isn't worth showing

/** The players left whose day matters most, as win chances for the team on the left. */
function Swings({ a, b }: { a: MatchupSide; b: MatchupSide }) {
  const all = [a, b].flatMap((side) => side.players.flatMap((p) => (p.swing ? [{ p, s: p.swing, right: side === b }] : [])))
    .filter(({ s }) => s.good - s.bad >= MIN_SWING)
    .sort((x, y) => (y.s.good - y.s.bad) - (x.s.good - x.s.bad)).slice(0, TOP_SWINGS)
  if (!all.length) return null
  return (
    <div className="mt-5" data-testid="swings">
      <h3 className="text-sm font-semibold">Who swings this game</h3>
      <p className="muted mb-2 text-xs">{a.name}’s chance of winning if the player has a bad day or a good one.</p>
      <ul className="grid gap-x-8 gap-y-2 sm:grid-cols-2">
        {all.map(({ p, s, right }) => (
          <li key={p.player_id} className="flex items-center gap-3 text-sm">
            <span className="h-2 w-2 shrink-0 rounded-full" style={{ background: right ? 'var(--series-2)' : 'var(--series-1)' }} aria-hidden />
            <span className="min-w-0 flex-1 truncate font-medium">{p.name ?? p.player_id}<span className="sr-only"> ({right ? b.name : a.name})</span></span>
            <span className="muted tabular text-xs whitespace-nowrap">
              ≤{s.bad_points.toFixed(0)}: <strong className="text-[var(--text-primary)]">{pct(right ? 1 - s.bad : s.bad)}</strong>
              <span className="mx-1.5">·</span>
              {s.good_points.toFixed(0)}+: <strong className="text-[var(--text-primary)]">{pct(right ? 1 - s.good : s.good)}</strong>
            </span>
          </li>
        ))}
      </ul>
    </div>
  )
}

const slotLabel = (slot: string | undefined) =>
  slot === 'SUPER_FLEX' ? 'SF' : slot?.includes('FLEX') ? 'FLEX' : slot ?? null

function Score({ side, right }: { side: MatchupSide; right?: boolean }) {
  const started = side.players.some((p) => p.points != null) || side.points > 0
  return (
    <div className={`min-w-0 ${right ? 'text-right' : ''}`}>
      <h2 className="truncate font-semibold">{side.name}</h2>
      <p className="tabular mt-1 text-2xl font-bold" style={{ color: right ? 'var(--series-2-ink)' : 'var(--series-1)' }}>
        {pct(side.win_prob)}
      </p>
      <p className="tabular mt-1 text-sm font-medium">
        {started && <>{pts(side.points)} now · </>}{pts(side.projected)} proj
      </p>
      <p className="muted tabular text-xs">likely {pts(side.low)}–{pts(side.high)}</p>
    </div>
  )
}

function status(p: MatchupPlayer): string {
  if (p.left == null) return p.player_id ? 'Not playing' : ''
  if (p.left === 0) return `${p.team} · final`
  if (p.left < 1) return `${p.team} · ${Math.max(1, Math.round(p.left * 60))} min left`
  return p.opponent ? `${p.team} ${versus(p)}` : p.team ?? ''
}

function Starter({ p, right }: { p?: MatchupPlayer; right?: boolean }) {
  if (!p) return <span />
  return (
    <div className={`flex min-w-0 items-center justify-between gap-2 sm:gap-3 ${right ? 'flex-row-reverse text-right' : ''}`}>
      <div className="min-w-0">
        {p.player_id
          ? <Link to={`/player/${p.player_id}`} className="block truncate text-sm font-semibold hover:text-[var(--accent)]">{p.name ?? p.player_id}</Link>
          : <span className="faint text-sm">Empty</span>}
        <span className={`flex items-center gap-1.5 ${right ? 'flex-row-reverse' : ''}`}>
          <span className="faint truncate text-xs">{status(p)}</span>
          {p.left !== 0 && <InjuryTag status={p.injury} />}
        </span>
      </div>
      <div className={`tabular shrink-0 ${right ? 'text-left' : 'text-right'}`}>
        <span className="block text-sm font-bold">{pts(p.points ?? p.projected)}</span>
        <span className="faint block text-xs">{p.points == null ? 'proj' : p.left ? `${pts(p.projected)} proj` : ''}</span>
      </div>
    </div>
  )
}
