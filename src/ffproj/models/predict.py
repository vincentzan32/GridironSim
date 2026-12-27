"""Generate projections for an upcoming week with the production model and store them.

There is one offense model per scoring format (full PPR, half PPR, standard) in
model_artifacts/current/<format>/, and one kicker/defense model shared by all formats in
current/special/ (their scoring has no receptions, so it's the same in every format).
Projections are stored per format.
"""

import json
import logging
from datetime import UTC, datetime
from zoneinfo import ZoneInfo

import pandas as pd
from sqlalchemy import Engine, text

from ffproj.config import DEFAULT_FORMAT, POSITIONS, PROJECT_ROOT, SCORING_FORMATS
from ffproj.db.models import Projection
from ffproj.db.upsert import upsert_df
from ffproj.features.build import build_features, inference_targets
from ffproj.features.context import DOUBTFUL
from ffproj.features.load import Tables, load_tables
from ffproj.ingest.sleeper_players import OUT_STATUSES, load_directory
from ffproj.models.blend import blend, market_wide
from ffproj.models.book import load_book  # noqa: F401  (re-exported)
from ffproj.models.train import ModelSet, target_names
from ffproj.models.wind import apply_wind

log = logging.getLogger(__name__)
PRODUCTION_DIR = PROJECT_ROOT / "model_artifacts" / "current"


class ProductionModel:
    """The offense model plus the kicker/defense model behind one `predict`.

    Each row goes to the model for its position. Without a K/DEF model (older artifacts),
    kicker and defense rows are dropped from the output.
    """

    def __init__(self, offense: ModelSet, special: ModelSet | None = None):
        self.offense, self.special = offense, special

    def predict(self, df: pd.DataFrame) -> pd.DataFrame:
        is_special = df["position"].astype(str).isin(["K", "DEF"])
        parts = []
        if (~is_special).any():
            parts.append(self.offense.predict(df[~is_special]))
        if is_special.any() and self.special is not None:
            parts.append(self.special.predict(df[is_special]))
        if not parts:
            return pd.DataFrame(columns=target_names(), dtype=float)
        return pd.concat(parts).sort_index()


def available_formats() -> list[str]:
    """Scoring formats that have a trained offense model."""
    root = PRODUCTION_DIR
    return [f for f in SCORING_FORMATS if (root / f / "meta.json").exists()]


def load_production_model(fmt: str = DEFAULT_FORMAT) -> tuple[ProductionModel, str]:
    version = json.loads((PRODUCTION_DIR / "version.json").read_text())["model_version"]
    special_dir = PRODUCTION_DIR / "special"
    special = ModelSet.load(special_dir) if (special_dir / "meta.json").exists() else None
    return ProductionModel(ModelSet.load(PRODUCTION_DIR / fmt), special), version


def next_week(games: pd.DataFrame) -> tuple[int, int]:
    """The earliest regular-season week that still has unplayed games."""
    reg = games[games["game_type"] == "REG"]
    unplayed = reg[reg["home_score"].isna()]
    if unplayed.empty:  # season over: last week of the latest season
        last = reg[reg["season"] == reg["season"].max()]
        return int(last["season"].max()), int(last["week"].max())
    first = unplayed.sort_values(["season", "week"]).iloc[0]
    return int(first["season"]), int(first["week"])


def started_teams(games: pd.DataFrame, season: int, week: int,
                  now: datetime | None = None) -> frozenset[str]:
    """NFL teams whose game in `week` has kicked off (game times are US Eastern)."""
    now = (now or datetime.now(UTC)).astimezone(ZoneInfo("America/New_York"))
    g = games[(games["season"] == season) & (games["week"] == week)
              & (games["game_type"] == "REG") & games["game_date"].notna()]
    kickoff = pd.to_datetime(g["game_date"].astype(str) + " " + g["gametime"].fillna("13:00"))
    g = g[g["home_score"].notna() | (kickoff <= now.replace(tzinfo=None))]
    return frozenset(g["home_team"]) | frozenset(g["away_team"])


def add_current_outs(tables: Tables, season: int, week: int,
                     directory: pd.DataFrame | None) -> None:
    """Mark players Sleeper lists as out (Out, IR, suspended...) as out for `week`.

    The official report only comes out at the end of the week and leaves out players on
    injured reserve, so on a Tuesday this is how we know who isn't playing. Later weeks are
    untouched: nobody knows return dates.
    """
    if directory is None or directory.empty:
        return
    status = directory["injury_status"]
    out = directory[status.isin(OUT_STATUSES | {"Doubtful"})]
    ids = tables.players.dropna(subset=["sleeper_id"]).drop_duplicates("sleeper_id")
    gsis = out["sleeper_id"].map(ids.set_index("sleeper_id")["gsis_id"]).dropna().unique()
    inj = tables.injuries
    if inj is None:
        inj = pd.DataFrame(columns=["player_id", "season", "week", "injury_report",
                                    "practice_report"])
    listed = inj["player_id"].isin(gsis) & (inj["season"] == season) & (inj["week"] == week)
    keep = inj.copy()
    keep.loc[listed, "injury_report"] = keep.loc[listed, "injury_report"].clip(lower=DOUBTFUL)
    new = sorted(set(gsis) - set(inj.loc[listed, "player_id"]))
    rows = pd.DataFrame({"player_id": new, "season": season, "week": week,
                         "injury_report": 3, "practice_report": 0})
    tables.injuries = pd.concat([keep, rows], ignore_index=True) if new else keep


def injury_tags(tables: Tables, directory: pd.DataFrame | None) -> dict[str, str]:
    """{player id: Sleeper's injury status right now ("Questionable", "Out"...)}, to show next
    to his projection."""
    if directory is None or directory.empty:
        return {}
    ids = tables.players.dropna(subset=["sleeper_id"]).drop_duplicates("sleeper_id")
    hurt = directory.dropna(subset=["injury_status"]).merge(ids[["sleeper_id", "gsis_id"]],
                                                            on="sleeper_id", suffixes=("_s", ""))
    return dict(zip(hurt["gsis_id"], hurt["injury_status"], strict=True))


def _sleeper_directory() -> pd.DataFrame | None:
    try:
        return load_directory()
    except Exception as e:  # projections without it beat no projections
        log.warning("Sleeper directory unavailable, using official reports only: %s", e)
        return None


def apply_market(preds: pd.DataFrame, feats: pd.DataFrame, market: pd.DataFrame | None,
                 season: int, week: int, fmt: str) -> pd.DataFrame:
    """Blend predictions with the other sites' for that week, where they have any."""
    if market is None:
        return preds
    m = market[(market["season"] == season) & (market["week"] == week)]
    if m.empty:
        return preds
    wide = market_wide(m, fmt).drop(columns=["season", "week"]).set_index("player_id")
    ids = feats.loc[preds.index, "player_id"]
    sources = wide.reindex(ids).set_axis(preds.index)
    offense = feats.loc[preds.index, "position"].astype(str).isin(POSITIONS)
    return blend(preds, sources, offense)


def project_week(tables: Tables, season: int, week: int, model: ProductionModel,
                 fmt: str = DEFAULT_FORMAT) -> pd.DataFrame:
    """Projection rows (mean + quantiles) for every active player with a game that week,
    in scoring format `fmt` (the model must be that format's).

    Only games before (season, week) feed the features, so this also works for past weeks.
    """
    history = tables.history_for(fmt)
    targets = inference_targets(season, week, tables.roster_weeks, tables.games,
                                tables.players, tables.injuries)
    feats = build_features(targets, history, tables.games, tables.players,
                           **tables.context(fmt))
    preds = apply_market(model.predict(feats), feats, tables.market, season, week, fmt)
    preds = apply_wind(preds, feats, tables.games)
    feats = feats.loc[preds.index]
    out = feats[["player_id", "player_name", "position", "team", "opponent", "season",
                 "week"]].copy()
    out["position"] = out["position"].astype(str)
    # No clipping: negative weeks are real (interceptions, fumbles), so low quantiles can be < 0.
    return pd.concat([out, preds], axis=1)


def project_weeks(tables: Tables, season: int, weeks: list[int], model: ProductionModel,
                  fmt: str = DEFAULT_FORMAT) -> dict[int, pd.DataFrame]:
    """Rest-of-season "book" for the simulator: {week: projections indexed by player_id}.

    Every week uses form as of the first week in `weeks` (what we actually know today),
    combined with that week's opponent, Vegas line and bye.
    """
    book = {w: pd.DataFrame(columns=["position", "mean"]) for w in weeks}
    targets = pd.concat([inference_targets(season, w, tables.roster_weeks, tables.games,
                                           tables.players, tables.injuries) for w in weeks],
                        ignore_index=True)
    if targets.empty:
        return book
    # All weeks in one go: the slow part, every player's form, is the same for each of them.
    all_feats = build_features(targets, tables.history_for(fmt), tables.games, tables.players,
                               asof=(season, weeks[0]), **tables.context(fmt))
    for w, feats in all_feats.groupby("week"):
        preds = apply_market(model.predict(feats), feats, tables.market, season, int(w), fmt)
        preds = apply_wind(preds, feats, tables.games)
        feats = feats.loc[preds.index]
        df = pd.concat([feats[["player_id", "player_name", "team", "opponent"]],
                        feats["position"].astype(str), preds], axis=1)
        book[int(w)] = df.set_index("player_id")
    return book


def save_projections(engine: Engine, book: dict[int, pd.DataFrame], season: int,
                     version: str, scoring: str = DEFAULT_FORMAT,
                     started: frozenset[str] = frozenset()) -> int:
    """Store a projection book in one scoring format. Replaces any older model's rows for the
    same weeks and format, except in the book's first week for teams that have `started`
    their game: what we said before kickoff is the record. (Rewriting it would also drop
    everyone who got hurt in the game, and flatter our accuracy.)"""
    with engine.connect() as conn:
        frozen = {t for t, in conn.execute(text(
            "select distinct team from projections where season = :s and week = :w "
            "and scoring = :f and team = any(:t)"),
            {"s": season, "w": min(book, default=0), "f": scoring, "t": list(started)})}
    frames = []
    for week, proj in book.items():
        if week == min(book) and frozen:
            proj = proj[~proj["team"].isin(frozen)]
        if proj.empty:
            continue
        qcols = [c for c in proj.columns if c.startswith("q")]
        frames.append(pd.DataFrame({
            "player_id": proj.index, "season": season, "week": week,
            "position": proj["position"].to_numpy(), "team": proj["team"].to_numpy(),
            "opponent": proj["opponent"].to_numpy(), "model_version": version,
            "scoring": scoring,
            "injury": proj["injury"].to_numpy() if "injury" in proj else None,
            "mean": proj["mean"].round(3).to_numpy(),
            "quantiles": [{c[1:]: round(float(v), 3) for c, v in zip(qcols, row, strict=True)}
                          for row in proj[qcols].to_numpy()],
        }))
    if not frames:
        return 0
    rows = pd.concat(frames, ignore_index=True)
    with engine.begin() as conn:
        conn.execute(text("delete from projections where season = :s and week = any(:w) "
                          "and scoring = :f and not (week = :first and team = any(:t))"),
                     {"s": season, "w": [int(w) for w in book], "f": scoring,
                      "first": int(min(book)), "t": list(frozen)})
    return upsert_df(engine, Projection.__table__, rows,
                     ["player_id", "season", "week", "scoring", "model_version"])


def run(engine: Engine, season: int | None = None, weeks: list[int] | None = None,
        last_week: int = 18, formats: list[str] | None = None
        ) -> dict[str, dict[int, pd.DataFrame]]:
    """Project every remaining regular-season week (default) in every scoring format that
    has a model, and store the results. Returns {format: book}."""
    tables = load_tables(engine)
    injuries = {}
    if season is None or weeks is None:
        season, first = next_week(tables.games)
        weeks = list(range(first, last_week + 1))
        directory = _sleeper_directory()
        add_current_outs(tables, season, first, directory)
        injuries = injury_tags(tables, directory)
    started = started_teams(tables.games, season, weeks[0])
    books = {}
    for fmt in formats or available_formats():
        model, version = load_production_model(fmt)
        books[fmt] = project_weeks(tables, season, weeks, model, fmt)
        this_week = books[fmt][weeks[0]]  # nobody knows who will be hurt in later weeks
        this_week["injury"] = [injuries.get(p) for p in this_week.index]
        save_projections(engine, books[fmt], season, version, fmt, started)
    return books
