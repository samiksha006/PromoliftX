"""Customer value estimate (CLV) — REVENUE-based and ASSUMPTION-BASED.

    CLV_H = run_rate * sum_{t=1..H} (1 - h)^t * (1 + r)^(-t/52)           [revenue]
    profit_scenario = margin * CLV_H                                         [only if the user supplies a margin]

run_rate  : observed non-fuel net sales per week over the trailing window (actual data).
h         : weekly hazard implied by the observed inactivity rate of the household's current state:
            h = 1 - (1 - p)^(1 / N), p = P(no purchase in next N weeks | state)  (empirical, history-only state).
r         : annual discount rate (ASSUMPTION, default in config).
margin    : NOT in the data; never defaulted. A scenario input only.
This is a simple, disclosed estimate; it does not model purchase-rate changes or reactivation.
"""

from __future__ import annotations

import numpy as np
import pandas as pd


def weekly_hazard(p_inactive: np.ndarray | float, horizon_weeks: int) -> np.ndarray | float:
    p = np.clip(p_inactive, 0.0, 1.0)
    return 1.0 - (1.0 - p) ** (1.0 / horizon_weeks)


def expected_survival_weeks(hazard: np.ndarray | float, horizon: int, annual_discount: float) -> np.ndarray:
    """sum_{t=1..H} (1-h)^t * (1+r)^(-t/52), vectorised over households."""
    h = np.atleast_1d(np.asarray(hazard, dtype=float))
    t = np.arange(1, horizon + 1)
    disc = (1.0 + annual_discount) ** (-t / 52.0)
    return ((1.0 - h)[:, None] ** t[None, :] * disc[None, :]).sum(axis=1)


def clv_table(household_keys: pd.Series, run_rate: np.ndarray, p_inactive: np.ndarray, horizon_weeks: int,
              inactivity_weeks: int, annual_discount: float, historical_sales: np.ndarray, margin: float | None = None) -> pd.DataFrame:
    h = weekly_hazard(p_inactive, inactivity_weeks)
    factor = expected_survival_weeks(h, horizon_weeks, annual_discount)
    out = pd.DataFrame({"household_key": household_keys.to_numpy(), "observed_total_sales_nonfuel": historical_sales,
                        "observed_run_rate_per_week": run_rate, "p_inactive_state": p_inactive, "weekly_hazard": h,
                        "expected_active_weeks_discounted": factor, f"clv_{horizon_weeks}w_revenue_estimate": run_rate * factor})
    out["evidence_label"] = "Estimated (assumption-based): revenue, not profit"
    if margin is not None:
        out[f"clv_{horizon_weeks}w_profit_scenario"] = out[f"clv_{horizon_weeks}w_revenue_estimate"] * margin
    return out
