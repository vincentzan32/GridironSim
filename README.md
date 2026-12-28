# GridironSim

ML-powered fantasy football projections with Monte Carlo start/sit, trade, and playoff-odds
simulation. Built for an 8-team full-PPR Sleeper league, and anyone can connect their own
Sleeper or public ESPN league from the browser, with full-PPR, half-PPR, standard or custom
scoring (6-point passing TDs, TE premium, points per carry).
League shape comes from the platform: any number of teams, any playoff size, lineup slots
(superflex, extra flexes, K/DEF), one- or two-week playoff rounds, re-seeding, divisions, best ball
and median scoring.

**Live app:** https://gridironsim.vercel.app

![Weekly projections](docs/screenshots/rankings.png)

## What it does

- **Projects every player's weekly fantasy points**, kickers and team defenses included, by
  averaging our own LightGBM model (trained on 2018–2025 NFL data) with Sleeper's and ESPN's
  projections, with a **calibrated range** for each. The average is more accurate than either
  site ([numbers below](#compared-with-sleeper-and-espn)).
- **Matchups:** this week's games in your league, side by side, with live points and each
  team's chance to win. Points already scored count, and players still on the field are
  projected for the time left on the clock. It also lists the players who swing each game:
  the win chance if they have a bad day or a good one.
- **Player pages:** season stats and a game log, with what we, Sleeper and ESPN projected
  next to what the player scored.
- **Accuracy page:** this season's error for all three sources, by position and by week.
- **Draft room:** a mock draft against computer teams, or a companion for your real draft.
  Each pick's advice comes from simulating the rest of the draft in your browser. The board
  is rebuilt from each new season's draft positions, so it carries on year after year.
  Paste a Sleeper draft's link and every pick fills in by itself. For auctions it prices
  every player for your league and updates as the money in the room runs down.
- **Start/sit:** the probability that player A outscores player B, from 10,000 simulated games,
  or up to five players ranked for one spot.
- **Trade evaluator:** simulated rest-of-season points and playoff odds for both teams,
  before vs. after a trade.
- **Playoff and championship odds:** simulates the rest of the league's schedule and its
  playoff bracket 10,000 times, using real rosters, records and the league's tiebreaker.
  Points already scored this week count, and once the playoffs start the page shows the
  bracket.
- **Season review:** who was lucky (each week's score against every other team's), how many
  points each manager left on the bench, and how the lineups our projections would have
  picked compare with the ones managers set. In the author's league they'd have scored about
  1.2 points a week more, with a standard error of 0.8, so that edge could be luck.
- **Advisor:** one page that tells a manager what to do this week: lineup swaps, waiver
  adds and K/DEF streams, IR stashes, and 2- and 3-way trade ideas with a drafted message
  to copy (nothing is ever sent). Every option is judged by re-simulating the season. A
  chat panel lets an LLM (Gemini by default) explain those numbers; it can only call our
  own tools, never invent stats. Design notes: [docs/advisor.md](docs/advisor.md).
- **Any league:** connect a league from the header with a Sleeper username, a league ID or
  link, or a public ESPN league's ID. Each league gets projections in its own scoring:
  full PPR, half PPR or standard, plus rules like 6-point passing TDs or TE premium. What
  can't be projected (first-down points, long-play bonuses) is listed as a note. No accounts: the browser remembers your league and
  team. Design notes: [docs/multi-league.md](docs/multi-league.md).
- **Works on phones:** every page fits a phone screen, with a menu button for the pages
  and tables that keep the key numbers in view (see [Screenshots](#screenshots)).

## Results

### Compared with Sleeper and ESPN

Startable players (the top 16 QB, 36 RB, 48 WR and 16 TE each week), full PPR, RMSE. Each
season's model is trained only on earlier seasons, and all sources are scored on the same games.

| Season | Our model alone | Sleeper | ESPN | **Blend (what the app shows)** |
|---|---|---|---|---|
| 2020 (clean test) | 7.838 | 7.716 | 7.679 | **7.656** |
| 2021 (clean test) | 7.631 | 7.805 | 7.675 | **7.588** |
| 2022 (clean test) | 7.527 | 7.500 | 7.542 | **7.448** |
| 2023 | 7.557 | 7.602 | 7.563 | **7.506** |
| 2024 | 7.517 | 7.502 | 7.447 | **7.427** |
| 2025 | 7.457 | 7.443 | 7.472 | **7.388** |
| 2026 to date | 7.451 | 7.380 | 7.420 | **7.325** |

- **The blend beats both sites in all seven seasons, by a small margin.** The features and the
  blend were chosen while looking at 2023–26, so the fair test is 2020–22, which nobody looked
  at until everything was fixed: 1.4% better than Sleeper and 0.9% better than ESPN, outside
  the 95% interval on both RMSE and MAE. (Over 2025–26: 0.7% and 1.2%.)
- **Our model alone doesn't beat them.** It roughly ties the sites, and trails both in 2026.
  The gain comes from averaging three forecasts whose errors differ, and two of those are
  the sites' own, plus a small correction for wind.
- **It also picks starters better.** When two startable players at a position are projected
  within 3 points of each other, the one the app projects higher outscored the other 56.0% of
  the time, against 55% for each site. That holds in 2020–22 and in 2023–26 (best in six of
  the seven seasons, with ESPN just ahead in 2024).
- **The percentages come true.** Calls the app gave 70–75% were right 72% of the time, and every
  other band from 50% to 90%+ was within about a point (2020–26):

  | We said | 52% | 57% | 62% | 67% | 72% | 77% | 82% | 87% | 93% |
  |---|---|---|---|---|---|---|---|---|---|
  | It happened | 53% | 57% | 62% | 68% | 72% | 77% | 82% | 87% | 92% |

- **The clean test also said no.** Extra points for teams with a high Vegas total, and fewer
  against a defense coming off its bye, both looked good on 2023–26. Neither helped on 2020–22,
  so neither is used.
- Full report: [`reports/benchmark.md`](reports/benchmark.md), from `scripts/benchmark.py`.

### Our model against simple baselines (held-out 2025 season)

The model is trained on 2018–2023, tuned on 2024, and scored on 2025. The 2025 results were
seen while later features (depth charts, draft position) were being chosen, so read them as
slightly optimistic.

| Position | Model MAE | Last-3 MAE | Season-avg MAE | Model RMSE | Best baseline RMSE | Model Spearman | Best baseline Spearman |
|---|---|---|---|---|---|---|---|
| **All** | **4.00** | 4.68 | 4.44 | **5.79** | 6.38 | **0.66** | 0.59 |
| QB | **5.79** | 6.86 | 6.63 | **7.40** | 8.65 | **0.55** | 0.44 |
| RB | **3.98** | 4.66 | 4.31 | **5.93** | 6.40 | **0.76** | 0.71 |
| WR | **3.91** | 4.53 | 4.38 | **5.64** | 6.18 | **0.68** | 0.61 |
| TE | **3.28** | 3.85 | 3.59 | **4.88** | 5.25 | **0.65** | 0.59 |

Kickers and team defenses have their own smaller model (same split, same baselines):

| Position | Model MAE | Last-3 MAE | Season-avg MAE | Model RMSE | Best baseline RMSE | Model Spearman | Best baseline Spearman |
|---|---|---|---|---|---|---|---|
| K | **3.85** | 4.39 | 4.16 | **4.80** | 5.23 | **0.14** | 0.12 |
| DEF | **4.72** | 5.40 | 5.10 | **5.94** | 6.55 | **0.28** | 0.08 |

Points use the league's scoring (full PPR, interceptions −1, Sleeper's standard K and DEF
scoring).

- **MAE 9.9% and RMSE 9.2% better than the best baseline.** Among fantasy-relevant
  players (roughly the startable pool each week), MAE is 9.6% better.
- **K/DEF: MAE 7.4% better.** Week-to-week rankings are noisy for every method, but the
  model's Vegas and matchup features rank defenses far better than recent averages do.
- **Spearman** is the rank correlation within position each week. It matters most for
  start/sit, which is a ranking problem.
- **Uncertainty is calibrated:** the 80% interval contains 81.0% of actual 2025 outcomes,
  and the 50% interval contains 51.5%.
- MAE is reported for the median model and RMSE for the mean model, because each model
  minimizes that metric (explained below).

Every scoring format has its own model set, trained and tested the same way
(fantasy-relevant players, median-model MAE):

| Format | Model MAE | Best baseline MAE | Better by | 80% interval coverage |
|---|---|---|---|---|
| Full PPR | **5.76** | 6.38 | 9.6% | 81.0% |
| Half PPR | **5.28** | 5.88 | 10.3% | 80.1% |
| Standard | **4.87** | 5.50 | 11.5% | 79.1% |

Full report with plots: [`reports/backtest.md`](reports/backtest.md).

## Architecture

```mermaid
flowchart LR
    NFL[nflverse<br/>nflreadpy] -->|scripts/ingest.py| PG[(Postgres)]
    PG -->|features/build.py| FEAT[Feature tables<br/>one per scoring format<br/>no leakage]
    FEAT -->|scripts/train.py| MODEL[LightGBM per format<br/>mean + 7 quantiles]
    MODEL -->|scripts/predict.py| PG
    SLP[Sleeper / ESPN<br/>league API] --> API
    PG --> API[FastAPI]
    API --> SIM[Monte Carlo engine]
    SIM --> API
    API --> FE[React frontend]
    MKT[Sleeper + ESPN<br/>projections] -->|ingest/market.py| PG
    WX[Open-Meteo<br/>wind forecasts] -->|ingest/weather.py| PG
    CRON[Scheduled GitHub Actions job<br/>scripts/refresh.py] -.-> NFL
```

```
src/ffproj/
  ingest/    nflverse loaders, PPR scoring, cleaning, Sleeper/ESPN league loaders
  features/  leakage-safe feature engineering
  models/    baselines, LightGBM training, evaluation, prediction
  simulate/  quantile sampling, lineups, start/sit, playoff odds, trades
  db/        SQLAlchemy models, idempotent upserts, Alembic migrations
  api/       FastAPI routes, schemas, service layer
scripts/     ingest, build_features, train, predict, refresh (scheduled job), accuracy checks
frontend/    React + TypeScript + Tailwind, hand-built SVG charts
```

## Design decisions

### Data
- **Scoring matches the league:** stored points are full PPR, except interceptions are −1
  (as in the league's Sleeper settings), configured once in `config.LEAGUE_SCORING`.
  Half PPR and standard are derived from them (minus 0.5 or 1 point per reception), so
  other formats need no re-ingest.
- **Fantasy points are computed from raw stats, not taken on trust.** The audit against
  nflverse's `fantasy_points_ppr` found 19 mismatches in 52,140 rows. Every one is +6
  points from a fumble-recovery TD by an offensive player, which nflverse leaves out and
  ESPN/Sleeper count.
- **Kickers and team defenses** are stored in the same `player_weeks` table. A defense's ID
  is its team code (`DET`), which is also Sleeper's ID for it. Its stats are the sum of the
  team's defensive box scores, and points allowed follow Sleeper's rule: the opponent's
  score minus its defensive TDs and safeties (the defense wasn't on the field for those).
  They get their own LightGBM model rather than joining the offense one. They have none of
  the usage features (targets, snaps) that drive offense, their signal is mostly Vegas
  (team total for kickers, opponent total for defenses), and keeping them separate leaves
  the offense model and its backtest untouched.
- **Idempotent ingest:** every table has a natural key, and loads use
  `INSERT … ON CONFLICT DO UPDATE`. Re-runs update rows in place, which also picks up late
  stat corrections. Chunks are sized to stay under Postgres's 65,535 bind-parameter limit.
- **ID mapping:** snap counts come from Pro Football Reference and use PFR IDs, while
  everything else uses GSIS IDs. They're joined via the nflverse player directory, with a
  99.9% match rate. Sleeper players map through `sleeper_id` (99% of projected players have
  one), and ESPN players through `espn_id` with a name-plus-position fallback.

### Features: no leakage by construction
For each player, rolling stats are computed *including* each game. They're attached to the
row being predicted with `merge_asof(..., allow_exact_matches=False)`, which joins the
latest game **strictly before** that week. `tests/test_features.py` proves it with a
perturbation test: scramble every stat from week N on, rebuild, and assert week N's
features are unchanged. That covers every feature, including the opponent-defense ones.

Training rows and upcoming-week rows go through **the same function**, so features can't
drift between training and serving, and a test checks this too. Features include:
- 3- and 5-game rolling averages and season-to-date averages of points, targets,
  carries, snap share and target share
- previous-season PPG
- fantasy points the opponent allows to the position
- Vegas spread and implied team total, rest days, home/away and age
- **usage:** expected points from the ffverse opportunity model (what an average player would
  score from the same targets, carries and throws), as rolling and exponentially weighted
  averages. Less noisy than points actually scored, because touchdowns are lumpy
- **role:** rank and share of expected points among the *available* teammates at the
  position, and how the likely starting QB has played
- **depth chart and draft position:** where the team lists the player this week, his place once
  absent teammates are skipped, and his average draft position before the season. They say
  what a role is *meant* to be, which past stats can't when it has just changed: the likely
  starting QB is now right 97% of the time in 2026, up from 89%
- **injuries:** the player's own report and practice status, and the target and carry share
  left behind by teammates who are out

A teammate counts as out only if he's Out or Doubtful on the final injury report or on a
reserve list, which is public before kickoff. Game-day inactives aren't used, and a second
perturbation test covers these features ([context.py](src/ffproj/features/context.py)).

### Model
- **One global LightGBM model with position as a feature**, rather than four per-position
  models. It gets 4× the data, and signals like snap share and implied totals mean the same
  thing at every position. Per-position models were compared on 2023 and 2024: error was
  a tie, and the global model ranked players better in both seasons (Spearman 0.371 vs 0.368
  and 0.388 vs 0.385), so it was kept.
- **The mean is a blend:** 60% the average of four LightGBM models that differ only in their
  random seed, 40% a ridge regression per position. Trees find interactions but predict in
  steps and wobble with the seed; a linear model is smooth. Averaging them cancels part of
  each one's error. Weights and tree settings were chosen on 2023 and 2024.
- **Time-based split only** (train 2018–23 / validate 2024 / test 2025, after refitting on
  2018–24 with the validated settings). A random split
  would leak future information into training through rolling features and league trends.
- **Mean vs. median:** fantasy points are right-skewed, so the mean (minimizes squared
  error) sits above the median (minimizes absolute error). The app shows the mean, because
  expected points are what add up across a lineup. The MAE comparison uses the median model.

### Uncertainty
- **Quantile regression** (7 LightGBM models, 5th–95th percentile), not one residual
  distribution per position. A boom-or-bust WR gets a wider band than a steady QB.
- **Conformal calibration:** out of sample the raw quantiles were slightly too narrow (77%
  coverage for a nominal 80%). Each quantile is shifted by the q-th quantile of its
  residuals on the 2024 validation season. 2025 coverage is 81.0%.

### Blend
- **Equal weights** on our model, Sleeper and ESPN. With three similar forecasts there is
  little for fitted weights to gain, and equal ones can't overfit. The sites' projected stat
  lines are scored with the same rules as ours ([market.py](src/ffproj/ingest/market.py),
  [blend.py](src/ffproj/models/blend.py)).
- **Our number is capped at 4 points from the sites' average.** Bigger gaps are mostly news
  we missed, not insight. The cap helped a little in every season.
- Averaging works because the errors partly cancel. Our model adds usage trends; the sites
  add news it can't see.

### Wind
- **All three projections miss some of what wind does to passing.** In 2018–22, quarterbacks
  scored about 0.18 points under their season average for every mph above 8, receivers and
  tight ends 0.11–0.12, and kickers 0.06. Running backs and defenses showed nothing clear.
- **Those sizes, rounded, were then tried on 2023–26**, on top of the blend and using the wind
  that had been *forecast* the day before (2023: just before kickoff), because the final
  measurement isn't known in time. In the games it changed, the average miss fell from 5.64 to
  5.57 points, and it fell in all four seasons. RMSE improved in the last two seasons only.
- The effect was first noticed in the 2023–26 errors, and the 8 mph start picked there. The sizes
  come from other seasons, but it isn't a fully blind test.
- Forecasts come from [Open-Meteo](https://open-meteo.com) for the coming week, open-air
  stadiums only: whether a retractable roof will be open isn't known in advance
  ([weather.py](src/ffproj/ingest/weather.py), [wind.py](src/ffproj/models/wind.py)).

### Draft room
- **Projected season points come from draft position**, learned from how players drafted
  around the same spot really scored in earlier seasons. Adding players' own past stats was
  tested and didn't help.
- **Advice plans your whole draft** (`frontend/src/draft.ts`, in a web worker, so it costs the
  server nothing). For each player you could take, it works out what each position should
  still offer at every later pick, from ADP and the exact snake gaps, and picks the player
  whose plan ends best. There are no roster rules: a backup counts for as often as he would
  start, so a second quarterback waits, and kickers go last because the same ones will still
  be there. Settings come from your league; weights are in `frontend/src/draftConfig.json`.
- **Following a Sleeper draft** happens in the browser too: Sleeper's draft data is public, so
  the page asks for new picks every 4 seconds. Only plain snake drafts are supported, and
  picks still to come are shown with their original team even if they were traded.
- **Auction prices** (`frontend/src/auction.ts`) share out all the money in the room by value
  over replacement, with $1 for each roster spot. The "going rate" gives the k-th player by
  draft position the k-th highest price. On the 2025 and 2026 boards (10 teams, $200) it was
  within $3 of ESPN's suggested prices on average, with a correlation of 0.97. What people
  really paid isn't public, so that's the best check I have.
- **Backtest** on real draft positions, scored by the best lineup each week, against drafting
  the same seat by ADP. On the seasons used to choose the weights (2022–2024): +74 points a
  season with 8 teams, +60 with 12. **On the held-out 2025 season it did not beat ADP:** +4 ± 48
  with 8 teams, −102 ± 40 with 12. In 2026 so far it's level (+14 and +3). It beat the logic it
  replaced in four of the five seasons, but not in 2025. Five seasons can't settle it, so
  treat the advice as a guide. Report: [`reports/draft.md`](reports/draft.md).

### Simulation
- **Sampling:** the 7 quantiles define a piecewise-linear inverse CDF, sampled with
  `u ~ U(0,1)` (inverse-transform sampling). Each player's distribution is shifted so its
  mean equals the mean projection, so simulated expected points match the displayed number.
- **Teammates and opponents are correlated.** A QB's luck is built from his receivers' and top
  back's luck plus some of his own, and a defense's from the opposing QB's and back's (a
  Gaussian copula written as a regression, [noise.py](src/ffproj/simulate/noise.py)). For a
  QB with two of his receivers, the simulated 80% range used to hold 67% of results; now it
  holds 77% ([`reports/correlation.md`](reports/correlation.md)). A player's own weeks
  are linked too, slightly (0.12): when we're wrong about a player, we tend to stay wrong.
- **Do the odds come true?** One league crowns one champion a year, so
  [season_check.py](scripts/season_check.py) replays made-up leagues through 2020–25: draft
  them from what we'd have projected at the time, ask for the odds, then play the season out
  with real results and one sensible pickup per team a week. The first run showed the odds
  were too sure of themselves: managers patch their weak spots, so a projected edge fades.
  About 70% of it is left next week and 40% nine weeks out, and the simulator now shrinks each
  team's edge to match. The first version of that (keep half) was chosen on 2023–25 and also
  won on 2020–22; the final curve was fitted on all six, so it has no clean test yet
  ([`reports/season_odds.md`](reports/season_odds.md)).
- **Projections are frozen at kickoff.** Refreshes run several times a week, some with games
  already played. A player hurt on Thursday is "Out" by Friday, and rewriting his projection
  would erase it from the record and flatter our accuracy numbers. So once a team kicks off,
  its players' projections (ours, Sleeper's and ESPN's) are never touched again.
- **Live games:** ESPN's public scoreboard gives the time left in each NFL game. A started
  player counts for his points so far plus his projection for the time left, and his range
  narrows as the clock runs ([live.py](src/ffproj/simulate/live.py)). Checked on play-by-play:
  a hot start says almost nothing about the rest of a game, so adding is right, and a range
  that shrinks a little slower than a square root of the time left fits best. Chosen on 2025;
  on 2026, 78–83% of lineup totals landed in the 80% range, against 72–80% with a square root
  ([`reports/live.md`](reports/live.md)). It doesn't know the score, who has the ball, or who
  left hurt.
- **Lineups are chosen by projection, then scored by sampled outcomes.** Choosing the best
  lineup after seeing the outcomes would be hindsight and would inflate every team.
- **Points already scored don't move.** Dropping or trading a player whose game has begun
  changes nothing this week: he scores for the team that started him. Without that rule the
  Advisor would "improve" a team by dropping a starter who had a bad Saturday.
- **Trades use common random numbers:** before and after share the same player draws, so
  the difference reflects the roster change rather than simulation noise.
- **Rest-of-season projections** use form "as of now" with each future week's opponent,
  Vegas line and bye (`build_features(..., asof=...)`). Without that, week 17 would look
  like the player had missed three games. Sportsbooks only post lines about a week ahead, so
  later weeks use each team's average implied total this season, with last season's counted
  as two extra games. On 2019–2026 that predicted later lines better than this season's
  average alone through about week 8, and about as well after.
- **Playoff bracket:** the bracket for any playoff size is generated, not hardcoded: the
  field is padded to the next power of two and seeded the standard way (1 v 8, 4 v 5, ...),
  so when it isn't a power of two the top seeds get first-round byes (6 teams: seeds 1-2
  wait for the 4v5 and 3v6 winners). It's stored as data (seeds, or "winner of game k"),
  and the higher seed wins ties. Fixed brackets by default; leagues set to re-seed pair the
  best survivor with the worst each round. A two-week round adds up both weeks. All 10,000
  brackets are simulated at once with numpy indexing. Weeks already played use real scores.
- **Playoff seeds:** by record, then the league's tiebreaker (total points, or on ESPN
  head-to-head, counting games already played). In leagues with divisions, each division's
  best team is seeded ahead of the rest, as on
  [Sleeper](https://support.sleeper.com/en/articles/2203518-how-do-playoff-teams-get-determined)
  and ESPN. Once the playoffs start, the platform's own seeds are used, because a
  commissioner can set them by hand.
- **The season ends.** Sleeper restarts its week count in the NFL playoffs, and `espn_api`
  stops counting at a league's last week. Taken at face value, a finished final would be
  simulated again with nobody projected, and the top seed would win every tie. A league past
  its last game is marked over: its real scores decide the bracket and advice stops.
- **Season review:** luck is wins minus all-play wins (beat 5 of 7 scores and the week is
  worth 0.71 wins). If a manager started someone who didn't play, our lineup is charged with
  the same mistake, since crediting us for leaving him out would be hindsight
  ([season.py](src/ffproj/simulate/season.py)).
- **Median scoring:** in leagues that use it, each regular-season week every team also
  plays the league median (a win for a top-half score). It counts in the standings but not
  in head-to-head tiebreaks.
- **Best ball:** nobody sets a lineup, so each simulation counts the best lineup from what
  everyone scored, instead of picking starters by projection first. The Advisor skips
  start/sit there, and skips pickups or trades in leagues that turn them off.
- **Deterministic:** everything is seeded, and tests assert identical output for a fixed
  seed and that probabilities sum correctly (playoff odds sum to the number of playoff
  spots, and each team's seed distribution sums to 1).

### Leagues and scoring formats
- **One model set per scoring format, not per league:** full PPR, half PPR and standard
  cover most leagues, and a league uses the one nearest its points per reception.
- **Custom rules adjust the projection:** the extra points per passing TD, TE catch, carry
  and so on, times how many of them Sleeper and ESPN project for that player
  (`src/ffproj/custom.py`). On 2025–26 games scored under six-point passing TDs, ignoring
  the rule left quarterbacks 2.2 points a game too low; with it they're 0.6 too high, and the
  typical error (RMSE) falls from 9.66 to 9.32. All seven sets of rules I tried
  got better: [docs/multi-league.md](docs/multi-league.md).
- Each format's label *and* its point features (rolling points, points allowed, last
  season's PPG) are in that format, and each format is selected, calibrated and tested on
  its own. Kickers and defenses don't catch passes, so they share one model.
- **League keys** (`sleeper:<id>`, `espn:<id>`, `demo`) go on every league request
  (`?league=`); no key means the site's own league. The server stays stateless and caches
  the 64 most recent leagues for 10 minutes each.
- **Private ESPN leagues aren't supported for visitors:** reading one takes the owner's
  login cookies, and a public site shouldn't collect those. The site's own private league
  can still use cookies from `.env`.

### Rate limits
Anyone can open the site, and three things cost real resources: Monte Carlo runs (our CPU),
loading a league we haven't cached (calls to Sleeper or ESPN on a visitor's behalf) and chat
(the Gemini quota). Each has a **token bucket** per client IP, and the costly ones also have
an overall bucket shared by everyone ([ratelimit.py](src/ffproj/api/ratelimit.py)):

| Budget | Per client | Whole site | What counts |
|---|---|---|---|
| Any request | 1,200 per 5 min | none | everything except `/health` |
| Simulations | 100 per 10 min | 600 per 10 min (live site: 600 per day) | playoff odds and trades: 1 per 10,000 sims; a new Advisor report: 5 |
| New leagues | 20 per 10 min | 200 per 10 min | loading a league that isn't cached, or looking up a Sleeper username |
| Chat | 20 per hour | 300 per day | each question |

- **Why token buckets:** they allow bursts (people click around), then hold a script to the
  refill rate. A refused request spends nothing and gets `429` with a `Retry-After` header,
  and the page says how long to wait. A simulation unit (10,000 simulated seasons) is about
  half a second of CPU; start/sit isn't counted because comparing two players takes
  milliseconds.
- **Why two buckets:** the client's own stops one person from crowding out everyone else;
  the overall one caps the total even when requests come from many addresses, which per-IP
  limits alone can't stop. Sleeper asks for under 1,000 calls a minute per IP, and the
  overall league cap keeps the whole site near 100.
- **Only new work counts:** a cached league or Advisor report, the demo league and the
  site's own league (refetched at most every 10 minutes, whoever asks) are free.
- **Serverless:** on Vercel the API runs as many short-lived instances, each with its own
  memory, so in-memory buckets alone don't hold. With `SHARED_RATE_LIMITS=true` the two
  budgets that cost money or quota, simulations and chat, are also counted in Postgres
  (fixed windows in a `rate_counts` table, one transaction per check, so a refused request
  costs nothing). The live site's overall simulation cap is per day: Vercel's free plan
  pauses the whole site if it uses up the month's CPU allowance, and 600 units a day is
  about 5 minutes of CPU.
- **Limits of the design:** Everyone behind one address (a
  household, an office) shares a bucket. Behind a proxy every request arrives from the
  proxy, so `CLIENT_IP_HEADER` names the header the proxy writes the caller's IP into
  (`x-real-ip` on Vercel, which overwrites any value a caller sends). It's off by default because a caller could forge that header
  when no proxy overwrites it.

### Phones
- **The same pages, laid out for a small screen**, rather than a separate mobile site.
  Tailwind breakpoints do most of it: below 1024px the row of page links becomes a menu
  button, and grids collapse to one column.
- **Tables keep the numbers that matter in view.** On a phone the projections table shows
  rank, player and points, with team, opponent, manager and the 80% range tucked under
  them. The playoff table keeps team names pinned while the other columns scroll sideways.
- **Charts are drawn at the width they're given.** The SVG charts were fixed-width, which
  pushed pages wider than the screen; a `ResizeObserver` hook now measures the space, and
  the seed heatmap shrinks its cells to fit.
- **Touch details:** tooltips open on tap and stay on screen, help text says "tap" where
  there's no hover, and form fields use 16px text because iOS Safari zooms into smaller ones.
- `e2e/mobile.spec.ts` runs on an emulated Pixel 7 and fails if any page scrolls sideways.

### Known limitations
- Custom scoring covers per-stat rules for QB, RB, WR and TE. First downs, yardage and
  long-play bonuses, and a league's own kicker or defense scoring aren't covered; the app
  says so.
- ESPN leagues get the same live points, lineups and roster rules as Sleeper ones. The loader
  was checked on one real league's saved reply (2018, from `espn_api`'s own tests), but not
  while games were on, and its TE premium and re-seeding settings only on made-up replies.
- The projections lean on Sleeper's and ESPN's public feeds. If one is missing for a player,
  the average uses what's left.
- An ESPN league's season review has luck but no lineups: ESPN only sends past lineups one
  week at a time.
- The draft board's likely range held 77% of results in 2022–25, a bit under the 80% it
  aims for.
- The model predicts points *given the player plays*. Players listed Out or Doubtful (on the
  official report, or by Sleeper when the projections are refreshed) get no projection for
  the current week, and players on reserve get none until they're activated. A backup who is
  active but unlikely to play is still projected as if he will.
- Injury features are only as fresh as the last refresh: Tuesday's projections come before
  the week's final injury report.
- The three format models are trained independently, so the gap between a player's
  full-PPR and half-PPR projections is close to, but not exactly, half the player's expected
  catches.
- The season simulation doesn't model each pickup and injury, only their overall effect on the
  gap between teams (see *Do the odds come true?*). Its team scores run a few points a week low,
  about equally for everyone, so that hardly moves the odds.
- Correlation is modeled for QBs and defenses only. Smaller links (the two QBs in a
  shootout, a kicker and his defense) are left out.
- Kicker and defense points are computed from nflverse box scores and checked against
  Sleeper's own stats: kickers match almost exactly, and 90% of defense-weeks match exactly
  (98% within a point). The gap is special-teams fumble recoveries, which the league scores
  at 1 point but nflverse doesn't separate from defensive recoveries (scored at 2).

## Running locally

Requirements: Python 3.11+, Docker, and Node 20+.

```bash
python -m venv .venv && .venv/Scripts/activate   # macOS/Linux: source .venv/bin/activate
pip install -e ".[dev]"
cp .env.example .env                               # LEAGUE_PLATFORM=demo works with no league
docker compose up -d                               # Postgres on localhost:5433

alembic upgrade head
python scripts/ingest.py          # 2018-current, ~5 min first time (cached to data/raw)
python scripts/build_features.py # a feature table per scoring format
python scripts/train.py           # backtest report + production models (optional: committed)
python scripts/predict.py         # every remaining week, in every scoring format

uvicorn ffproj.api.main:app --reload             # API on :8000, docs at /docs
cd frontend && npm install && npm run dev        # app on :5173
```

### Testing

Four layers. Python unit tests cover 99% of the lines in `src/` and `scripts/`, and CI fails
under 95%:

| Layer | Command | What it covers |
|---|---|---|
| Unit | `pytest -m "not integration"` | Scoring on hand-checked examples, cleaning, the leakage test, per-format points and features, model routing, simulation determinism, league parsing, league keys and scoring-format detection, API with a fake service (league and format parameters, error statuses, Sleeper connect with a mocked API), projections stored per format, idempotent upserts, the advisor on a synthetic league (fixed seed, legal lineups and trades), chat with a fake LLM |
| Integration | `pytest -m integration` | The real database, model files, Sleeper league and FastAPI app together: unique natural keys, every team playing each week is projected in every format, half PPR below full PPR for receivers and K/DEF equal across formats, sane quantiles, every endpoint on real data, every advisor recommendation legal on the real league, migrations up/down/up (on the test DB only) |
| Frontend unit | `cd frontend && npm test` | Draft logic (legal picks, snake order, advice), auction prices and league settings |
| End-to-end | `cd frontend && npm run e2e` | A real browser (installed Edge via Playwright) through every page: filters, search, start/sit, trade, playoff odds, page titles, keyboard outlines, the Advisor (cards, copy button, chat, busy message), and switching and connecting leagues (demo, Sleeper username and links, a private ESPN league; Sleeper and ESPN mocked). Fails on any console error |

`pytest` runs the first two; integration tests skip when the app database has no
projections (as in CI). The `app` end-to-end tests need both dev servers running; the
`advisor` ones start their own API on :8001 with the fake LLM provider (no API calls) and
serve a production build on :5174. One opt-in test calls Gemini for real:
`FFPROJ_LIVE_LLM=1 pytest tests/integration/test_live_llm.py`. Lint: `ruff check .`

### Connecting your league
**From the app:** click the league button in the header. For Sleeper, enter your username
(it lists your leagues and finds your team) or paste a league ID or link. For ESPN, paste
a public league's ID or link (the number after `leagueId=`). The browser remembers the
league and your team. Sleeper's API is public, so no login is ever needed.

**The site's default league** (what visitors see first) is set on the server, in `.env`
locally or as Railway variables. Leave it unset to start everyone on "connect a league",
or use `LEAGUE_PLATFORM=demo` for a sample league:

```
LEAGUE_PLATFORM=sleeper
LEAGUE_ID=<your league id>   # the number in sleeper.com/leagues/<LEAGUE_ID>/...
```

`GET /league?league=<key>` lists any rostered players the app couldn't match to nflverse,
the league's scoring format, and `notes` for scoring the projections don't cover (for
example points for first downs).

**A private ESPN league** can be the site's default: set `LEAGUE_PLATFORM=espn`,
`LEAGUE_ID`, and the `ESPN_S2` and `ESPN_SWID` cookies. They're only ever sent for that
league. To get them, open DevTools on fantasy.espn.com, go to
Application, then Cookies, and copy `espn_s2` and `SWID` (keep SWID's curly braces). They are
login credentials, so keep them out of git.

## Deploy

The live site runs on free tiers only: **Vercel** (the React site plus the API as a Python
serverless function), **Neon** Postgres, and **GitHub Actions** for the refresh.

- **Site and API (Vercel):** [vercel.json](vercel.json) builds `frontend/` into static files
  and sends `/api/*` to [api/index.py](api/index.py), which mounts the FastAPI app at `/api`
  on the same domain (no CORS). The API's own dependencies are kept small to fit Vercel's
  500 MB function limit: it reads stored projections and never imports LightGBM,
  scikit-learn or scipy, which live in the `[train]` extra. `.vercelignore` keeps `.env`
  and local data out of uploads.
- **Database (Neon):** load it once from a local database with
  `pg_dump --no-owner --no-acl ffproj | psql "<neon direct url>"`, then `alembic upgrade head`.
- **Refresh:** [refresh.yml](.github/workflows/refresh.yml) runs `scripts/refresh.py` against
  the `PROD_DATABASE_URL` repository secret, every morning during the season and again after
  teams name their inactive players, about 90 minutes before kickoff. GitHub can start
  scheduled jobs hours late, so [schedule.yml](.github/workflows/schedule.yml) checks every half
  hour whether a refresh is due and hasn't run
  ([refresh_due.py](scripts/refresh_due.py)), and starts one if so. A failed refresh is retried
  up to twice. It can also be run by hand from the Actions tab.
  A new season starts on 1 August, as soon as nflverse has its schedule and rosters; the files
  that need games played are optional until week 1 is over. GitHub switches scheduled jobs off
  after 60 days without activity in a public repo, so check in August that
  "Keep projections fresh" is still on.
- **Vercel environment variables:** `DATABASE_URL` (Neon's pooled URL), `LEAGUE_PLATFORM`,
  `LEAGUE_ID`, `MY_TEAM`, `GEMINI_API_KEY`, `SHARED_RATE_LIMITS=true`,
  `CLIENT_IP_HEADER=x-real-ip`, and `FFPROJ_DATA_DIR=/tmp/ffproj` (only `/tmp` is writable).

Tradeoffs of serverless: after a quiet spell an instance takes a few seconds to start. For
data that only changes at a refresh, Vercel's CDN hides that by answering from its last copy
(up to about 3 hours old) while it fetches a new one; league pages still wait. And caches (projections, leagues, Advisor reports) are per instance. The
[Dockerfile](Dockerfile) still builds a single long-running API server for hosts that run
containers.

## Screenshots

**Advisor:** lineup swaps, waiver adds, K/DEF streams, IR stashes and trade ideas for one
team, each judged by re-simulating the season, with a chat panel that explains them.

![Advisor](docs/screenshots/advisor.png)

**Draft room:** advice for each pick, from simulating the rest of the draft.

![Draft room](docs/screenshots/draft.png)

**Auction drafts:** what each player is worth in your league, updated as the money runs down.

![Auction room](docs/screenshots/auction.png)

**Matchups:** live points and win chances for this week's games, and which players swing them.

![Matchups](docs/screenshots/matchups.png)

![Accuracy](docs/screenshots/accuracy.png)

| Player detail | Start / sit |
|---|---|
| ![Player](docs/screenshots/player.png) | ![Start/sit](docs/screenshots/startsit.png) |

![Playoff odds](docs/screenshots/playoffs.png)

**Your league:** the header button picks your team, switches leagues, or connects a new one
by Sleeper username, league ID or link, or a public ESPN league ID.

<img src="docs/screenshots/connect.png" alt="League dialog" width="512">

**On a phone:**

<img src="docs/screenshots/phone-rankings.png" alt="Projections on a phone" width="300"> <img src="docs/screenshots/phone-playoffs.png" alt="Playoff odds on a phone" width="300">

_Screenshots use demo mode: a fake 8-team league drafted from real players and projections.
Regenerate them with `cd frontend && npm run screenshots`._
