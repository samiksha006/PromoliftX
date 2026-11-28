"""Descriptive campaign, coupon-redemption and household response tables."""

from __future__ import annotations

import numpy as np
import pandas as pd
from statsmodels.stats.proportion import proportion_confint


def household_campaign(desc: pd.DataFrame, ct: pd.DataFrame, cr: pd.DataFrame) -> pd.DataFrame:
    """One row per (household_key, CAMPAIGN) assignment. Redemption = at least one coupon redemption row for that pair."""
    if ct.duplicated(["household_key", "CAMPAIGN"]).any():
        ct = ct.drop_duplicates(["household_key", "CAMPAIGN"])           # assignment is a set; repeated rows carry no extra information
    red = cr.groupby(["household_key", "CAMPAIGN"]).agg(n_redemptions=("COUPON_UPC", "size"), n_distinct_coupons=("COUPON_UPC", "nunique"),
                                                         first_redemption_day=("DAY", "min")).reset_index()
    out = ct[["household_key", "CAMPAIGN"]].merge(desc[["CAMPAIGN", "DESCRIPTION", "START_DAY", "END_DAY"]], on="CAMPAIGN", how="left", validate="many_to_one")
    out = out.merge(red, on=["household_key", "CAMPAIGN"], how="left")
    out["n_redemptions"] = out["n_redemptions"].fillna(0).astype("int64")
    out["n_distinct_coupons"] = out["n_distinct_coupons"].fillna(0).astype("int64")
    out["redeemed"] = out["n_redemptions"] > 0
    return out.rename(columns={"DESCRIPTION": "campaign_type"}).sort_values(["CAMPAIGN", "household_key"]).reset_index(drop=True)


def campaign_overview(desc: pd.DataFrame, hc: pd.DataFrame, cr: pd.DataFrame, coupon: pd.DataFrame, last_day: int) -> pd.DataFrame:
    g = hc.groupby("CAMPAIGN").agg(households_assigned=("household_key", "size"), redeeming_households=("redeemed", "sum"),
                                   redemptions=("n_redemptions", "sum")).reset_index()
    cp = coupon.groupby("CAMPAIGN").agg(coupons=("COUPON_UPC", "nunique"), coupon_products=("PRODUCT_ID", "nunique"), coupon_rows=("COUPON_UPC", "size")).reset_index()
    out = desc.rename(columns={"DESCRIPTION": "campaign_type"}).merge(g, on="CAMPAIGN", how="left").merge(cp, on="CAMPAIGN", how="left")
    for c in ("households_assigned", "redeeming_households", "redemptions", "coupons", "coupon_products", "coupon_rows"):
        out[c] = out[c].fillna(0).astype("int64")
    out["duration_days"] = out["END_DAY"] - out["START_DAY"] + 1
    out["observed_fraction"] = (np.minimum(out["END_DAY"], last_day) - out["START_DAY"] + 1).clip(lower=0) / out["duration_days"]
    out["redemption_rate"] = np.where(out["households_assigned"] > 0, out["redeeming_households"] / out["households_assigned"].where(out["households_assigned"] > 0, 1), np.nan)
    out["redemptions_per_assigned_household"] = np.where(out["households_assigned"] > 0, out["redemptions"] / out["households_assigned"].where(out["households_assigned"] > 0, 1), np.nan)
    pairs = set(zip(hc["household_key"], hc["CAMPAIGN"]))
    unassigned = sum((h, c) not in pairs for h, c in zip(cr["household_key"], cr["CAMPAIGN"]))
    out.attrs["redemptions_by_unassigned_households"] = int(unassigned)
    return out.sort_values("CAMPAIGN").reset_index(drop=True)


def response_by_group(hc: pd.DataFrame, groups: pd.DataFrame, group_col: str) -> pd.DataFrame:
    """Redemption rate by group x campaign type with Wilson 95% intervals (unit = household-campaign assignment)."""
    d = hc.merge(groups[["household_key", group_col]], on="household_key", how="left")
    d[group_col] = d[group_col].fillna("(no group)")
    g = d.groupby([group_col, "campaign_type"]).agg(assignments=("household_key", "size"), redeemed=("redeemed", "sum"),
                                                     households=("household_key", "nunique")).reset_index()
    lo, hi = proportion_confint(g["redeemed"], g["assignments"], method="wilson")
    g["redemption_rate"], g["ci_low"], g["ci_high"] = g["redeemed"] / g["assignments"], lo, hi
    g["evidence_label"] = "Observed (descriptive; assignment is not random)"
    return g
