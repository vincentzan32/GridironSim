"""Leagues with their own scoring rules: 6-point passing TDs, TE premium, points per carry...

The models know three formats (full, half and no PPR). A league with other rules uses the
closest one, and each player's projection then moves by what the difference is worth to him:
a QB projected for 1.6 passing TDs gains 3.2 points if they count 6 instead of 4. The
projected stats are Sleeper's and ESPN's. See docs/multi-league.md for how well this works.

A custom format is written as the base format plus the differences, by Sleeper's names for
the stats: "ppr~bonus_rec_te:0.5,pass_td:2". It fits anywhere a plain "ppr" does.
"""

import re

import pandas as pd

from ffproj.config import (
    DEFAULT_FORMAT,
    FORMAT_LABELS,
    SCORING_FORMATS,
    format_rules,
    nearest_format,
)

# Stat -> (ScoringRules field or None if normally worth nothing, ESPN's stat id,
#          the real stat in player_weeks, label).
RULES = {
    "pass_td": ("passing_tds", "4", "passing_tds", "passing TDs"),
    "pass_yd": ("passing_yards", "3", "passing_yards", "passing yards"),
    "pass_int": ("passing_interceptions", "20", "passing_interceptions", "interceptions"),
    "pass_2pt": ("passing_2pt_conversions", "19", "passing_2pt_conversions",
                 "passing 2-pt conversions"),
    "pass_att": (None, "0", "attempts", "pass attempts"),
    "pass_cmp": (None, "1", "completions", "completions"),
    "pass_inc": (None, "2", "attempts - completions", "incompletions"),
    "pass_sack": (None, "64", "sacks_suffered", "sacks taken"),
    "rush_td": ("rushing_tds", "25", "rushing_tds", "rushing TDs"),
    "rush_yd": ("rushing_yards", "24", "rushing_yards", "rushing yards"),
    "rush_2pt": ("rushing_2pt_conversions", "26", "rushing_2pt_conversions",
                 "rushing 2-pt conversions"),
    "rush_att": (None, "23", "carries", "carries"),
    "rec": ("receptions", "53", "receptions", "catches"),
    "rec_td": ("receiving_tds", "43", "receiving_tds", "receiving TDs"),
    "rec_yd": ("receiving_yards", "42", "receiving_yards", "receiving yards"),
    "rec_2pt": ("receiving_2pt_conversions", "44", "receiving_2pt_conversions",
                "receiving 2-pt conversions"),
    "rec_tgt": (None, "58", "targets", "targets"),
    "bonus_rec_te": (None, None, "case when position = 'TE' then receptions end", "TE catches"),
    "bonus_rec_rb": (None, None, "case when position = 'RB' then receptions end", "RB catches"),
    "bonus_rec_wr": (None, None, "case when position = 'WR' then receptions end", "WR catches"),
    "fum_lost": ("fumbles_lost", "72", "coalesce(sack_fumbles_lost, 0) + coalesce("
                 "rushing_fumbles_lost, 0) + coalesce(receiving_fumbles_lost, 0)", "fumbles lost"),
}
MAX_POINTS = 100  # per unit of a stat: anything bigger is a typo or an attack
_ENTRY = re.compile(r"([a-z0-9_]+):(-?\d+(?:\.\d+)?)")

# Sleeper's scoring for kickers and defenses, which is what those projections assume.
SPECIAL = {
    "fgm_0_19": 3, "fgm_20_29": 3, "fgm_30_39": 3, "fgm_40_49": 4, "fgm_50_59": 5, "fgm_50p": 5,
    "fgm_60p": 6, "fgmiss": -1, "xpm": 1, "xpmiss": -1, "sack": 1, "int": 2, "ff": 1,
    "fum_rec": 2, "def_td": 6, "safe": 2, "blk_kick": 2, "def_st_td": 6, "def_st_ff": 1,
    "def_st_fum_rec": 1, "pts_allow_0": 10, "pts_allow_1_6": 7, "pts_allow_7_13": 4,
    "pts_allow_14_20": 1, "pts_allow_21_27": 0, "pts_allow_28_34": -1, "pts_allow_35p": -4,
}
SPECIAL_KEYS = re.compile(r"(fgm|xpm|pts_allow|yds_allow|def_|sack|int$|ff$|safe$|blk_kick)")
UNCOVERED_KEYS = re.compile(r"(bonus_|.*_fd$|.*_40p|.*_50p|rec_\d|.*_first)")


# ---------------------------------------------------------------- the format string
def split_format(fmt: str | None) -> tuple[str, dict[str, float]]:
    """"ppr~pass_td:2" -> ("ppr", {"pass_td": 2.0}). ValueError if it isn't a format."""
    base, _, rest = (fmt or DEFAULT_FORMAT).partition("~")
    if base not in SCORING_FORMATS:
        raise ValueError(f"unknown scoring format {base!r}")
    extras = {}
    for part in rest.split(",") if rest else []:
        m = _ENTRY.fullmatch(part)
        if not m or m[1] not in RULES or abs(float(m[2])) > MAX_POINTS:
            raise ValueError(f"unknown scoring rule {part!r}")
        extras[m[1]] = float(m[2])
    return base, extras


def join_format(base: str, extras: dict[str, float]) -> str:
    """The one way to write a format, so equal rules share a cache entry."""
    kept = {k: round(v, 4) for k, v in sorted(extras.items()) if abs(v) >= 1e-4}
    return base + ("~" + ",".join(f"{k}:{v:g}" for k, v in kept.items()) if kept else "")


def check_format(fmt: str | None) -> str | None:
    """A scoring format from a request, tidied. ValueError if it isn't one."""
    return None if fmt is None else join_format(*split_format(fmt))


def describe(fmt: str) -> str:
    """"full PPR, with passing TDs +2 and TE catches +0.5"."""
    base, extras = split_format(fmt)
    parts = [f"{RULES[k][3]} {v:+g}" for k, v in extras.items()]
    if not parts:
        return FORMAT_LABELS[base]
    return f"{FORMAT_LABELS[base]}, with " + " and ".join(
        [", ".join(parts[:-1]), parts[-1]] if len(parts) > 1 else parts)


# ---------------------------------------------------------------- reading a league
def league_format(points: dict[str, float]) -> str:
    """The format of a league that gives {stat: points}. A stat it doesn't mention is taken
    to be worth the usual."""
    base = nearest_format(float(points.get("rec") or 0))
    rules = format_rules(base)
    return join_format(base, {
        k: max(-MAX_POINTS, min(MAX_POINTS, float(points[k] or 0) - (
            getattr(rules, field) if field else 0.0)))
        for k, (field, *_) in RULES.items() if k in points})


def sleeper_notes(scoring: dict[str, float]) -> list[str]:
    """What a Sleeper league scores that the projections leave out."""
    notes = []
    if any(v and k not in RULES and UNCOVERED_KEYS.match(k) and not k.startswith("fgm")
           for k, v in scoring.items()):
        notes.append("Your league gives points for things like first downs, long plays or "
                     "big games. Those aren't in the projections.")
    if any(SPECIAL_KEYS.match(k) and abs(float(v or 0) - SPECIAL.get(k, 0)) > 1e-6
           for k, v in scoring.items()):
        notes.append("Your league scores kickers or defenses its own way. Their projections "
                     "use Sleeper's standard scoring.")
    return notes


# ---------------------------------------------------------------- the adjustment
def _sum_sql(extras: dict[str, float], stat) -> str:
    # Safe to write into the query: names come from RULES, values are floats.
    return " + ".join(f"({v!r}) * coalesce({stat(k)}, 0)" for k, v in extras.items()) or "0"


def actual_sql(extras: dict[str, float]) -> str:
    """What the differences were worth in a real game (a player_weeks row)."""
    return _sum_sql(extras, lambda k: RULES[k][2])


def projected_sql(extras: dict[str, float]) -> str:
    """What they're worth in a site's projection (a market_projections row)."""
    return _sum_sql(extras, lambda k: f"(stats->>'{k}')::float")


def ups_and_downs(extras: dict[str, float]) -> tuple[dict, dict]:
    """The rules that pay more than usual, and those that pay less."""
    return ({k: v for k, v in extras.items() if v > 0},
            {k: v for k, v in extras.items() if v < 0})


def adjust(d: pd.DataFrame, up: pd.Series, down: pd.Series, mean: str = "mean",
           quantiles: list[str] = ()) -> pd.DataFrame:
    """Projections moved by the points a league's rules add (`up`) and take away (`down`).

    Points added make the range wider in proportion: they come from the same big games that
    make a player's ceiling. Points taken away only shift it. On 2024-25 games,
    under seven sets of rules, that beat only shifting it nearly every time.
    """
    up, down = (s.reindex(d.index).fillna(0.0) for s in (up, down))
    out, old = d.copy(), d[mean]
    stretch = 1 + up / pd.concat([old, up], axis=1).max(axis=1).clip(lower=0.5)
    out[mean] = old + up + down
    for q in quantiles:
        out[q] = out[mean] + (d[q] - old) * stretch
    return out
