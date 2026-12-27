"""Data access for the API. Projections are read from Postgres and cached in memory until the
weekly job writes a newer batch (detected via max(created_at)). There is one projection book
per scoring format (ppr, half, std); a league uses the one for its format."""

import logging
import re
import threading
import time
from datetime import UTC, datetime

import pandas as pd
from sqlalchemy import Engine, text

from ffproj.advisor import chat, llm
from ffproj.advisor.context import AdvisorContext, build_context
from ffproj.advisor.report import advise
from ffproj.config import DEFAULT_FORMAT, SCORING_FORMATS, get_settings
from ffproj.custom import actual_sql, adjust, projected_sql, split_format, ups_and_downs
from ffproj.ingest import scoreboard
from ffproj.ingest.league import (
    CACHE_TTL,
    default_league_key,
    demo_league,
    fetch_league,
    fetch_sleeper_results,
    is_cached,
    parse_league_key,
)
from ffproj.ingest.sleeper_players import load_directory
from ffproj.models.book import load_book
from ffproj.models.pairs import right_calls
from ffproj.simulate.engine import QCOLS
from ffproj.simulate.live import lock_started
from ffproj.simulate.season import season_review

log = logging.getLogger(__name__)
LIVE_TTL = 120  # seconds a league is reused while NFL games are on
DIRECTORY_TTL = 3600  # re-read the (daily) Sleeper directory cache at most hourly
ADVICE_CACHE_SIZE = 16
CUSTOM_BOOKS = 8  # custom-scoring projections kept in memory


# A game is over once it has a score, or 5 hours after kickoff (times are US Eastern): scores
# only arrive with the scheduled refresh, and the site shouldn't wait for it to move on.
GAME_OVER = ("(home_score is not null or coalesce(game_date + coalesce(gametime, '13:00')::time "
             "+ interval '5 hours' < now() at time zone 'America/New_York', false))")


# Whether a player_weeks row was an away game (null if the game isn't stored).
AWAY = ("(select g.away_team = player_weeks.team from games g "
        "where g.game_id = player_weeks.game_id)")


def as_bool(value) -> bool | None:
    return None if value is None or pd.isna(value) else bool(value)


class UnknownTeam(LookupError):
    pass


class NoProjections(LookupError):
    pass

POSITION_TOKENS = {"qb", "rb", "wr", "te", "k", "def"}
POSITION_ALIASES = {"dst": "def", "pk": "k"}


def _norm(text: str) -> str:
    """Lowercase, hyphens to spaces, drop other punctuation.

    "Amon-Ra St. Brown" -> "amon ra st brown"
    """
    return re.sub(r"[^a-z0-9 ]", "", text.lower().replace("-", " "))


class Service:
    def __init__(self, engine: Engine | None):
        self.engine = engine
        self._lock = threading.Lock()
        self._book_keys: dict[str, tuple] = {}            # format -> batch key
        self._books: dict[str, dict[int, pd.DataFrame]] = {}  # format -> {week: frame}
        self._players: pd.DataFrame | None = None
        self._directory: tuple[float, pd.DataFrame | None] | None = None
        self._form: dict[tuple, pd.DataFrame] = {}
        self._advice: dict[tuple, dict] = {}
        self._advice_lock = threading.Lock()
        self._provider: tuple[tuple, llm.Provider] | None = None
        self._season_players: tuple | None = None  # (book key, everyone with a game)
        self._accuracy: dict[tuple, dict] = {}
        self._reviews: dict[str, tuple] = {}  # league key -> (what it covers, review)
        self._demo: tuple[tuple, object] | None = None  # (book key, demo league)

    # ------------------------------------------------------------------ basics
    def _scalar(self, sql: str, **params):
        with self.engine.connect() as conn:
            return conn.execute(text(sql), params).scalar()

    def projection_status(self, scoring: str = DEFAULT_FORMAT
                          ) -> tuple[int | None, list[int], str | None, str | None]:
        """(season, weeks with projections, model_version, updated_at) of the stored batch
        in one scoring format. Weeks whose games are all finished are left out: their
        projections stay in the table as a record, but the app moves on to the next week."""
        with self.engine.connect() as conn:
            row = conn.execute(text(
                "select season, max(model_version), max(created_at) from projections "
                "where scoring = :f group by season order by season desc limit 1"),
                {"f": scoring}).first()
            if row is None:
                return None, [], None, None
            weeks = [r[0] for r in conn.execute(text(
                "select distinct week from projections where season = :s and scoring = :f "
                "order by week"), {"s": row[0], "f": scoring})]
            played, unplayed = conn.execute(text(
                f"select max(week) filter (where {GAME_OVER}), "
                f"min(week) filter (where not {GAME_OVER}) from games "
                "where season = :s and game_type = 'REG'"), {"s": row[0]}).one()
        if unplayed is not None:
            weeks = [w for w in weeks if w >= unplayed] or weeks[-1:]
        elif played is not None:  # season over: keep showing the last projected week
            weeks = weeks[-1:]
        return int(row[0]), weeks, row[1], str(row[2])

    def scoring_formats(self) -> list[str]:
        """Scoring formats with stored projections."""
        with self.engine.connect() as conn:
            have = {r[0] for r in conn.execute(text("select distinct scoring from projections"))}
        return [f for f in SCORING_FORMATS if f in have]

    def players(self) -> pd.DataFrame:
        players = self._players  # a local copy: book() clears the cache after a refresh
        if players is None:
            with self.engine.connect() as conn:
                players = self._players = pd.read_sql("select * from players", conn)
        return players

    # ------------------------------------------------------------------ projections
    def book(self, scoring: str | None = None) -> tuple[int | None, dict[int, pd.DataFrame]]:
        """(season, {week: projections}) in a scoring format (default full PPR). A format
        that was never projected falls back to full PPR, so the app keeps working."""
        fmt = scoring or DEFAULT_FORMAT
        base, extras = split_format(fmt)
        if extras:
            return self._custom_book(fmt, base, extras)
        season, weeks, version, updated = self.projection_status(fmt)
        if season is None and fmt != DEFAULT_FORMAT:
            log.warning("no %s projections stored; using full PPR", fmt)
            return self.book(DEFAULT_FORMAT)
        key = (season, tuple(weeks), version, updated, fmt)
        with self._lock:
            if key != self._book_keys.get(fmt):
                self._books[fmt] = load_book(self.engine, season, weeks, fmt) if season else {}
                if fmt in self._book_keys:  # a refresh ran: names, teams and form changed too
                    self._players, self._form = None, {}
                self._book_keys[fmt] = key
            return season, self._books[fmt]

    def _custom_book(self, fmt: str, base: str, extras: dict[str, float]
                     ) -> tuple[int | None, dict[int, pd.DataFrame]]:
        """The base format's projections, adjusted for a league's own rules."""
        season, book = self.book(base)
        if season is None:
            return season, book
        key = (self._book_keys.get(base) or self._book_keys.get(DEFAULT_FORMAT), fmt)
        with self._lock:
            if key == self._book_keys.get(fmt):
                return season, self._books[fmt]
        up, down = ups_and_downs(extras)
        with self.engine.connect() as conn:
            worth = pd.read_sql(text(
                f"select player_id, week, avg({projected_sql(up)}) as up, "
                f"avg({projected_sql(down)}) as down from market_projections "
                "where season = :s group by player_id, week"), conn, params={"s": season})
        by_week = {w: g.set_index("player_id") for w, g in worth.groupby("week")}
        none = worth.iloc[:0].set_index("player_id")
        out = {w: adjust(d, by_week.get(w, none)["up"], by_week.get(w, none)["down"],
                         quantiles=[c for c in QCOLS if c in d]) for w, d in book.items()}
        with self._lock:
            self._books[fmt], self._book_keys[fmt] = out, key
            custom = [f for f in self._books if "~" in f]
            for old in custom[:-CUSTOM_BOOKS]:
                del self._books[old], self._book_keys[old]
        return season, out

    def finished_teams(self, season: int, week: int) -> frozenset[str]:
        """NFL teams whose game in `week` is over."""
        with self.engine.connect() as conn:
            rows = conn.execute(text(
                "select home_team, away_team from games where season = :s and week = :w "
                f"and game_type = 'REG' and {GAME_OVER}"), {"s": season, "w": week}).all()
        return frozenset(t for r in rows for t in r)

    def games_left(self, season: int, week: int) -> dict[str, float]:
        """{NFL team: share of this week's game still to play}, for games that have started:
        the live scoreboard, or without it the finished games we have stored."""
        left = dict.fromkeys(self.finished_teams(season, week), 0.0)
        live = scoreboard.games_left(season, week) or {}
        left.update({t: share for t, share in live.items() if share < 1})
        return left

    def league_book(self, league) -> tuple[int | None, dict[int, pd.DataFrame]]:
        """The book a league's simulations use: its scoring format, with this week's
        games counted as far as they've been played."""
        season, book = self.book(league.scoring_format)
        if season is None or not league.live_points:
            return season, book
        return season, lock_started(book, league,
                                    self.games_left(season, league.current_week))

    def week_or_next(self, week: int | None, scoring: str | None = None
                     ) -> tuple[int, int, pd.DataFrame]:
        season, book = self.book(scoring)
        if not book:
            raise LookupError("no projections stored yet: run scripts/predict.py")
        w = week if week is not None else min(book)
        if w not in book:
            raise LookupError(f"no projections for week {w} (available: {sorted(book)})")
        return season, w, book[w]

    def rest_of_season(self, position: str | None, limit: int, scoring: str | None = None,
                       last_week: int = 17) -> dict:
        """Projected points added up over the weeks left. Most fantasy leagues finish in
        week 17, so week 18 only counts once it's all that remains. A game that has kicked
        off doesn't count: those points can't be picked up any more."""
        season, first, _ = self.week_or_next(None, scoring)
        _, book = self.book(scoring)
        weeks = [w for w in sorted(book) if w <= last_week] or sorted(book)
        started = set(self.games_left(season, first))
        by_week = pd.DataFrame({
            w: book[w]["mean"].where(~book[w]["team"].isin(started)) if w == first
            else book[w]["mean"] for w in weeks})
        info = pd.concat([book[w] for w in weeks])
        info = info[~info.index.duplicated()]  # a player's soonest week
        if position:
            by_week = by_week[info.loc[by_week.index, "position"] == position.upper()]
        by_week = by_week.dropna(how="all")
        total = by_week.sum(axis=1).nlargest(limit)
        return {"season": season, "weeks": weeks, "players": [{
            "player_id": pid, "name": info.at[pid, "player_name"],
            "position": info.at[pid, "position"], "team": info.at[pid, "team"],
            "injury": info.loc[pid].get("injury") or None,
            "total": round(float(points), 1),
            "per_game": round(float(by_week.loc[pid].mean()), 1),
            "weeks": [None if pd.isna(p) else round(float(p), 1) for p in by_week.loc[pid]],
        } for pid, points in total.items()]}

    @staticmethod
    def to_projection(pid: str, row: pd.Series, season: int, week: int,
                      left: dict[str, float] | None = None) -> dict:
        """`left` is games_left for that week, to mark games that have started: the numbers
        shown are still the ones from before kickoff."""
        return {
            "player_id": pid, "name": row.get("player_name"), "position": row["position"],
            "team": row.get("team"), "opponent": row.get("opponent"),
            "away": as_bool(row.get("away")),
            "injury": row.get("injury") or None,
            "game": game_state(row.get("team"), left),
            "wind": None if pd.isna(wind := row.get("wind")) else round(float(wind)),
            "season": season, "week": week, "mean": round(float(row["mean"]), 2),
            "quantiles": {c[1:]: round(float(row[c]), 2) for c in QCOLS},
        }

    def recent_games(self, player_id: str, n: int = 8,
                     scoring: str | None = None) -> list[dict]:
        """Last n regular-season games, points in the scoring format."""
        with self.engine.connect() as conn:
            rows = conn.execute(text(
                f"select season, week, opponent, {_points_sql(scoring)}, {AWAY} from player_weeks "
                "where player_id = :p and season_type = 'REG' "
                "order by season desc, week desc limit :n"),
                {"p": player_id, "n": n, "off": _catch_off(scoring)}).all()
        return [{"season": r[0], "week": r[1], "opponent": r[2], "points": round(r[3], 2),
                 "away": r[4]}
                for r in reversed(rows)]

    def search(self, q: str, limit: int = 20, week: int | None = None,
               scoring: str | None = None) -> list[dict]:
        """Forgiving player search, best projections first.

        Case and punctuation are ignored, and every word typed must appear somewhere in the
        name: "jamarr", "marr cha", "amonra" and "st brown" all work. Initials work too
        ("jsn", "cmc"). A word equal to a team ("det") also matches that team's players; a
        position ("wr", "k", "def"/"dst") only filters by position. With `week`, only players with a
        projection that week are returned (e.g. no one on a bye).
        """
        season, book = self.book(scoring)
        tokens = _norm(q).split()
        if not book or not tokens:
            return []
        if week is not None:
            pool = book.get(week, pd.DataFrame(columns=["player_name", "mean"]))
        else:
            pool = pd.concat([b for b in book.values() if not b.empty])
            pool = pd.concat([pool, self._unprojected(season)])
            pool = pool[~pool.index.duplicated()]
        normed = pool["player_name"].fillna("").map(_norm)
        names = normed.str.replace(" ", "", regex=False)
        initials = normed.map(lambda n: "".join(w[0] for w in n.split()))
        teams = pool["team"].fillna("").str.lower()
        positions = pool["position"].fillna("").str.lower()
        mask = pd.Series(True, index=pool.index)
        for tok in tokens:
            tok = POSITION_ALIASES.get(tok, tok)
            if tok in POSITION_TOKENS:
                mask &= positions == tok
            else:
                mask &= (names.str.contains(tok, regex=False) | (initials == tok)
                         | (teams == tok))
        hits = pool[mask].sort_values("mean", ascending=False).head(limit)
        return [{"player_id": pid, "name": r["player_name"], "position": r["position"],
                 "team": r["team"]} for pid, r in hits.iterrows()]

    def _unprojected(self, season: int) -> pd.DataFrame:
        """Everyone who played this season, for search: injured players have stats to look up
        but no projection. Reloaded with each projection batch."""
        key = self._book_keys.get(DEFAULT_FORMAT)
        if self._season_players is None or self._season_players[0] != key:
            with self.engine.connect() as conn:
                df = pd.read_sql(text(
                    "select distinct on (player_id) player_id, player_name, position, team "
                    "from player_weeks where season = :s order by player_id, week desc"), conn,
                    params={"s": season})
            self._season_players = (key, df.set_index("player_id").assign(mean=-1.0))
        return self._season_players[1]

    # ------------------------------------------------------------------ stats and accuracy
    def player_info(self, player_id: str) -> dict | None:
        """Name, position, latest team and age, for any player we have stats for."""
        p = self.players()
        p = p[p["gsis_id"] == player_id]
        if p.empty:
            return None
        r = p.iloc[0]
        with self.engine.connect() as conn:
            team = conn.execute(text(
                "select team from player_weeks where player_id = :p "
                "order by season desc, week desc limit 1"), {"p": player_id}).scalar()
        born = pd.to_datetime(r["birth_date"]) if pd.notna(r["birth_date"]) else None
        return {"player_id": player_id, "name": r["name"], "position": r["position"],
                "team": team,
                "age": None if born is None else round((pd.Timestamp.now() - born).days
                                                       / 365.25, 1)}

    def game_log(self, player_id: str, season: int, scoring: str | None = None) -> list[dict]:
        """Every regular-season game a player played: box score, points, and what we, Sleeper
        and ESPN projected for it."""
        fmt = scoring or DEFAULT_FORMAT
        with self.engine.connect() as conn:
            log = pd.read_sql(text(
                f"select week, team, opponent, {AWAY} as away, {_points_sql(scoring)} as points, "
                f"{', '.join(f'{sql} as {c}' for c, sql in STAT_LINE.items())} "
                "from player_weeks where player_id = :p "
                "and season = :s and season_type = 'REG' order by week"), conn,
                params={"p": player_id, "s": season, "off": _catch_off(fmt)})
            proj = past_projections(conn, season, fmt, player_id)
        rows = log.merge(proj, on="week", how="left").astype(object)
        return rows.where(rows.notna(), None).to_dict(orient="records")

    def seasons_played(self, player_id: str, scoring: str | None = None) -> list[dict]:
        """Season totals, newest first: games, points, points per game, stat line."""
        with self.engine.connect() as conn:
            df = pd.read_sql(text(
                f"select season, count(*) as games, sum({_points_sql(scoring)}) as points, "
                + ", ".join(f"sum({sql}) as {c}" for c, sql in STAT_LINE.items())
                + " from player_weeks where player_id = :p and season_type = 'REG' "
                "group by season order by season desc"), conn,
                params={"p": player_id, "off": _catch_off(scoring)})
        df.insert(3, "ppg", df["points"] / df["games"])
        df = df.astype(object)
        return df.where(df.notna(), None).to_dict(orient="records")

    def latest_played(self) -> int | None:
        """The last season with results. In August that isn't the season we project."""
        with self.engine.connect() as conn:
            return conn.execute(text("select max(season) from player_weeks")).scalar()

    def accuracy(self, season: int, scoring: str | None = None) -> dict:
        """How our projections, Sleeper's and ESPN's did against real results this season.
        Cached until new games come in (a dozen numbers from thousands of rows)."""
        fmt = scoring or DEFAULT_FORMAT
        with self.engine.connect() as conn:
            last = conn.execute(text("select max(week) from player_weeks where season = :s "
                                     "and season_type = 'REG'"), {"s": season}).scalar()
            key = (season, fmt, last)
            if key in self._accuracy:
                return self._accuracy[key]
            params = {"s": season, "off": _catch_off(fmt)}
            proj = past_projections(conn, season, fmt)
            real = pd.read_sql(text(
                f"select player_id, position, week, {_points_sql(scoring)} as points "
                "from player_weeks where season = :s and season_type = 'REG' "
                "and position in ('QB', 'RB', 'WR', 'TE')"), conn, params=params)
        out = {"season": season, "scoring": fmt, **score_sources(real.merge(
            proj, on=["player_id", "week"]))}
        _make_room(self._accuracy)
        self._accuracy[key] = out
        return out

    def draft_board(self, scoring: str | None = None) -> dict:
        """The coming season's draft board: ADP and projected points per player.

        For a league with its own rules, a position's points go up or down by what those
        rules were worth to that position over the last three seasons."""
        base, extras = split_format(scoring)
        with self.engine.connect() as conn:
            df = pd.read_sql(text(
                # Someone we couldn't match to a player of ours is stored as "sleeper-<id>".
                "select d.player_id, coalesce(p.sleeper_id, "
                "substring(d.player_id from '^sleeper-(.+)$')) as sleeper_id, d.season, d.name, "
                "d.position, d.team, d.age, adp, points, low, high, last_points, last_games, "
                "updated_at from draft_board d left join players p on p.gsis_id = d.player_id "
                "where scoring = :f and season = (select max(season) from draft_board) "
                "order by adp"),
                conn, params={"f": base})
            if df.empty:
                raise LookupError("The draft board isn't ready yet.")
            if extras:
                df = _custom_board(df, conn, base, extras)
        season, updated = int(df["season"].iloc[0]), str(df["updated_at"].max())
        players = df.drop(columns=["season", "updated_at"]).astype(object)
        return {"season": season, "updated": updated,
                "players": players.where(players.notna(), None).to_dict(orient="records")}

    # ------------------------------------------------------------------ league
    def league(self, key: str | None = None):
        """(league, unmatched players) for a league key ("sleeper:<id>", "espn:<id>",
        "demo"); no key means the site's own league. Raises RuntimeError when no key is given
        and none is configured, and ingest.league.LeagueError when a league can't load."""
        key = key or default_league_key()
        if not key:
            raise RuntimeError("No league configured: set LEAGUE_ID (see .env.example) or "
                               "connect a league.")
        season, book = self.book()
        if parse_league_key(key)[0] == "demo":
            if not book:
                raise RuntimeError("no projections stored yet")
            # Drafted from the projections, so rebuilt only when they change.
            book_key = self._book_keys.get(DEFAULT_FORMAT)
            if self._demo is None or self._demo[0] != book_key or book_key is None:
                lg = demo_league(book, season)
                lg.key = "demo"
                self._demo = (book_key, lg)
            return self._demo[1], []
        # Points and the game clock have to be about the same age, so while games are on a
        # league is re-read every two minutes instead of ten.
        week = min(book, default=0)
        on = any(0 < share < 1 for share in self.games_left(season, week).values()) if week else 0
        return fetch_league(self.players(), season=season, key=key,
                            ttl_seconds=LIVE_TTL if on else CACHE_TTL)

    def league_cached(self, key: str | None) -> bool:
        """Whether league(key) can answer without calling Sleeper or ESPN: the demo, the
        site's own league (refetched at most every 10 minutes, whoever asks), or a league
        fetched in the last 10 minutes."""
        if not key or key.strip().lower() in ("demo", default_league_key()):
            return True
        season, _ = self.book()
        return is_cached(key, season)

    def season_review(self, league) -> dict:
        """What has happened in a league this regular season (simulate.season). Kept until
        another week finishes, as past weeks don't change."""
        done = list(range(1, min(league.current_week - 1, league.regular_season_weeks) + 1))
        fmt = league.scoring_format
        covers = (league.season, len(done), self._book_key_now(fmt))
        hit = self._reviews.get(league.key)
        if hit and hit[0] == covers:
            return hit[1]
        platform, _, league_id = (league.key or default_league_key() or "").partition(":")
        results = league.results
        if platform == "sleeper" and done:
            results = fetch_sleeper_results(league.platform_id or league_id, done,
                                            self.players())
        with self.engine.connect() as conn:
            proj = past_projections(conn, league.season, fmt)
        players = self.players()
        out = season_review(results, proj, dict(zip(players["gsis_id"], players["position"],
                                                    strict=True)), league.slots)
        if len(self._reviews) >= ADVICE_CACHE_SIZE:
            self._reviews.pop(next(iter(self._reviews)))
        self._reviews[league.key] = (covers, out)
        return out

    # ------------------------------------------------------------------ advisor
    def directory(self) -> pd.DataFrame | None:
        """Sleeper's player directory (injuries), or None if it can't be loaded."""
        now = time.time()
        if self._directory is None or now - self._directory[0] > DIRECTORY_TTL:
            try:
                d = load_directory()
            except Exception as e:  # offline with no cache: advise without injury data
                log.warning("Sleeper directory unavailable: %s", e)
                d = None
            self._directory = (now, d)
        return self._directory[1]

    def form(self, season: int, scoring: str | None = None) -> pd.DataFrame:
        """Per player and season (this one and last): games, points per game (in the scoring
        format), last week."""
        key = (season, scoring or DEFAULT_FORMAT)
        cache = self._form  # a local copy, as in players()
        if key not in cache:
            with self.engine.connect() as conn:
                _make_room(cache)
                cache[key] = pd.read_sql(text(
                    "select player_id, season, count(*) as games, "
                    f"avg({_points_sql(scoring)}) as ppg, max(week) as last_week "
                    "from player_weeks where season_type = 'REG' and season >= :s "
                    "group by player_id, season"), conn,
                    params={"s": season - 1, "off": _catch_off(scoring)})
        return cache[key]

    @staticmethod
    def default_team(league) -> str:
        """In the site's own league, MY_TEAM matched on team name or manager name
        (case-insensitive); otherwise the first team. (A connected league's UI remembers
        which team is yours.) A league with no key was built for the site's own league."""
        own = league.key in ("", default_league_key())
        want = get_settings().my_team.strip().lower() if own else ""
        for t in league.teams:
            if want and want in (t.name.lower(), (t.owner or "").lower()):
                return t.team_id
        return league.teams[0].team_id

    def advisor_context(self, team_id: str, league=None,
                        league_key: str | None = None) -> AdvisorContext:
        league = league or self.league(league_key)[0]
        season, book = self.league_book(league)
        if not book:
            raise NoProjections("no projections stored yet: run scripts/predict.py")
        if team_id not in {t.team_id for t in league.teams}:
            raise UnknownTeam(f"no team {team_id!r} in the league")
        left = self.games_left(season, league.current_week)
        return build_context(league, team_id, book, self.players(), self.directory(),
                             self.form(season, league.scoring_format), season=season,
                             n_sims=get_settings().advisor_sims, seed=0,
                             started={t for t, share in left.items() if share < 1})

    def advice(self, team_id: str, league_key: str | None = None,
               before_compute=None) -> dict:
        """advise() for a team, cached until projections or the league's rosters change.

        The key combines the projection batch with a fingerprint of rosters, lineups,
        records and the current week, so a waiver pickup on the platform shows up on the
        next league refresh, while repeat visits are instant. `before_compute` is called
        just before a report is computed (never for a cached one): the API charges the
        caller's simulation budget there, and an exception it raises stops the work.
        """
        league, _ = self.league(league_key)
        left = self.games_left(league.season, league.current_week)
        # While games are on the points change every minute: a report is kept for ten.
        live = (int(time.time() // CACHE_TTL) if any(left.values())
                else hash(tuple(sorted(league.live_points.items()))))
        key = (self._book_key_now(league.scoring_format), league.key, team_id,
               _league_fingerprint(league), live, frozenset(left))
        with self._advice_lock:  # one computation at a time; the second caller hits cache
            if key not in self._advice:
                if before_compute is not None:
                    before_compute()
                t0 = time.time()
                report = advise(self.advisor_context(team_id, league))
                report["projection_version"] = key[0][2] if key[0] else None
                report["scoring_format"] = league.scoring_format
                report["generated_at"] = datetime.now(UTC).isoformat(timespec="seconds")
                report["seconds"] = round(time.time() - t0, 2)
                if len(self._advice) >= ADVICE_CACHE_SIZE:
                    self._advice.pop(next(iter(self._advice)))
                self._advice[key] = report
            return self._advice[key]

    def chat_provider(self) -> llm.Provider:
        """The configured LLM provider (client reused across requests). Raises
        llm.LLMNotConfigured when the provider's key is missing."""
        st = get_settings()
        key = (st.llm_provider, st.gemini_api_key, st.gemini_model, st.gemini_fallback_models,
               st.anthropic_api_key, st.anthropic_model)
        if self._provider is None or self._provider[0] != key:
            self._provider = (key, llm.get_provider(st))
        return self._provider[1]

    def chat(self, team_id: str, message: str, history: list[dict],
             league_key: str | None = None) -> dict:
        provider = self.chat_provider()  # fails fast before any advisor work
        tools = chat.AdvisorTools(self, team_id, league_key)
        return chat.answer(provider, tools, message, history)

    def _book_key_now(self, scoring: str | None = None):
        """The batch key of the book a format actually uses (after any fallback)."""
        self.book(scoring)
        fmt = scoring if scoring in self._book_keys else DEFAULT_FORMAT
        return self._book_keys.get(fmt)


# Box-score numbers shown on a player's page: name -> SQL. Made field goals are stored by
# distance, so they're added up here.
_FG_MADE = " + ".join(f"fg_made_{d}" for d in
                      ("0_19", "20_29", "30_39", "40_49", "50_59", "60_"))
STAT_LINE = {c: c for c in (
    "completions", "attempts", "passing_yards", "passing_tds", "passing_interceptions",
    "carries", "rushing_yards", "rushing_tds", "targets", "receptions", "receiving_yards",
    "receiving_tds", "fg_att", "pat_made", "def_sacks", "def_interceptions",
    "def_points_allowed",
)} | {"fg_made": _FG_MADE}

# Projections for past weeks of a season (:s) in a format (:f, :off), one row per player-week.
# Weeks before the site had this method (BLENDED_SINCE) come from the backtest; later ones are
# what it showed before kickoff.
BLENDED_SINCE = "lgbm-20261226"
PAST_PROJECTIONS = """
select player_id, week, ours, low, high, sleeper, espn, up, down from (
    select coalesce(b.player_id, p.player_id) as player_id, coalesce(b.week, p.week) as week,
           coalesce(p.now_mean, b.mean, p.mean) as ours, coalesce(p.now_q10, b.q10, p.q10) as low,
           coalesce(p.now_q90, b.q90, p.q90) as high
    from (select * from backtest_projections where season = :s and scoring = :f) b
    full join (select *, case when blended then mean end as now_mean,
                      case when blended then q10 end as now_q10,
                      case when blended then q90 end as now_q90
               from (select distinct on (player_id, week) player_id, week, mean,
                            (quantiles->>'0.10')::float as q10,
                            (quantiles->>'0.90')::float as q90,
                            model_version >= '{since}' as blended
                     from projections where season = :s and scoring = :f
                     order by player_id, week, created_at desc) latest
    ) p using (player_id, week)
) o full join (
    select player_id, week,
           max({points}) filter (where source = 'sleeper') as sleeper,
           max({points}) filter (where source = 'espn') as espn,
           avg({up}) as up, avg({down}) as down
    from market_projections where season = :s group by player_id, week
) m using (player_id, week) where true"""


def past_projections(conn, season: int, scoring: str, player_id: str | None = None
                     ) -> pd.DataFrame:
    """What we, Sleeper and ESPN projected in a season's past weeks, in a scoring format."""
    base, extras = split_format(scoring)
    up, down = ups_and_downs(extras)
    sql = PAST_PROJECTIONS.format(
        points=f"points - :off * coalesce(receptions, 0) + {projected_sql(extras)}",
        up=projected_sql(up), down=projected_sql(down), since=BLENDED_SINCE)
    d = pd.read_sql(text(sql + (" and player_id = :p" if player_id else "")), conn, params={
        "s": season, "f": base, "off": _catch_off(base),
        **({"p": player_id} if player_id else {})})
    if extras:
        d = adjust(d.astype({"ours": float, "low": float, "high": float}),
                   d["up"].astype(float), d["down"].astype(float), "ours", ["low", "high"])
    return d.drop(columns=["up", "down"])


def _custom_board(board: pd.DataFrame, conn, base: str, extras: dict[str, float]
                  ) -> pd.DataFrame:
    """Draft board points under a league's own rules (see Service.draft_board)."""
    season = int(board["season"].iloc[0])
    real = pd.read_sql(text(
        f"select player_id, position, season, sum({_points_sql(base)}) as points, "
        f"sum({actual_sql(extras)}) as extra from player_weeks where season_type = 'REG' "
        "and season between :s - 3 and :s - 1 group by player_id, position, season"), conn,
        params={"s": season, "off": _catch_off(base)})
    by_pos = real.groupby("position")[["extra", "points"]].sum()
    worth = board["position"].map(by_pos["extra"] / by_pos["points"]).fillna(0.0)
    last = real[real["season"] == season - 1].groupby("player_id")["extra"].sum()
    out = board.copy()
    for c in ("points", "low", "high"):
        out[c] = (board[c] * (1 + worth)).round(1)
    out["last_points"] = board["last_points"] + board["player_id"].map(last).fillna(0.0)
    return out


def game_state(team: str | None, left: dict[str, float] | None) -> str | None:
    """"live" or "final" once a team's game this week has started (`left` is games_left)."""
    share = (left or {}).get(team, 1)
    return None if share == 1 else "live" if share else "final"


ACCURACY_SOURCES = ("ours", "sleeper", "espn")
MIN_PROJECTED = 8.0  # "startable": the three sources' average projects at least this much


def score_sources(d: pd.DataFrame) -> dict:
    """Error of each source on the same player-games: those all three projected, for players
    worth starting (chosen by the average projection, never by the result)."""
    d = d.dropna(subset=list(ACCURACY_SOURCES))
    d = d[d[list(ACCURACY_SOURCES)].mean(axis=1) >= MIN_PROJECTED]

    def errors(g: pd.DataFrame) -> dict:
        return {s: {"mae": round(float((g[s] - g["points"]).abs().mean()), 3),
                    "rmse": round(float(((g[s] - g["points"]) ** 2).mean() ** 0.5), 3)}
                for s in ACCURACY_SOURCES}

    if d.empty:
        return {"games": 0, "overall": None, "by_position": [], "by_week": [],
                "in_range": None, "start_sit": {"calls": 0, "right": None}}
    return {
        "games": len(d), "overall": errors(d),
        "in_range": round(float(d["points"].between(d["low"], d["high"]).mean()), 3),
        "start_sit": right_calls(d, ACCURACY_SOURCES),
        "by_position": [{"position": p, "games": len(g), **errors(g)}
                        for p, g in d.groupby("position")],
        "by_week": [{"week": int(w), "games": len(g), **errors(g)} for w, g in d.groupby("week")],
    }


def _make_room(cache: dict, size: int = ADVICE_CACHE_SIZE) -> None:
    """Drop the oldest entries: custom scoring makes the number of formats open-ended."""
    while len(cache) >= size:
        cache.pop(next(iter(cache)))


def _catch_off(scoring: str | None) -> float:
    """Points per catch to take off full PPR: 0 (ppr), 0.5 (half), 1 (std)."""
    return 1.0 - SCORING_FORMATS[split_format(scoring)[0]]


def _points_sql(scoring: str | None) -> str:
    """Fantasy points in a format, from stored full-PPR points (bind :off = _catch_off)."""
    return ("fantasy_points_ppr - :off * coalesce(receptions, 0) + "
            + actual_sql(split_format(scoring)[1]))


def _league_fingerprint(league) -> int:
    return hash((league.current_week, tuple(
        (t.team_id, tuple(t.player_ids), tuple(t.starters), tuple(t.reserve), t.wins,
         t.losses, t.ties) for t in league.teams)))
