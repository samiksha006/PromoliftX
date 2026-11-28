"""Shared evaluation metrics for binary risk models."""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd
from sklearn.metrics import average_precision_score, brier_score_loss, confusion_matrix, f1_score, precision_score, recall_score, roc_auc_score


def best_f1_threshold(y: np.ndarray, p: np.ndarray) -> float:
    """Threshold maximising F1 on the given (validation) data; ties -> higher threshold."""
    cands = np.unique(np.quantile(p, np.linspace(0.02, 0.98, 97)))
    scores = [f1_score(y, p >= t, zero_division=0) for t in cands]
    best = np.max(scores)
    return float(max(t for t, s in zip(cands, scores) if s == best))


def binary_metrics(y: np.ndarray, p: np.ndarray, threshold: float) -> dict[str, Any]:
    y = np.asarray(y).astype(int)
    is_probability = bool(np.nanmin(p) >= 0.0 and np.nanmax(p) <= 1.0)     # rule-based ranking scores are not probabilities: Brier n/a
    brier = float(brier_score_loss(y, p)) if is_probability else np.nan
    out: dict[str, Any] = {"n": int(len(y)), "base_rate": float(y.mean()), "threshold": float(threshold), "score_is_probability": is_probability}
    if len(set(y)) < 2:
        return {**out, "roc_auc": np.nan, "pr_auc": np.nan, "brier": brier, "precision": np.nan, "recall": np.nan,
                "f1": np.nan, "tn": np.nan, "fp": np.nan, "fn": np.nan, "tp": np.nan, "lift_top_decile": np.nan}
    pred = p >= threshold
    tn, fp, fn, tp = confusion_matrix(y, pred, labels=[0, 1]).ravel()
    k = max(1, int(round(0.1 * len(y))))
    top = np.argsort(-p, kind="stable")[:k]
    return {**out, "roc_auc": float(roc_auc_score(y, p)), "pr_auc": float(average_precision_score(y, p)), "brier": brier,
            "precision": float(precision_score(y, pred, zero_division=0)), "recall": float(recall_score(y, pred, zero_division=0)),
            "f1": float(f1_score(y, pred, zero_division=0)), "tn": int(tn), "fp": int(fp), "fn": int(fn), "tp": int(tp),
            "lift_top_decile": float(y[top].mean() / y.mean()) if y.mean() > 0 else np.nan}


def calibration_table(y: np.ndarray, p: np.ndarray, bins: int = 10) -> pd.DataFrame:
    """Reliability table on equal-count bins of predicted probability."""
    d = pd.DataFrame({"y": np.asarray(y).astype(int), "p": p})
    d["bin"] = pd.qcut(d["p"].rank(method="first"), bins, labels=False)
    g = d.groupby("bin").agg(n=("y", "size"), mean_predicted=("p", "mean"), observed_rate=("y", "mean")).reset_index()
    g["abs_gap"] = (g["mean_predicted"] - g["observed_rate"]).abs()
    return g


def expected_calibration_error(cal: pd.DataFrame) -> float:
    return float((cal["n"] * cal["abs_gap"]).sum() / cal["n"].sum())
