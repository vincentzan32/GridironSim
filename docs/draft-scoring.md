# Draft scoring fix: plan and progress

Branch `fix/draft-scoring`, PR into `main`.

## Diagnosis (done)
- Bench players only counted if they beat the best non-starter at their position. A backup QB
  did (+8 points); every RB and WR after about round 10 did not, so 120 of 128 picks in rounds
  10-13 were exact ties, broken by ADP. All 32 replayed drafts took a second QB and TE.
- Inputs are current (2027 ADP). 2026 results, age and injuries were not used.

## Plan
1. [ ] New score in `frontend/src/draft.ts`, weights in `frontend/src/draftConfig.json`
2. [ ] Draft page: settings from the league, scoring selector, reasons per pick
3. [ ] Backtest: weekly lineups, old vs new vs ADP, 8 and 12 teams, one command
4. [ ] Tune on 2022-2024, evaluate once on 2025, report 2026 separately
5. [ ] Full tests, review, PR

## Decisions
- No fixed roster rules (no cap on QBs, no "kickers last"). Only the legal-lineup requirement
  is enforced; the rest has to come out of the score.
- League settings come from the connected league. With none, the starting values come from
  the config file and can all be changed on the page.
- Sleeper's old season projections were edited during the season, so they are not used.
