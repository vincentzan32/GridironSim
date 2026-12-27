"""Everything the advisor needs, gathered into one plain object.

`build_context` is pure: the API's service layer loads the inputs (league, projections,
players table, Sleeper directory, recent form) and every advisor function works from the
result, which keeps them unit-testable with small hand-built leagues.
"""

from dataclasses import dataclass, field

import pandas as pd

from ffproj.ingest.sleeper_players import ir_eligible
from ffproj.simulate.engine import locked_starters
from ffproj.simulate.league import League

# Sleeper injury statuses that keep a player out of this week's game.
OUT_THIS_WEEK = {"Out", "IR", "PUP", "NFI", "Sus", "NA", "DNR", "COV"}
# ...and the ones with no known return date: treated as out for every remaining week in the
# baseline. The IR section values "if he returns" separately and says so.
OUT_INDEFINITELY = {"IR", "PUP", "NFI"}
FANTASY_POSITIONS = ("QB", "RB", "WR", "TE", "K", "DEF")


@dataclass
class PlayerInfo:
    player_id: str
    name: str
    position: str
    nfl_team: str | None = None
    injury_status: str | None = None
    injury_body_part: str | None = None
    injury_notes: str | None = None
    ir_eligible: bool = False


@dataclass
class Form:
    """A player's actual scoring this season (or last, if he barely played this one)."""
    ppg: float
    games: int
    season: int
    last_week: int  # last regular-season week he played in `season`


@dataclass
class AdvisorContext:
    league: League
    team_id: str
    book: dict[int, pd.DataFrame]       # projections, with unavailable players removed
    players: dict[str, PlayerInfo]      # every player the advisor may mention
    free_agents: list[str]              # projected in some remaining week, on no roster
    injured_free_agents: list[str]      # unrostered, injured, unprojected (IR stash pool)
    form: dict[str, Form] = field(default_factory=dict)
    raw_book: dict[int, pd.DataFrame] = field(default_factory=dict)  # before masking
    season: int = 0
    n_sims: int = 20000
    seed: int = 0
    locked: dict[str, str] = field(default_factory=dict)  # this week's started players
    started: set[str] = field(default_factory=set)  # NFL teams whose game this week has begun
    _memo: dict = field(default_factory=dict, repr=False, compare=False)

    @property
    def me(self):
        return self.league.team(self.team_id)

    @property
    def next_week(self) -> int:
        return self.league.current_week

    @property
    def weeks(self) -> list[int]:
        """Weeks that still matter: the rest of the regular season plus the playoffs."""
        return [w for w in self.league.sim_weeks if w in self.book]

    @property
    def playoff_weeks(self) -> list[int]:
        return [w for w in self.league.playoff_weeks if w in self.weeks]

    def info(self, pid: str) -> PlayerInfo:
        return self.players.get(pid) or PlayerInfo(pid, pid, "?")

    def mean(self, pid: str, week: int) -> float | None:
        proj = self.book.get(week)
        if proj is None or pid not in proj.index:
            return None
        return float(proj.at[pid, "mean"])

    def card(self, pid: str, week: int | None = None) -> dict:
        """A player as the API shows him, with his projection for `week` if given."""
        i = self.info(pid)
        d = {"player_id": pid, "name": i.name, "position": i.position, "team": i.nfl_team,
             "injury_status": i.injury_status}
        if week is not None:
            proj = self.book.get(week)
            has = proj is not None and pid in proj.index
            d["proj"] = round(float(proj.at[pid, "mean"]), 2) if has else None
            d["opponent"] = (proj.at[pid, "opponent"] if has and "opponent" in proj else None)
            away = proj.at[pid, "away"] if has and "away" in proj else None
            d["away"] = None if away is None or pd.isna(away) else bool(away)
            if not has:
                d["note"] = self.why_no_projection(pid, week)
        return d

    def why_no_projection(self, pid: str, week: int) -> str:
        i = self.info(pid)
        if i.injury_status in OUT_THIS_WEEK:
            return i.injury_status
        proj = self.book.get(week)
        teams = set(proj["team"].dropna()) if proj is not None and "team" in proj else set()
        if i.nfl_team and teams and i.nfl_team not in teams:
            return "bye"
        return "no projection"

    def ros_points(self, pid: str) -> float:
        """Sum of his projected means over the remaining weeks (zero for missing weeks, and
        for this week once his game has begun: those points can't move to another team)."""
        key = ("ros", pid)
        if key not in self._memo:
            self._memo[key] = sum(self.mean(pid, w) or 0.0 for w in self.weeks
                                  if not (w == self.next_week and pid in self.locked))
        return self._memo[key]

    def rostered(self) -> set[str]:
        return {p for t in self.league.teams for p in t.player_ids}

    def active_roster(self, team_id: str | None = None) -> list[str]:
        """Players outside IR slots."""
        t = self.league.team(team_id or self.team_id)
        return [p for p in t.player_ids if p not in t.reserve]

    def open_ir_slots(self, team_id: str | None = None) -> int:
        t = self.league.team(team_id or self.team_id)
        return max(0, self.league.ir_slots - len(t.reserve))

    def open_roster_spots(self, team_id: str | None = None) -> int | None:
        t = self.league.team(team_id or self.team_id)
        if self.league.max_active is None:
            return None
        size = t.roster_size if t.roster_size is not None else len(self.active_roster(t.team_id))
        return self.league.max_active - size


def mask_book(book: dict[int, pd.DataFrame], first_week: int, out_now: set[str],
              out_all: set[str]) -> dict[int, pd.DataFrame]:
    """Projections with unavailable players removed: `out_now` from `first_week` only,
    `out_all` from every week. A removed player scores zero and is never started. One who
    got hurt in this week's game keeps what he scored in it."""
    out = {}
    for w, df in book.items():
        gone = out_all | (out_now if w == first_week else set())
        if w == first_week and "left" in df:
            gone = gone - set(df.index[df["left"] < 1])
        out[w] = df[~df.index.isin(gone)] if gone else df
    return out


def build_context(league: League, team_id: str, book: dict[int, pd.DataFrame],
                  players: pd.DataFrame, directory: pd.DataFrame | None = None,
                  form: pd.DataFrame | None = None, season: int = 0, n_sims: int = 20000,
                  seed: int = 0, started: set[str] | None = None) -> AdvisorContext:
    """Assemble an AdvisorContext.

    players: our players table (gsis_id, name, position, sleeper_id).
    directory: Sleeper's slim directory (injury fields), optional.
    form: per player and season: player_id, season, games, ppg, last_week (optional).
    started: NFL teams whose game this week has begun, to tell "played" from "bye".
    """
    league.team(team_id)  # raises if unknown
    names = players.set_index("gsis_id")
    injuries = _injuries_by_gsis(players, directory)

    rostered = {p for t in league.teams for p in t.player_ids}
    reserve = {p for t in league.teams for p in t.reserve}
    status = {pid: row.get("injury_status") for pid, row in injuries.items()}
    out_now = reserve | set(league.unavailable_now) | {
        p for p, s in status.items() if s in OUT_THIS_WEEK}
    out_all = {p for p, s in status.items() if s in OUT_INDEFINITELY}
    masked = mask_book(book, league.current_week, out_now, out_all)

    weeks = [w for w in league.sim_weeks if w in masked]
    projected = set().union(*(set(masked[w].index) for w in weeks)) if weeks else set()
    free_agents = sorted(projected - rostered)

    injured_fa = sorted(
        p for p, row in injuries.items()
        if p not in rostered and p in names.index
        and names.at[p, "position"] in FANTASY_POSITIONS[:4]
        and row.get("injury_status") in OUT_THIS_WEEK and row.get("team"))

    info: dict[str, PlayerInfo] = {}
    nfl_team: dict[str, str] = {}
    book_pos: dict[str, str] = {}
    for w in sorted(book, reverse=True):  # the earliest week wins: it's the freshest team
        if "team" in book[w]:
            nfl_team.update(book[w]["team"].dropna().to_dict())
        book_pos.update(book[w]["position"].dropna().to_dict())
    for pid in rostered | projected | set(injured_fa):
        row = names.loc[pid] if pid in names.index else None
        inj = injuries.get(pid, {})
        st = inj.get("injury_status")
        info[pid] = PlayerInfo(
            player_id=pid,
            name=str(row["name"]) if row is not None and pd.notna(row["name"]) else pid,
            position=(str(row["position"]) if row is not None and pd.notna(row["position"])
                      else book_pos.get(pid, "?")),
            nfl_team=nfl_team.get(pid) or inj.get("team"),
            injury_status=st, injury_body_part=inj.get("injury_body_part"),
            injury_notes=inj.get("injury_notes"),
            ir_eligible=ir_eligible(st, league.ir_rules),
        )

    return AdvisorContext(league=league, team_id=team_id, book=masked, players=info,
                          free_agents=free_agents, injured_free_agents=injured_fa,
                          form=_form_map(form, season), raw_book=book, season=season,
                          n_sims=n_sims, seed=seed, locked=locked_starters(league, masked),
                          started=started or set())


def _injuries_by_gsis(players: pd.DataFrame, directory: pd.DataFrame | None) -> dict:
    """gsis_id -> Sleeper directory row (as a dict, NaN cleaned to None)."""
    if directory is None or directory.empty:
        return {}
    d = directory.astype(object).where(directory.notna(), None)
    by_sleeper = {r["sleeper_id"]: r for r in d.to_dict(orient="records")}
    out = {}
    for r in by_sleeper.values():  # the directory's own gsis id...
        if r.get("gsis_id"):
            out[r["gsis_id"]] = r
    sid = players.dropna(subset=["sleeper_id"]) if "sleeper_id" in players else players[:0]
    for g, s in zip(sid["gsis_id"], sid["sleeper_id"], strict=True):  # ...or our mapping
        if str(s) in by_sleeper:
            out[g] = by_sleeper[str(s)]
    return out


def _form_map(form: pd.DataFrame | None, season: int) -> dict[str, Form]:
    """This season's scoring if he played 3+ games, else last season's."""
    if form is None or form.empty:
        return {}
    out = {}
    for pid, g in form.groupby("player_id"):
        g = g.set_index("season")
        pick = None
        if season in g.index and g.at[season, "games"] >= 3:
            pick = season
        elif season - 1 in g.index and g.at[season - 1, "games"] >= 3:
            pick = season - 1
        elif season in g.index:
            pick = season
        if pick is not None:
            r = g.loc[pick]
            out[pid] = Form(ppg=float(r["ppg"]), games=int(r["games"]), season=int(pick),
                            last_week=int(r["last_week"]))
    return out
