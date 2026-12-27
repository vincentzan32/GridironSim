"""Load a fantasy league (teams, rosters, schedule, standings) from Sleeper or ESPN.

A league is named by a key: "sleeper:<id>", "espn:<id>" or "demo". `fetch_league()` loads
one (the site's own league from LEAGUE_PLATFORM / LEAGUE_ID when no key is given). Each
platform has a pure conversion function (`league_from_sleeper`, `league_from_espn`) into
our platform-agnostic `League`, unit-tested with fake API responses.

Sleeper's API is public (league ID only). ESPN leagues load by ID when they're public; the
site's own private ESPN league can use the `espn_s2` and `SWID` cookies from `.env`, but
other people's private leagues aren't supported (see docs/multi-league.md).
"""

import logging
import re
import time
from collections import OrderedDict
from datetime import UTC, datetime, timedelta

import pandas as pd

from ffproj.config import (
    ALL_POSITIONS,
    DEFAULT_FORMAT,
    Settings,
    get_settings,
)
from ffproj.custom import RULES, league_format, sleeper_notes
from ffproj.ingest.sleeper_players import norm_name
from ffproj.ingest.tls import certificates
from ffproj.simulate.engine import n_rounds, seeds_from_bracket
from ffproj.simulate.league import DEFAULT_SLOTS, League, Matchup, Team
from ffproj.simulate.season import TeamWeek

log = logging.getLogger(__name__)


# ----------------------------------------------------------------------------- league keys

class LeagueError(Exception):
    """A league couldn't be loaded. `status` is the HTTP status the API answers with."""
    status = 502


class BadLeagueKey(LeagueError):
    status = 400


class LeagueNotFound(LeagueError):
    status = 404


class LeaguePrivate(LeagueError):
    status = 403


PLATFORMS = ("sleeper", "espn")
_LEAGUE_ID = re.compile(r"^\d{1,25}$")


def parse_league_key(key: str) -> tuple[str, str]:
    """'sleeper:123' -> ('sleeper', '123'); 'demo' -> ('demo', ''). Raises BadLeagueKey."""
    key = key.strip().lower()
    if key == "demo":
        return "demo", ""
    platform, _, league_id = key.partition(":")
    if platform not in PLATFORMS or not _LEAGUE_ID.match(league_id):
        raise BadLeagueKey(f"Unknown league {key!r}: expected sleeper:<id> or espn:<id>.")
    return platform, league_id


def default_league_key(settings: Settings | None = None) -> str | None:
    """The site's own league, from LEAGUE_PLATFORM / LEAGUE_ID (None if not configured)."""
    settings = settings or get_settings()
    platform = settings.league_platform.strip().lower()
    if platform == "demo":
        return "demo"
    if not settings.league_id:
        return None
    return f"{platform}:{settings.league_id.strip()}"


PLATFORM_LABELS = {"sleeper": "Sleeper", "espn": "ESPN", "demo": "demo"}


def platform_of(key: str | None) -> str:
    """'sleeper:123' -> 'sleeper'. A league with no key is the site's own league."""
    key = key or default_league_key() or ""
    return key.partition(":")[0].strip().lower()


def platform_label(key: str | None) -> str:
    """'sleeper:123' -> 'Sleeper', for copy like "your Sleeper league"."""
    p = platform_of(key)
    return PLATFORM_LABELS.get(p, p or "fantasy")



# ESPN lineup-slot label -> our slot name. Bench / IR slots are ignored.
ESPN_SLOT_MAP = {
    "QB": "QB", "RB": "RB", "WR": "WR", "TE": "TE",
    "RB/WR/TE": "FLEX", "RB/WR": "WRRB_FLEX", "WR/TE": "REC_FLEX", "OP": "SUPER_FLEX",
    "K": "K", "D/ST": "DEF",
}
UNAVAILABLE_STATUSES = {"OUT", "INJURY_RESERVE", "SUSPENSION"}
# ESPN team abbreviations that differ from nflverse's (used to match D/ST to a team code).
ESPN_TEAM_CODES = {"WSH": "WAS", "LAR": "LA"}
ESPN_FIRST_DOWNS = {211, 212, 213}  # its scoring ids for first downs
ESPN_CATCH = 53     # its scoring id for a reception
ESPN_TE = "6"       # its id for tight ends in a rule that pays positions differently
ESPN_DST = "16"
SLOT_ORDER = ["QB", "RB", "WR", "TE", "FLEX", "WRRB_FLEX", "REC_FLEX", "SUPER_FLEX", "K", "DEF"]


def build_id_map(players: pd.DataFrame) -> tuple[dict, dict]:
    """(espn_id -> gsis_id, (normalized name, position) -> gsis_id) from the players table."""
    by_espn = {str(e): g for e, g in zip(players["espn_id"], players["gsis_id"], strict=True)
               if e is not None and not pd.isna(e)}
    by_name = {}
    for g, n, p in zip(players["gsis_id"], players["name"], players["position"], strict=True):
        if isinstance(n, str):
            by_name.setdefault((norm_name(n), p), g)
    return by_espn, by_name


def _text(value) -> str | None:
    return None if value is None else str(value)


def league_from_espn(espn, players: pd.DataFrame, season: int,
                     week_points: dict[tuple[str, int], float] | None = None,
                     ) -> tuple[League, list[dict]]:
    """Convert an espn_api League. Returns (league, unmatched players) for reporting.
    `week_points` ({(team id, NFL week): points}) is only needed halfway through a two-week
    playoff round, when espn_api has just the round's total."""
    by_espn, by_name = build_id_map(players)
    s = espn.settings
    unmatched: list[dict] = []
    out_now: set[str] = set()

    # Matchup period -> NFL weeks (usually 1:1, but leagues can have 2-week periods).
    periods = {int(k): v for k, v in (getattr(s, "matchup_periods", None) or {}).items()}
    period_week = {p: weeks[0] for p, weeks in periods.items()} or None

    def to_week(period: int) -> int:
        return period_week.get(period, period) if period_week else period

    slots = {}
    for label, count in s.position_slot_counts.items():
        if count and label in ESPN_SLOT_MAP:
            slots[ESPN_SLOT_MAP[label]] = slots.get(ESPN_SLOT_MAP[label], 0) + count
    starter_slots = [slot for slot in SLOT_ORDER for _ in range(slots.get(slot, 0))]

    week = espn_week(espn)
    live: dict[str, float] = {}
    teams = []
    for t in espn.teams:
        pids, reserve = [], []
        lineup: dict[str, list] = {}  # slot -> who is in it
        for pl in t.roster:
            where = getattr(pl, "lineupSlot", "")
            is_dst = pl.position == "D/ST"
            if is_dst:  # a team defense: our id is the team code
                team = str(getattr(pl, "proTeam", "") or "").upper()
                gsis = ESPN_TEAM_CODES.get(team, team)
            else:
                gsis = by_espn.get(str(pl.playerId)) or by_name.get((norm_name(pl.name),
                                                                      pl.position))
            if where in ESPN_SLOT_MAP:
                lineup.setdefault(ESPN_SLOT_MAP[where], []).append(gsis)
            points = ((getattr(pl, "stats", None) or {}).get(week) or {}).get("points")
            if gsis is not None and points is not None:
                live[gsis] = float(points)
            if is_dst:
                pids.append(gsis)
                continue
            if pl.position not in ALL_POSITIONS:
                continue
            if gsis is None:
                unmatched.append({"team": t.team_name, "name": pl.name,
                                  "position": pl.position})
                continue
            pids.append(gsis)
            if where == "IR":
                reserve.append(gsis)
            if where == "IR" or (getattr(pl, "injuryStatus", None) or "") in UNAVAILABLE_STATUSES:
                out_now.add(gsis)
        starters = [lineup[slot].pop(0) if lineup.get(slot) else None for slot in starter_slots]
        owner = (getattr(t, "owners", None) or [{}])[0] or {}
        teams.append(Team(team_id=str(t.team_id), name=t.team_name, player_ids=pids,
                          wins=t.wins, losses=t.losses, ties=t.ties,
                          points_for=float(t.points_for),
                          owner=owner.get("displayName") or " ".join(
                              x for x in (owner.get("firstName"), owner.get("lastName")) if x),
                          owner_id=str(owner.get("id") or ""),
                          starters=starters if any(starters) else [], reserve=reserve,
                          roster_size=sum(getattr(pl, "lineupSlot", "") != "IR"
                                          for pl in t.roster),
                          division=_text(getattr(t, "division_id", None))))

    # Each team's schedule lists its opponent per matchup period; dedupe pairs.
    schedule, seen = [], set()
    for t in espn.teams:
        for period, opp in enumerate(t.schedule, start=1):
            if period > s.reg_season_count:
                break
            pair = (period, *sorted([str(t.team_id), str(opp.team_id)]))
            if pair[1] != pair[2] and pair not in seen:
                seen.add(pair)
                schedule.append(Matchup(to_week(period), pair[1], pair[2]))

    tiebreak = "head_to_head" if "H2H" in str(s.playoff_seed_tie_rule).upper() \
        else "points_for"
    playoff_rounds = espn_playoff_rounds(s, periods)
    league = League(
        name=s.name, season=season,
        current_week=week,
        regular_season_weeks=to_week(s.reg_season_count),
        playoff_teams=s.playoff_team_count, teams=teams, schedule=schedule, slots=slots,
        tiebreaker=tiebreak, unavailable_now=out_now,
        playoff_weeks=[w for r in playoff_rounds for w in r], playoff_rounds=playoff_rounds,
        actual_scores=(espn_playoff_scores(espn, playoff_rounds)
                       | unfinished_round(week_points or {}, playoff_rounds, week)),
        live_points=live, starter_slots=starter_slots,
        bench_slots=s.position_slot_counts.get("BE"),
        ir_slots=int(s.position_slot_counts.get("IR") or 0),
        ir_rules={"reserve_allow_out": 1},  # ESPN's IR takes players who are out or on IR
        trade_deadline=espn_deadline(getattr(s, "trade_deadline", 0), season, week),
        reseed=bool((getattr(s, "_raw_schedule_settings", None) or {}).get("playoffReseed")),
        median_game=bool(getattr(s, "median_scoring", False)),
        results=espn_results(espn, periods),
    )
    # ESPN keeps each team's seed (espn_api calls it `standing`).
    seeds = {str(t.team_id): int(getattr(t, "standing", 0) or 0) for t in espn.teams}
    if not league.remaining_weeks and sorted(seeds.values()) == list(range(1, len(seeds) + 1)):
        league.playoff_seeds = seeds
    # ESPN scoring items: {statId: points}. 53 is receptions; a league that lists scoring
    # items but not 53 gives 0 per catch (standard). No items at all: we can't tell.
    items = {int(x["id"]): float(x.get("points") or 0)
             for x in getattr(s, "scoring_format", None) or [] if "id" in x}
    points = {k: items[int(espn_id)] for k, (_, espn_id, *_) in RULES.items()
              if espn_id and int(espn_id) in items}
    # A rule can pay some positions differently: {position id: points}.
    by_position = {int(x["statId"]): {k: float(v) for k, v in x["pointsOverrides"].items()
                                      if k != ESPN_DST}
                   for x in (getattr(s, "_raw_scoring_settings", None) or {}).get(
                       "scoringItems", []) if x.get("pointsOverrides")}
    te_catch = by_position.get(ESPN_CATCH, {}).pop(ESPN_TE, None)
    if te_catch is not None:
        points["bonus_rec_te"] = te_catch - points.get("rec", 0.0)
    league.scoring_format = league_format(points) if items else DEFAULT_FORMAT
    if ESPN_FIRST_DOWNS & {i for i, worth in items.items() if worth}:
        league.notes.append("Your league gives points for first downs. Those aren't in the "
                            "projections.")
    if any(worth != items.get(stat, 0.0) for stat, rule in by_position.items()
           for worth in rule.values()):
        league.notes.append("Your league scores some positions differently. The projections "
                            "only count that for tight ends' catches.")
    return league, unmatched


def espn_week(espn) -> int:
    """The NFL week in progress. espn_api's `current_week` stops at the league's last week,
    so the final would never count as over; `scoringPeriodId` keeps going."""
    return max(int(getattr(espn, "current_week", 0) or 0),
               int(getattr(espn, "scoringPeriodId", 0) or 0))


def espn_results(espn, periods: dict[int, list]) -> list[TeamWeek]:
    """Every team's score in each finished regular-season matchup (no lineups: ESPN only
    sends those one week at a time)."""
    current = espn_week(espn)
    out = []
    for t in espn.teams:
        scores = getattr(t, "scores", None) or []
        for i, (opp, pts) in enumerate(zip(t.schedule, scores, strict=False), start=1):
            nfl_weeks = periods.get(i, [i])
            if i > espn.settings.reg_season_count or nfl_weeks[-1] >= current or pts is None:
                break
            bye = opp.team_id == t.team_id
            out.append(TeamWeek(int(nfl_weeks[0]), str(t.team_id),
                                None if bye else str(opp.team_id), float(pts)))
    return out


def espn_playoff_rounds(s, periods: dict[int, list]) -> list[list[int]]:
    """NFL weeks in each playoff round: the matchup periods after the regular season, one
    per round ([] for no playoffs). A period can span two weeks (a two-week round)."""
    k = min(int(getattr(s, "playoff_team_count", 0) or 0),
            int(getattr(s, "team_count", 0) or 10**6))
    if k < 2:
        return []
    reg = int(s.reg_season_count)
    n = n_rounds(k)
    if all(reg + r in periods for r in range(1, n + 1)):
        return [[int(w) for w in periods[reg + r]] for r in range(1, n + 1)]
    # No period map: rounds follow the last regular-season week, playoff_matchup_period_length
    # weeks each.
    length = int(getattr(s, "playoff_matchup_period_length", 0) or 1)
    last = int(periods[reg][-1]) if reg in periods else reg
    return [list(range(last + 1 + r * length, last + 1 + (r + 1) * length)) for r in range(n)]


def espn_deadline(ms: float | None, season: int, week: int, now: datetime | None = None
                  ) -> int | None:
    """The last NFL week trades go through, from ESPN's deadline (a time in milliseconds;
    0 = none). NFL weeks run Tuesday to Monday; week 1 starts the day after Labor Day."""
    if not ms:
        return None
    when = datetime.fromtimestamp(ms / 1000, UTC)
    sept_1 = datetime(season, 9, 1, tzinfo=UTC)
    week_1 = sept_1 + timedelta(days=-sept_1.weekday() % 7 + 1)
    last = (when - week_1).days // 7 + 1
    # Passed earlier this week: trades are already closed.
    return min(last, week - 1) if when <= (now or datetime.now(UTC)) else last


def unfinished_round(week_points: dict[tuple[str, int], float], rounds: list[list[int]],
                     week: int) -> dict[tuple[str, int], float]:
    """Scores for the finished weeks of a two-week playoff round that's still going."""
    done = {w for r in rounds if r and r[0] < week <= r[-1] for w in r if w < week}
    return {(t, w): points for (t, w), points in week_points.items() if w in done}


def espn_week_points(espn) -> dict[tuple[str, int], float]:
    """{(team id, NFL week): points} for every week played. Costs a request."""
    games = espn.espn_request.league_get(params={"view": "mMatchup"}).get("schedule") or []
    return {(str(side["teamId"]), int(w)): float(points)
            for g in games for side in (g.get("home"), g.get("away")) if side
            for w, points in (side.get("pointsByScoringPeriod") or {}).items()}


def espn_playoff_scores(espn, rounds: list[list[int]]) -> dict:
    """{(team_id, week): points} for playoff rounds already finished.

    espn_api gives each team one score per matchup period it played (byes included), in
    period order, so the score for round r is at index reg_season_count + r. ESPN reports
    a two-week round as one total; it goes on the round's first week (the simulator adds up
    a round's weeks, so the total is what counts) and the other weeks get 0.
    """
    done_before = espn_week(espn)
    reg = int(espn.settings.reg_season_count)
    out = {}
    for r, weeks in enumerate(rounds):
        if not weeks or weeks[-1] >= done_before:
            break
        for t in espn.teams:
            scores = getattr(t, "scores", None) or []
            if reg + r < len(scores) and scores[reg + r] is not None:
                out[(str(t.team_id), weeks[0])] = float(scores[reg + r])
                out.update({(str(t.team_id), w): 0.0 for w in weeks[1:]})
    return out


def demo_league(book: dict, season: int, n_teams: int = 8, reg_weeks: int = 16,
                playoff_teams: int = 4, seed: int = 7) -> League:
    """A fake 8-team league for demos/screenshots (LEAGUE_PLATFORM=demo).

    Teams snake-draft real players by their average projection over the remaining weeks,
    the way a manager values players, and start the best lineup by that same average ("set
    it and forget it"). So this week's matchups and byes give the Advisor real start/sit
    swaps, as in a real league. Roster rules match a typical Sleeper league (7 bench spots,
    1 IR spot). Past results are random but seeded.
    """
    import numpy as np

    from ffproj.simulate.engine import assign_slots
    rng = np.random.default_rng(seed)
    current = min(book)
    # Everyone with a remaining game (a player on bye this week still gets drafted).
    value = pd.concat([df["mean"] for df in book.values()], axis=1).mean(axis=1)
    position = pd.concat([df["position"] for df in book.values()]).groupby(level=0).first()
    pool = pd.DataFrame({"position": position, "value": value}).sort_values(
        "value", ascending=False, kind="stable")
    need = {"QB": 2, "RB": 5, "WR": 5, "TE": 2, "K": 1, "DEF": 1}
    rosters: list[list[str]] = [[] for _ in range(n_teams)]
    counts = [dict.fromkeys(need, 0) for _ in range(n_teams)]
    order = list(range(n_teams))
    rnd = 0
    picked_any = True
    # Stop once a whole round drafts nobody (e.g. the book has no kickers to fill K).
    while picked_any and any(sum(c.values()) < sum(need.values()) for c in counts):
        picked_any = False
        for t in (order if rnd % 2 == 0 else order[::-1]):
            for pid, row in pool.iterrows():
                pos = row["position"]
                if counts[t].get(pos, need.get(pos, 0)) < need.get(pos, 0):
                    rosters[t].append(pid)
                    counts[t][pos] += 1
                    pool = pool.drop(pid)
                    picked_any = True
                    break
        rnd += 1
    names = ["Gridiron Gurus", "Fourth & Long", "Hail Mary Heroes", "Blitz Brigade",
             "The Audibles", "End Zone Elite", "Pick Six Pack", "Red Zone Rebels"]
    managers = ["gurus_gm", "longshot", "hailmary22", "blitzer", "audible_al", "endzone",
                "pick6pat", "redzone_rx"]
    starter_slots = [s for s, n in DEFAULT_SLOTS.items() for _ in range(n)]

    def lineup(roster: list[str]) -> list:
        """Starters in starter_slots order, picked by season-long value."""
        assigned = assign_slots([(float(value[p]), position[p], p) for p in roster],
                                DEFAULT_SLOTS)
        by_slot: dict[str, list[str]] = {}
        for slot, pid in assigned:
            by_slot.setdefault(slot, []).append(pid)
        return [by_slot[s].pop(0) if by_slot.get(s) else None for s in starter_slots]
    ids = [str(i + 1) for i in range(n_teams)]
    schedule = []
    for w in range(1, reg_weeks + 1):  # circle-method round robin, repeated
        r = (w - 1) % (n_teams - 1)
        rot = [ids[0]] + ids[1:][r:] + ids[1:][:r]
        schedule += [Matchup(w, rot[i], rot[n_teams - 1 - i]) for i in range(n_teams // 2)]
    played = current - 1
    wins = dict.fromkeys(ids, 0)
    pf = dict.fromkeys(ids, 0.0)
    for m in schedule:
        if m.week <= played:
            sa, sb = rng.normal(115, 22), rng.normal(115, 22)
            pf[m.team_a] += sa
            pf[m.team_b] += sb
            wins[m.team_a if sa > sb else m.team_b] += 1
    teams = [Team(ids[i], names[i % len(names)], rosters[i], wins=wins[ids[i]],
                  losses=played - wins[ids[i]], points_for=round(pf[ids[i]], 1),
                  owner=managers[i % len(managers)], starters=lineup(rosters[i]),
                  roster_size=len(rosters[i]))
             for i in range(n_teams)]
    return League(name="Demo League", season=season, current_week=current,
                  regular_season_weeks=max(reg_weeks, current), playoff_teams=playoff_teams,
                  teams=teams, schedule=schedule,
                  playoff_weeks=[max(reg_weeks, current) + 1, max(reg_weeks, current) + 2],
                  starter_slots=starter_slots, bench_slots=7, ir_slots=1)


# ----------------------------------------------------------------------------- Sleeper

SLEEPER_API = "https://api.sleeper.app/v1"
# Sleeper's roster_positions labels already match our slot names; bench/IR/taxi/IDP ignored.
SLEEPER_SLOTS = {"QB", "RB", "WR", "TE", "FLEX", "WRRB_FLEX", "REC_FLEX", "SUPER_FLEX",
                 "K", "DEF"}


def sleeper_playoff_rounds(league: dict) -> list[list[int]]:
    """Weeks in each bracket round, starting at playoff_week_start ([] for no playoffs).

    Sleeper's playoff_round_type: 0 = one week per round, 1 = a two-week championship,
    2 = two weeks per round.
    """
    s = league.get("settings") or {}
    k = min(int(s.get("playoff_teams") or 0), int(league.get("total_rosters") or 10**6))
    if k < 2:
        return []
    rtype = int(s.get("playoff_round_type") or 0)
    n = n_rounds(k)
    lengths = [2 if rtype == 2 or (rtype == 1 and r == n - 1) else 1 for r in range(n)]
    week = int(s.get("playoff_week_start") or 15)
    rounds = []
    for length in lengths:
        rounds.append(list(range(week, week + length)))
        week += length
    return rounds


def sleeper_regular_season(league: dict) -> int:
    """The last week of the regular season: the one before the playoffs, or week 17 (the last
    week most leagues use) when the league is set to have no playoffs."""
    s = league.get("settings") or {}
    if "playoff_teams" in s and not s["playoff_teams"]:
        return 17
    return int(s.get("playoff_week_start") or 15) - 1


def sleeper_playoff_weeks(league: dict) -> list[int]:
    """Every playoff week, in order."""
    return [w for r in sleeper_playoff_rounds(league) for w in r]


def sleeper_week(state: dict, league: dict) -> int:
    """The fantasy week a Sleeper league is in, from Sleeper's /state/nfl.

    Sleeper starts counting weeks again in the NFL playoffs and the offseason, and moves on to
    the next season while people still look at last season's league. A league whose season
    is over is in the week after its last one, so all its games count as played.
    """
    reg_end = sleeper_regular_season(league)
    over = max([reg_end, *sleeper_playoff_weeks(league)]) + 1
    now, season = int(state.get("season") or 0), int(league.get("season") or 0)
    phase = state.get("season_type") or "regular"
    if now > season or (now == season and phase not in ("regular", "pre")):
        return over
    if now < season or phase == "pre":
        return 1
    return min(max(1, int(state.get("week") or 1)), over)


def sleeper_id_lookup(players: pd.DataFrame):
    """A function from Sleeper id to our player id (None for players we don't have)."""
    ids = {str(s): g for s, g in zip(players["sleeper_id"], players["gsis_id"], strict=True)
           if s is not None and not pd.isna(s)}
    return lambda sid: ids.get(str(sid))


def results_from_sleeper(matchups: dict[int, list[dict]], to_gsis) -> list[TeamWeek]:
    """Finished weeks from raw /matchups/{week} responses: scores, lineups, and what every
    rostered player scored. A week nobody scored in (not played) is left out."""
    out = []
    for week, rows in sorted(matchups.items()):
        if not any(m.get("points") for m in rows):
            continue
        for m in rows:
            opp = [str(o["roster_id"]) for o in rows if o is not m
                   and m.get("matchup_id") is not None and o.get("matchup_id") == m["matchup_id"]]
            # custom_points: a score the commissioner corrected by hand.
            points = m.get("custom_points")
            out.append(TeamWeek(
                week, str(m["roster_id"]), opp[0] if opp else None,
                float(m.get("points") or 0.0) if points is None else float(points),
                [g for s in m.get("starters") or [] if (g := to_gsis(s))],
                {g: float(p or 0.0) for s, p in (m.get("players_points") or {}).items()
                 if (g := to_gsis(s))}))
    return out


def fetch_sleeper_results(league_id: str, weeks: list[int], players: pd.DataFrame
                          ) -> list[TeamWeek]:
    """Every finished week of a Sleeper league."""
    pages = _sleeper_pages([f"/league/{league_id}/matchups/{w}" for w in weeks])
    matchups = {w: page or [] for w, page in zip(weeks, pages, strict=True)}
    return results_from_sleeper(matchups, sleeper_id_lookup(players))


def sleeper_seeds(games: list[dict], league: League) -> dict[str, int]:
    """{team id: playoff seed} from Sleeper's /winners_bracket; {} if we can't tell.

    Each game has a number (m), two sides (t1, t2: roster ids) and, for a side that won its
    way there, the game it came from (t1_from: {"w": 1}). p = 1 marks the final.
    """
    by_number = {g.get("m"): g for g in games}
    k = min(league.playoff_teams, len(league.teams))

    def side(game: dict, name: str):
        won = (game.get(f"{name}_from") or {}).get("w")
        return tree(by_number[won]) if won is not None else str(game[name])

    def tree(game: dict) -> tuple:
        return side(game, "t1"), side(game, "t2")

    order = sorted(league.teams, key=lambda t: (-(t.wins + 0.5 * t.ties), -t.points_for))
    standings = {t.team_id: i for i, t in enumerate(order, start=1)}
    try:
        final = next(g for g in games if g.get("p") == 1)
        return seeds_from_bracket(tree(final), standings, k) or {}
    except (StopIteration, KeyError, ValueError):  # no bracket yet, or a team missing from it
        return {}


def league_from_sleeper(league: dict, rosters: list[dict], users: list[dict],
                        matchups: dict[int, list[dict]], nfl_week: int,
                        players: pd.DataFrame, bracket: list[dict] | None = None,
                        ) -> tuple[League, list[dict]]:
    """Convert raw Sleeper API JSON into our League. Pure function (no network).

    `matchups` maps week -> the /matchups/{week} response for every week we need:
    remaining regular-season weeks (teams sharing a `matchup_id` play each other) and
    completed playoff weeks (their `points` become actual scores in the bracket sim).
    """
    gsis_pos = dict(zip(players["gsis_id"], players["position"], strict=True))
    to_gsis = sleeper_id_lookup(players)

    users_by_id = {u["user_id"]: u for u in users}
    unmatched: list[dict] = []
    out_now: set[str] = set()
    teams = []
    for r in rosters:
        tid = str(r["roster_id"])
        user = users_by_id.get(r.get("owner_id")) or {}
        owner = user.get("display_name") or ""
        name = (user.get("metadata") or {}).get("team_name") or owner or f"Team {tid}"
        reserve = {str(x) for x in r.get("reserve") or []}  # players in IR slots
        taxi = {str(x) for x in r.get("taxi") or []}
        pids, reserve_ids = [], []
        for sid in r.get("players") or []:
            # Team defenses are in the players table too, keyed by Sleeper's team code ("DET").
            gsis = to_gsis(sid)
            if gsis is None:
                unmatched.append({"team": name, "sleeper_id": str(sid)})
                continue
            if gsis_pos.get(gsis) not in ALL_POSITIONS:
                continue
            pids.append(gsis)
            if str(sid) in reserve:
                out_now.add(gsis)
                reserve_ids.append(gsis)
        starters = [None if str(sid) == "0" else to_gsis(sid) for sid in r.get("starters") or []]
        n_players = len(r.get("players") or [])
        st = r.get("settings") or {}
        pf = float(st.get("fpts", 0)) + float(st.get("fpts_decimal", 0)) / 100
        teams.append(Team(tid, name, pids, wins=int(st.get("wins", 0)),
                          losses=int(st.get("losses", 0)), ties=int(st.get("ties", 0)),
                          points_for=round(pf, 2), owner=owner,
                          owner_id=str(r.get("owner_id") or ""), starters=starters,
                          reserve=reserve_ids,
                          roster_size=n_players - len(reserve) - len(taxi),
                          division=_text(st.get("division"))))

    s = league.get("settings") or {}
    reg_end = sleeper_regular_season(league)
    playoff_weeks = sleeper_playoff_weeks(league)
    actual = {(str(m["roster_id"]), w): float(m.get("points") or 0.0)
              for w in playoff_weeks if w < nfl_week for m in matchups.get(w, [])}

    # Points so far this week. Whether a player's game is over is decided elsewhere.
    live = {g: float(pts or 0.0) for m in matchups.get(nfl_week, [])
            for sid, pts in (m.get("players_points") or {}).items() if (g := to_gsis(sid))}

    schedule = []
    for week in sorted(w for w in matchups if w <= reg_end):
        pairs: dict[int, list[str]] = {}
        for m in matchups[week]:
            if m.get("matchup_id") is not None:
                pairs.setdefault(m["matchup_id"], []).append(str(m["roster_id"]))
        for ids in pairs.values():
            if len(ids) == 2:
                schedule.append(Matchup(week, *sorted(ids)))

    slots: dict[str, int] = {}
    positions = league.get("roster_positions") or []
    for pos in positions:
        if pos in SLEEPER_SLOTS:
            slots[pos] = slots.get(pos, 0) + 1
    deadline = s.get("trade_deadline")

    lg = League(
        name=league.get("name", "Sleeper league"), season=int(league.get("season", 0)),
        current_week=max(1, nfl_week), regular_season_weeks=reg_end,
        playoff_teams=int(s.get("playoff_teams", 4) or 0), teams=teams, schedule=schedule,
        slots=slots or dict(DEFAULT_SLOTS), tiebreaker="points_for", unavailable_now=out_now,
        playoff_weeks=playoff_weeks, playoff_rounds=sleeper_playoff_rounds(league),
        actual_scores=actual, live_points=live,
        # Sleeper's playoff_seed_type 1 = re-seed each round; league_average_match 1 = every
        # team also plays the league median each regular-season week.
        reseed=int(s.get("playoff_seed_type") or 0) == 1,
        median_game=int(s.get("league_average_match") or 0) == 1,
        best_ball=int(s.get("best_ball") or 0) == 1,
        pickups_off=int(s.get("disable_adds") or 0) == 1,
        trades_off=int(s.get("disable_trades") or 0) == 1,
        starter_slots=[p for p in positions if p in SLEEPER_SLOTS],
        bench_slots=sum(p == "BN" for p in positions) if positions else None,
        ir_slots=int(s.get("reserve_slots") or 0),
        ir_rules={k: v for k, v in s.items() if k.startswith("reserve_allow_")},
        # Sleeper uses 99 for "no deadline".
        trade_deadline=None if deadline in (None, 0, 99) else int(deadline),
    )
    scoring = league.get("scoring_settings") or {}
    lg.scoring_format = league_format(scoring)
    lg.notes = sleeper_notes(scoring)
    lg.playoff_seeds = sleeper_seeds(bracket or [], lg)
    return lg, unmatched


def _sleeper_get(client, path: str):
    """GET a Sleeper API path. None if there's no such thing (Sleeper answers 404, or "null");
    network trouble becomes a LeagueError (502)."""
    import httpx
    try:
        r = client.get(path)
        if r.status_code == 404:
            return None
        r.raise_for_status()
        return r.json()
    except (httpx.HTTPError, ValueError) as e:  # ValueError: a body that isn't JSON
        raise LeagueError(f"Sleeper didn't answer ({e.__class__.__name__}); try again.") from e


def _sleeper_pages(paths: list[str]) -> list:
    """Several Sleeper pages at once, in the order asked for. One at a time, a league with a
    whole season ahead of it took 20 round trips."""
    from concurrent.futures import ThreadPoolExecutor

    import httpx
    with (httpx.Client(base_url=SLEEPER_API, timeout=15, verify=certificates()) as c,
          ThreadPoolExecutor(6) as pool):
        return list(pool.map(lambda path: _sleeper_get(c, path), paths))


def sleeper_renewal(league: dict, users: list[dict], state: dict) -> str | None:
    """The id of this league's current season, if it was renewed: Sleeper gives a league a new
    id every year. None until the new one has drafted, so last season stays up until then.

    A league only links back to the one before it, so we look for it among the leagues of the
    managers most likely to still be in it (the commissioner first).
    """
    latest, last = None, str(league.get("league_id"))
    managers = sorted(users, key=lambda u: not u.get("is_owner"))[:3]
    now = int(state.get("league_season") or state.get("season") or 0)
    for season in range(int(league.get("season") or now), now):
        pages = _sleeper_pages([f"/user/{u['user_id']}/leagues/nfl/{season + 1}"
                                for u in managers])
        new = next((lg for page in pages for lg in page or []
                    if str(lg.get("previous_league_id")) == last), None)
        if new is None:
            break
        last = str(new["league_id"])
        if new.get("status") not in ("pre_draft", "drafting"):
            latest = last
    return latest


def fetch_sleeper(league_id: str, players: pd.DataFrame) -> tuple[League, list[dict]]:
    base = f"/league/{league_id}"
    league, rosters, users, state = _sleeper_pages(
        [base, f"{base}/rosters", f"{base}/users", "/state/nfl"])
    if league is None:
        raise LeagueNotFound(f"No Sleeper league with ID {league_id}.")
    renewed = sleeper_renewal(league, users or [], state or {})
    if renewed:
        return fetch_sleeper(renewed, players)
    reg_end = sleeper_regular_season(league)
    nfl_week = sleeper_week(state or {}, league)
    weeks = list(range(max(1, nfl_week), reg_end + 1))
    # Finished playoff rounds, and the one being played (for points so far).
    weeks += [w for w in sleeper_playoff_weeks(league) if w <= nfl_week]
    started = nfl_week > reg_end and bool(sleeper_playoff_rounds(league))
    pages = _sleeper_pages([f"{base}/matchups/{w}" for w in weeks]
                           + ([f"{base}/winners_bracket"] if started else []))
    bracket = pages.pop() if started else None
    matchups = {w: page or [] for w, page in zip(weeks, pages, strict=True)}
    lg, unmatched = league_from_sleeper(league, rosters or [], users or [], matchups, nfl_week,
                                        players, bracket)
    lg.platform_id = league_id
    return lg, unmatched


# ----------------------------------------------------------------------------- dispatch

def fetch_espn(league_id: str, players: pd.DataFrame, season: int,
               espn_s2: str | None = None, swid: str | None = None
               ) -> tuple[League, list[dict]]:
    """A public ESPN league (or a private one, given its owner's cookies)."""
    from espn_api.football import League as EspnLeague
    from espn_api.requests.espn_requests import ESPNAccessDenied, ESPNInvalidLeague
    try:
        espn = EspnLeague(league_id=int(league_id), year=season, espn_s2=espn_s2, swid=swid)
    except ESPNAccessDenied as e:
        raise LeaguePrivate(f"ESPN league {league_id} is private. Ask the league manager to "
                            "make it viewable to the public (League settings), or use "
                            "Sleeper.") from e
    except ESPNInvalidLeague as e:
        raise LeagueNotFound(f"No ESPN league with ID {league_id} for {season}.") from e
    except Exception as e:  # network, ESPN outages, unexpected payloads
        raise LeagueError(f"ESPN didn't answer ({e.__class__.__name__}); try again.") from e
    league, unmatched = league_from_espn(espn, players, season)
    if any(r[0] < league.current_week <= r[-1] for r in league.playoff_rounds):
        try:
            week_points = espn_week_points(espn)
        except Exception as e:
            raise LeagueError(f"ESPN didn't answer ({e.__class__.__name__}); try again.") from e
        league, unmatched = league_from_espn(espn, players, season, week_points)
    return league, unmatched


CACHE_SIZE = 64  # most recently used leagues kept in memory
CACHE_TTL = 600   # seconds a fetched league is reused before asking the platform again
_cache: OrderedDict = OrderedDict()


def is_cached(key: str, season: int, ttl_seconds: int = CACHE_TTL) -> bool:
    """Whether fetch_league would answer from memory, without calling the platform."""
    try:
        platform, league_id = parse_league_key(key)
    except BadLeagueKey:
        return False
    hit = _cache.get((f"{platform}:{league_id}", season))
    return hit is not None and time.time() - hit[0] < ttl_seconds


def fetch_league(players: pd.DataFrame, settings: Settings | None = None,
                 season: int | None = None, ttl_seconds: int = CACHE_TTL,
                 key: str | None = None) -> tuple[League, list]:
    """Fetch a league by key (default: the site's own league), cached for `ttl_seconds`.

    Raises RuntimeError when no key is given and no league is configured, and LeagueError
    (with an HTTP status) when a league can't be loaded.
    """
    settings = settings or get_settings()
    own = default_league_key(settings)
    key = key or own
    if not key:
        raise RuntimeError("LEAGUE_ID is not set (see .env.example)")
    platform, league_id = parse_league_key(key)
    key = f"{platform}:{league_id}"
    if season is None:
        from ffproj.ingest.nflverse import upcoming_season
        season = upcoming_season()
    ck = (key, season)
    if ck in _cache and time.time() - _cache[ck][0] < ttl_seconds:
        _cache.move_to_end(ck)
        return _cache[ck][1]

    if platform == "sleeper":
        result = fetch_sleeper(league_id, players)
    else:
        # Cookies from .env only ever go to the site's own league.
        cookies = ({"espn_s2": settings.espn_s2 or None, "swid": settings.espn_swid or None}
                   if key == own else {})
        try:
            result = fetch_espn(league_id, players, season, **cookies)
        except LeagueNotFound:  # ESPN leagues keep their id, but this one isn't renewed yet
            try:
                result = fetch_espn(league_id, players, season - 1, **cookies)
            except LeagueError:
                result = None
            if result is None:
                raise
    result[0].key = key
    _cache[ck] = (time.time(), result)
    _cache.move_to_end(ck)
    while len(_cache) > CACHE_SIZE:
        _cache.popitem(last=False)
    return result


_USERNAME = re.compile(r"^[\w.-]{1,40}$")


def sleeper_user_leagues(username: str, season: int | None = None) -> dict:
    """A Sleeper user's NFL leagues for a season: {user, season, leagues: [...]}, each league
    with its key and scoring format, so the UI can list them before loading one."""
    import httpx
    username = username.strip()
    if not _USERNAME.match(username):
        raise BadLeagueKey("That doesn't look like a Sleeper username.")
    with httpx.Client(base_url=SLEEPER_API, timeout=15, verify=certificates()) as c:
        user = _sleeper_get(c, f"/user/{username}")  # safe: checked against _USERNAME
        if not user:
            raise LeagueNotFound(f"No Sleeper user named {username!r}.")
        if season is None:
            state = _sleeper_get(c, "/state/nfl") or {}
            season = int(state.get("league_season") or state.get("season"))
        leagues = _sleeper_get(c, f"/user/{user['user_id']}/leagues/nfl/{season}") or []
    return {
        "user": {"user_id": str(user["user_id"]), "display_name": user.get("display_name")
                 or username},
        "season": season,
        "leagues": [{
            "key": f"sleeper:{lg['league_id']}", "league_id": str(lg["league_id"]),
            "name": lg.get("name") or "Sleeper league", "season": int(lg.get("season") or season),
            "teams": int(lg.get("total_rosters") or 0), "status": lg.get("status"),
            "scoring_format": league_format(lg.get("scoring_settings") or {}),
        } for lg in leagues],
    }
