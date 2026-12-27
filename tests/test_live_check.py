"""The play-by-play check of the live-game rule."""

import numpy as np
import pandas as pd
import pytest

from scripts import live_check as lc


def play(seconds, qtr=1, **cols):
    base = dict.fromkeys(lc.COLUMNS)
    return base | {"season": 2026, "week": 1, "season_type": "REG", "qtr": qtr,
                   "game_seconds_remaining": seconds} | cols


@pytest.fixture
def pbp():
    td = {"passer_player_id": "qb", "receiver_player_id": "wr", "complete_pass": 1,
          "passing_yards": 50, "receiving_yards": 50, "pass_touchdown": 1, "td_player_id": "wr"}
    return pd.DataFrame([
        play(3000, **td),
        play(2000, passer_player_id="qb", receiver_player_id="wr", complete_pass=0,
             interception=1, td_player_id="cb"),  # returned for a touchdown: not the WR's
        play(1000, rusher_player_id="rb", rushing_yards=20, fumble_lost=1,
             fumbled_1_player_id="rb"),
        play(900, rusher_player_id="rb", two_point_conv_result="success"),
        play(500, qtr=5, rusher_player_id="rb", rushing_yards=10),  # overtime
        play(100, season_type="POST", rusher_player_id="rb", rushing_yards=99),
    ])


def test_points_from_plays(pbp):
    total = lc.scoring_plays(pbp).groupby("player_id")["points"].sum()
    assert total.to_dict() == pytest.approx({"qb": 2 + 4 - 1, "wr": 1 + 5 + 6,
                                             "rb": 2 - 2 + 2 + 1})


def test_snapshots_split_a_game_at_the_clock(pbp):
    proj = pd.DataFrame({"season": 2026, "week": 1, "player_id": ["qb", "wr", "rb"],
                         "mean": [18.0, 12.0, 3.0], "q10": 5.0, "q90": 25.0})
    d = lc.snapshots(lc.scoring_plays(pbp), proj)
    assert set(d["player_id"]) == {"qb", "wr"}  # nobody starts the running back
    qb = d[d["player_id"] == "qb"].set_index("left")
    assert qb.loc[0.75, "now"] == 6 and qb.loc[0.75, "to_come"] == -1
    assert qb.loc[0.5, "now"] == 5 and qb.loc[0.5, "to_come"] == 0


def test_a_right_rule_covers_80_percent():
    rng = np.random.default_rng(0)
    n, left, sd = 8000, 0.25, 6.0
    now = rng.normal(9, 3, n)
    d = pd.DataFrame({"season": 2026, "week": 1, "player_id": range(n), "left": left, "mean": 12.0,
                      "q10": 12 - lc.Z80 / 2 * sd, "q90": 12 + lc.Z80 / 2 * sd, "now": now,
                      "to_come": rng.normal(left * 12, left ** 0.4 * sd, n)})
    right = lc.coverage(d, 0.4)
    assert right["lineup totals inside 80% range"] == pytest.approx(0.8, abs=0.03)
    assert abs(right["carry-over of a hot start"]) < 0.05 and abs(right["average miss"]) < 0.15
    assert lc.coverage(d, 0.8)["lineup totals inside 80% range"] < 0.65
    assert "0.25" not in lc.table(d, 0.4).to_markdown(index=False).split("\n")[0]


def test_report_is_written(pbp, monkeypatch, tmp_path):
    (tmp_path / "reports").mkdir()
    (tmp_path / "model_artifacts").mkdir()
    week = [pbp.assign(season=s, passer_player_id=pbp["passer_player_id"] + str(i))
            for s in lc.SEASONS for i in range(lc.LINEUP)]
    proj = pd.DataFrame([{"season": s, "week": 1, "player_id": f"qb{i}", "scoring": "ppr",
                          "mean": 15.0 + i, "q10": 5.0, "q90": 25.0}
                         for s in lc.SEASONS for i in range(lc.LINEUP)])
    proj.to_parquet(tmp_path / "model_artifacts" / "backtest.parquet")

    class Loaded:
        def select(self, cols):
            return self

        def to_pandas(self):
            return pd.concat(week, ignore_index=True)

    monkeypatch.setattr(lc, "PROJECT_ROOT", tmp_path)
    monkeypatch.setattr(lc.nfl, "load_pbp", lambda seasons: Loaded())
    lc.main()
    text = (tmp_path / "reports" / "live.md").read_text(encoding="utf-8")
    assert "### 2025" in text and "### 2026" in text
