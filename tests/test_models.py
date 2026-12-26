import numpy as np
import pandas as pd
import pytest

from ffproj.features.build import build_features, feature_columns, prepare_history, training_targets
from ffproj.models.evaluate import coverage, pinball_loss, relevant_mask, weekly_spearman
from ffproj.models.predict import next_week
from ffproj.models.train import (
    RIDGE_WEIGHT,
    ModelSet,
    calibrate,
    fit_model_set,
    mean_targets,
    target_names,
)
from tests.test_features import synthetic_league


@pytest.fixture(scope="module")
def frames():
    pw, snaps, games, players = synthetic_league(seasons=(2021, 2022, 2023), weeks=8)
    h = prepare_history(pw, snaps)
    df = build_features(training_targets(h), h, games, players)
    df = df[df.position.isin(["QB", "RB", "WR", "TE"])]  # the offense model's rows
    return df[df.season < 2023], df[df.season == 2023], feature_columns(df)


@pytest.mark.parametrize("per_position", [False, True])
def test_predictions_have_all_targets_and_no_quantile_crossing(frames, per_position):
    train, valid, feats = frames
    ms = fit_model_set(train, feats, per_position, rounds={k: 20 for k in _keys(per_position)})
    p = ms.predict(valid)
    assert list(p.columns) == target_names()
    assert not p.isna().any().any()
    q = p[[c for c in p.columns if c.startswith("q")]].to_numpy()
    assert (np.diff(q, axis=1) >= 0).all()


def test_save_load_roundtrip(frames, tmp_path):
    train, valid, feats = frames
    ms = fit_model_set(train, feats, False, rounds={k: 20 for k in _keys(False)})
    ms.quantile_offsets = {"q0.90": 1.5}
    ms.save(tmp_path)
    loaded = ModelSet.load(tmp_path)
    pd.testing.assert_frame_equal(ms.predict(valid), loaded.predict(valid))


def test_blended_mean_averages_seeds_and_ridge(frames, tmp_path):
    train, valid, feats = frames
    keys = mean_targets(4) + target_names()[1:]
    ms = fit_model_set(train, feats, False, rounds={k: 20 for k in keys}, blend=True)
    trees = np.mean([ms.boosters[t].predict(valid[ms.features]) for t in mean_targets(4)], axis=0)
    want = (1 - RIDGE_WEIGHT) * trees + RIDGE_WEIGHT * ms.ridge.predict(valid)
    np.testing.assert_allclose(ms.predict(valid)["mean"], want)
    ms.save(tmp_path)
    pd.testing.assert_frame_equal(ms.predict(valid), ModelSet.load(tmp_path).predict(valid))
    # Missing and absurd inputs still give a finite, bounded prediction.
    odd = valid.head(4).copy()
    odd[ms.ridge.features] = np.nan
    assert np.isfinite(ms.predict(odd)["mean"]).all()
    odd[ms.ridge.features] = 1e9
    assert ms.predict(odd)["mean"].abs().max() < 200


def test_calibrate_hits_target_coverage_on_holdout(frames):
    train, valid, feats = frames
    ms = fit_model_set(train, feats, False, rounds={k: 20 for k in _keys(False)})
    calibrate(ms, valid)
    p = ms.predict(valid)
    for q in (0.10, 0.50, 0.90):
        share = np.mean(valid["fantasy_points"] <= p[f"q{q:.2f}"])
        assert share == pytest.approx(q, abs=0.03)


def test_metrics():
    assert pinball_loss([10], [8], 0.9) == pytest.approx(0.9 * 2)
    assert pinball_loss([10], [12], 0.9) == pytest.approx(0.1 * 2)
    assert coverage([1, 5, 9], [0, 0, 0], [6, 6, 6]) == pytest.approx(2 / 3)
    df = pd.DataFrame({"season": 2025, "week": 1, "position": ["WR"] * 6,
                       "pred": [1, 2, 3, 4, 5, 6], "fantasy_points": [2, 4, 6, 8, 10, 12],
                       "pred_season_avg": [6, 5, 4, 3, 2, 1]})
    assert weekly_spearman(df, "pred") == pytest.approx(1.0)
    assert relevant_mask(df).sum() == 6  # fewer than 48 WRs -> all relevant


def test_next_week_is_first_unplayed():
    games = pd.DataFrame({"season": [2026] * 3, "week": [13, 14, 14], "game_type": "REG",
                          "home_score": [20, None, 17]})
    assert next_week(games) == (2026, 14)
    games["home_score"] = 1
    assert next_week(games) == (2026, 14)


def _keys(per_position):
    if not per_position:
        return target_names()
    return [f"{p}__{t}" for p in ("QB", "RB", "WR", "TE") for t in target_names()]


def test_production_model_routes_rows_by_position():
    """Offense rows go to the offense model, K/DEF rows to the special model, order kept."""
    from ffproj.features.build import special_feature_columns
    from ffproj.models.predict import ProductionModel

    pw, snaps, games, players = synthetic_league(seasons=(2021, 2022, 2023), weeks=8)
    h = prepare_history(pw, snaps)
    df = build_features(training_targets(h), h, games, players)
    off = df[df.position.isin(["QB", "RB", "WR", "TE"])]
    spec = df[df.position.isin(["K", "DEF"])]
    rounds = {k: 20 for k in _keys(False)}
    off_ms = fit_model_set(off, feature_columns(df), False, rounds=rounds)
    spec_ms = fit_model_set(spec, special_feature_columns(df), False, rounds=rounds)

    test = df[df.season == 2023]
    p = ProductionModel(off_ms, spec_ms).predict(test)
    assert list(p.index) == list(test.index) and not p.isna().any().any()
    is_spec = test.position.isin(["K", "DEF"])
    pd.testing.assert_frame_equal(p[~is_spec], off_ms.predict(test[~is_spec]))
    pd.testing.assert_frame_equal(p[is_spec], spec_ms.predict(test[is_spec]))
    # Without a K/DEF model (older artifacts) those rows are left out, not NaN.
    assert list(ProductionModel(off_ms).predict(test).index) == list(test[~is_spec].index)
