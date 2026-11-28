"""Product-week promotion and price ASSOCIATIONS (fixed-effects models). Not causal effects.

Panel: full product x week grid for the top products, weeks 9-101 (the weeks covered by ``causal_data``). The source lists only
FEATURED product-store-weeks, so a missing record = not featured (verified on all 36.8 M rows: no record has display = 0 and
mailer = 0). Weeks without a sale are zero units (the household sample is what is observed, so zeros are real in-sample outcomes).

Identification caveats (always shown with the results): displays/mailers/discounts are chosen by the retailer, plausibly
when demand is expected to be high (endogenous); prices and promotions move together; the transaction data are a household
sample; prices are measured as the MEDIAN LINE-LEVEL net unit price (not total sales / total units) to reduce division bias.
"""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd
import statsmodels.api as sm
import statsmodels.formula.api as smf
from statsmodels.stats.multitest import multipletests

ASSOC_LABEL = "Estimated association (observational fixed-effects model): not a causal effect"


def build_panel(lines: pd.DataFrame, causal: pd.DataFrame, cfg: dict[str, Any], covered_stores: list[str]) -> pd.DataFrame:
    """Full product x week grid for the top products. ``causal_data`` lists only FEATURED product-store-weeks (verified), so a
    missing record = not featured. Sales are restricted to the stores covered by ``causal_data`` (treatment and outcome from the same
    stores); shares are featured-store counts / number of covered stores, capped at 1."""
    n_stores = len(covered_stores)
    ids = set(causal["PRODUCT_ID"])
    L = lines.loc[(~lines["is_fuel"]) & lines["PRODUCT_ID"].isin(ids) & lines["STORE_ID"].isin(set(covered_stores)),
                  ["PRODUCT_ID", "COMMODITY_DESC", "WEEK_NO", "QUANTITY", "SALES_VALUE", "unit_price"]].copy()
    top = L.groupby("PRODUCT_ID")["SALES_VALUE"].sum().sort_values(ascending=False, kind="stable").head(int(cfg["top_products_panel"])).index
    L = L[L["PRODUCT_ID"].isin(top)]
    L["net_unit"] = np.where((L["QUANTITY"] > 0) & (L["SALES_VALUE"] > 0), L["SALES_VALUE"] / L["QUANTITY"].where(L["QUANTITY"] > 0, 1), np.nan)
    agg = L.groupby(["PRODUCT_ID", "WEEK_NO"]).agg(units=("QUANTITY", "sum"), sales=("SALES_VALUE", "sum"), lines=("QUANTITY", "size"),
                                                  med_net_price=("net_unit", "median"), med_shelf_price=("unit_price", "median")).reset_index()
    lo, hi = int(cfg["panel_first_week"]), int(cfg["panel_last_week"])
    grid = pd.MultiIndex.from_product([sorted(top), range(lo, hi + 1)], names=["PRODUCT_ID", "WEEK_NO"]).to_frame(index=False)
    grid["WEEK_NO"] = grid["WEEK_NO"].astype("int64")
    panel = grid.merge(causal[causal["PRODUCT_ID"].isin(top)], on=["PRODUCT_ID", "WEEK_NO"], how="left").merge(agg, on=["PRODUCT_ID", "WEEK_NO"], how="left")
    for c in ("store_rows", "display_rows", "mailer_rows", "units", "sales", "lines"):
        panel[c] = panel[c].fillna(0)
    panel["display_share"] = (panel["display_rows"] / n_stores).clip(upper=1.0)
    panel["mailer_share"] = (panel["mailer_rows"] / n_stores).clip(upper=1.0)
    panel["feature_share"] = (panel["store_rows"] / n_stores).clip(upper=1.0)
    panel["featured"] = panel["store_rows"] > 0
    panel["has_sale"] = panel["lines"] > 0
    comm = L.drop_duplicates("PRODUCT_ID").set_index("PRODUCT_ID")["COMMODITY_DESC"]
    panel["COMMODITY_DESC"] = panel["PRODUCT_ID"].map(comm)
    return panel.sort_values(["PRODUCT_ID", "WEEK_NO"]).reset_index(drop=True)


def _coef_rows(res, model: str, terms: list[str], n_obs: int, n_products: int) -> list[dict[str, Any]]:
    ci = res.conf_int()
    rows = []
    for t in terms:
        rows.append({"model": model, "term": t, "coef": float(res.params[t]), "std_err_cluster_product": float(res.bse[t]),
                     "ci_low": float(ci.loc[t, 0]), "ci_high": float(ci.loc[t, 1]), "p_value": float(res.pvalues[t]),
                     "n_obs": n_obs, "n_products": n_products, "evidence_label": ASSOC_LABEL})
    return rows


def promo_models(panel: pd.DataFrame) -> pd.DataFrame:
    """Poisson (log-link) models of units on display/mailer share. exp(coef) = rate ratio for a 0 -> 1 change in share."""
    d = panel.copy()
    d["pid"] = d["PRODUCT_ID"].astype("category").cat.codes
    d = d[d.groupby("PRODUCT_ID")["units"].transform("sum") > 0]
    groups = d["PRODUCT_ID"].astype("category").cat.codes.to_numpy()
    rows = []
    for name, formula in (("product + week fixed effects", "units ~ display_share + mailer_share + C(PRODUCT_ID) + C(WEEK_NO)"),
                          ("product fixed effects only", "units ~ display_share + mailer_share + C(PRODUCT_ID)")):
        res = smf.glm(formula, data=d, family=sm.families.Poisson()).fit(cov_type="cluster", cov_kwds={"groups": groups})
        r = _coef_rows(res, name, ["display_share", "mailer_share"], int(len(d)), int(d["PRODUCT_ID"].nunique()))
        for x in r:
            x["rate_ratio"], x["rr_ci_low"], x["rr_ci_high"] = float(np.exp(x["coef"])), float(np.exp(x["ci_low"])), float(np.exp(x["ci_high"]))
        rows += r
    return pd.DataFrame(rows)


def elasticity_pooled(panel: pd.DataFrame) -> pd.DataFrame:
    d = panel[panel["has_sale"] & (panel["units"] > 0) & panel["med_net_price"].notna()].copy()
    d["log_units"], d["log_price"] = np.log(d["units"]), np.log(d["med_net_price"])
    groups = d["PRODUCT_ID"].astype("category").cat.codes.to_numpy()
    res = smf.ols("log_units ~ log_price + display_share + mailer_share + C(PRODUCT_ID) + C(WEEK_NO)", data=d).fit(cov_type="cluster", cov_kwds={"groups": groups})
    out = pd.DataFrame(_coef_rows(res, "pooled log-log, product + week FE (weeks with sales)", ["log_price", "display_share", "mailer_share"], int(len(d)), int(d["PRODUCT_ID"].nunique())))
    out["note"] = "log_price coefficient = price association (elasticity-like) under strong assumptions; conditional on weeks with sales"
    return out


def elasticity_by_product(panel: pd.DataFrame, cfg: dict[str, Any]) -> pd.DataFrame:
    rows = []
    for pid, g in panel[panel["has_sale"] & (panel["units"] > 0) & panel["med_net_price"].notna()].groupby("PRODUCT_ID"):
        n = len(g)
        cv = float(g["med_net_price"].std(ddof=1) / g["med_net_price"].mean()) if n > 1 else 0.0
        row = {"PRODUCT_ID": pid, "COMMODITY_DESC": g["COMMODITY_DESC"].iloc[0], "weeks_with_sales": n, "price_cv": cv, "total_units": float(g["units"].sum())}
        if n >= cfg["min_weeks_with_sales"] and cv >= cfg["min_price_cv"]:
            controls = [c for c in ("display_share", "mailer_share") if g[c].std(ddof=0) > 1e-9]   # a constant control is collinear with the intercept
            while True:                                                                              # drop controls until the design has full column rank
                X = sm.add_constant(np.column_stack([np.log(g["med_net_price"])] + [g[c] for c in controls]))
                if np.linalg.matrix_rank(X) == X.shape[1] or not controls:
                    break
                controls = controls[:-1]
            if n <= X.shape[1] + 5:
                row.update(status="not estimated: too few weeks for the number of controls")
            else:
                res = sm.OLS(np.log(g["units"].to_numpy()), X).fit(cov_type="HC1")
                ci = res.conf_int()[1]
                row.update(status="estimated", elasticity=float(res.params[1]), ci_low=float(ci[0]), ci_high=float(ci[1]),
                           p_value=float(res.pvalues[1]), controls_used=",".join(controls) or "none")
        else:
            row.update(status="not estimated: insufficient weeks or price variation")
        rows.append(row)
    out = pd.DataFrame(rows)
    est = out["status"] == "estimated"
    out["q_value_fdr"] = np.nan
    if est.sum():
        out.loc[est, "q_value_fdr"] = multipletests(out.loc[est, "p_value"], method="fdr_bh")[1]
    out["significant_fdr_5pct"] = out["q_value_fdr"] < 0.05
    out["evidence_label"] = ASSOC_LABEL
    return out


def price_response_curve(panel: pd.DataFrame, n_boot: int, seed: int) -> pd.DataFrame:
    d = panel[panel["has_sale"] & (panel["units"] > 0) & panel["med_net_price"].notna()].copy()
    d["price_index"] = d["med_net_price"] / d.groupby("PRODUCT_ID")["med_net_price"].transform("median")
    d["units_index"] = d["units"] / d.groupby("PRODUCT_ID")["units"].transform("mean")
    edges = [0, 0.8, 0.9, 0.97, 1.03, np.inf]
    labels = ["< 0.80 (deep discount)", "0.80-0.90", "0.90-0.97", "0.97-1.03 (typical)", "> 1.03 (above typical)"]
    d["bucket"] = pd.cut(d["price_index"], edges, labels=labels, right=False)
    rng = np.random.default_rng(seed)
    prods = d["PRODUCT_ID"].unique()
    by_prod = {p: g for p, g in d.groupby("PRODUCT_ID")}
    rows = []
    for b in labels:
        sel = d[d["bucket"] == b]
        boots = []
        for _ in range(n_boot):
            ps = rng.choice(prods, len(prods))
            x = pd.concat([by_prod[p] for p in ps[:100]])
            xb = x[x["bucket"] == b]["units_index"]
            if len(xb):
                boots.append(xb.mean())
        lo, hi = (np.percentile(boots, [2.5, 97.5]) if boots else (np.nan, np.nan))
        rows.append({"price_index_bucket": b, "product_weeks": int(len(sel)), "products": int(sel["PRODUCT_ID"].nunique()),
                     "mean_units_index": float(sel["units_index"].mean()) if len(sel) else np.nan, "ci_low": lo, "ci_high": hi,
                     "evidence_label": "Observed (descriptive): units relative to each product's own average in weeks with sales"})
    return pd.DataFrame(rows)


def product_promo_comparison(panel: pd.DataFrame, cfg: dict[str, Any], min_weeks: int = 8) -> pd.DataFrame:
    """Raw average weekly units: widely featured weeks (>= promo_threshold of stores) vs weeks with no feature record."""
    thr = float(cfg["promo_threshold"])
    d = panel.copy()
    d["state"] = np.where(d["feature_share"] >= thr, "featured", np.where(~d["featured"], "base", "limited"))
    piv = d[d["state"] != "limited"].groupby(["PRODUCT_ID", "state"])["units"].agg(["mean", "size"]).unstack("state")
    piv.columns = [f"{a}_{b}" for a, b in piv.columns]
    piv = piv.reset_index()
    for c in ("mean_featured", "mean_base", "size_featured", "size_base"):
        if c not in piv:
            piv[c] = np.nan
    piv = piv.rename(columns={"mean_featured": "avg_weekly_units_featured", "mean_base": "avg_weekly_units_not_featured",
                              "size_featured": "featured_weeks", "size_base": "not_featured_weeks"})
    piv = piv[(piv["featured_weeks"] >= min_weeks) & (piv["not_featured_weeks"] >= min_weeks)].copy()
    base = piv["avg_weekly_units_not_featured"]
    piv["raw_ratio_featured_vs_not"] = np.where(base > 0, piv["avg_weekly_units_featured"] / base.where(base > 0, 1), np.nan)
    piv = piv.merge(panel.drop_duplicates("PRODUCT_ID")[["PRODUCT_ID", "COMMODITY_DESC"]], on="PRODUCT_ID", how="left")
    piv["evidence_label"] = "Observed (descriptive raw comparison; not adjusted, not causal)"
    return piv.sort_values("PRODUCT_ID").reset_index(drop=True)


def commodity_promo_summary(commodity_mart: pd.DataFrame, panel: pd.DataFrame, cfg: dict[str, Any]) -> pd.DataFrame:
    thr = float(cfg["promo_threshold"])
    p = panel.assign(promoted=panel["feature_share"] >= thr)
    s = p.groupby("COMMODITY_DESC").apply(lambda g: pd.Series({"panel_products": g["PRODUCT_ID"].nunique(), "panel_sales": g["sales"].sum(),
                                                               "share_of_panel_sales_in_promoted_weeks": g.loc[g["promoted"], "sales"].sum() / g["sales"].sum() if g["sales"].sum() else np.nan}), include_groups=False).reset_index()
    out = commodity_mart[["DEPARTMENT", "COMMODITY_DESC", "sales", "quantity", "households", "discount_share", "coupon_lines", "lines", "is_fuel"]].merge(s, on="COMMODITY_DESC", how="left")
    out["coupon_line_share"] = out["coupon_lines"] / out["lines"]
    out["evidence_label"] = "Observed (descriptive)"
    return out.drop(columns=["coupon_lines", "lines"])
