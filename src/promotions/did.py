"""Observational difference-in-differences for campaigns (household level).

Question: how did non-fuel net spend of households ASSIGNED to a campaign change from an equal-length pre-window to the
campaign window, relative to the same change among households NOT assigned? Treatment = presence in ``campaign_table``
for that campaign (exposure to the mailer is not observed, only assignment). Outcome = non-fuel net sales (``SALES_VALUE``,
already net of discounts). Unit = household. Windows are equal length: pre = [s-L, s-1], campaign = [s, min(e, last day)].

This is an OBSERVATIONAL estimate. Assignment is not random, campaigns overlap in time, and parallel trends is an assumption.
Reported with: household-bootstrap 95% intervals, an ANCOVA alternative, a placebo pre-trend test (pre-window vs the window
before it), baseline balance (standardised mean difference) and a sensitivity analysis excluding households exposed to
overlapping campaigns. It must never be described as proven causal impact.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd

LABEL = "Observational estimate (difference-in-differences, non-random assignment): association, not proven causal"


@dataclass
class BasketIndex:
    """Household-coded basket arrays for fast window sums."""

    households: list[str]
    code: np.ndarray
    day: np.ndarray
    sales: np.ndarray

    @classmethod
    def from_baskets(cls, baskets: pd.DataFrame, households: list[str], value_col: str = "sales_nonfuel") -> "BasketIndex":
        idx = {h: i for i, h in enumerate(households)}
        return cls(households, baskets["household_key"].map(idx).to_numpy(), baskets["day"].to_numpy(), baskets[value_col].to_numpy(dtype=float))

    def window_sum(self, a: int, b: int) -> np.ndarray:
        m = (self.day >= a) & (self.day <= b)
        return np.bincount(self.code[m], weights=self.sales[m], minlength=len(self.households))

    def window_count(self, a: int, b: int) -> np.ndarray:
        m = (self.day >= a) & (self.day <= b)
        return np.bincount(self.code[m], minlength=len(self.households))


def _did(pre: np.ndarray, post: np.ndarray, tr: np.ndarray) -> float:
    return float((post[tr].mean() - pre[tr].mean()) - (post[~tr].mean() - pre[~tr].mean()))


def _ancova(pre: np.ndarray, post: np.ndarray, tr: np.ndarray) -> float:
    X = np.column_stack([np.ones(len(pre)), tr.astype(float), pre])
    return float(np.linalg.lstsq(X, post, rcond=None)[0][1])


def _cf_post_treated(pre: np.ndarray, post: np.ndarray, tr: np.ndarray) -> float:
    return float(pre[tr].mean() + (post[~tr].mean() - pre[~tr].mean()))


def _smd(x: np.ndarray, tr: np.ndarray) -> float:
    v = (x[tr].var(ddof=1) + x[~tr].var(ddof=1)) / 2
    return float((x[tr].mean() - x[~tr].mean()) / np.sqrt(v)) if v > 0 else 0.0


def estimate(pre: np.ndarray, post: np.ndarray, tr: np.ndarray, n_boot: int, seed: int, pre2: np.ndarray | None = None) -> dict[str, Any]:
    """Point estimates and household-bootstrap intervals (resampling within treated and control separately)."""
    rng = np.random.default_rng(seed)
    t_idx, c_idx = np.flatnonzero(tr), np.flatnonzero(~tr)
    out: dict[str, Any] = {
        "n_treated": int(len(t_idx)), "n_control": int(len(c_idx)),
        "treated_pre_mean": float(pre[tr].mean()), "treated_post_mean": float(post[tr].mean()),
        "control_pre_mean": float(pre[~tr].mean()), "control_post_mean": float(post[~tr].mean()),
        "did_abs": _did(pre, post, tr), "ancova_abs": _ancova(pre, post, tr), "smd_pre": _smd(pre, tr),
    }
    cf = _cf_post_treated(pre, post, tr)
    out["counterfactual_treated_post_mean"] = cf
    out["relative_lift"] = out["did_abs"] / cf if cf > 0 else np.nan
    boots = {"did": [], "anc": [], "rel": [], "plc": []}
    for _ in range(n_boot):
        bi = np.concatenate([rng.choice(t_idx, len(t_idx)), rng.choice(c_idx, len(c_idx))])
        p, q, g = pre[bi], post[bi], tr[bi]
        boots["did"].append(_did(p, q, g))
        boots["anc"].append(_ancova(p, q, g))
        c2 = _cf_post_treated(p, q, g)
        boots["rel"].append(boots["did"][-1] / c2 if c2 > 0 else np.nan)
        if pre2 is not None:
            boots["plc"].append(_did(pre2[bi], p, g))
    for key, name in (("did", "did"), ("anc", "ancova"), ("rel", "relative")):
        lo, hi = np.nanpercentile(boots[key], [2.5, 97.5])
        out[f"{name}_ci_low"], out[f"{name}_ci_high"] = float(lo), float(hi)
    if pre2 is not None:
        out["placebo_did_abs"] = _did(pre2, pre, tr)
        lo, hi = np.percentile(boots["plc"], [2.5, 97.5])
        out["placebo_ci_low"], out["placebo_ci_high"] = float(lo), float(hi)
        out["pretrend_concern"] = bool(lo > 0 or hi < 0)
    return out


def campaign_did(bi: BasketIndex, desc_row: pd.Series, assigned: np.ndarray, other_overlap: np.ndarray, last_day: int,
                 cfg: dict[str, Any], subset: np.ndarray | None = None) -> dict[str, Any]:
    """DiD for one campaign. ``assigned``/``other_overlap`` are boolean arrays over ``bi.households``; ``subset`` restricts households."""
    s, e = int(desc_row["START_DAY"]), min(int(desc_row["END_DAY"]), last_day)
    L = e - s + 1
    base = {"campaign": int(desc_row["CAMPAIGN"]), "campaign_type": desc_row["DESCRIPTION"], "start_day": s, "end_day_observed": e,
            "window_days": L, "evidence_label": LABEL}
    if s - L < 1:
        return {**base, "status": "skipped: pre-window would start before day 1"}
    pre = bi.window_sum(s - L, s - 1)
    post = bi.window_sum(s, e)
    eligible = bi.window_count(s - L, s - 1) >= int(cfg["min_pre_baskets"])
    if subset is not None:
        eligible &= subset
    tr = assigned[eligible]
    res = {**base, "n_eligible": int(eligible.sum())}
    if tr.sum() < cfg["min_group"] or (~tr).sum() < cfg["min_group"]:
        return {**res, "status": f"skipped: fewer than {cfg['min_group']} households in treated or control group"}
    pre2 = bi.window_sum(s - 2 * L, s - L - 1) if s - 2 * L >= 1 else None
    main = estimate(pre[eligible], post[eligible], tr, int(cfg["bootstrap"]), int(cfg["seed"]) + res["campaign"],
                    None if pre2 is None else pre2[eligible])
    res.update(main)
    res["placebo_available"] = pre2 is not None
    res["overlap_share_treated"] = float(other_overlap[eligible][tr].mean())
    res["overlap_share_control"] = float(other_overlap[eligible][~tr].mean())
    keep = ~other_overlap[eligible]
    tr_k = tr[keep]
    if tr_k.sum() >= cfg["min_group"] and (~tr_k).sum() >= cfg["min_group"]:
        r = estimate(pre[eligible][keep], post[eligible][keep], tr_k, int(cfg["bootstrap"]), int(cfg["seed"]) + 1000 + res["campaign"])
        res.update({"restricted_n_treated": r["n_treated"], "restricted_n_control": r["n_control"], "restricted_did_abs": r["did_abs"],
                    "restricted_did_ci_low": r["did_ci_low"], "restricted_did_ci_high": r["did_ci_high"], "restricted_relative_lift": r["relative_lift"]})
    res["ci_excludes_zero"] = bool(res["did_ci_low"] > 0 or res["did_ci_high"] < 0)
    res["status"] = "ok"
    return res


def overlap_flags(desc: pd.DataFrame, assigned_matrix: np.ndarray, campaigns: list[int], last_day: int) -> dict[int, np.ndarray]:
    """For each campaign, households assigned to ANY OTHER campaign whose window overlaps [s-L, e_observed]."""
    win = {int(r.CAMPAIGN): (int(r.START_DAY), int(r.END_DAY)) for r in desc.itertuples()}
    out = {}
    for j, c in enumerate(campaigns):
        s, e = win[c][0], min(win[c][1], last_day)
        a = s - (e - s + 1)
        others = [k for k, c2 in enumerate(campaigns) if c2 != c and win[c2][0] <= e and win[c2][1] >= a]
        out[c] = assigned_matrix[:, others].any(axis=1) if others else np.zeros(assigned_matrix.shape[0], dtype=bool)
    return out
