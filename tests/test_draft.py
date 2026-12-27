"""The draft board: reading ADP, matching players, and the rank-to-points curve."""

import httpx
import numpy as np
import pandas as pd
import pytest

from ffproj.models import draft


def _raw(pid, pos, ppr, **kw):
    return {"player_id": pid, "team": kw.get("team", "DET"),
            "player": {"position": pos, "first_name": kw.get("first", "A"),
                       "last_name": kw.get("last", f"P{pid}")},
            "stats": {"adp_ppr": ppr, "adp_half_ppr": ppr, "adp_std": kw.get("std", ppr)}}


def test_parse_adp_drops_the_undrafted():
    d = draft.parse_adp([_raw(1, "WR", 3.2), _raw(2, "RB", 999), _raw(3, "LB", 5),
                         _raw(4, "RB", 999, std=80.0)], 2026)
    assert d["sleeper_id"].tolist() == ["1", "4"]
    assert d["name"].iloc[0] == "A P1"
    assert np.isnan(d["ppr"].iloc[1]) and d["std"].iloc[1] == 80.0


def test_load_adp_reads_finished_drafts_from_disk(tmp_path, monkeypatch):
    path = tmp_path / "adp.csv"
    draft.parse_adp([_raw(1, "WR", 3.2)], 2020).to_csv(path, index=False)
    asked = []

    def fetch(season):
        asked.append(season)
        return draft.parse_adp([_raw(1, "WR", 1.0)], season)

    d = draft.load_adp(2022, path, fetch)
    assert asked == [2021, 2022] and d["season"].tolist() == [2020, 2021, 2022]
    assert d["ppr"].iloc[0] == 3.2
    assert len(draft.load_adp(2021, tmp_path / "none.csv", fetch)) == 2

    monkeypatch.setattr(httpx, "get", lambda url, **kw: httpx.Response(
        200, json=[_raw(1, "WR", 2.0)], request=httpx.Request("GET", url)))
    assert draft.fetch_adp(2026)["ppr"].tolist() == [2.0]


PLAYERS = pd.DataFrame({
    "gsis_id": ["g1", "g2", "DET"], "name": ["Al One", "Bo Two Jr.", "Detroit Lions D/ST"],
    "position": ["WR", "RB", "DEF"], "birth_date": ["2000-09-01", None, None],
    "sleeper_id": ["1", None, "DET"]})


def _weeks():
    return pd.DataFrame({
        "player_id": ["g1", "g1", "g1", "g2"], "season": [2024, 2024, 2025, 2025],
        "week": [1, 2, 1, 1], "season_type": ["REG", "REG", "REG", "POST"],
        "receptions": [5.0, 3.0, 4.0, None], "fantasy_points_ppr": [15.0, 10.0, 20.0, 30.0]})


def test_draft_frame_uses_only_what_was_known_then():
    totals = draft.season_totals(_weeks(), "half")
    assert totals.set_index(["player_id", "season"])["points"].to_dict() == {
        ("g1", 2024): 21.0, ("g1", 2025): 18.0}  # half a point per catch, no playoffs
    adp = draft.parse_adp([_raw(1, "WR", 1.0), _raw(2, "RB", 2.0, first="Bo", last="Two"),
                           _raw(77, "RB", 3.0, first="New", last="Rookie"),
                           _raw("DET", "DEF", 90.0)], 2025)
    d = draft.draft_frame(adp, totals, PLAYERS, "half").set_index("name")
    assert d["player_id"].tolist() == ["g1", "g2", "sleeper-77", "DET"]  # g2 matched by name
    assert d.loc["A P1", "last_points"] == 21.0 and d.loc["A P1", "last_games"] == 2
    assert d.loc["A P1", "age"] == pytest.approx(25, abs=0.01)
    assert d.loc["New Rookie", "rank"] == 2
    assert d.loc["Bo Two", "points"] == 0  # drafted, never played
    assert np.isnan(d.loc["New Rookie", "points"])  # can't tell what he scored


def _history(seasons=range(2020, 2026), n=30, seed=0):
    rng = np.random.default_rng(seed)
    return pd.DataFrame([{"position": pos, "season": s, "rank": r,
                          "points": max(0, (300 - 55 * np.log(r)) * rng.uniform(0.5, 1.4))}
                         for s in seasons for pos in ("RB", "WR") for r in range(1, n + 1)])


def test_rank_curve_falls_with_rank_and_its_range_brackets_it():
    curve = draft.RankCurve().fit(_history())
    now = pd.DataFrame({"position": ["RB"] * 4 + ["K"], "rank": [1, 10, 30, 90, 1]})
    p = curve.predict(now)
    assert p["points"].iloc[0] > p["points"].iloc[1] > p["points"].iloc[2]
    assert p["points"].iloc[3] == p["points"].iloc[2]  # flat past the deepest rank seen
    assert p["points"].iloc[4] == draft.MIN_POINTS     # a position with no history
    drafted = p.head(4)
    assert (drafted["low"] < drafted["points"]).all()
    assert (drafted["high"] > drafted["points"]).all()
    grid = curve.predict(pd.DataFrame({"position": "RB", "rank": range(1, 31)}))["points"]
    assert (np.diff(grid) <= 0).all()


def test_a_star_range_ignores_late_round_busts():
    h = _history()
    h.loc[h["rank"] > 20, "points"] = 0.0  # every late pick busts
    top = draft.RankCurve().fit(h).predict(pd.DataFrame({"position": ["RB"], "rank": [1]}))
    assert top["low"].iloc[0] > 50


@pytest.mark.db
def test_build_board_learns_from_finished_seasons_only(db_engine):
    from ffproj.db.models import Player, PlayerWeek
    from ffproj.db.upsert import upsert_df
    ids = [f"g{i}" for i in range(1, 9)]
    upsert_df(db_engine, Player.__table__, pd.DataFrame({
        "gsis_id": ids, "name": ids, "position": "WR",
        "sleeper_id": [i[1:] for i in ids]}), ["gsis_id"])

    def season(s, last, points):
        return pd.DataFrame([{"player_id": p, "position": "WR", "season": s, "week": w,
                              "season_type": "REG", "receptions": 0.0,
                              "fantasy_points_ppr": points / (i + 1)}
                             for i, p in enumerate(ids) for w in (1, last)])
    pw = pd.concat([season(2024, 18, 100.0), season(2025, 18, 100.0), season(2026, 9, 900.0)])
    upsert_df(db_engine, PlayerWeek.__table__, pw, ["player_id", "season", "week", "season_type"])
    adp = pd.concat([draft.parse_adp([_raw(int(i[1:]), "WR", float(i[1:])) for i in ids], s)
                     for s in (2024, 2025, 2026, 2027)])
    assert draft.build_board(db_engine, 2027, adp) == 8 * 3  # three scoring formats
    top = pd.read_sql("select * from draft_board where scoring = 'ppr' order by adp",
                      db_engine).iloc[0]
    # Two finished seasons say 200 for the first receiver; half of 2026 (1800) is ignored.
    assert top["points"] == pytest.approx(200, abs=25) and top["last_points"] == 1800
    assert draft.build_board(db_engine, 2028, adp) == 0  # no ADP yet: nothing changes


def test_preseason_adp_downloads_only_a_missing_season(tmp_path, caplog):
    path = tmp_path / "adp.csv"
    pd.concat([draft.parse_adp([_raw(1, "WR", 3.2)], s) for s in (2024, 2025, 2026)]).to_csv(
        path, index=False)

    def down(season):
        raise RuntimeError("offline")

    d = draft.preseason_adp(PLAYERS, 2025, path, down)
    assert d["player_id"].tolist() == ["g1", "g1"] and d["season"].tolist() == [2024, 2025]
    live = draft.preseason_adp(PLAYERS, 2027, path, lambda s: draft.parse_adp(
        [_raw(9, "RB", 50.0, first="Bo", last="Two")], s))
    assert live.iloc[-1][["player_id", "season", "ppr"]].tolist() == ["g2", 2027, 50.0]
    assert len(draft.preseason_adp(PLAYERS, 2027, path, down)) == 3 and "offline" in caplog.text
    assert draft.preseason_adp(PLAYERS, 2027, tmp_path / "none.csv", down).empty
