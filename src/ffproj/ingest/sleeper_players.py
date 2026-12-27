"""Sleeper's player directory: injury status for every NFL player, cached locally.

`/players/nfl` is ~15 MB and Sleeper asks clients to fetch it at most once a day, so the raw
response is cached in data/raw/sleeper_players.json and reused until it is a day old.
`slim_directory` (pure, unit tested) keeps the columns the advisor needs.
"""

import json
import logging
import re
import time
from collections.abc import Callable
from pathlib import Path

import pandas as pd

from ffproj.config import RAW_DIR

log = logging.getLogger(__name__)

SLEEPER_PLAYERS_URL = "https://api.sleeper.app/v1/players/nfl"
CACHE_PATH = RAW_DIR / "sleeper_players.json"
MAX_AGE_SECONDS = 24 * 3600

# Sleeper injury_status values that mean the player won't play this week.
OUT_STATUSES = {"Out", "IR", "PUP", "Sus", "NA", "DNR", "COV", "NFI"}
# Statuses that always qualify for an IR slot; leagues can allow more (see ir_eligible).
IR_ALWAYS = {"IR", "PUP", "NFI"}
# Sleeper league setting -> injury_status it lets into an IR slot.
IR_SETTING_STATUS = {"reserve_allow_out": "Out", "reserve_allow_doubtful": "Doubtful",
                     "reserve_allow_sus": "Sus", "reserve_allow_cov": "COV",
                     "reserve_allow_dnr": "DNR", "reserve_allow_na": "NA"}

COLUMNS = ["sleeper_id", "name", "position", "team", "status", "injury_status",
           "injury_body_part", "injury_notes", "gsis_id", "news_updated"]


def slim_directory(raw: dict) -> pd.DataFrame:
    """One row per player from the raw `/players/nfl` JSON (keyed by Sleeper id)."""
    rows = []
    for sid, p in raw.items():
        name = p.get("full_name") or " ".join(
            x for x in (p.get("first_name"), p.get("last_name")) if x) or None
        gsis = (p.get("gsis_id") or "").strip() or None
        rows.append({
            "sleeper_id": str(sid), "name": name, "position": p.get("position"),
            "team": p.get("team"), "status": p.get("status"),
            "injury_status": p.get("injury_status"),
            "injury_body_part": p.get("injury_body_part"),
            "injury_notes": p.get("injury_notes"), "gsis_id": gsis,
            "news_updated": p.get("news_updated"),
        })
    return pd.DataFrame(rows, columns=COLUMNS)


def norm_name(name: str) -> str:
    """'Amon-Ra St. Brown Jr.' -> 'amonrastbrown', for matching players by name."""
    name = re.sub(r"\b(jr|sr|ii|iii|iv|v)\b\.?", "", name.lower())
    return re.sub(r"[^a-z]", "", name)


def fill_sleeper_ids(players: pd.DataFrame, directory: pd.DataFrame,
                     recent: set[str]) -> pd.DataFrame:
    """Give players nflverse has no Sleeper id for one from Sleeper's directory.

    First by the directory's own gsis id, then by name and position. A name match has to be
    unique on both sides, among players on an NFL roster this season (`recent`) and still
    without an id, so an old namesake can't take a rookie's place. Without this, rookies
    neither source links (mostly kickers) don't exist in a Sleeper league.
    """
    out = players.copy()
    used = set(out["sleeper_id"].dropna())
    spare = directory[~directory["sleeper_id"].isin(used) & directory["team"].notna()]
    by_gsis = spare.dropna(subset=["gsis_id"]).drop_duplicates("gsis_id")
    by_gsis = dict(zip(by_gsis["gsis_id"], by_gsis["sleeper_id"], strict=True))

    def by_name(df: pd.DataFrame, id_col: str) -> dict[tuple, str]:
        """{(name, position): id}, only for names one player has."""
        df = df.dropna(subset=["name", "position"])
        keys = pd.Series(list(zip(df["name"].map(norm_name), df["position"], strict=True)),
                         index=df.index, dtype=object)
        once = ~keys.duplicated(keep=False)
        return dict(zip(keys[once], df.loc[once, id_col], strict=True))

    missing = out[out["sleeper_id"].isna() & out["gsis_id"].isin(recent)]
    named = by_name(spare[spare["gsis_id"].isna()], "sleeper_id")
    found = {g: named[k] for k, g in by_name(missing, "gsis_id").items() if k in named}
    found |= {g: s for g, s in by_gsis.items() if g in set(missing["gsis_id"])}
    fill = out["sleeper_id"].isna()
    out.loc[fill, "sleeper_id"] = out.loc[fill, "gsis_id"].map(found)
    out["sleeper_id"] = out["sleeper_id"].astype(object).where(out["sleeper_id"].notna(), None)
    return out


def ir_eligible(injury_status: str | None, league_settings: dict) -> bool:
    """Whether a player with this Sleeper injury_status may sit in this league's IR slot."""
    if not injury_status:
        return False
    if injury_status in IR_ALWAYS:
        return True
    return any(league_settings.get(k) and injury_status == status
               for k, status in IR_SETTING_STATUS.items())


def load_directory(refresh: bool = False, max_age: float = MAX_AGE_SECONDS,
                   path: Path = CACHE_PATH, fetch: Callable[[], dict] | None = None,
                   ) -> pd.DataFrame:
    """The slim directory, from the local cache unless it is missing, stale, or `refresh`.

    If the download fails, a stale cache is used rather than failing (injury data a day or
    two old beats none); with no cache at all the error propagates.
    """
    fresh = path.exists() and time.time() - path.stat().st_mtime < max_age
    if fresh and not refresh:
        return slim_directory(json.loads(path.read_text(encoding="utf-8")))
    try:
        raw = (fetch or _download)()
    except Exception:
        if path.exists():
            log.warning("Sleeper directory download failed; using the stale cache")
            return slim_directory(json.loads(path.read_text(encoding="utf-8")))
        raise
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(raw), encoding="utf-8")
    return slim_directory(raw)


def _download() -> dict:
    import httpx
    log.info("downloading the Sleeper player directory")
    r = httpx.get(SLEEPER_PLAYERS_URL, timeout=60)
    r.raise_for_status()
    return r.json()
