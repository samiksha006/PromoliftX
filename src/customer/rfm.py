"""RFM scoring on ``household_key`` (recency vs the end of the observation window)."""

from __future__ import annotations

import numpy as np
import pandas as pd

RFM_RULES = """Rule-based descriptive segments (R,F,M are 1-5 quintile scores, 5 = best):
Champions: R>=4 & F>=4 & M>=4 | Loyal: F>=4 & R>=3 | Promising: R>=4 & F<=2 | At risk: R<=2 & F>=3 |
Hibernating: R<=2 & F<=2 | Needs attention: everything else (first matching rule wins)."""


def _quintile(series: pd.Series, ascending: bool) -> pd.Series:
    """Rank-based quintile 1-5 (ties broken by order, so every score level is populated)."""
    ranks = series.rank(method="first", ascending=ascending)
    return pd.qcut(ranks, 5, labels=False).astype("int64") + 1


def rfm_scores(hh: pd.DataFrame, monetary_col: str = "monetary_nonfuel") -> pd.DataFrame:
    out = hh[["household_key", "recency_days", "frequency", monetary_col]].copy()
    out["R"] = _quintile(out["recency_days"], ascending=False)    # fewer days since last purchase = better
    out["F"] = _quintile(out["frequency"], ascending=True)
    out["M"] = _quintile(out[monetary_col], ascending=True)
    out["rfm_score"] = out["R"].astype(str) + out["F"].astype(str) + out["M"].astype(str)
    r, f, m = out["R"], out["F"], out["M"]
    conds = [(r >= 4) & (f >= 4) & (m >= 4), (f >= 4) & (r >= 3), (r >= 4) & (f <= 2), (r <= 2) & (f >= 3), (r <= 2) & (f <= 2)]
    names = ["Champions", "Loyal", "Promising", "At risk", "Hibernating"]
    out["rfm_segment"] = np.select(conds, names, default="Needs attention")
    return out.drop(columns=[monetary_col])
