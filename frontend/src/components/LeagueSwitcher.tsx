import { useEffect, useId, useRef, useState, type ReactNode } from 'react'
import { createPortal } from 'react-dom'
import { api, type ConnectLeague, type Owners, type SleeperLeagues } from '../api'
import { parseLeagueInput, platformName, scoringLabel, useLeague, type SavedLeague } from '../league'
import { ErrorBox, Icon, Segmented } from './ui'

/** Header button showing the active league; opens the switch / connect dialog. */
export function LeagueSwitcher({ siteLeague }: { siteLeague: string | null | undefined }) {
  const lg = useLeague()
  const [open, setOpen] = useState(false)
  const label = lg.ownersError ? 'League didn’t load' : lg.name ?? (lg.ownersLoading ? 'Loading league…' : 'Connect a league')
  // "2026 Fantasy Full PPR" already says its format.
  const fmt = scoringLabel(lg.scoring)
  const showFmt = !!lg.name && !lg.name.toLowerCase().includes(fmt.toLowerCase())
  return (
    <>
      <button type="button" onClick={() => setOpen(true)} data-testid="league-switcher"
        className="flex w-44 min-w-0 shrink-0 items-center justify-between gap-2 rounded-full border px-3.5 py-1.5 text-xs font-semibold transition-colors hover:bg-[var(--hover)] sm:w-60"
        style={{ borderColor: lg.ownersError ? 'var(--danger)' : 'var(--border)' }}
        title={lg.ownersError ? `This league didn't load: ${lg.ownersError.message}` : 'Switch or connect a league'}>
        <span className="min-w-0 flex-1 truncate text-left">{label}</span>
        {showFmt && <span className="muted hidden whitespace-nowrap sm:inline">{fmt}</span>}
        <svg width={12} height={12} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={2.5} className="shrink-0" aria-hidden>
          <path d="m6 9 6 6 6-6" />
        </svg>
      </button>
      {/* Portal: the header's backdrop blur would otherwise contain the fixed overlay. */}
      {open && createPortal(<LeagueDialog siteLeague={siteLeague} onClose={() => setOpen(false)} />, document.body)}
    </>
  )
}

function LeagueDialog({ siteLeague, onClose }: { siteLeague: string | null | undefined; onClose: () => void }) {
  const lg = useLeague()
  const titleId = useId()
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && onClose()
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [onClose])

  const choose = (l: SavedLeague) => {
    lg.connect(l)
    onClose()
  }
  const others = lg.recent.filter((r) => r.key !== lg.league?.key)
  const onSite = !lg.league
  const showSite = !onSite && !!siteLeague
  // Offer the demo unless it's what you're on (as a connected league or as the site's own).
  const showDemo = (lg.league?.key ?? siteLeague) !== 'demo' && !others.some((r) => r.key === 'demo')

  return (
    <div className="fixed inset-0 z-50 flex items-start justify-center overflow-y-auto p-4 pt-[8vh] fade-in" style={{ background: 'color-mix(in srgb, var(--bg) 80%, transparent)' }}
      onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div role="dialog" aria-modal="true" aria-labelledby={titleId}
        className="card modal pad w-full max-w-lg">
        <div className="mb-4 flex items-start justify-between gap-3">
          <h2 id={titleId} className="text-lg font-bold tracking-tight">Your league</h2>
          <button type="button" onClick={onClose} aria-label="Close" className="muted rounded-md p-1 hover:bg-[var(--hover)]">
            <Icon.x />
          </button>
        </div>

        {lg.owners ? (
          <div className="mb-5 space-y-3">
            <div>
              <div className="font-semibold" data-testid="current-league">{lg.owners.league}</div>
              <div className="muted text-xs">
                {platformName(lg.owners.platform)} · {scoringLabel(lg.owners.scoring_format)} projections
                {onSite ? ' · this site\'s league' : ''}
              </div>
            </div>
            <TeamSelect owners={lg.owners} value={lg.myTeamId} onChange={(id) => lg.setMyTeam(id)} label="Your team" />
          </div>
        ) : lg.ownersError ? (
          <div className="mb-5"><ErrorBox error={lg.ownersError} /></div>
        ) : null}

        {(others.length > 0 || showSite || showDemo) && (
          <Block title="Switch league">
            <ul className="space-y-1.5">
              {showSite && (
                <Row label="This site's league" sub="The league this app was set up for"
                  action={<button type="button" className="btn btn-sm" onClick={() => { lg.useSiteLeague(); onClose() }}>Switch</button>} />
              )}
              {others.map((r) => (
                <Row key={r.key} label={r.name} sub={`${platformName(r.platform)} · ${scoringLabel(r.scoring)}`}
                  action={<>
                    <button type="button" className="btn btn-sm" onClick={() => choose(r)}>Switch</button>
                    <button type="button" className="muted rounded-md p-1 hover:bg-[var(--hover)]" aria-label={`Forget ${r.name}`}
                      onClick={() => lg.forget(r.key)}><Icon.x /></button>
                  </>} />
              ))}
              {showDemo && (
                <Row label="Demo league" sub="A sample 8-team league, to look around"
                  action={<button type="button" className="btn btn-sm" onClick={() => choose(
                    { key: 'demo', name: 'Demo League', platform: 'demo', scoring: 'ppr', myTeamId: '1' })}>Try it</button>} />
              )}
            </ul>
          </Block>
        )}

        <ConnectForm onConnect={choose} />
      </div>
    </div>
  )
}

function Block({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="mb-5">
      <h3 className="eyebrow mb-2">{title}</h3>
      {children}
    </section>
  )
}

function Row({ label, sub, action }: { label: ReactNode; sub?: ReactNode; action: ReactNode }) {
  return (
    <li className="flex items-center gap-3 rounded-lg border px-3 py-2" style={{ borderColor: 'var(--border)' }}>
      <div className="min-w-0 flex-1">
        <div className="truncate text-sm font-medium">{label}</div>
        {sub && <div className="muted truncate text-xs">{sub}</div>}
      </div>
      <div className="flex shrink-0 items-center gap-1">{action}</div>
    </li>
  )
}

function TeamSelect({ owners, value, onChange, label }: {
  owners: Owners; value: string | null; onChange: (teamId: string) => void; label: string
}) {
  return (
    <label className="flex items-center gap-3 text-sm">
      <span className="muted shrink-0">{label}</span>
      <select className="input min-w-0 flex-1 font-medium" value={value ?? ''} aria-label={label}
        onChange={(e) => onChange(e.target.value)}>
        <option value="">I'm not in this league</option>
        {owners.teams.map((t) => (
          <option key={t.team_id} value={t.team_id}>{t.name}{t.owner && t.owner !== t.name ? ` (${t.owner})` : ''}</option>
        ))}
      </select>
    </label>
  )
}

type Platform = 'Sleeper' | 'ESPN'

/** Sleeper: a username (lists their leagues) or a league ID / link. ESPN: a public league's
 * ID or link. The league is loaded once to confirm it works and to pick your team. */
function ConnectForm({ onConnect }: { onConnect: (l: SavedLeague) => void }) {
  const [platform, setPlatform] = useState<Platform>('Sleeper')
  const [text, setText] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<Error | null>(null)
  const [found, setFound] = useState<SleeperLeagues | null>(null)
  const [preview, setPreview] = useState<{ owners: Owners; team: string } | null>(null)
  const input = useRef<HTMLInputElement>(null)
  useEffect(() => input.current?.focus(), [platform])

  const reset = () => {
    setError(null)
    setFound(null)
    setPreview(null)
  }
  const run = async (fn: () => Promise<void>) => {
    setBusy(true)
    setError(null)
    try {
      await fn()
    } catch (e) {
      setError(e as Error)
    } finally {
      setBusy(false)
    }
  }
  const load = (key: string, userId?: string) => run(async () => {
    const owners = await api.owners(key)
    const mine = userId ? owners.teams.find((t) => t.owner_id === userId)?.team_id : undefined
    setPreview({ owners, team: mine ?? '' })
  })
  const find = () => {
    reset()
    const p = parseLeagueInput(platform === 'Sleeper' ? 'sleeper' : 'espn', text)
    if (p.kind === 'error') return setError(new Error(p.message))
    if (p.kind === 'league') return load(p.key)
    return run(async () => {
      const res = await api.sleeperLeagues(p.username)
      if (res.leagues.length === 0) throw new Error(`${res.user.display_name} has no NFL leagues for ${res.season}.`)
      setFound(res)
    })
  }

  return (
    <Block title="Connect a league">
      <div className="mb-3 flex items-center gap-3">
        <Segmented options={['Sleeper', 'ESPN'] as const} value={platform} label="Platform"
          onChange={(v) => { setPlatform(v); setText(''); reset() }} />
      </div>
      <form className="flex gap-2" onSubmit={(e) => { e.preventDefault(); find() }}>
        <input ref={input} className="input min-w-0 flex-1" value={text} onChange={(e) => setText(e.target.value)}
          maxLength={200} aria-label={platform === 'Sleeper' ? 'Sleeper username or league ID' : 'ESPN league ID'}
          placeholder={platform === 'Sleeper' ? 'Sleeper username, league ID or link' : 'ESPN league ID or link'} />
        <button className="btn" disabled={busy || !text.trim()}>{busy ? 'Looking…' : 'Find'}</button>
      </form>
      <p className="muted mt-2 text-xs">
        {platform === 'Sleeper'
          ? 'Sleeper leagues are public, so no login is needed.'
          : 'Public ESPN leagues only (League settings → make viewable to public). Private leagues can\'t be read without the owner\'s login cookies, which this site never asks for.'}
      </p>

      {error && <div className="mt-3"><ErrorBox error={error} /></div>}

      {found && !preview && (
        <ul className="mt-3 space-y-1.5" aria-label="Your leagues">
          {found.leagues.map((l: ConnectLeague) => (
            <Row key={l.key} label={l.name} sub={`${l.teams} teams · ${scoringLabel(l.scoring_format)} · ${l.season}`}
              action={<button type="button" className="btn btn-sm" disabled={busy}
                onClick={() => load(l.key, found.user.user_id)}>Choose</button>} />
          ))}
        </ul>
      )}

      {preview && (
        <div className="mt-3 space-y-3 rounded-lg border p-3" style={{ borderColor: 'var(--border)' }} data-testid="league-preview">
          <div>
            <div className="font-semibold">{preview.owners.league}</div>
            <div className="muted text-xs">
              {platformName(preview.owners.platform)} · {preview.owners.teams.length} teams ·{' '}
              {scoringLabel(preview.owners.scoring_format)} projections
            </div>
          </div>
          <TeamSelect owners={preview.owners} value={preview.team} label="Which team is yours?"
            onChange={(team) => setPreview({ ...preview, team })} />
          <button type="button" className="btn w-full" onClick={() => onConnect({
            key: preview.owners.key, name: preview.owners.league, platform: preview.owners.platform,
            scoring: preview.owners.scoring_format, myTeamId: preview.team || null,
          })}>Use this league</button>
        </div>
      )}
    </Block>
  )
}
