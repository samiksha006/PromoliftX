"""Inactivity-risk model (OPERATIONAL definition: no purchase in the next N weeks; NOT observed churn).

Design: weekly-cutoff snapshots of households that purchased in the trailing window. Features use ONLY weeks <= cutoff;
the label uses weeks (cutoff, cutoff + N]. Splits are temporal with purging: validation cutoffs are >= max(train)+N and test
cutoffs >= max(validation)+N, so no label window overlaps an earlier split's labels. Baselines: base rate, recency rule and an
empirical state table. Models: logistic regression and histogram gradient boosting. Hyperparameters are chosen on validation
PR-AUC only; the test split is touched once. Sensitivity: household-disjoint evaluation.
"""

from __future__ import annotations

import hashlib
from typing import Any, Mapping

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.inspection import permutation_importance
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from src.customer import activity
from src.ml import metrics as M

FEATURES = ["weeks_since_last", "active_weeks_4", "active_weeks_13", "active_weeks_26", "baskets_13", "baskets_26", "spend_13", "spend_26",
            "avg_basket_26", "spend_ratio_13_vs_prior_13", "tenure_weeks", "activity_ratio_to_date"]


def snapshot_features(B: np.ndarray, S: np.ndarray, cutoff: int, trailing: int) -> pd.DataFrame:
    """Features at the end of week ``cutoff`` (1-based) from baskets-per-week ``B`` and non-fuel sales-per-week ``S`` [household x week].
    Only columns < cutoff are read."""
    Bp, Sp = B[:, :cutoff], S[:, :cutoff]
    active = Bp > 0
    has = active.any(axis=1)
    last = np.where(has, cutoff - 1 - active[:, ::-1].argmax(axis=1), -1)
    first = np.where(has, active.argmax(axis=1), cutoff)
    f = pd.DataFrame({
        "weeks_since_last": np.where(has, cutoff - 1 - last, cutoff),
        "active_weeks_4": active[:, -4:].sum(axis=1), "active_weeks_13": active[:, -13:].sum(axis=1),
        "active_weeks_26": active[:, -trailing:].sum(axis=1),
        "baskets_13": Bp[:, -13:].sum(axis=1), "baskets_26": Bp[:, -trailing:].sum(axis=1),
        "spend_13": Sp[:, -13:].sum(axis=1), "spend_26": Sp[:, -trailing:].sum(axis=1),
        "tenure_weeks": cutoff - first, "activity_ratio_to_date": active.sum(axis=1) / cutoff,
    })
    f["avg_basket_26"] = f["spend_26"] / f["baskets_26"].clip(lower=1)
    prior13 = Sp[:, -26:-13].sum(axis=1) if cutoff > 26 else np.zeros(len(f))
    f["spend_ratio_13_vs_prior_13"] = (f["spend_13"] / (prior13 + 1.0)).clip(upper=10.0)
    f["in_population"] = f["active_weeks_26"] > 0
    return f


def build_snapshots(B: np.ndarray, S: np.ndarray, households: list[str], cutoffs: list[int], horizon: int, trailing: int,
                    with_label: bool = True) -> pd.DataFrame:
    frames = []
    for c in cutoffs:
        f = snapshot_features(B, S, c, trailing)
        if with_label:
            f["y"] = (B[:, c:c + horizon].sum(axis=1) == 0).astype(int)
        f.insert(0, "cutoff", c)
        f.insert(0, "household_key", households)
        frames.append(f[f["in_population"]].drop(columns="in_population"))
    return pd.concat(frames, ignore_index=True)


def _hgb(depth: int, lr: float, max_iter: int, seed: int) -> HistGradientBoostingClassifier:
    return HistGradientBoostingClassifier(max_depth=depth, learning_rate=lr, max_iter=max_iter, random_state=seed, early_stopping=False)


def _lr(c: float, seed: int):
    return make_pipeline(StandardScaler(), LogisticRegression(C=c, max_iter=2000, random_state=seed))


class StateTableBaseline:
    """Empirical inactivity rate by (recency bucket x trailing-activity bucket), fitted on training rows only."""

    def fit(self, X: pd.DataFrame, y: np.ndarray) -> "StateTableBaseline":
        r, a = activity.state_buckets(X["weeks_since_last"].to_numpy(dtype=float), X["active_weeks_26"].to_numpy())
        d = pd.DataFrame({"r": r, "a": a, "y": y})
        self.cell = d.groupby(["r", "a"])["y"].agg(["mean", "size"])
        self.by_r = d.groupby("r")["y"].mean()
        self.prior = float(np.mean(y))
        return self

    def predict_proba1(self, X: pd.DataFrame) -> np.ndarray:
        r, a = activity.state_buckets(X["weeks_since_last"].to_numpy(dtype=float), X["active_weeks_26"].to_numpy())
        out = []
        for ri, ai in zip(r, a):
            if (ri, ai) in self.cell.index and self.cell.loc[(ri, ai), "size"] >= 30:
                out.append(self.cell.loc[(ri, ai), "mean"])
            else:
                out.append(self.by_r.get(ri, self.prior))
        return np.asarray(out, dtype=float)


def _score(model, X: pd.DataFrame) -> np.ndarray:
    return model.predict_proba(X[FEATURES])[:, 1] if hasattr(model, "predict_proba") else model.predict_proba1(X)


def _household_group(h: str) -> int:
    return int(hashlib.sha1(h.encode()).hexdigest(), 16) % 2


def run_inactivity(B: np.ndarray, S: np.ndarray, households: list[str], demo: set[str], cfg: Mapping[str, Any]) -> dict[str, Any]:
    seed, H, trailing = int(cfg["seed"]), int(cfg["horizon_weeks"]), int(cfg["trailing_active_weeks"])
    tr = build_snapshots(B, S, households, cfg["train_cutoffs"], H, trailing)
    va = build_snapshots(B, S, households, cfg["val_cutoffs"], H, trailing)
    te = build_snapshots(B, S, households, cfg["test_cutoffs"], H, trailing)
    assert max(cfg["train_cutoffs"]) + H <= min(cfg["val_cutoffs"]) and max(cfg["val_cutoffs"]) + H <= min(cfg["test_cutoffs"]), "purged split violated"
    assert max(cfg["test_cutoffs"]) + H <= B.shape[1] - 1, "test label window extends into the partial final week"

    # --- hyperparameter selection on validation PR-AUC only ---
    candidates: dict[str, tuple[str, Any]] = {}
    for c in cfg["lr_c_grid"]:
        candidates[f"logistic(C={c})"] = ("logistic", lambda c=c: _lr(c, seed))
    for d, lr in cfg["hgb_grid"]:
        candidates[f"hist_gb(depth={d},lr={lr})"] = ("hist_gb", lambda d=d, lr=lr: _hgb(int(d), float(lr), int(cfg["hgb_max_iter"]), seed))
    grid_rows, best = [], {}
    for name, (family, make) in candidates.items():
        m = make().fit(tr[FEATURES], tr["y"])
        ap = average_precision_score(va["y"], _score(m, va))
        grid_rows.append({"candidate": name, "family": family, "val_pr_auc": float(ap)})
        if family not in best or ap > best[family][0]:
            best[family] = (ap, name, make)

    # --- fit final models; baselines ---
    models: dict[str, Any] = {}
    thresholds: dict[str, float] = {}
    scores_val: dict[str, np.ndarray] = {}
    scores_test: dict[str, np.ndarray] = {}
    trva = pd.concat([tr, va], ignore_index=True)
    prior = float(tr["y"].mean())
    base_scores = {"baseline: base rate": (lambda X: np.full(len(X), prior)),
                   "baseline: recency rule": (lambda X: np.minimum(X["weeks_since_last"].to_numpy(dtype=float) / 52.0, 1.0))}
    for name, fn in base_scores.items():
        scores_val[name], scores_test[name] = fn(va), fn(te)
    sb = StateTableBaseline().fit(tr, tr["y"].to_numpy())
    scores_val["baseline: state table"] = sb.predict_proba1(va)
    sb_full = StateTableBaseline().fit(trva, trva["y"].to_numpy())
    scores_test["baseline: state table"] = sb_full.predict_proba1(te)
    for family, (ap, name, make) in best.items():
        label = f"{family} [{name}]"
        m_tr = make().fit(tr[FEATURES], tr["y"])                      # train-only model -> validation scores and threshold
        scores_val[label] = _score(m_tr, va)
        m_final = make().fit(trva[FEATURES], trva["y"])               # train+validation (all labels known before the first test cutoff)
        scores_test[label] = _score(m_final, te)
        models[label] = m_final
    for name in scores_val:
        thresholds[name] = M.best_f1_threshold(va["y"].to_numpy(), scores_val[name])

    metric_rows = []
    for name in scores_val:
        for split, df, sc in (("validation", va, scores_val[name]), ("test", te, scores_test[name])):
            metric_rows.append({"model": name, "split": split, **M.binary_metrics(df["y"].to_numpy(), sc, thresholds[name])})
    metrics = pd.DataFrame(metric_rows)
    model_names = [n for n in scores_test if not n.startswith("baseline")]
    best_name = max(model_names, key=lambda n: metrics[(metrics.model == n) & (metrics.split == "validation")]["pr_auc"].item())
    best_model = models[best_name]

    cal = M.calibration_table(te["y"].to_numpy(), scores_test[best_name], int(cfg["calibration_bins"]))
    cal["model"] = best_name
    imp = permutation_importance(best_model, te[FEATURES], te["y"], scoring="average_precision", n_repeats=int(cfg["permutation_repeats"]), random_state=seed)
    importance = pd.DataFrame({"feature": FEATURES, "pr_auc_drop_mean": imp.importances_mean, "pr_auc_drop_sd": imp.importances_std,
                               "model": best_name}).sort_values("pr_auc_drop_mean", ascending=False).reset_index(drop=True)
    importance["note"] = "predictive importance on the test split; not a causal effect"

    # --- subgroups on the test split ---
    te = te.assign(p=scores_test[best_name], has_demographic_record=te["household_key"].isin(demo))
    te["tenure_group"] = pd.qcut(te["tenure_weeks"].rank(method="first"), 3, labels=["short tenure", "medium tenure", "long tenure"])
    te["spend_group"] = pd.qcut(te["spend_26"].rank(method="first"), 3, labels=["low spend", "mid spend", "high spend"])
    sub_rows = []
    for col in ("has_demographic_record", "tenure_group", "spend_group"):
        for val, g in te.groupby(col, observed=True):
            sub_rows.append({"subgroup": col, "value": str(val), **M.binary_metrics(g["y"].to_numpy(), g["p"].to_numpy(), thresholds[best_name])})
    # --- household-disjoint sensitivity ---
    gA = tr["household_key"].map(_household_group) == 0
    gB_test = te["household_key"].map(_household_group) == 1
    sens_rows = []
    for family, (ap, name, make) in best.items():
        mA = make().fit(pd.concat([tr, va])[lambda d: d["household_key"].map(_household_group) == 0][FEATURES], pd.concat([tr, va])[lambda d: d["household_key"].map(_household_group) == 0]["y"])
        sc = _score(mA, te[gB_test])
        sens_rows.append({"model": f"{family} [{name}]", "protocol": "train on household group A, test on unseen household group B (test cutoffs)",
                          **M.binary_metrics(te.loc[gB_test, "y"].to_numpy(), sc, thresholds.get(f"{family} [{name}]", 0.5))})
    return {"metrics": metrics, "grid": pd.DataFrame(grid_rows), "calibration": cal, "importance": importance,
            "subgroups": pd.DataFrame(sub_rows), "household_disjoint": pd.DataFrame(sens_rows), "best_name": best_name, "best_model": best_model,
            "threshold": thresholds[best_name], "test_predictions": te[["household_key", "cutoff", "y", "p"]].assign(model=best_name),
            "sizes": {"train": len(tr), "validation": len(va), "test": len(te), "base_rate_train": prior, "base_rate_test": float(te["y"].mean())}}


def score_window_end(model, B: np.ndarray, S: np.ndarray, households: list[str], trailing: int, last_week: int, threshold: float, horizon: int) -> pd.DataFrame:
    f = snapshot_features(B, S, last_week, trailing)
    f.insert(0, "household_key", households)
    pop = f["in_population"].to_numpy()
    p = np.full(len(f), np.nan)
    p[pop] = model.predict_proba(f.loc[pop, FEATURES])[:, 1]
    out = f[["household_key", "weeks_since_last", "active_weeks_26", "spend_26"]].copy()
    out["p_inactive_next_horizon"] = p
    out["horizon_weeks"] = horizon
    out["high_risk_flag"] = np.where(pop, p >= threshold, False)
    out["population_status"] = np.where(pop, "active in trailing window", f"no purchase in last {trailing} weeks (already inactive; not scored)")
    out["evidence_label"] = "Predicted: operational inactivity risk (no purchase in the next horizon), not observed churn"
    return out
