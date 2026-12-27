"""Sleeper player directory: slimming, IR eligibility and the once-a-day cache (no network)."""

import json
import os
import time

import pandas as pd
import pytest

from ffproj.ingest.sleeper_players import (
    fill_sleeper_ids,
    ir_eligible,
    load_directory,
    slim_directory,
)

RAW = {
    "4881": {"full_name": "Lamar Jackson", "position": "QB", "team": "BAL",
             "status": "Inactive", "injury_status": "IR", "injury_body_part": "Thumb",
             "gsis_id": "00-0034796 "},
    "11564": {"first_name": "Drake", "last_name": "Maye", "position": "QB", "team": "NE",
              "status": "Active", "injury_status": "Out", "gsis_id": None},
    "DET": {"position": "DEF", "team": "DET"},
}


def test_slim_directory_keeps_injury_fields_and_cleans_ids():
    d = slim_directory(RAW).set_index("sleeper_id")
    assert d.loc["4881", "injury_status"] == "IR"
    assert d.loc["4881", "gsis_id"] == "00-0034796"  # whitespace stripped
    assert d.loc["11564", "name"] == "Drake Maye"    # built from first + last
    assert pd.isna(d.loc["11564", "gsis_id"])
    assert d.loc["DET", "position"] == "DEF"


@pytest.mark.parametrize("status,settings,expected", [
    ("IR", {}, True), ("PUP", {}, True),
    ("Out", {}, False), ("Out", {"reserve_allow_out": 1}, True),
    ("Doubtful", {"reserve_allow_out": 1}, False),
    ("Doubtful", {"reserve_allow_doubtful": 1}, True),
    ("Sus", {"reserve_allow_sus": 1}, True), ("Questionable", {"reserve_allow_out": 1}, False),
    (None, {"reserve_allow_out": 1}, False),
])
def test_ir_eligibility_follows_league_settings(status, settings, expected):
    assert ir_eligible(status, settings) is expected


def test_fresh_cache_is_reused_without_downloading(tmp_path):
    path = tmp_path / "players.json"
    path.write_text(json.dumps(RAW))

    def boom():
        raise AssertionError("should not download while the cache is fresh")
    assert len(load_directory(path=path, fetch=boom)) == 3


def test_stale_cache_is_refreshed(tmp_path):
    path = tmp_path / "players.json"
    path.write_text(json.dumps(RAW))
    old = time.time() - 2 * 24 * 3600
    os.utime(path, (old, old))
    fresh = {"1": {"full_name": "New Guy", "position": "WR"}}
    d = load_directory(path=path, fetch=lambda: fresh)
    assert d["name"].tolist() == ["New Guy"]
    assert json.loads(path.read_text()) == fresh  # cache rewritten


def test_failed_download_falls_back_to_stale_cache(tmp_path):
    path = tmp_path / "players.json"
    path.write_text(json.dumps(RAW))
    old = time.time() - 2 * 24 * 3600
    os.utime(path, (old, old))

    def fail():
        raise ConnectionError("sleeper down")
    assert len(load_directory(path=path, fetch=fail)) == 3


def test_no_cache_and_failed_download_raises(tmp_path):
    def fail():
        raise ConnectionError("sleeper down")
    with pytest.raises(ConnectionError):
        load_directory(path=tmp_path / "missing.json", fetch=fail)


def test_missing_sleeper_ids_are_filled_in():
    """Rookie kickers often have no Sleeper id in nflverse, nor a gsis id at Sleeper."""
    players = pd.DataFrame(
        [("g1", "Trey Smack", "K", None), ("g2", "Lamar Jackson", "QB", "4881"),
         ("g3", "Mike Hill", "WR", None), ("g4", "Mike Hill", "WR", None),
         ("g5", "Old Timer", "RB", None), ("g6", "Other Spelling", "TE", None)],
        columns=["gsis_id", "name", "position", "sleeper_id"])

    def entry(name, pos, gsis=None, team="GB"):
        return {"full_name": name, "position": pos, "gsis_id": gsis, "team": team}
    d = slim_directory({
        "13545": entry("Trey Smack Jr.", "K"), "4881": entry("Lamar Jackson", "QB"),
        "1": entry("Mike Hill", "WR"), "2": entry("Old Timer", "RB"),
        "3": entry("Named Differently", "TE", gsis="g6"), "4": entry("Trey Smack", "K", team=None),
    })
    out = fill_sleeper_ids(players, d, recent={"g1", "g2", "g3", "g4", "g6"})
    got = dict(zip(out["gsis_id"], out["sleeper_id"], strict=True))
    assert got["g1"] == "13545"                       # by name and position
    assert got["g6"] == "3"                           # by the directory's gsis id
    assert got["g2"] == "4881"                        # never replaced
    assert got["g3"] is None and got["g4"] is None    # two players share the name
    assert got["g5"] is None                          # not in the league this season
