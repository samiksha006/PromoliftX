"""Stage ``customer``: RFM, segmentation, inactivity states, CLV estimate, cohorts."""

from __future__ import annotations

import numpy as np
import pandas as pd

from src.common.io import RunContext
from src.customer import activity, clv, cohorts, rfm, segmentation
from src.logging_setup import get_logger
from src.settings import Settings

log = get_logger("stage.customer")


def run(ctx: RunContext, state: dict, settings: Settings) -> None:
    cfg = settings.cfg["customer"]
    a = settings.cfg["analysis"]
    marts = state["marts"]
    hh, hc, hw = marts["marts/household"], marts["marts/household_commodity"], marts["marts/household_week"]
    n_weeks = a["last_week"] - a["first_week"] + 1

    ctx.save_table("customer/rfm", rfm.rfm_scores(hh))
    seg = segmentation.run_segmentation(hh, hc, cfg, n_weeks)
    ctx.save_table("customer/segments", seg["assignments"])
    ctx.save_table("customer/segment_profiles", seg["profiles"])
    ctx.save_table("customer/segment_category_index", seg["category_index"])
    ctx.save_table("customer/segmentation_evaluation", seg["evaluation"])
    ctx.save_table("customer/segmentation_sensitivity", seg["sensitivity"])
    ctx.save_table("customer/segmentation_feature_log", seg["feature_log"])
    ctx.notes["segmentation"] = {"selected_k": seg["selected_k"], "reason": seg["selection_reason"], "features": seg["features"]}
    log.info("segmentation: k=%d (%s)", seg["selected_k"], seg["selection_reason"])

    households = hh["household_key"].tolist()
    mat = activity.activity_matrix(hw, households, n_weeks)
    H, trailing = int(cfg["inactivity_weeks"]), int(cfg["clv_run_rate_weeks"])
    table = activity.inactivity_state_table(mat, H, trailing, first_cutoff=trailing + 1, last_label_week=a["last_week"] - 1)
    ctx.save_table("customer/inactivity_state_table", table)
    cur = activity.current_state_probability(table, mat, a["last_week"], trailing)
    hw_nf = hw.pivot_table(index="household_key", columns="week", values="sales_nonfuel", aggfunc="sum", fill_value=0.0).reindex(households, fill_value=0.0)
    recent = hw_nf.loc[:, [w for w in hw_nf.columns if w > a["last_week"] - trailing]].sum(axis=1).to_numpy()
    cl = clv.clv_table(hh["household_key"], recent / trailing, cur["p_inactive_horizon"].to_numpy(), int(cfg["clv_horizon_weeks"]), H,
                       float(cfg["clv_discount_rate_annual"]), hh["monetary_nonfuel"].to_numpy())
    cl = pd.concat([cl, cur[["weeks_since_last_purchase", "active_weeks_trailing"]].reset_index(drop=True)], axis=1)
    cl["inactive_at_window_end_operational"] = cur["weeks_since_last_purchase"].to_numpy() > H
    ctx.save_table("customer/clv", cl)
    ctx.save_table("customer/cohorts", cohorts.cohort_activity(hw, int(cfg["cohort_block_weeks"]), n_weeks))
    ctx.notes["clv_assumptions"] = {"horizon_weeks": int(cfg["clv_horizon_weeks"]), "run_rate_weeks": trailing,
                                    "annual_discount_rate": float(cfg["clv_discount_rate_annual"]), "inactivity_weeks": H,
                                    "margin": None, "basis": "revenue (no margin data); hazard from observed state-based inactivity rates"}
    state["segments"] = seg["assignments"]
    state["segment_profiles"] = seg["profiles"]
    state["clv"] = cl
