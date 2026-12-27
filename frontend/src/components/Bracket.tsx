import type { BracketGame, TeamOdds } from '../api'
import { pct, pts } from '../hooks'

const roundName = (left: number) => ['Final', 'Semifinals', 'Quarterfinals'][left] ?? `Round of ${2 ** (left + 1)}`

/** The fantasy playoff bracket: finished rounds with scores, this round with win chances. */
export function Bracket({ games, teams, week }: { games: BracketGame[]; teams: TeamOdds[]; week: number }) {
  const name = (id: string | null) => teams.find((t) => t.team_id === id)?.name
  const last = Math.max(...games.map((g) => g.round))
  const byRound = Array.from({ length: last }, (_, i) => games.filter((g) => g.round === i + 1))
  return (
    <div className="grid gap-4 md:grid-flow-col md:auto-cols-fr">
      {byRound.map((round, i) => {
        const weeks = round[0].weeks
        const live = weeks.includes(week)
        return (
          <section key={i} aria-label={roundName(last - i - 1)} className="flex min-w-0 flex-col gap-3">
            <div className="flex items-center gap-2">
              <h3 className="text-sm font-semibold">{roundName(last - i - 1)}</h3>
              <span className="muted text-xs">week {weeks.join('–')}</span>
              {live && <span className="tag tag-strong">Now</span>}
            </div>
            <div className="flex flex-1 flex-col justify-around gap-3">
              {round.map((g, k) => (
                <div key={k} className="divide-y divide-[var(--border)] rounded-xl border" style={{ borderColor: 'var(--border)' }} data-testid="bracket-game">
                  <Side name={name(g.team_a)} p={g.p_a} score={g.score_a} final={g.final} />
                  <Side name={name(g.team_b)} p={g.p_a == null ? null : 1 - g.p_a} score={g.score_b} final={g.final} />
                </div>
              ))}
            </div>
          </section>
        )
      })}
    </div>
  )
}

function Side({ name, p, score, final }: { name?: string; p: number | null; score: number | null; final: boolean }) {
  const won = final && p === 1
  const lost = final && p === 0
  return (
    <div className="flex items-center justify-between gap-3 px-3 py-2 text-sm">
      <span className={`truncate ${won ? 'font-bold' : 'font-medium'} ${name && !lost ? '' : 'muted'}`}>{name ?? 'To be decided'}</span>
      <span className={`tabular shrink-0 font-semibold ${lost ? 'muted' : ''}`}>{final && score != null ? pts(score) : p != null ? pct(p) : ''}</span>
    </div>
  )
}
