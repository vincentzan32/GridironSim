"""LightGBM training: a mean model for the point projection plus quantile models for ranges.

A "model set" is a dict of boosters keyed by target name ("mean", "q0.10", ...). It is
either global (position is a feature) or split per position; `predict` hides the difference.

The offense mean is a blend: several LightGBM models that differ only in their random seed,
plus one ridge regression per position. Trees find interactions but predict in steps and wobble
with the seed; the linear model extrapolates smoothly. Averaging cancels part of each one's error.
"""

import json
from dataclasses import dataclass, field
from pathlib import Path

import lightgbm as lgb
import numpy as np
import pandas as pd

QUANTILES = [0.05, 0.10, 0.25, 0.50, 0.75, 0.90, 0.95]
POSITIONS = ["QB", "RB", "WR", "TE"]

BASE_PARAMS = {
    "learning_rate": 0.03,
    "num_leaves": 31,
    "min_data_in_leaf": 100,   # fantasy points are noisy; big leaves avoid fitting noise
    "feature_fraction": 0.8,
    "bagging_fraction": 0.8,
    "bagging_freq": 1,
    "lambda_l2": 1.0,
    "verbose": -1,
    "seed": 42,
    "deterministic": True,
    "num_threads": 4,
}


# Offense has ~60 more, highly correlated features (usage, role, injuries): smaller trees and
# fewer features per tree, so no single stat dominates. Chosen on 2023 and 2024.
OFFENSE_PARAMS = {**BASE_PARAMS, "learning_rate": 0.02, "num_leaves": 15,
                  "min_data_in_leaf": 200, "feature_fraction": 0.3}
MEAN_SEEDS = 4
RIDGE_WEIGHT = 0.4


def _params(target: str, base: dict = BASE_PARAMS) -> dict:
    if target.startswith("mean"):  # L2 -> predicts the conditional mean. "mean", "mean2", ...
        return {**base, "objective": "regression", "seed": base["seed"] + int(target[4:] or 0)}
    return {**base, "objective": "quantile", "alpha": float(target[1:])}


def target_names() -> list[str]:
    return ["mean"] + [f"q{q:.2f}" for q in QUANTILES]


def mean_targets(seeds: int) -> list[str]:
    return ["mean"] + [f"mean{i}" for i in range(1, seeds)]


@dataclass
class Ridge:
    """Per-position linear model, stored as plain numbers. Missing values take the training
    median; inputs are clipped to the training range so an odd value can't blow it up."""
    features: list[str]
    positions: dict = field(default_factory=dict)  # pos -> median/lo/hi/mean/scale/coef/bias

    @classmethod
    def fit(cls, df: pd.DataFrame, features: list[str], y_col: str) -> "Ridge":
        from sklearn.linear_model import RidgeCV
        r = cls([f for f in features if f != "position"])
        for pos in POSITIONS:
            g = df[df["position"] == pos]
            if g.empty:
                continue
            X = g[r.features].astype(float)
            med = X.median().fillna(0.0)
            X = X.fillna(med)
            mean, scale = X.mean(), X.std().replace(0, 1.0)
            m = RidgeCV(np.logspace(1, 5, 9)).fit((X - mean) / scale, g[y_col])
            r.positions[pos] = {"median": med.tolist(), "lo": X.min().tolist(),
                                "hi": X.max().tolist(), "mean": mean.tolist(),
                                "scale": scale.tolist(), "coef": m.coef_.tolist(),
                                "bias": float(m.intercept_)}
        return r

    def predict(self, df: pd.DataFrame) -> np.ndarray:
        out = np.zeros(len(df))
        pos = df["position"].astype(str).to_numpy()
        X = df[self.features].to_numpy(dtype=float)
        for p, m in self.positions.items():
            rows = pos == p
            x = np.where(np.isnan(X[rows]), m["median"], X[rows])
            x = (np.clip(x, m["lo"], m["hi"]) - m["mean"]) / m["scale"]
            out[rows] = x @ np.asarray(m["coef"]) + m["bias"]
        return out


def _fit_one(target, X_tr, y_tr, X_va=None, y_va=None, num_rounds=None, params=BASE_PARAMS):
    """Early-stop on validation if given; otherwise train exactly `num_rounds`."""
    dtr = lgb.Dataset(X_tr, y_tr)
    if X_va is not None:
        dva = lgb.Dataset(X_va, y_va, reference=dtr)
        return lgb.train(_params(target, params), dtr, num_boost_round=3000, valid_sets=[dva],
                         callbacks=[lgb.early_stopping(100, verbose=False)])
    return lgb.train(_params(target, params), dtr, num_boost_round=num_rounds)


@dataclass
class ModelSet:
    features: list[str]
    per_position: bool
    boosters: dict = field(default_factory=dict)  # key: target or (position, target)
    # Additive per-quantile corrections learned on a held-out season (see `calibrate`).
    quantile_offsets: dict = field(default_factory=dict)
    mean_seeds: int = 1
    ridge: Ridge | None = None

    def best_iterations(self) -> dict:
        return {_key_str(k): b.best_iteration or b.current_iteration()
                for k, b in self.boosters.items()}

    def predict(self, df: pd.DataFrame) -> pd.DataFrame:
        """Columns: mean, q0.05 ... q0.95. Quantiles are sorted per row so they never cross."""
        out = pd.DataFrame(index=df.index, columns=target_names(), dtype=float)
        groups = ([(pos, df[df["position"] == pos]) for pos in POSITIONS] if self.per_position
                  else [(None, df)])
        for pos, g in groups:
            if g.empty:
                continue
            X = g[self.features]
            def run(t, X=X, pos=pos):
                b = self.boosters[(pos, t) if self.per_position else t]
                return b.predict(X, num_iteration=b.best_iteration or None)
            out.loc[g.index, "mean"] = np.mean([run(t) for t in mean_targets(self.mean_seeds)],
                                               axis=0)
            for t in target_names()[1:]:
                out.loc[g.index, t] = run(t)
        if self.ridge is not None and len(df):
            out["mean"] = (1 - RIDGE_WEIGHT) * out["mean"] + RIDGE_WEIGHT * self.ridge.predict(df)
        qcols = [c for c in out.columns if c.startswith("q")]
        for c in qcols:
            out[c] += self.quantile_offsets.get(c, 0.0)
        out[qcols] = np.sort(out[qcols].to_numpy(), axis=1)  # fix quantile crossing
        return out

    def save(self, path: Path) -> None:
        path.mkdir(parents=True, exist_ok=True)
        for old in path.glob("*.txt"):
            old.unlink()
        for k, b in self.boosters.items():
            b.save_model(str(path / f"{_key_str(k)}.txt"),
                         num_iteration=b.best_iteration or None)
        (path / "meta.json").write_text(json.dumps(
            {"features": self.features, "per_position": self.per_position,
             "quantile_offsets": self.quantile_offsets, "mean_seeds": self.mean_seeds,
             "ridge": self.ridge and {"features": self.ridge.features,
                                      "positions": self.ridge.positions},
             "keys": [_key_str(k) for k in self.boosters]}, indent=2))

    @classmethod
    def load(cls, path: Path) -> "ModelSet":
        meta = json.loads((path / "meta.json").read_text())
        ms = cls(features=meta["features"], per_position=meta["per_position"],
                 quantile_offsets=meta.get("quantile_offsets", {}),
                 mean_seeds=meta.get("mean_seeds", 1),
                 ridge=Ridge(**meta["ridge"]) if meta.get("ridge") else None)
        for ks in meta["keys"]:
            key = tuple(ks.split("__")) if meta["per_position"] else ks
            ms.boosters[key] = lgb.Booster(model_file=str(path / f"{ks}.txt"))
        return ms


def calibrate(ms: ModelSet, holdout: pd.DataFrame, y_col: str = "fantasy_points") -> dict:
    """Conformal-style quantile calibration on a held-out season.

    For quantile level q, we want P(y <= pred_q) = q on new data. Quantile models fit on
    training data tend to be overconfident (intervals too narrow) out of sample. The fix:
    take the residuals y - pred_q on the holdout and shift pred_q by their q-th quantile,
    which makes the holdout coverage exactly q by construction.
    """
    ms.quantile_offsets = {}
    raw = ms.predict(holdout)
    offsets = {}
    for q in QUANTILES:
        col = f"q{q:.2f}"
        offsets[col] = float(np.quantile(holdout[y_col] - raw[col], q))
    ms.quantile_offsets = offsets
    return offsets


def _key_str(k) -> str:
    return "__".join(k) if isinstance(k, tuple) else k


def fit_model_set(train: pd.DataFrame, features: list[str], per_position: bool,
                  valid: pd.DataFrame | None = None, rounds: dict | None = None,
                  y_col: str = "fantasy_points", params: dict = BASE_PARAMS,
                  blend: bool = False) -> ModelSet:
    """Fit mean + quantile models. Pass `valid` to early-stop, or `rounds` (from a previous
    early-stopped fit) to train a fixed number of iterations on all data. `blend` averages
    several seeds and a ridge regression into the mean (used for offense)."""
    ms = ModelSet(features=features, per_position=per_position,
                  mean_seeds=MEAN_SEEDS if blend else 1,
                  ridge=Ridge.fit(train, features, y_col) if blend else None)
    feats = [f for f in features if not (per_position and f == "position")]
    ms.features = feats
    groups = [(pos, train["position"] == pos) for pos in POSITIONS] if per_position \
        else [(None, slice(None))]
    for pos, mask in groups:
        tr = train.loc[mask]
        va = valid.loc[valid["position"] == pos] if (valid is not None and per_position) \
            else valid
        for t in mean_targets(ms.mean_seeds) + target_names()[1:]:
            key = (pos, t) if per_position else t
            if rounds is not None:
                ms.boosters[key] = _fit_one(t, tr[feats], tr[y_col],
                                            num_rounds=rounds[_key_str(key)], params=params)
            else:
                ms.boosters[key] = _fit_one(t, tr[feats], tr[y_col], va[feats], va[y_col],
                                            params=params)
    return ms
