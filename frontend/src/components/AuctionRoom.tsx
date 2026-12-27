import { useMemo, useState } from 'react'
import type { DraftBoardPlayer } from '../api'
import { auctionState, type Price, type Sale } from '../auction'
import type { DraftConfig } from '../draft'
import { pct } from '../hooks'
import { MyTeam } from './DraftTeam'
import { PositionBadge, Segmented, StatTile } from './ui'

const FILTERS = ['All', 'QB', 'RB', 'WR', 'TE', 'K', 'DEF'] as const
const BARGAIN = 3 // dollars between worth and going rate before we point it out

/** An auction in progress: fair prices for your league, kept up to date with what's been spent. */
export function AuctionRoom({ players, config, budget, sales, onSales, onNew }: {
  players: DraftBoardPlayer[]; config: DraftConfig; budget: number; sales: Sale[]
  onSales: (s: Sale[]) => void; onNew: () => void
}) {
  const s = useMemo(() => auctionState(players, config, budget, sales), [players, config, budget, sales])
  const byId = useMemo(() => new Map(players.map((p) => [p.player_id, p])), [players])
  const [picked, setPicked] = useState<string | null>(null)
  const up = s.prices.find((p) => p.player.player_id === picked)
  const roster = sales.filter((x) => x.mine).flatMap((x) => byId.get(x.id) ?? [])
  // Draft position comes from one-quarterback drafts, so it says little about prices where two can start.
  const twoQb = (config.slots.SUPER_FLEX ?? 0) > 0 || (config.slots.QB ?? 0) > 1
  const sell = (price: number, mine: boolean) => {
    if (!up) return
    onSales([...sales, { id: up.player.player_id, price, mine }])
    setPicked(null)
  }
  return (
    <div className="space-y-5">
      <div className="card pad" data-testid="auction-status">
        <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
          <StatTile label="Money left" value={`$${s.money}`} sub={`of $${budget}`} />
          <StatTile label="Max bid" value={`$${s.maxBid}`} sub="keeps $1 for each other spot" />
          <StatTile label="Spots to fill" value={s.spots} />
          <StatTile label="Room prices" value={Math.abs(s.inflation) < 0.005 ? 'Normal' : `${s.inflation > 0 ? '+' : '−'}${pct(Math.abs(s.inflation))}`}
            sub={s.inflation > 0.005 ? 'players left cost more' : s.inflation < -0.005 ? 'players left cost less' : 'nothing over- or underpaid'} />
        </div>
        <div className="mt-4 flex flex-wrap justify-end gap-2">
          <button className="btn-quiet" disabled={!sales.length} onClick={() => onSales(sales.slice(0, -1))}>Undo</button>
          <button className="btn-quiet" onClick={onNew}>New draft</button>
        </div>
      </div>

      {up && <OnTheBlock key={up.player.player_id} p={up} maxBid={s.maxBid} showGoing={!twoQb} onSell={sell} onCancel={() => setPicked(null)} />}

      <div className="grid grid-cols-1 items-start gap-5 lg:grid-cols-5">
        <div className="min-w-0 lg:col-span-3"><PriceList prices={s.prices} showGoing={!twoQb} onPick={setPicked} /></div>
        <div className="space-y-5 lg:col-span-2">
          <MyTeam roster={roster} c={config} />
          {sales.length > 0 && (
            <section className="card pad" aria-label="Sold">
              <h2 className="mb-3 font-semibold">Sold</h2>
              <ul className="max-h-72 space-y-1.5 overflow-y-auto text-sm" tabIndex={0} aria-label="Players sold">
                {[...sales].reverse().map((x) => (
                  <li key={x.id} className="flex items-center gap-3">
                    <span className="truncate">{byId.get(x.id)?.name}</span>
                    {x.mine && <span className="tag tag-strong">You</span>}
                    <span className="tabular ml-auto font-semibold">${x.price}</span>
                  </li>
                ))}
              </ul>
            </section>
          )}
        </div>
      </div>
      <p className="hang-quote muted text-xs">
        “Worth” is what he’s worth to your team now: his projected points above someone you could get for $1, as a share of the money
        in the room, and less if he’d sit on your bench.
        {twoQb ? ' There’s no going rate here: we only have draft positions from leagues that start one quarterback.'
          : ' “Going” is our guess at what the room will pay, from where he’s usually drafted. On past boards it was within $3 of ESPN’s suggested prices on average.'}
      </p>
    </div>
  )
}

/** The player being bid on: how high to go, and what he sold for. */
function OnTheBlock({ p, maxBid, showGoing, onSell, onCancel }: {
  p: Price; maxBid: number; showGoing: boolean; onSell: (price: number, mine: boolean) => void; onCancel: () => void
}) {
  const [text, setText] = useState(String(showGoing ? p.going : p.worth || 1))
  const price = /^\d+$/.test(text) ? Number(text) : 0
  return (
    <section className="card pad" aria-label="On the block" data-testid="on-the-block" style={{ borderColor: 'var(--text)' }}>
      <div className="flex flex-wrap items-center gap-x-6 gap-y-4">
        <div className="min-w-48 flex-1">
          <div className="flex items-center gap-2"><PositionBadge pos={p.player.position} /><h2 className="truncate font-semibold">{p.player.name}</h2></div>
          <p className="muted mt-1 text-sm">
            {p.worth > 0 ? <>Bid up to <strong className="text-[var(--text)]">${p.worth}</strong></> : 'Your roster doesn’t need him'}
            {showGoing && <>, likely to go for about ${p.going}</>}.{p.worth > 0 && !p.fills && ' He’d be a backup for you.'}
          </p>
        </div>
        <label className="text-sm"><span className="muted mb-1 block text-xs font-medium">Sold for $</span>
          <input className="input w-24" inputMode="numeric" value={text} onChange={(e) => setText(e.target.value.trim())} /></label>
        <div className="flex flex-wrap gap-2 self-end">
          <button className="btn" disabled={price < 1 || price > maxBid} onClick={() => onSell(price, true)}>I got him</button>
          <button className="btn-quiet" disabled={price < 1} onClick={() => onSell(price, false)}>Someone else did</button>
          <button className="btn-quiet" onClick={onCancel}>Cancel</button>
        </div>
      </div>
      {(price < 1 || price > maxBid) && <p className="mt-3 text-sm" role="alert">{price < 1
        ? <><strong>Not a price.</strong> Enter a whole number of dollars, at least 1.</>
        : <><strong>Over your max bid.</strong> You can spend ${maxBid} at most and still fill your roster. Someone else can still have paid this.</>}</p>}
    </section>
  )
}

function PriceList({ prices, showGoing, onPick }: { prices: Price[]; showGoing: boolean; onPick: (id: string) => void }) {
  const [pos, setPos] = useState<(typeof FILTERS)[number]>('All')
  const [q, setQ] = useState('')
  const clean = (x: string) => x.toLowerCase().replace(/[^a-z0-9]/g, '')
  const list = prices.filter((p) => (pos === 'All' || p.player.position === pos) && clean(p.player.name).includes(clean(q)))
  return (
    <section className="card overflow-hidden" aria-label="Prices">
      <div className="space-y-3 pt-5 pb-4 pad-x">
        <input className="input w-full" placeholder="Find a player…" aria-label="Find a player" value={q} onChange={(e) => setQ(e.target.value)} />
        <div><Segmented label="Position" options={FILTERS} value={pos} onChange={setPos} /></div>
      </div>
      <div className="inset-focus max-h-[560px] overflow-y-auto" tabIndex={0} aria-label="Player prices">
        <table className="data-table edge">
          <thead><tr>
            <th className="py-2.5 pr-2">Player</th><th className="hidden px-2 text-right sm:table-cell">Proj</th>
            {showGoing && <th className="px-2 text-right">Going</th>}<th className="px-2 text-right">Worth</th>
            <th className="pl-2"><span className="sr-only">Bid</span></th>
          </tr></thead>
          <tbody>
            {list.slice(0, 100).map((p) => (
              <tr key={p.player.player_id}>
                <td className="w-full max-w-0 py-2 pr-2"><span className="flex items-center gap-2"><PositionBadge pos={p.player.position} />
                  <span className="min-w-0"><span className="block truncate font-medium">{p.player.name}</span>
                    <span className="muted text-xs">{p.player.team ?? 'No team'}{!p.fills && ' · backup'}</span></span></span></td>
                <td className="muted tabular hidden px-2 text-right sm:table-cell">{Math.round(p.player.points)}</td>
                {showGoing && <td className="muted tabular px-2 text-right">${p.going}</td>}
                <td className="tabular px-2 text-right font-bold" style={showGoing && p.worth - p.going >= BARGAIN ? { color: 'var(--over)' } : undefined}>{showGoing && p.worth - p.going >= BARGAIN && '▲ '}${p.worth}</td>
                <td className="py-1.5 pl-2 text-right">
                  <button className="btn-quiet btn-sm"
                    aria-label={`Bid on ${p.player.name}`} onClick={() => { onPick(p.player.player_id); setQ(''); window.scrollTo({ top: 0, behavior: 'smooth' }) }}>Bid</button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        {!list.length && <p className="muted py-4 text-sm pad-x">No players match.</p>}
      </div>
    </section>
  )
}
