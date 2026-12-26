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
from ffproj.ingest.league import (
    default_league_key,
    demo_league,
    fetch_league,
    is_cached,
    parse_league_key,
)
from ffproj.ingest.sleeper_players import load_directory
from ffproj.models.book import load_book
from ffproj.simulate.engine import QCOLS

log = logging.getLogger(__name__)
DIRECTORY_TTL = 3600  # re-read the (daily) Sleeper directory cache at most hourly
ADVICE_CACHE_SIZE = 16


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
                "select max(week) filter (where home_score is not null), "
                "min(week) filter (where home_score is null) from games "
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
        if self._players is None:
            with self.engine.connect() as conn:
                self._players = pd.read_sql("select * from players", conn)
        return self._players

    # ------------------------------------------------------------------ projections
    def book(self, scoring: str | None = None) -> tuple[int | None, dict[int, pd.DataFrame]]:
        """(season, {week: projections}) in a scoring format (default full PPR). A format
        that was never projected falls back to full PPR, so the app keeps working."""
        fmt = scoring or DEFAULT_FORMAT
        season, weeks, version, updated = self.projection_status(fmt)
        if season is None and fmt != DEFAULT_FORMAT:
            log.warning("no %s projections stored; using full PPR", fmt)
            return self.book(DEFAULT_FORMAT)
        key = (season, tuple(weeks), version, updated, fmt)
        with self._lock:
            if key != self._book_keys.get(fmt):
                self._books[fmt] = load_book(self.engine, season, weeks, fmt) if season else {}
                self._book_keys[fmt] = key
            return season, self._books[fmt]

    def week_or_next(self, week: int | None, scoring: str | None = None
                     ) -> tuple[int, int, pd.DataFrame]:
        season, book = self.book(scoring)
        if not book:
            raise LookupError("no projections stored yet: run scripts/predict.py")
        w = week if week is not None else min(book)
        if w not in book:
            raise LookupError(f"no projections for week {w} (available: {sorted(book)})")
        return season, w, book[w]

    @staticmethod
    def to_projection(pid: str, row: pd.Series, season: int, week: int) -> dict:
        return {
            "player_id": pid, "name": row.get("player_name"), "position": row["position"],
            "team": row.get("team"), "opponent": row.get("opponent"),
            "season": season, "week": week, "mean": round(float(row["mean"]), 2),
            "quantiles": {c[1:]: round(float(row[c]), 2) for c in QCOLS},
        }

    def recent_games(self, player_id: str, n: int = 8,
                     scoring: str | None = None) -> list[dict]:
        """Last n regular-season games, points in the scoring format."""
        with self.engine.connect() as conn:
            rows = conn.execute(text(
                f"select season, week, opponent, {_points_sql()} from player_weeks "
                "where player_id = :p and season_type = 'REG' "
                "order by season desc, week desc limit :n"),
                {"p": player_id, "n": n, "off": _catch_off(scoring)}).all()
        return [{"season": r[0], "week": r[1], "opponent": r[2], "points": round(r[3], 2)}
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
        return fetch_league(self.players(), season=season, key=key)

    def league_cached(self, key: str | None) -> bool:
        """Whether league(key) can answer without calling Sleeper or ESPN: the demo, the
        site's own league (refetched at most every 10 minutes, whoever asks), or a league
        fetched in the last 10 minutes."""
        if not key or key.strip().lower() in ("demo", default_league_key()):
            return True
        season, _ = self.book()
        return is_cached(key, season)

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
        if key not in self._form:
            with self.engine.connect() as conn:
                self._form[key] = pd.read_sql(text(
                    f"select player_id, season, count(*) as games, avg({_points_sql()}) as ppg, "
                    "max(week) as last_week "
                    "from player_weeks where season_type = 'REG' and season >= :s "
                    "group by player_id, season"), conn,
                    params={"s": season - 1, "off": _catch_off(scoring)})
        return self._form[key]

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
        season, book = self.book(league.scoring_format)
        if not book:
            raise NoProjections("no projections stored yet: run scripts/predict.py")
        if team_id not in {t.team_id for t in league.teams}:
            raise UnknownTeam(f"no team {team_id!r} in the league")
        return build_context(league, team_id, book, self.players(), self.directory(),
                             self.form(season, league.scoring_format), season=season,
                             n_sims=get_settings().advisor_sims, seed=0)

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
        key = (self._book_key_now(league.scoring_format), league.key, team_id,
               _league_fingerprint(league))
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


def _catch_off(scoring: str | None) -> float:
    """Points per catch to take off full PPR: 0 (ppr), 0.5 (half), 1 (std)."""
    return 1.0 - SCORING_FORMATS[scoring or DEFAULT_FORMAT]


def _points_sql() -> str:
    """Fantasy points in a format, from stored full-PPR points (bind :off = _catch_off)."""
    return "fantasy_points_ppr - :off * coalesce(receptions, 0)"


def _league_fingerprint(league) -> int:
    return hash((league.current_week, tuple(
        (t.team_id, tuple(t.player_ids), tuple(t.starters), tuple(t.reserve), t.wins,
         t.losses, t.ties) for t in league.teams)))
