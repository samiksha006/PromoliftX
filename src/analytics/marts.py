"""Analytical marts built from the transaction fact.

Grain rules: household identity is ``household_key``; baskets are (household_key, BASKET_ID);
weeks use ``WEEK_NO`` only (no calendar dates). Fuel / extreme-quantity lines are *flagged*
(``is_fuel``), reported separately and never dropped. ``SALES_VALUE`` is already net of the
loyalty and coupon-match discounts (dataset user guide), so discounts are never subtracted again.
"""

from __future__ import annotations

from typing import Any, Mapping

import numpy as np
import pandas as pd

from src.common.errors import PipelineError

PRODUCT_ATTRS = ["DEPARTMENT", "COMMODITY_DESC", "SUB_COMMODITY_DESC", "MANUFACTURER", "BRAND"]


def fuel_mask(attrs: pd.DataFrame, rules: Mapping[str, Any]) -> pd.Series:
    """Rule-based fuel flag from product attributes (config-driven, documented)."""
    m = attrs["DEPARTMENT"].isin(rules.get("fuel_departments", []))
    m |= attrs["COMMODITY_DESC"].isin(rules.get("fuel_commodities", []))
    for token in rules.get("fuel_sub_commodity_contains", []):
        m |= attrs["SUB_COMMODITY_DESC"].fillna("").str.upper().str.contains(token.upper(), regex=False)
    return m


def prepare_lines(fact: pd.DataFrame, dim_product: pd.DataFrame, rules: Mapping[str, Any]) -> pd.DataFrame:
    """Attach product attributes and derived line measures; row count must be preserved."""
    n = len(fact)
    dp = dim_product[["PRODUCT_ID", *PRODUCT_ATTRS]]
    out = fact.merge(dp, on="PRODUCT_ID", how="left", validate="many_to_one")
    if len(out) != n:
        raise PipelineError("product join changed the number of fact rows")
    if out["COMMODITY_DESC"].isna().any():
        raise PipelineError("fact rows without a product dimension match")
    out["is_fuel"] = fuel_mask(out, rules).to_numpy()
    disc = -(out["RETAIL_DISC"] + out["COUPON_MATCH_DISC"])           # positive = loyalty/match discount given
    gross = out["SALES_VALUE"] + disc                                  # guide: SALES_VALUE - (RETAIL_DISC + COUPON_MATCH_DISC)
    qty = out["QUANTITY"].astype("float64")
    out["loyalty_discount"] = disc
    out["gross_value"] = gross
    out["unit_price"] = np.where(qty > 0, gross / qty.where(qty > 0, 1.0), np.nan)
    out["discount_depth"] = np.where(gross > 0, disc / gross.where(gross > 0, 1.0), np.nan)
    out["has_coupon"] = out["COUPON_DISC"] < 0
    out["sales_nonfuel"] = out["SALES_VALUE"].where(~out["is_fuel"], 0.0)
    out["qty_nonfuel"] = out["QUANTITY"].where(~out["is_fuel"], 0)
    return out


def basket_mart(lines: pd.DataFrame) -> pd.DataFrame:
    g = lines.groupby(["household_key", "BASKET_ID"], sort=True, observed=True)
    b = g.agg(day=("DAY", "min"), day_max=("DAY", "max"), week=("WEEK_NO", "min"),
              n_stores=("STORE_ID", "nunique"), store_id=("STORE_ID", "first"),
              n_lines=("PRODUCT_ID", "size"), quantity=("QUANTITY", "sum"), qty_nonfuel=("qty_nonfuel", "sum"),
              sales=("SALES_VALUE", "sum"), sales_nonfuel=("sales_nonfuel", "sum"),
              n_commodities=("COMMODITY_DESC", "nunique"), loyalty_discount=("loyalty_discount", "sum"),
              gross_value=("gross_value", "sum"), n_coupon_lines=("has_coupon", "sum")).reset_index()
    if (b["day"] != b["day_max"]).any() or (b["n_stores"] != 1).any():
        raise PipelineError("a basket spans several days or stores; basket grain assumption violated")
    return b.drop(columns=["day_max", "n_stores"])


def household_commodity(lines: pd.DataFrame) -> pd.DataFrame:
    """Sales and baskets per household and commodity (non-fuel); negative net sales are kept in ``sales``."""
    nf = lines.loc[~lines["is_fuel"]]
    g = nf.groupby(["household_key", "COMMODITY_DESC"], observed=True)
    return g.agg(sales=("SALES_VALUE", "sum"), baskets=("BASKET_ID", "nunique"),
                 quantity=("QUANTITY", "sum")).reset_index()


def _entropy(shares: pd.Series) -> float:
    p = shares[shares > 0]
    return float(-(p * np.log(p)).sum()) if len(p) else 0.0


def household_mart(baskets: pd.DataFrame, lines: pd.DataFrame, hh_commodity: pd.DataFrame,
                   demographic_households: set[str], reference_day: int) -> pd.DataFrame:
    g = baskets.groupby("household_key", observed=True)
    h = g.agg(frequency=("BASKET_ID", "size"), monetary=("sales", "sum"), monetary_nonfuel=("sales_nonfuel", "sum"),
              avg_basket_value=("sales", "mean"), avg_lines_per_basket=("n_lines", "mean"),
              avg_qty_nonfuel_per_basket=("qty_nonfuel", "mean"), first_day=("day", "min"), last_day=("day", "max"),
              shop_days=("day", "nunique"), active_weeks=("week", "nunique"),
              total_discount=("loyalty_discount", "sum"), total_gross=("gross_value", "sum"),
              coupon_lines=("n_coupon_lines", "sum"), total_lines=("n_lines", "sum")).reset_index()
    h["recency_days"] = reference_day - h["last_day"]
    h["recency_weeks"] = h["recency_days"] / 7.0
    h["tenure_days"] = h["last_day"] - h["first_day"] + 1
    h["mean_days_between_shop_days"] = np.where(h["shop_days"] > 1, (h["last_day"] - h["first_day"]) / (h["shop_days"] - 1).clip(lower=1), np.nan)
    h["discount_share"] = np.where(h["total_gross"] > 0, h["total_discount"] / h["total_gross"].where(h["total_gross"] > 0, 1.0), np.nan)
    h["coupon_line_share"] = h["coupon_lines"] / h["total_lines"]
    hc = hh_commodity.copy()
    pos = hc.assign(sales_pos=hc["sales"].clip(lower=0))
    tot = pos.groupby("household_key", observed=True)["sales_pos"].transform("sum")
    pos["share"] = np.where(tot > 0, pos["sales_pos"] / tot.where(tot > 0, 1.0), 0.0)
    div = pos.groupby("household_key", observed=True).agg(n_commodities=("COMMODITY_DESC", "nunique"),
                                                          category_entropy=("share", _entropy),
                                                          top_commodity_share=("share", "max")).reset_index()
    top = pos.sort_values(["household_key", "sales_pos", "COMMODITY_DESC"], ascending=[True, False, True]).drop_duplicates("household_key")
    div = div.merge(top[["household_key", "COMMODITY_DESC"]].rename(columns={"COMMODITY_DESC": "top_commodity"}), on="household_key", how="left")
    div["category_entropy_norm"] = np.where(div["n_commodities"] > 1, div["category_entropy"] / np.log(div["n_commodities"].clip(lower=2)), 0.0)
    h = h.merge(div, on="household_key", how="left", validate="one_to_one")
    fuel = lines.groupby("household_key", observed=True).apply(
        lambda d: float(d.loc[d["is_fuel"], "SALES_VALUE"].sum() / d["SALES_VALUE"].sum()) if d["SALES_VALUE"].sum() else 0.0,
        include_groups=False).rename("fuel_sales_share").reset_index()
    h = h.merge(fuel, on="household_key", how="left", validate="one_to_one")
    h["has_demographic_record"] = h["household_key"].isin(demographic_households)
    return h.drop(columns=["total_discount", "total_gross", "coupon_lines", "total_lines"]).sort_values("household_key").reset_index(drop=True)


def household_week_mart(baskets: pd.DataFrame) -> pd.DataFrame:
    return baskets.groupby(["household_key", "week"], observed=True).agg(
        sales=("sales", "sum"), sales_nonfuel=("sales_nonfuel", "sum"), baskets=("BASKET_ID", "size")).reset_index()


def weekly_mart(baskets: pd.DataFrame, lines: pd.DataFrame, first_week: int, last_week: int,
                partial_weeks: list[int]) -> pd.DataFrame:
    w = baskets.groupby("week", observed=True).agg(
        sales=("sales", "sum"), sales_nonfuel=("sales_nonfuel", "sum"), baskets=("BASKET_ID", "size"),
        households=("household_key", "nunique"), lines=("n_lines", "sum"), qty_nonfuel=("qty_nonfuel", "sum"),
        loyalty_discount=("loyalty_discount", "sum"), gross_value=("gross_value", "sum")).reindex(range(first_week, last_week + 1))
    w.index.name = "WEEK_NO"
    w = w.reset_index()
    w["avg_basket_value"] = w["sales"] / w["baskets"]
    w["discount_share"] = w["loyalty_discount"] / w["gross_value"]
    w["is_partial_week"] = w["WEEK_NO"].isin(partial_weeks)
    return w


def _entity_mart(lines: pd.DataFrame, keys: list[str]) -> pd.DataFrame:
    g = lines.groupby(keys, observed=True, dropna=False)
    m = g.agg(sales=("SALES_VALUE", "sum"), quantity=("QUANTITY", "sum"), lines=("PRODUCT_ID", "size"),
              baskets=("BASKET_ID", "nunique"), households=("household_key", "nunique"), weeks_active=("WEEK_NO", "nunique"),
              loyalty_discount=("loyalty_discount", "sum"), gross_value=("gross_value", "sum"),
              coupon_lines=("has_coupon", "sum"), is_fuel=("is_fuel", "max")).reset_index()
    m["discount_share"] = np.where(m["gross_value"] > 0, m["loyalty_discount"] / m["gross_value"].where(m["gross_value"] > 0, 1.0), np.nan)
    m["avg_net_price_per_unit"] = np.where(m["quantity"] > 0, m["sales"] / m["quantity"].where(m["quantity"] > 0, 1.0), np.nan)
    total = m["sales"].sum()
    m = m.sort_values(["sales", *keys], ascending=[False] + [True] * len(keys)).reset_index(drop=True)
    m["sales_share"] = m["sales"] / total
    m["cumulative_sales_share"] = m["sales_share"].cumsum()
    m["sales_rank"] = np.arange(1, len(m) + 1)
    return m


def product_mart(lines: pd.DataFrame) -> pd.DataFrame:
    m = _entity_mart(lines, ["PRODUCT_ID"])
    attrs = lines.drop_duplicates("PRODUCT_ID")[["PRODUCT_ID", *PRODUCT_ATTRS]]
    return m.merge(attrs, on="PRODUCT_ID", how="left", validate="one_to_one")


def commodity_mart(lines: pd.DataFrame) -> pd.DataFrame:
    m = _entity_mart(lines, ["DEPARTMENT", "COMMODITY_DESC"])
    return m


def department_mart(lines: pd.DataFrame) -> pd.DataFrame:
    return _entity_mart(lines, ["DEPARTMENT"])


def manufacturer_mart(lines: pd.DataFrame) -> pd.DataFrame:
    """Manufacturers are identified by code only (no names exist in the data)."""
    return _entity_mart(lines, ["MANUFACTURER"])


def commodity_week_mart(lines: pd.DataFrame) -> pd.DataFrame:
    """Sales, quantity and baskets per department x commodity x week (drives the app's department/commodity/week filters)."""
    g = lines.groupby(["DEPARTMENT", "COMMODITY_DESC", "WEEK_NO"], observed=True)
    out = g.agg(sales=("SALES_VALUE", "sum"), quantity=("QUANTITY", "sum"), baskets=("BASKET_ID", "nunique"), lines=("PRODUCT_ID", "size"),
                is_fuel=("is_fuel", "max")).reset_index()
    return out.sort_values(["DEPARTMENT", "COMMODITY_DESC", "WEEK_NO"]).reset_index(drop=True)


def build_all_marts(lines: pd.DataFrame, demographic_households: set[str], settings_cfg: Mapping[str, Any]) -> dict[str, pd.DataFrame]:
    a = settings_cfg["analysis"]
    baskets = basket_mart(lines)
    hc = household_commodity(lines)
    return {
        "marts/basket": baskets,
        "marts/household": household_mart(baskets, lines, hc, demographic_households, a["reference_day"]),
        "marts/household_week": household_week_mart(baskets),
        "marts/household_commodity": hc,
        "marts/weekly": weekly_mart(baskets, lines, a["first_week"], a["last_week"], a["partial_weeks"]),
        "marts/product": product_mart(lines),
        "marts/commodity": commodity_mart(lines),
        "marts/commodity_week": commodity_week_mart(lines),
        "marts/department": department_mart(lines),
        "marts/manufacturer": manufacturer_mart(lines),
    }
