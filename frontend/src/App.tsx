import { useEffect, useRef, useState } from 'react'
import { Link, NavLink, Route, Routes, useLocation } from 'react-router-dom'
import { api } from './api'
import { LeagueSwitcher } from './components/LeagueSwitcher'
import { PageGuard } from './components/PageGuard'
import { TooltipProvider } from './components/Tooltip'
import { EmptyState, Icon, Logo, ThemeToggle } from './components/ui'
import { useAsync } from './hooks'
import { useLeague } from './league'
import Accuracy from './pages/Accuracy'
import Advisor from './pages/Advisor'
import Draft from './pages/Draft'
import Matchups from './pages/Matchups'
import Player from './pages/Player'
import Playoffs from './pages/Playoffs'
import Rankings from './pages/Rankings'
import Review from './pages/Review'
import StartSit from './pages/StartSit'
import Trade from './pages/Trade'

const NAV = [
  ['/', 'Projections'],
  ['/matchups', 'Matchups'],
  ['/player', 'Players'],
  ['/start-sit', 'Start / Sit'],
  ['/trade', 'Trade'],
  ['/playoffs', 'Playoffs'],
  ['/advisor', 'Advisor'],
  ['/draft', 'Draft'],
  ['/accuracy', 'Accuracy'],
] as const

const linkClass = (isActive: boolean) => isActive
  ? 'bg-[var(--accent-soft)] text-[var(--accent-ink)]'
  : 'text-[var(--text-secondary)] hover:bg-[var(--hover)] hover:text-[var(--text-primary)]'

export default function App() {
  const meta = useAsync(() => api.meta(), [])
  const lg = useLeague()
  const { pathname } = useLocation()
  return (
    <TooltipProvider>
      <header className="sticky top-0 z-40 border-b backdrop-blur-xl"
        style={{ borderColor: 'var(--border)', background: 'color-mix(in srgb, var(--page) 78%, transparent)' }}>
        <MenuBar>
          <NavLink to="/" aria-label="GridironSim home" className="mr-3 flex shrink-0 items-center gap-2.5">
            <Logo />
            <span className="hidden text-[15px] font-bold tracking-tight sm:inline">GridironSim</span>
          </NavLink>
          {/* The full row of pages from 1024px up; smaller screens get the menu button. */}
          <nav aria-label="Pages" className="hidden flex-1 lg:flex xl:gap-0.5">
            {NAV.map(([to, label]) => (
              <NavLink key={to} to={to} end={to === '/'}
                className={({ isActive }) => `whitespace-nowrap rounded-lg px-1.5 py-1.5 xl:px-2 text-sm font-medium transition-colors ${linkClass(isActive)}`}>
                {label}
              </NavLink>
            ))}
          </nav>
          <div className="flex-1 lg:hidden" />
          <LeagueSwitcher siteLeague={meta.data?.default_league} />
          {meta.data && (
            <span className="hidden shrink-0 items-center gap-2 whitespace-nowrap rounded-full border px-3 py-1 text-xs font-medium xl:inline-flex"
              style={{ borderColor: 'var(--border)' }} title={`${meta.data.season} season, model ${meta.data.model_version}, updated ${meta.data.projections_updated}`}>
              <span className="h-1.5 w-1.5 rounded-full" style={{ background: 'var(--good)' }} aria-hidden />
              Week {meta.data.next_week}
            </span>
          )}
          <ThemeToggle />
        </MenuBar>
      </header>
      <main className="mx-auto max-w-6xl px-4 pt-6 pb-16 sm:pt-8">
        {/* A new league or scoring format remounts the pages, so they refetch for it. */}
        <div className="fade-up" key={`${lg.league?.key ?? 'site'}|${lg.scoring}`}>
          <PageGuard page={pathname}>
          <Routes>
            <Route path="/" element={<Rankings />} />
            <Route path="/matchups" element={<Matchups />} />
            <Route path="/player" element={<Player />} />
            <Route path="/player/:id" element={<Player />} />
            <Route path="/start-sit" element={<StartSit />} />
            <Route path="/trade" element={<Trade />} />
            <Route path="/playoffs" element={<Playoffs />} />
            <Route path="/playoffs/review" element={<Review />} />
            <Route path="/advisor" element={<Advisor />} />
            <Route path="/draft" element={<Draft />} />
            <Route path="/accuracy" element={<Accuracy />} />
            <Route path="*" element={<NotFound />} />
          </Routes>
          </PageGuard>
        </div>
      </main>
      <footer className="faint mx-auto max-w-6xl border-t px-4 py-6 text-xs" style={{ borderColor: 'var(--border)' }}>
        Projections average our own model (trained on NFL data since 2018, from nflverse), Sleeper and ESPN. Odds from 10,000 Monte Carlo simulations.
        {meta.data && <> Model {meta.data.model_version}.</>}
      </footer>
    </TooltipProvider>
  )
}

function NotFound() {
  return (
    <EmptyState icon={<Icon.alert />} title="There's no page here">
      The address may be mistyped or out of date. <Link to="/" className="font-semibold underline">Go to projections</Link>
    </EmptyState>
  )
}

/**
 * The header row, plus (below 1024px) a menu button that opens the list of pages under it.
 * The menu closes when a page is picked, on Escape, or on a tap outside the header.
 */
function MenuBar({ children }: { children: React.ReactNode }) {
  const [open, setOpen] = useState(false)
  const ref = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (!open) return
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && setOpen(false)
    const onDown = (e: PointerEvent) => {
      if (!ref.current?.contains(e.target as Node)) setOpen(false)
    }
    document.addEventListener('keydown', onKey)
    document.addEventListener('pointerdown', onDown)
    return () => {
      document.removeEventListener('keydown', onKey)
      document.removeEventListener('pointerdown', onDown)
    }
  }, [open])
  return (
    <div ref={ref}>
      <div className="mx-auto flex max-w-6xl items-center gap-2 px-4 py-2.5">
        {children}
        <button type="button" onClick={() => setOpen((o) => !o)}
          className="muted flex h-9 w-9 shrink-0 items-center justify-center rounded-lg transition-colors hover:bg-[var(--hover)] hover:text-[var(--text-primary)] lg:hidden"
          aria-label="Menu" aria-expanded={open} aria-controls="page-menu">
          {open ? <Icon.x /> : <Icon.menu />}
        </button>
      </div>
      {open && (
        <nav id="page-menu" aria-label="Pages" className="border-t lg:hidden" style={{ borderColor: 'var(--border)' }}>
          <div className="mx-auto grid max-w-6xl grid-cols-2 gap-1 px-4 py-3 sm:grid-cols-3">
            {NAV.map(([to, label]) => (
              <NavLink key={to} to={to} end={to === '/'} onClick={() => setOpen(false)}
                className={({ isActive }) => `rounded-lg px-3 py-3 text-[15px] font-medium transition-colors ${linkClass(isActive)}`}>
                {label}
              </NavLink>
            ))}
          </div>
        </nav>
      )}
    </div>
  )
}
