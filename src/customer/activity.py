"""Household activity matrices and OPERATIONAL inactivity statistics.

"Inactive" here means *no purchase during the next N weeks*. It is not observed churn: the data contain no
account-closure or cancellation signal, and a household can return after any gap.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

RECENCY_EDGES = [0, 2, 4, 8, 16]          # weeks since last purchase -> buckets [0,2) [2,4) [4,8) [8,16) [16,inf)
ACTIVITY_EDGES = [0, 1, 5, 13, 21]        # active weeks in trailing window -> buckets 0, 1-4, 5-12, 13-20, 21+
RECENCY_LABELS = ["0-1 wk", "2-3 wk", "4-7 wk", "8-15 wk", "16+ wk"]
ACTIVITY_LABELS = ["0 wk", "1-4 wk", "5-12 wk", "13-20 wk", "21+ wk"]


def activity_matrix(hw: pd.DataFrame, households: list[str], n_weeks: int) -> np.ndarray:
    """Boolean [household, week] matrix: any purchase in that week (week 1 -> column 0)."""
    idx = {h: i for i, h in enumerate(households)}
    m = np.zeros((len(households), n_weeks), dtype=bool)
    rows = hw["household_key"].map(idx).to_numpy()
    m[rows, hw["week"].to_numpy() - 1] = True
    return m


def state_at(mat: np.ndarray, cutoff: int, trailing: int) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """State as of the end of week ``cutoff`` using ONLY weeks <= cutoff.
    Returns (has_history, weeks_since_last_purchase, active_weeks_in_trailing_window)."""
    past = mat[:, :cutoff]
    has = past.any(axis=1)
    last = np.where(has, cutoff - 1 - (past[:, ::-1].argmax(axis=1)), -1)    # 0-based index of last active week
    since = np.where(has, (cutoff - 1) - last, np.inf)
    act = mat[:, max(0, cutoff - trailing):cutoff].sum(axis=1)
    return has, since, act


def _bucket(values: np.ndarray, edges: list[int]) -> np.ndarray:
    return np.searchsorted(np.asarray(edges), values, side="right") - 1


def state_buckets(since: np.ndarray, act: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    return _bucket(np.where(np.isinf(since), 10_000, since), RECENCY_EDGES), _bucket(act, ACTIVITY_EDGES)


def inactivity_state_table(mat: np.ndarray, horizon: int, trailing: int, first_cutoff: int, last_label_week: int, min_count: int = 30) -> pd.DataFrame:
    """Observed rate of 'no purchase in the next ``horizon`` weeks' by state (recency bucket x trailing-activity bucket),
    pooled over all cutoffs. Uses only history <= cutoff for the state, and weeks in (cutoff, cutoff+horizon] for the label.
    States with fewer than ``min_count`` observations fall back to the recency-bucket rate."""
    rows = []
    for c in range(first_cutoff, last_label_week - horizon + 1):
        has, since, act = state_at(mat, c, trailing)
        r, a = state_buckets(since, act)
        label = ~mat[:, c:c + horizon].any(axis=1)
        sel = has
        rows.append(pd.DataFrame({"r": r[sel], "a": a[sel], "inactive": label[sel]}))
    d = pd.concat(rows)
    full = d.groupby(["r", "a"])["inactive"].agg(n="size", inactive_n="sum").reset_index()
    by_r = d.groupby("r")["inactive"].agg(n_r="size", inactive_r="sum").reset_index()
    full = full.merge(by_r, on="r")
    full["rate"] = np.where(full["n"] >= min_count, full["inactive_n"] / full["n"], full["inactive_r"] / full["n_r"])
    full["basis"] = np.where(full["n"] >= min_count, "state", "recency-bucket fallback")
    full["recency_bucket"] = full["r"].map(lambda i: RECENCY_LABELS[i])
    full["activity_bucket"] = full["a"].map(lambda i: ACTIVITY_LABELS[i])
    full["horizon_weeks"] = horizon
    return full.rename(columns={"n": "observations", "inactive_n": "inactive_observations"})[
        ["r", "a", "recency_bucket", "activity_bucket", "observations", "inactive_observations", "rate", "basis", "horizon_weeks"]]


def current_state_probability(table: pd.DataFrame, mat: np.ndarray, end_week: int, trailing: int) -> pd.DataFrame:
    """Look up each household's inactivity probability from its state at ``end_week`` (state uses only data <= end_week)."""
    has, since, act = state_at(mat, end_week, trailing)
    r, a = state_buckets(since, act)
    lookup = table.set_index(["r", "a"])["rate"]
    fallback = table.groupby("r").apply(lambda g: g["rate"].mean(), include_groups=False)
    p = np.array([lookup.get((ri, ai), fallback.get(ri, np.nan)) for ri, ai in zip(r, a)], dtype=float)
    return pd.DataFrame({"weeks_since_last_purchase": since, "active_weeks_trailing": act, "p_inactive_horizon": p})
