# Draft scoring fix: plan and progress

Branch `fix/draft-scoring`, PR into `main`.

## Diagnosis (done)
- Bench players only counted if they beat the best non-starter at their position. A backup QB
  did (+8 points); every RB and WR after about round 10 did not, so 120 of 128 picks in rounds
  10-13 were exact ties, broken by ADP. All 32 replayed drafts took a second QB and TE.
- Inputs are current (2027 ADP). 2026 results, age and injuries were not used.

## Plan
1. [x] New score in `frontend/src/draft.ts`, weights in `frontend/src/draftConfig.json`
2. [x] Draft page: settings from the league, scoring selector, reasons per pick
3. [x] Backtest: weekly lineups, old vs new vs ADP, 8 and 12 teams, one command
4. [x] Tune on 2022-2024, evaluate once on 2025, report 2026 separately
5. [x] Full tests, review, PR

## Decisions
- No fixed roster rules (no cap on QBs, no "kickers last"). Only the legal-lineup requirement
  is enforced; the rest has to come out of the score.
- League settings come from the connected league. With none, the starting values come from
  the config file and can all be changed on the page.
- Sleeper's old season projections were edited during the season, so they are not used.
- Weights: `wait` 1 beat 0.8 and 0.9, `risk` on beat off, `upside` 1 was slightly best; `bust`
  0 to 0.4 made little difference. All judged on 2022-2024. Missed games last season did
  predict falling short (-27% +/- 11% for a whole season out); age and having no NFL record
  barely did, so their weights are close to zero.
- Tried and dropped: treating free agents as stronger than the best one's projection.
- Tests of the removed rules (one spare QB, kickers last) were replaced, since the rules are gone.

## Result
Full tables: `reports/draft.md`. Points a season against drafting the same seat by ADP
(± is the 95% interval over simulated drafts, not over seasons):

| | 8 teams, new | 8 teams, old | 12 teams, new | 12 teams, old |
|---|---|---|---|---|
| 2022-2024 (tuning) | +74 ± 23 | +1 ± 22 | +60 ± 20 | -29 ± 22 |
| 2025 (held out) | +4 ± 48 | +50 ± 39 | -102 ± 40 | -24 ± 38 |
| 2026 (unfinished) | +14 ± 41 | -75 ± 43 | +3 ± 34 | -82 ± 35 |

The held-out season does not confirm the gain. The weights were left alone after seeing it.

## Sample 8-team drafts (2027 board, ADP in brackets)
| Round | Spot 1 | Spot 4 | Spot 8 |
|---|---|---|---|
| 1 | WR Ja'Marr Chase (3) | WR Jaxon Smith-Njigba (5) | WR Amon-Ra St. Brown (7) |
| 2 | RB Ashton Jeanty (19) | TE Trey McBride (14) | RB James Cook III (10) |
| 3 | TE Trey McBride (14) | WR Nico Collins (20) | WR Christian Watson (29) |
| 4 | WR Tetairoa McMillan (34) | WR Christian Watson (29) | QB Josh Allen (28) |
| 5 | WR Zay Flowers (37) | RB Chase Brown (39) | WR Zay Flowers (37) |
| 6 | QB Joe Burrow (57) | QB Joe Burrow (57) | RB Kyren Williams (47) |
| 7 | WR Luther Burden III (45) | RB Blake Corum (49) | TE Harold Fannin Jr. (70) |
| 8 | RB Tony Pollard (66) | WR Jameson Williams (60) | WR Jameson Williams (60) |
| 9 | WR KC Concepcion Jr. (51) | RB Tony Pollard (66) | RB Tony Pollard (66) |
| 10 | RB David Montgomery (75) | QB Justin Herbert (82) | QB Drake Maye (59) |
| 11 | TE Kyle Pitts Sr. (85) | WR DK Metcalf (79) | WR DK Metcalf (79) |
| 12 | QB Caleb Williams (87) | TE Dalton Kincaid (100) | TE Kyle Pitts Sr. (85) |
| 13 | WR Makai Lemon (91) | WR Makai Lemon (91) | WR Jakobi Meyers (97) |
| 14 | RB Aaron Jones Sr. (112) | RB Kenny Gainwell (110) | RB Aaron Jones Sr. (112) |
| 15 | K Brandon Aubrey (164) | K Brandon Aubrey (164) | DEF New England Patriots (160) |
| 16 | DEF Minnesota Vikings (177) | DEF New England Patriots (160) | K Brandon Aubrey (164) |

## Weaknesses, and what to fix next
1. Projections are only a curve over ADP rank, so the advice can't know a player the market
   has wrong. A clean archive of preseason projections, saved every August from now on, is
   the real fix.
2. Computer drafters use one-quarterback ADP even in superflex leagues. Sleeper has a separate
   ADP for those (`adp_2qb`), but storing it needs a database migration.
3. Current injuries aren't used. Sleeper sends them, but there is no history to test them on.
4. Five seasons is too few to choose between close weights.
