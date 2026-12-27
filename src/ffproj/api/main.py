"""FastAPI app. Run locally: uvicorn ffproj.api.main:app --reload"""

import os
from typing import Annotated

import numpy as np
from fastapi import APIRouter, Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from pydantic import AfterValidator

from ffproj.advisor import llm
from ffproj.api import ratelimit, schemas
from ffproj.api.service import NoProjections, Service, UnknownTeam, as_bool, game_state
from ffproj.custom import check_format, describe
from ffproj.db.session import get_engine
from ffproj.ingest.league import (
    LeagueError,
    default_league_key,
    platform_of,
    sleeper_user_leagues,
)
from ffproj.simulate import engine as sim
from ffproj.simulate.matchups import week_matchups

app = FastAPI(title="Fantasy Football Projections", version="1.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=os.environ.get("FRONTEND_ORIGINS", "*").split(","),
    allow_methods=["*"],
    allow_headers=["*"],
)
# Every route except /health is on this router, which charges each request to the general
# per-client budget (api/ratelimit.py). Routes that simulate, fetch a league or call the LLM
# also charge their own budget. Health checks are never limited.
router = APIRouter(dependencies=[ratelimit.limit("api")])
ADVISOR_COST = 5  # compute units for a fresh Advisor report (~20,000 sims of everything)

_service: Service | None = None


def get_service() -> Service:
    global _service
    if _service is None:
        _service = Service(get_engine())
    return _service


def _not_found(e: Exception):
    raise HTTPException(status_code=404, detail=str(e)) from e


# ?league=sleeper:<id> | espn:<id> | demo on every league endpoint; omitted = the site's own.
LEAGUE_Q = Query(None, alias="league", max_length=40, description=schemas.LEAGUE_KEY_DOC)
# ?scoring= on player endpoints (a league's own endpoints use its format).
Scoring = Annotated[str | None, Query(max_length=400, description=(
    "Scoring format: ppr, half or std (default ppr), plus any rules that differ from it, "
    "like ppr~pass_td:2,bonus_rec_te:0.5 (see custom.py)")), AfterValidator(check_format)]


def _league_or_503(svc: Service, key: str | None, request: Request):
    """Load a league or answer with why not: 400 bad key, 403 private ESPN league,
    404 no such league, 429 too many new leagues, 502 platform unreachable, 503 nothing
    configured. Only a league that has to be fetched from Sleeper/ESPN counts against the
    caller's league budget."""
    if not svc.league_cached(key):
        ratelimit.check(request, "league")
    try:
        return svc.league(key)
    except LeagueError as e:
        raise HTTPException(status_code=e.status, detail=str(e)) from e
    except RuntimeError as e:  # league not configured / no projections yet
        raise HTTPException(status_code=503, detail=str(e)) from e
    except Exception as e:  # anything unexpected from the platform client
        raise HTTPException(status_code=502, detail=f"league fetch failed: {e}") from e


def _edge_cached(response: Response) -> None:
    """Let Vercel's CDN answer for data that only changes when the refresh job runs.

    For 5 minutes it reuses an answer; for the next 3 hours it still replies at once with
    that answer while fetching a new one behind it, so visitors don't wait for a sleeping
    server and database to wake up. Browsers always ask the CDN. Errors aren't cached (they
    don't carry this header). Of a league's own pages, only matchups (for a minute) and the
    season review (finished weeks) are.
    """
    response.headers["Cache-Control"] = (
        "public, max-age=0, s-maxage=300, stale-while-revalidate=10800")


def _edge_minute(response: Response) -> None:
    """Matchup pages ask again every minute while games are on. Everyone in a league gets the
    same answer, so the CDN shares it for a minute instead of simulating once per viewer."""
    response.headers["Cache-Control"] = "public, max-age=0, s-maxage=60"


EDGE = [Depends(_edge_cached)]


@app.get("/health")
def health():
    return {"status": "ok"}


@router.get("/meta", response_model=schemas.Meta, dependencies=EDGE)
def meta(svc: Service = Depends(get_service)):
    season, weeks, version, updated = svc.projection_status()
    return {"season": season or 0, "next_week": min(weeks) if weeks else 0,
            "model_version": version, "projections_updated": updated,
            "league_configured": default_league_key() is not None,
            "default_league": default_league_key(), "scoring_formats": svc.scoring_formats()}


@router.get("/players/search", response_model=list[schemas.PlayerHit], dependencies=EDGE)
def search_players(q: str = Query(min_length=2), week: int | None = None,
                   scoring: Scoring = None, svc: Service = Depends(get_service)):
    """Search by any part of a name (case/punctuation-insensitive). `week` limits results to
    players with a projection that week."""
    return svc.search(q, week=week, scoring=scoring)


@router.get("/projections", response_model=list[schemas.Projection], dependencies=EDGE)
def projections(week: int | None = None, position: str | None = None,
                limit: int = Query(100, ge=1, le=500), scoring: Scoring = None,
                svc: Service = Depends(get_service)):
    try:
        season, w, proj = svc.week_or_next(week, scoring)
    except LookupError as e:
        _not_found(e)
    if position:
        proj = proj[proj["position"] == position.upper()]
    proj = proj.sort_values("mean", ascending=False).head(limit)
    left = svc.games_left(season, w)
    return [svc.to_projection(pid, r, season, w, left) for pid, r in proj.iterrows()]


@router.get("/projections/rest", response_model=schemas.RestOfSeason, dependencies=EDGE)
def rest_of_season(position: str | None = None, limit: int = Query(150, ge=1, le=500),
                   scoring: Scoring = None, svc: Service = Depends(get_service)):
    """Players ranked by projected points over the games left through week 17."""
    try:
        return svc.rest_of_season(position, limit, scoring)
    except LookupError as e:
        _not_found(e)


@router.get("/players/{player_id}/projection", response_model=schemas.PlayerDetail,
            dependencies=EDGE)
def player_projection(player_id: str, week: int | None = None,
                      scoring: Scoring = None, svc: Service = Depends(get_service)):
    try:
        season, w, proj = svc.week_or_next(week, scoring)
    except LookupError as e:
        _not_found(e)
    _, book = svc.book(scoring)
    upcoming = [svc.to_projection(player_id, b.loc[player_id], season, wk)
                for wk, b in sorted(book.items()) if player_id in b.index]
    current = (svc.to_projection(player_id, proj.loc[player_id], season, w,
                                 svc.games_left(season, w))
               if player_id in proj.index else None)
    info = svc.player_info(player_id)
    if current is None and not upcoming and info is None:
        raise HTTPException(404, f"no player {player_id}")
    return {"player": info, "projection": current, "upcoming": upcoming,
            "recent": svc.recent_games(player_id, scoring=scoring)}


@router.get("/players/{player_id}/stats", response_model=schemas.PlayerStats, dependencies=EDGE)
def player_stats(player_id: str, season: int | None = Query(None, ge=2018, le=2100),
                 scoring: Scoring = None, svc: Service = Depends(get_service)):
    """A player's season totals, and one season's game log with what we, Sleeper and ESPN
    projected for each game."""
    seasons = svc.seasons_played(player_id, scoring)
    if not seasons:
        raise HTTPException(404, f"no games for player {player_id}")
    season = season or seasons[0]["season"]
    return {"seasons": seasons, "season": season,
            "games": svc.game_log(player_id, season, scoring)}


@router.get("/accuracy", response_model=schemas.Accuracy, dependencies=EDGE)
def accuracy(season: int | None = Query(None, ge=2018, le=2100),
             scoring: Scoring = None, svc: Service = Depends(get_service)):
    """Our projections against Sleeper's and ESPN's, on the same games."""
    season = season or svc.latest_played()
    if season is None:
        raise HTTPException(503, "no results stored yet")
    return svc.accuracy(season, scoring)


@router.get("/draft/board", response_model=schemas.DraftBoard, dependencies=EDGE)
def draft_board(scoring: Scoring = None, svc: Service = Depends(get_service)):
    """Players for next season's draft, with ADP and projected points. The draft room itself
    (computer drafters, advice) runs in the browser."""
    try:
        return svc.draft_board(scoring)
    except LookupError as e:
        raise HTTPException(503, str(e)) from e


@router.get("/startsit", response_model=schemas.StartSit)
def start_sit(a: str, b: str, week: int | None = None,
              n_sims: int = Query(sim.DEFAULT_SIMS, ge=500, le=50000),
              scoring: Scoring = None, svc: Service = Depends(get_service)):
    try:
        season, w, proj = svc.week_or_next(week, scoring)
    except LookupError as e:
        _not_found(e)
    for pid in (a, b):
        if pid not in proj.index:
            raise HTTPException(404, f"player {pid} has no projection for week {w} (bye/out?)")
    r = sim.start_sit(proj, a, b, n_sims=n_sims, seed=0)
    left = svc.games_left(season, w)
    return {"week": w, "a": svc.to_projection(a, proj.loc[a], season, w, left),
            "b": svc.to_projection(b, proj.loc[b], season, w, left),
            "p_a": r["p_a"], "p_b": r["p_b"], "a_range": r["a"], "b_range": r["b"],
            "margin": r["margin"], "n_sims": n_sims}


@router.get("/startsit/options", response_model=schemas.StartOptions)
def start_options(players: list[str] = Query(min_length=2, max_length=6),
                  week: int | None = None,
                  n_sims: int = Query(sim.DEFAULT_SIMS, ge=500, le=50000),
                  scoring: Scoring = None, svc: Service = Depends(get_service)):
    """Several players for one spot, highest projection first. Expected points decide who to
    start (as in every lineup here); `p_top` says how often he'd have been the best choice."""
    try:
        season, w, proj = svc.week_or_next(week, scoring)
    except LookupError as e:
        _not_found(e)
    ids = list(dict.fromkeys(players))
    for pid in ids:
        if pid not in proj.index:
            raise HTTPException(404, f"player {pid} has no projection for week {w} (bye/out?)")
    top = sim.chance_of_top(proj, ids, n_sims=n_sims, seed=0)
    left = svc.games_left(season, w)
    order = sorted(ids, key=lambda p: (-float(proj.at[p, "mean"]), p))
    return {"week": w, "n_sims": n_sims, "players": [
        {"projection": svc.to_projection(p, proj.loc[p], season, w, left), "p_top": top[p]}
        for p in order]}


@router.get("/league", response_model=schemas.LeagueInfo)
def league_info(request: Request, league_key: str | None = LEAGUE_Q,
                svc: Service = Depends(get_service)):
    league, unmatched = _league_or_503(svc, league_key, request)
    season, book = svc.book(league.scoring_format)
    nxt = book.get(league.current_week)
    left = svc.games_left(season, league.current_week) if nxt is not None else {}
    players = svc.players().set_index("gsis_id")
    teams = []
    for t in league.teams:
        roster = []
        for pid in t.player_ids:
            p = players.loc[pid] if pid in players.index else None
            team = nxt.loc[pid, "team"] if nxt is not None and pid in nxt.index else None
            roster.append({
                "player_id": pid, "name": None if p is None else p["name"],
                "position": None if p is None else p["position"],
                "team": team, "game": game_state(team, left),
                "next_week_mean": (round(float(nxt.loc[pid, "mean"]), 2)
                                   if nxt is not None and pid in nxt.index else None),
                "out_this_week": pid in league.unavailable_now,
            })
        roster.sort(key=lambda r: -(r["next_week_mean"] or 0))
        teams.append({"team_id": t.team_id, "name": t.name, "owner": t.owner or None,
                      "owner_id": t.owner_id or None, "wins": t.wins,
                      "losses": t.losses, "ties": t.ties, "points_for": t.points_for,
                      "roster": roster})
    return {"key": league.key or default_league_key() or "", "platform": platform_of(league.key),
            "scoring_format": league.scoring_format,
            "scoring_label": describe(league.scoring_format),
            "name": league.name, "season": league.season, "current_week": league.current_week,
            "regular_season_weeks": league.regular_season_weeks,
            "playoff_teams": league.playoff_teams, "slots": league.slots, "teams": teams,
            "bench_slots": league.bench_slots, "trades_open": league.trades_open,
            "season_over": league.over,
            "not_started": league.not_started(svc.projection_status()[0]),
            "unmatched_players": unmatched, "notes": league.notes}


@router.get("/league/owners", response_model=schemas.Owners)
def league_owners(request: Request, league_key: str | None = LEAGUE_Q,
                  svc: Service = Depends(get_service)):
    """Player -> fantasy team for every rostered player (IR included), plus which team is
    yours. Small and cached with the league, so any page can label players by owner."""
    league, _ = _league_or_503(svc, league_key, request)
    return {"league": league.name, "key": league.key or default_league_key() or "",
            "platform": platform_of(league.key), "scoring_format": league.scoring_format,
            "my_team_id": svc.default_team(league),
            "teams": [{"team_id": t.team_id, "name": t.name, "owner": t.owner or None,
                       "owner_id": t.owner_id or None} for t in league.teams],
            "owners": {pid: t.team_id for t in league.teams for pid in t.player_ids}}


@router.get("/league/playoff-odds", response_model=schemas.PlayoffOdds)
def playoff_odds(request: Request, n_sims: int = Query(sim.DEFAULT_SIMS, ge=500, le=50000),
                 league_key: str | None = LEAGUE_Q, svc: Service = Depends(get_service)):
    league, _ = _league_or_503(svc, league_key, request)
    ratelimit.check(request, "compute", ratelimit.sims_cost(n_sims))
    _, book = svc.league_book(league)
    odds = sim.playoff_odds(league, book, n_sims=n_sims, seed=0)
    return {"league": league.name, "season": league.season,
            "weeks_remaining": league.remaining_weeks, "playoff_teams": league.playoff_teams,
            "tiebreaker": league.tiebreaker, "n_sims": n_sims,
            "playoff_weeks": league.playoff_weeks, "median_game": league.median_game,
            "divisions": league.divisions, "reseed": league.reseed,
            "current_week": league.current_week,
            "season_over": league.over,
            "not_started": league.not_started(svc.projection_status()[0]),
            "bracket": odds.attrs["bracket"],
            "teams": odds.replace({np.nan: None}).to_dict(orient="records")}


@router.get("/league/matchups", response_model=schemas.Matchups,
            dependencies=[Depends(_edge_minute)])
def league_matchups(request: Request, league_key: str | None = LEAGUE_Q,
                    svc: Service = Depends(get_service)):
    """This week's games: both lineups, points so far, projected finals and win chances."""
    league, _ = _league_or_503(svc, league_key, request)
    _, book = svc.league_book(league)
    week = league.current_week
    names = svc.players().set_index("gsis_id")
    proj = book.get(week)
    games = week_matchups(league, book)
    for player in (p for g in games for s in ("a", "b") for p in g[s]["players"]):
        pid = player["player_id"]
        known = names.loc[pid] if pid in names.index else None
        row = proj.loc[pid] if pid in proj.index else None
        player |= {"name": None if known is None else known["name"],
                   "position": None if known is None else known["position"],
                   "team": None if row is None else row["team"],
                   "opponent": None if row is None else row["opponent"],
                   "away": None if row is None else as_bool(row.get("away")),
                   "injury": None if row is None else row.get("injury") or None}
    left = svc.games_left(league.season, week)
    return {"league": league.name, "week": week, "games": games,
            "playoffs": week > league.regular_season_weeks, "season_over": league.over,
            "not_started": league.not_started(svc.projection_status()[0]),
            "live": any(0 < share < 1 for share in left.values()),
            "has_live_points": bool(league.live_points)}


@router.get("/league/review", response_model=schemas.SeasonReview, dependencies=EDGE)
def league_review(request: Request, league_key: str | None = LEAGUE_Q,
                  svc: Service = Depends(get_service)):
    """The regular season so far: luck, points left on the bench, and how the lineups our
    projections would have picked compare with the ones managers set."""
    league, _ = _league_or_503(svc, league_key, request)
    try:
        review = svc.season_review(league)
    except LeagueError as e:
        raise HTTPException(status_code=e.status, detail=str(e)) from e
    teams = [{"team_id": t.team_id, "name": t.name, **review["teams"][t.team_id]}
             for t in league.teams if t.team_id in review["teams"]]
    teams.sort(key=lambda t: (-t["wins"] - t["ties"] / 2, -t["points"]))
    return {"league": league.name, "season": league.season, "chances": review["chances"],
            "teams": teams}


@router.post("/trade/evaluate", response_model=schemas.TradeResult)
def trade_evaluate(req: schemas.TradeRequest, request: Request,
                   svc: Service = Depends(get_service)):
    league, _ = _league_or_503(svc, req.league, request)
    ratelimit.check(request, "compute", ratelimit.sims_cost(req.n_sims))
    _, book = svc.league_book(league)
    try:
        return sim.evaluate_trade(league, book, req.team_a, req.team_b, req.a_gives,
                                  req.b_gives, n_sims=req.n_sims, seed=0)
    except (ValueError, KeyError, StopIteration) as e:
        raise HTTPException(400, f"invalid trade: {e}") from e


# --------------------------------------------------------------------------- advisor
@router.get("/advisor/teams", response_model=schemas.AdvisorTeams)
def advisor_teams(request: Request, league_key: str | None = LEAGUE_Q,
                  svc: Service = Depends(get_service)):
    """Teams the advisor can analyze, and the one to open by default (MY_TEAM)."""
    league, _ = _league_or_503(svc, league_key, request)
    return {"default_team_id": svc.default_team(league),
            "teams": [{"team_id": t.team_id, "name": t.name, "owner": t.owner or t.name}
                      for t in league.teams]}


@router.get("/advisor/{team_id}", response_model=schemas.AdvisorReport)
def advisor(team_id: str, request: Request, league_key: str | None = LEAGUE_Q,
            svc: Service = Depends(get_service)):
    """Every recommendation for one team: start/sit, waiver adds/drops, K/DEF streaming,
    IR moves and stashes, and 2-team / 3-way trade ideas with drafted messages. All numbers
    come from the projections and the Monte Carlo simulator (no LLM). Cached per projection
    batch and league state, so only the first request after a change is slow (~6 s), and
    only that one counts against the caller's simulation budget."""
    _league_or_503(svc, league_key, request)
    try:
        return svc.advice(team_id, league_key, before_compute=lambda: ratelimit.check(
            request, "compute", ADVISOR_COST))
    except UnknownTeam as e:
        _not_found(e)
    except NoProjections as e:
        raise HTTPException(503, str(e)) from e


@router.post("/advisor/chat", response_model=schemas.ChatResponse)
def advisor_chat(req: schemas.ChatRequest, request: Request,
                 svc: Service = Depends(get_service)):
    """Ask the Advisor a question. An LLM (Gemini by default) answers using the advisor's
    own numbers via tool calls; it never makes up stats. At most two LLM calls per question.
    429 when the LLM is rate limited or the caller asked too much lately, 503 when no key
    is configured."""
    _league_or_503(svc, req.league, request)
    try:
        svc.chat_provider()  # no key: 503 before spending the caller's chat budget
        ratelimit.check(request, "chat")
        return svc.chat(req.team_id, req.message, [h.model_dump() for h in req.history],
                        league_key=req.league)
    except llm.LLMNotConfigured as e:
        raise HTTPException(503, str(e)) from e
    except llm.LLMBusy as e:
        raise HTTPException(429, llm.BUSY_MESSAGE, headers={"Retry-After": "60"}) from e
    except llm.LLMError as e:
        raise HTTPException(502, f"The Advisor couldn't answer: {e}") from e
    except UnknownTeam as e:
        _not_found(e)
    except NoProjections as e:
        raise HTTPException(503, str(e)) from e


# --------------------------------------------------------------------------- connect
@router.get("/connect/sleeper/{username}", response_model=schemas.SleeperLeagues)
def connect_sleeper(username: str, request: Request,
                    season: int | None = Query(None, ge=2017, le=2100)):
    """A Sleeper user's NFL leagues for the season (Sleeper's API is public: no login).
    Pick one and pass its key as ?league= to every league endpoint. Each lookup counts
    against the caller's league budget, like loading a new league."""
    ratelimit.check(request, "league")
    try:
        return sleeper_user_leagues(username, season)
    except LeagueError as e:
        raise HTTPException(status_code=e.status, detail=str(e)) from e


app.include_router(router)  # last: it copies the routes defined above
