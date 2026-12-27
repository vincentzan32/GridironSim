import { useEffect, useRef, useState } from 'react'
import { Link, NavLink, Route, Routes, useLocation, useNavigationType } from 'react-router-dom'
import { api } from './api'
import pages from './pages.json'
import { LeagueSwitcher } from './components/LeagueSwitcher'
import { PageGuard } from './components/PageGuard'
import { TooltipProvider } from './components/Tooltip'
import { EmptyState, Icon, Logo, PageTitle } from './components/ui'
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

// The tabs, underlined when active, with the first one on the page's left edge.
const tabClass = (isActive: boolean) => `border-b-2 py-2.5 text-sm font-semibold whitespace-nowrap transition-colors ${isActive
  ? 'border-[var(--primary)] text-[var(--primary)]' : 'border-transparent text-[var(--muted)] hover:text-[var(--text)]'}`

/** Start each page at its top. Back and forward keep the browser's own position. */
function useScrollToTop(pathname: string) {
  const how = useNavigationType()
  useEffect(() => {
    if (how !== 'POP') window.scrollTo(0, 0)
  }, [pathname, how])
}

export default function App() {
  const meta = useAsync(() => api.meta(), [])
  const lg = useLeague()
  const { pathname } = useLocation()
  useScrollToTop(pathname)
  return (
    <TooltipProvider>
      <header className="sticky top-0 z-40 border-b" style={{ borderColor: 'var(--border)', background: 'var(--bg)' }}>
        <MenuBar>
          <NavLink to="/" aria-label="GridironSim home" className="flex shrink-0 items-center gap-2.5">
            <Logo />
            <span className="hidden text-base font-bold tracking-tight min-[420px]:inline">GridironSim</span>
          </NavLink>
          <div className="flex-1" />
          {meta.data && (
            <span className="muted hidden shrink-0 text-xs whitespace-nowrap sm:inline"
              title={`${meta.data.season} season, model ${meta.data.model_version}, updated ${meta.data.projections_updated}`}>
              Week {meta.data.next_week}
            </span>
          )}
          <LeagueSwitcher siteLeague={meta.data?.default_league} />
        </MenuBar>
        {/* The full row of pages from 1024px up; smaller screens get the menu button. */}
        <nav aria-label="Pages" className="mx-auto hidden max-w-6xl justify-between px-4 lg:flex">
          {pages.map(({ path, label }) => (
            <NavLink key={path} to={path} end={path === '/'} className={({ isActive }) => tabClass(isActive)}>{label}</NavLink>
          ))}
        </nav>
      </header>
      {/* At least a screen tall, so the footer never jumps while a page loads. */}
      <main className="mx-auto min-h-svh max-w-6xl px-4 pt-6 pb-16 sm:pt-8">
        {/* A new league or scoring format remounts the pages, so they refetch for it. */}
        <div className="fade-in" key={`${lg.league?.key ?? 'site'}|${lg.scoring}`}>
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
      <footer className="muted mx-auto max-w-6xl px-4 text-xs"><div className="border-t py-6" style={{ borderColor: 'var(--border)' }}>
        Projections average our own model (trained on NFL data since 2018, from nflverse), Sleeper and ESPN. Odds from 10,000 Monte Carlo simulations.
        {meta.data && <> Model <code>{meta.data.model_version}</code>.</>}
      </div></footer>
    </TooltipProvider>
  )
}

function NotFound() {
  return (
    <><PageTitle title="Page not found" />
    <EmptyState icon={<Icon.alert />} title="There's no page here">
      The address may be mistyped or out of date. <Link to="/" className="link">Go to projections</Link>
    </EmptyState></>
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
      <div className="mx-auto flex max-w-6xl items-center gap-4 px-4 py-2.5">
        {children}
        <button type="button" onClick={() => setOpen((o) => !o)}
          className="muted flex h-9 w-9 shrink-0 items-center justify-center rounded-lg transition-colors hover:bg-[var(--hover)] hover:text-[var(--text)] lg:hidden"
          aria-label="Menu" aria-expanded={open} aria-controls="page-menu">
          {open ? <Icon.x /> : <Icon.menu />}
        </button>
      </div>
      {open && (
        <nav id="page-menu" aria-label="Pages" className="border-t lg:hidden" style={{ borderColor: 'var(--border)' }}>
          <div className="mx-auto grid max-w-6xl grid-cols-2 gap-1 px-4 py-3 sm:grid-cols-3">
            {pages.map(({ path, label }) => (
              <NavLink key={path} to={path} end={path === '/'} onClick={() => setOpen(false)}
                className={({ isActive }) => `rounded-lg px-3 py-3 text-[15px] font-semibold ${isActive
                  ? 'bg-[var(--primary-soft)] text-[var(--primary)]' : 'text-[var(--muted)] hover:bg-[var(--hover)] hover:text-[var(--text)]'}`}>
                {label}
              </NavLink>
            ))}
          </div>
        </nav>
      )}
    </div>
  )
}
