"""Other sites' projections: parsing, caching, matching players, and the blend."""

import json

import httpx
import numpy as np
import pandas as pd
import pytest

from ffproj.ingest import market as mk
from ffproj.models.blend import MAX_GAP, MIN_COVERAGE, blend, market_wide
from ffproj.models.predict import apply_market

SLEEPER = [
    {"player_id": 1, "team": "DET", "player": {"position": "WR"},
     "stats": {"pts_ppr": 99, "rec": 6, "rec_yd": 80, "rec_td": 0.5}},
    {"player_id": 2, "team": "DET", "player": {"position": "QB"},
     "stats": {"pts_ppr": 99, "pass_yd": 250, "pass_td": 2, "pass_int": 1}},
    {"player_id": "DET", "team": "DET", "player": {"position": "DEF"}, "stats": {"pts_std": 7.5}},
    {"player_id": 4, "player": {"position": "WR"}, "stats": {"adp_ppr": 999}},  # not projected
    {"player_id": 5, "player": {"position": "LB"}, "stats": {"pts_ppr": 3}},
]


def _espn(season=2026, week=3):
    def stat(source, split, wk, stats):
        return {"statSourceId": source, "statSplitTypeId": split, "scoringPeriodId": wk,
                "seasonId": season, "stats": stats}
    return {"players": [
        {"player": {"id": 11, "defaultPositionId": 3, "stats": [
            stat(0, 1, week, {"42": 200}),            # what happened: not a projection
            stat(1, 1, week + 1, {"42": 300}),        # another week
            stat(1, 1, week, {"42": 70, "53": 5, "43": 0.5})]}},
        {"player": {"id": 12, "defaultPositionId": 1, "stats": [stat(1, 1, week, {})]}},
        {"player": {"id": 13, "defaultPositionId": 16, "stats": [stat(1, 1, week, {"42": 9})]}},
    ]}


def test_sleeper_stat_lines_are_scored_with_our_rules():
    d = mk.parse_sleeper(SLEEPER, 2026, 3).set_index("source_id")
    assert list(d.index) == ["1", "2", "DET"]  # unprojected players and linebackers dropped
    assert d.loc["1", "points"] == pytest.approx(6 + 8 + 3)
    assert d.loc["2", "points"] == pytest.approx(10 + 8 - 1)  # interceptions cost 1 here
    assert d.loc["DET", "points"] == 7.5
    assert d.loc["1", "receptions"] == 6


def test_espn_uses_only_that_weeks_projection():
    d = mk.parse_espn(_espn(), 2026, 3)
    assert d["source_id"].tolist() == ["11"]  # no zero projections, no other positions
    assert d["points"].iloc[0] == pytest.approx(7 + 5 + 3)


def test_load_market_caches_and_survives_an_outage(tmp_path):
    calls = []

    def sleeper(season, week):
        calls.append(week)
        return SLEEPER

    def down(season, week):
        raise httpx.ConnectError("down")

    fetch = {"sleeper": sleeper, "espn": down}
    d = mk.load_market(2026, [3, 4], cache_dir=tmp_path, fetch=fetch)
    assert set(d["source"]) == {"sleeper"} and set(d["week"]) == {3, 4}  # ESPN is skipped
    mk.load_market(2026, [3, 4], cache_dir=tmp_path, fetch=fetch)
    assert calls == [3, 4]  # the second time comes from the cache
    mk.load_market(2026, [3], refresh=True, cache_dir=tmp_path, fetch=fetch)
    assert calls == [3, 4, 3]
    # A failed refresh keeps the copy we have.
    kept = mk.load_market(2026, [3], refresh=True, cache_dir=tmp_path,
                          fetch={"sleeper": down, "espn": down})
    assert len(kept) == 3
    empty = mk.load_market(2025, [1], cache_dir=tmp_path, fetch={"sleeper": down, "espn": down})
    assert empty.empty and list(empty.columns) == mk.COLUMNS


def test_fetchers_ask_for_the_right_week(monkeypatch):
    seen = []

    def get(url, **kw):
        seen.append((url, kw))
        return httpx.Response(200, json={"ok": 1}, request=httpx.Request("GET", url))

    monkeypatch.setattr(httpx, "get", get)
    assert mk._get_sleeper(2026, 3) == {"ok": 1} and mk._get_espn(2026, 3) == {"ok": 1}
    assert seen[0][0].endswith("/nfl/2026/3")
    assert seen[1][1]["params"]["scoringPeriodId"] == 3
    assert '"1120263"' in seen[1][1]["headers"]["X-Fantasy-Filter"]


def _market_rows(*rows):
    """Rows without a stat line get an empty one."""
    return pd.DataFrame([r if len(r) == len(mk.COLUMNS) else (*r, "{}") for r in rows],
                        columns=mk.COLUMNS)


def test_players_are_matched_by_either_sites_id():
    players = pd.DataFrame({"gsis_id": ["p1", "p2"], "sleeper_id": ["1", None],
                            "espn_id": ["11", None]})
    directory = pd.DataFrame({"sleeper_id": ["2", "9"], "gsis_id": ["p2", None]})
    d = mk.match_players(_market_rows(
        ("sleeper", "1", "WR", "DET", 2026, 3, 10.0, 5.0),
        ("sleeper", "2", "WR", "DET", 2026, 3, 9.0, 4.0),     # only Sleeper's directory knows
        ("sleeper", "9", "WR", "DET", 2026, 3, 8.0, 3.0),     # nobody knows him
        ("sleeper", "LAR", "DEF", "LAR", 2026, 3, 7.0, 0.0),  # Sleeper's code for the Rams
        ("espn", "11", "WR", None, 2026, 3, 12.0, 6.0)), players, directory)
    assert set(zip(d["player_id"], d["source"], strict=True)) == {
        ("p1", "sleeper"), ("p2", "sleeper"), ("LA", "sleeper"), ("p1", "espn")}


@pytest.mark.db
def test_sync_never_rewrites_a_finished_week(db_engine):
    from ffproj.db.models import Player
    from ffproj.db.upsert import upsert_df
    upsert_df(db_engine, Player.__table__, pd.DataFrame({
        "gsis_id": ["p1"], "sleeper_id": ["1"], "espn_id": ["11"]}), ["gsis_id"])

    def loader(points):
        def load(season, weeks, refresh=False):
            return _market_rows(*[("sleeper", "1", "WR", "DET", season, w, points, 5.0)
                                  for w in weeks])
        return load

    # Weeks 1-2 are done, 3-4 are still to play, and last season is missing entirely.
    assert mk.sync_market(db_engine, 2026, 3, last_week=4, load=loader(10.0)) == 8
    assert mk.sync_market(db_engine, 2026, 4, last_week=4, load=loader(20.0)) == 1
    d = pd.read_sql("select season, week, points from market_projections", db_engine)
    now = d[d["season"] == 2026].set_index("week")["points"]
    assert now.to_dict() == {1: 10.0, 2: 10.0, 3: 10.0, 4: 20.0}
    assert mk.sync_market(db_engine, 2026, 5, last_week=4, load=loader(1.0)) == 0


@pytest.mark.db
def test_sync_leaves_players_whose_game_has_started(db_engine):
    from ffproj.db.models import Player
    from ffproj.db.upsert import upsert_df
    from ffproj.models.predict import save_projections
    upsert_df(db_engine, Player.__table__, pd.DataFrame({
        "gsis_id": ["p1", "p2"], "sleeper_id": ["1", "2"], "espn_id": ["11", "22"]}), ["gsis_id"])
    save_projections(db_engine, {3: pd.DataFrame({
        "position": "WR", "team": ["DET", "KC"], "opponent": "X", "mean": 9.0, "q0.50": 9.0},
        index=["p1", "p2"])}, 2026, "v1")

    def sync(points, started=frozenset()):
        def load(season, weeks, refresh=False):
            return _market_rows(*[("sleeper", i, "WR", None, season, w, points, 5.0)
                                  for w in weeks for i in ("1", "2")])
        mk.sync_market(db_engine, 2026, 3, last_week=4, load=load, started=started)
        d = pd.read_sql("select * from market_projections where season = 2026", db_engine)
        return d.set_index(["player_id", "week"])["points"]

    sync(10.0)
    after = sync(20.0, frozenset(["DET"]))
    assert after["p1", 3] == 10.0 and after["p2", 3] == 20.0 and after["p1", 4] == 20.0


def test_stat_lines_use_the_same_names_for_both_sites():
    d = mk.parse_sleeper(SLEEPER, 2026, 3).set_index("source_id")
    assert json.loads(d.loc["2", "stats"]) == {"pass_td": 2.0, "pass_yd": 250.0, "pass_int": 1.0}
    assert d.loc["DET", "stats"] == "{}"
    espn = json.loads(mk.parse_espn(_espn(), 2026, 3)["stats"].iloc[0])
    assert espn == {"rec": 5.0, "rec_yd": 70.0, "rec_td": 0.5, "bonus_rec_wr": 5.0}


def test_cached_files_without_stat_lines_are_fetched_again(tmp_path):
    fetch = {"sleeper": lambda s, w: SLEEPER, "espn": lambda s, w: _espn(s, w)}
    old = mk.load_market(2026, [3], cache_dir=tmp_path, fetch=fetch).drop(columns="stats")
    old.to_parquet(tmp_path / "sleeper_2026_03.parquet")
    assert mk.load_market(2026, [3], cache_dir=tmp_path, fetch=fetch)["stats"].notna().all()


@pytest.mark.db
def test_sync_fills_in_missing_stat_lines_but_not_points(db_engine):
    from ffproj.db.models import MarketProjection, Player
    from ffproj.db.upsert import upsert_df
    upsert_df(db_engine, Player.__table__, pd.DataFrame({
        "gsis_id": ["p1"], "sleeper_id": ["1"], "espn_id": ["11"]}), ["gsis_id"])
    upsert_df(db_engine, MarketProjection.__table__, pd.DataFrame({
        "player_id": ["p1"], "season": 2026, "week": 1, "source": "sleeper", "points": 10.0,
        "receptions": 5.0}), ["player_id", "season", "week", "source"])

    def load(season, weeks, refresh=False):
        if season != 2026:
            return pd.DataFrame(columns=mk.COLUMNS)
        return _market_rows(*[("sleeper", "1", "WR", "DET", season, w, 99.0, 5.0, '{"rec": 5.0}')
                              for w in weeks])

    mk.sync_market(db_engine, 2026, 2, last_week=1, load=load)
    d = pd.read_sql("select points, stats from market_projections", db_engine)
    assert d.to_dict("records") == [{"points": 10.0, "stats": {"rec": 5.0}}]


# ----------------------------------------------------------------- blend
def _preds(n=2, mean=10.0):
    return pd.DataFrame({"mean": mean, "q0.10": 4.0, "q0.90": 18.0}, index=range(n))


def test_blend_averages_whatever_sources_there_are():
    s = pd.DataFrame({"sleeper": [14.0, np.nan], "espn": [12.0, 14.0]})
    out = blend(_preds(), s)
    assert out["mean"].tolist() == [12.0, 12.0]
    # The whole distribution moves with the mean.
    assert out["q0.10"].tolist() == [6.0, 6.0] and out["q0.90"].tolist() == [20.0, 20.0]
    pd.testing.assert_frame_equal(blend(_preds(), pd.DataFrame(index=[0, 1])), _preds())


def test_a_projection_far_from_every_site_counts_only_so_much():
    preds = _preds(3)  # we say 10
    sites = pd.DataFrame({"sleeper": [22.0, 11.0, np.nan], "espn": [20.0, np.nan, np.nan]})
    out = blend(preds, sites)["mean"]
    assert out[0] == pytest.approx((21 - MAX_GAP + 22 + 20) / 3)  # not (10 + 22 + 20) / 3
    assert out[1] == pytest.approx(10.5)                          # close enough: untouched
    assert out[2] == 10                                           # nothing to compare with


def test_players_no_site_expects_to_play_are_shrunk():
    n = MIN_COVERAGE + 2
    s = pd.DataFrame({"sleeper": 10.0, "espn": 10.0}, index=range(n))
    s.loc[[0, 1]] = np.nan
    offense = pd.Series(True, index=range(n))
    offense[1] = False  # a kicker: ESPN doesn't cover them, so silence means nothing
    out = blend(_preds(n), s, offense)
    assert out.loc[0, "mean"] == pytest.approx(10 / 3)
    assert out.loc[0, "q0.90"] == pytest.approx(6)
    assert out.loc[1, "mean"] == 10
    # With hardly anyone published yet, a missing player tells us nothing.
    few = blend(_preds(5), s.head(5), offense.head(5))
    assert few.loc[0, "mean"] == 10


def test_market_wide_converts_to_the_scoring_format():
    m = pd.DataFrame({"player_id": "p1", "season": 2026, "week": 3,
                      "source": ["sleeper", "espn"], "points": [15.0, 13.0],
                      "receptions": [6.0, 4.0]})
    assert market_wide(m, "half").loc[0, ["sleeper", "espn"]].tolist() == [12.0, 11.0]


def test_apply_market_blends_only_the_week_asked_for():
    feats = pd.DataFrame({"player_id": ["p1", "p2"], "position": ["WR", "WR"]}, index=[7, 8])
    preds = _preds().set_axis([7, 8])
    m = pd.DataFrame({"player_id": ["p1"], "season": [2026], "week": [3],
                      "source": ["sleeper"], "points": [12.0], "receptions": [5.0]})
    out = apply_market(preds, feats, m, 2026, 3, "ppr")
    assert out["mean"].tolist() == [11.0, 10.0]
    assert apply_market(preds, feats, m, 2026, 4, "ppr") is preds
    assert apply_market(preds, feats, None, 2026, 3, "ppr") is preds
