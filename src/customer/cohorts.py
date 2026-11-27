"""Cohorts by FIRST OBSERVED purchase week block.

All households are observed from week 1, so the first observed purchase is left-censored and is NOT an acquisition
date. Cohorts therefore describe 'when a household first appears in this dataset', not customer age.
"""

from __future__ import annotations

import numpy as np
import pandas as pd


def cohort_activity(hw: pd.DataFrame, block_weeks: int, n_weeks: int) -> pd.DataFrame:
    first = hw.groupby("household_key")["week"].min().rename("first_week").reset_index()
    first["cohort_block"] = (first["first_week"] - 1) // block_weeks + 1
    d = hw.merge(first, on="household_key")
    d["calendar_block"] = (d["week"] - 1) // block_weeks + 1
    size = first.groupby("cohort_block").size().rename("cohort_households")
    act = d.groupby(["cohort_block", "calendar_block"])["household_key"].nunique().rename("active_households").reset_index()
    out = act.merge(size, on="cohort_block")
    out["active_rate"] = out["active_households"] / out["cohort_households"]
    n_blocks = int(np.ceil(n_weeks / block_weeks))
    out["cohort_weeks"] = out["cohort_block"].map(lambda b: f"{(b - 1) * block_weeks + 1}-{min(b * block_weeks, n_weeks)}")
    out["calendar_weeks"] = out["calendar_block"].map(lambda b: f"{(b - 1) * block_weeks + 1}-{min(b * block_weeks, n_weeks)}")
    out["note"] = "left-censored: first observed purchase, not acquisition"
    return out[out["calendar_block"] <= n_blocks].sort_values(["cohort_block", "calendar_block"]).reset_index(drop=True)
