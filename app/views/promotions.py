import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import numpy as np
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

from app import ui

ui.header("Promotion Analytics", "Campaign performance, observational campaign-effect estimates, redemption patterns and product-level promotion and price associations.", "Observed", "Estimated")
ui.caveat("Campaign assignment is **not random** (assigned households already spent far more beforehand), campaigns overlap in time, and mailer exposure is not observed. "
          "Estimates below are observational associations with diagnostics — **not proven causal impact**.")

ov = ui.table("promotions/campaign_overview")
did = ui.table("promotions/did_campaign")
dseg = ui.table("promotions/did_campaign_segment", required=False)
rseg = ui.table("promotions/response_by_segment", required=False)
rdem = ui.table("promotions/response_by_demographic_record", required=False)
hc = ui.table("promotions/household_campaign")
models = ui.table("promotions/promo_models")
pooled = ui.table("promotions/elasticity_pooled")
byp = ui.table("promotions/elasticity_by_product")
curve = ui.table("promotions/price_response_curve")
comp = ui.table("promotions/product_promo_comparison")
csum = ui.table("promotions/commodity_promo_summary")

types = sorted(ov["campaign_type"].unique())
with st.sidebar:
    st.markdown("#### Promotion filters")
    sel_types = st.multiselect("Campaign type", types, default=types)
ovf = ov[ov["campaign_type"].isin(sel_types)]
didf = did[did["campaign_type"].isin(sel_types)]

tabs = st.tabs(["Campaigns", "Campaign effect (DiD)", "Response patterns", "Product promotions & price", "Discounts & coupons"])

with tabs[0]:
    c = st.columns(4)
    c[0].metric("Campaigns", f"{len(ovf)}")
    c[1].metric("Household-campaign assignments", f"{int(ovf['households_assigned'].sum()):,}")
    c[2].metric("Assignments with a redemption", ui.pct(ovf["redeeming_households"].sum() / max(1, ovf["households_assigned"].sum())), help="Observed, descriptive.")
    c[3].metric("Coupon redemptions", f"{int(ovf['redemptions'].sum()):,}")
    s = ovf.sort_values("START_DAY")
    fig = go.Figure(go.Bar(y=s["CAMPAIGN"].astype(str), x=s["duration_days"], base=s["START_DAY"], orientation="h", marker_color=s["campaign_type"].map({t: ui.SEQ[i] for i, t in enumerate(types)}),
                           hovertext=s["campaign_type"]))
    fig.update_layout(xaxis_title="DAY (no calendar anchor; data ends at day 711)", yaxis_title="Campaign", title="Campaign windows (overlap is common)")
    fig.add_vline(x=711, line_dash="dash", annotation_text="last observed day")
    ui.plot(fig, key="promo_timeline", height=520)
    ui.plot(px.bar(ovf.sort_values("CAMPAIGN"), x=ovf.sort_values("CAMPAIGN")["CAMPAIGN"].astype(str), y="redemption_rate", color="campaign_type", labels={"x": "Campaign", "redemption_rate": "Share of assigned households that redeemed"}), key="promo_redeem")
    ui.show_df(ovf[["CAMPAIGN", "campaign_type", "START_DAY", "END_DAY", "observed_fraction", "households_assigned", "redeeming_households", "redemption_rate", "coupons", "coupon_products"]].round(3), "campaign_overview")

with tabs[1]:
    ok = didf[didf["status"] == "ok"]
    k = st.columns(4)
    k[0].metric("Estimable campaigns", f"{len(ok)} of {len(didf)}", help="Others had fewer than 30 households in a group or no pre-window.")
    k[1].metric("Interval excludes zero", f"{int(ok['ci_excludes_zero'].sum())}" if len(ok) else "0")
    k[2].metric("Pre-trend concerns", f"{int(ok['pretrend_concern'].fillna(False).sum())}" if len(ok) else "0", help="Placebo test: treated and control already diverged BEFORE the campaign.")
    k[3].metric("Median baseline imbalance (SMD)", f"{ok['smd_pre'].median():.2f}" if len(ok) else "n/a", help="Standardised difference in pre-campaign spend between assigned and not-assigned households; above 0.1 is notable.")
    if ok.empty:
        ui.empty_state("No campaign is estimable under the current filters.")
    else:
        est = st.radio("Estimate", ["DiD — absolute ($ per household)", "ANCOVA — absolute ($ per household)", "DiD — relative lift"], horizontal=True)
        base = ok
        seg_choice = "All households"
        if dseg is not None:
            seg_choice = st.selectbox("Households", ["All households"] + sorted(dseg["segment_label"].unique()))
            if seg_choice != "All households":
                base = dseg[(dseg["segment_label"] == seg_choice) & (dseg["status"] == "ok") & dseg["campaign_type"].isin(sel_types)]
        if base.empty:
            ui.empty_state("No estimable campaigns for this selection (groups below the minimum size).")
        else:
            cols = {"DiD — absolute ($ per household)": ("did_abs", "did_ci_low", "did_ci_high"), "ANCOVA — absolute ($ per household)": ("ancova_abs", "ancova_ci_low", "ancova_ci_high"),
                    "DiD — relative lift": ("relative_lift", "relative_ci_low", "relative_ci_high")}[est]
            b = base.sort_values("campaign")
            colr = np.where(b["pretrend_concern"].fillna(False), ui.PALETTE["bad"], ui.PALETTE["primary"])
            fig = go.Figure(go.Scatter(x=b[cols[0]], y=b["campaign"].astype(str), mode="markers", marker=dict(color=colr, size=9),
                                       error_x=dict(type="data", symmetric=False, array=b[cols[2]] - b[cols[0]], arrayminus=b[cols[0]] - b[cols[1]])))
            fig.add_vline(x=0, line_dash="dash")
            fig.update_layout(title=f"{est} with 95% bootstrap interval — {seg_choice} (red = pre-trend concern)", xaxis_title=est, yaxis_title="Campaign")
            ui.plot(fig, key="promo_forest", height=max(380, 24 * len(b) + 120))
            st.caption("Interpretation: intervals containing zero mean the data do not distinguish a campaign effect from no effect. DiD and ANCOVA can disagree because they rest on different assumptions — treat the spread as part of the uncertainty.")
            diag = b[["campaign", "campaign_type", "n_treated", "n_control", "smd_pre", "pretrend_concern", "overlap_share_control", "ci_excludes_zero"] + [c for c in ("restricted_did_abs",) if c in b.columns]].round(3)
            ui.show_df(diag, "did_diagnostics")
    with st.expander("Method"):
        st.markdown("Unit: household. Treatment: assigned to the campaign. Outcome: non-fuel net sales (already net of discounts). Windows: equal-length pre-period and campaign window (clipped at the last observed day). "
                    "Estimators: difference-in-differences and ANCOVA. Uncertainty: household bootstrap (resampling within groups). Diagnostics: placebo pre-trend test, baseline standardised mean difference, share of households exposed to overlapping campaigns and an overlap-restricted sensitivity estimate (unavailable when too few households remain).")

with tabs[2]:
    ui.badges("Observed")
    if rseg is not None:
        r = rseg[rseg["campaign_type"].isin(sel_types)]
        fig = px.bar(r, x="segment_label", y="redemption_rate", color="campaign_type", barmode="group", error_y=r["ci_high"] - r["redemption_rate"], error_y_minus=r["redemption_rate"] - r["ci_low"],
                     labels={"segment_label": "", "redemption_rate": "Redemption rate (Wilson 95% CI)"})
        ui.plot(fig, key="promo_resp_seg")
    if rdem is not None:
        r = rdem[rdem["campaign_type"].isin(sel_types)]
        ui.plot(px.bar(r, x="demographic_status", y="redemption_rate", color="campaign_type", barmode="group", labels={"demographic_status": "", "redemption_rate": "Redemption rate"}), key="promo_resp_dem")
        st.caption("Households with a demographic record are a self-selected, much more active subset; differences here are not demographic effects.")
    h = hc[hc["campaign_type"].isin(sel_types)].groupby("household_key", as_index=False).agg(assigned=("CAMPAIGN", "size"), redeemed=("redeemed", "sum"))
    ui.plot(px.histogram(h, x="assigned", nbins=30, labels={"assigned": "Campaigns a household was assigned to"}), key="promo_assign_hist")

with tabs[3]:
    ui.badges("Estimated")
    ui.caveat("Retailers choose what to feature and discount (likely when demand is expected to be high), and discounts and displays move together. These are fixed-effects **associations**, not causal elasticities or lifts.")
    st.subheader("Display and mailer association with weekly units")
    m = models.copy()
    fig = go.Figure()
    for name, g in m.groupby("model"):
        fig.add_trace(go.Scatter(x=g["rate_ratio"], y=g["term"], mode="markers", name=name, error_x=dict(type="data", symmetric=False, array=g["rr_ci_high"] - g["rate_ratio"], arrayminus=g["rate_ratio"] - g["rr_ci_low"])))
    fig.add_vline(x=1, line_dash="dash")
    fig.update_layout(xaxis_title="Rate ratio of units: feature in all covered stores vs none (cluster-robust 95% CI)", yaxis_title="")
    ui.plot(fig, key="promo_rr", height=300)
    st.subheader("Price association")
    pe = pooled.set_index("term").loc["log_price"]
    c = st.columns(3)
    c[0].metric("Pooled log-log price coefficient", f"{pe['coef']:.2f}", help="Product + week fixed effects, display/mailer controls, cluster-robust by product.")
    c[1].metric("95% CI", f"{pe['ci_low']:.2f} to {pe['ci_high']:.2f}")
    est = byp[byp["status"] == "estimated"]
    c[2].metric("Products estimated", f"{len(est)}", help="Need ≥30 weeks with sales and ≥5% price variation; FDR-corrected.")
    only_sig = st.checkbox("Only FDR-significant products (5%)", value=False)
    e = est[est["significant_fdr_5pct"]] if only_sig else est
    ui.plot(px.histogram(e, x="elasticity", nbins=40, labels={"elasticity": "Per-product price association (log-log)"}), key="promo_elast")
    curve_f = curve.dropna(subset=["mean_units_index"])
    fig = go.Figure(go.Scatter(x=curve_f["price_index_bucket"], y=curve_f["mean_units_index"], mode="lines+markers", error_y=dict(type="data", symmetric=False, array=curve_f["ci_high"] - curve_f["mean_units_index"], arrayminus=curve_f["mean_units_index"] - curve_f["ci_low"])))
    fig.update_layout(xaxis_title="Net price relative to the product's own typical price", yaxis_title="Units relative to the product's average sale week", title="Discount sensitivity (Observed, descriptive)")
    ui.plot(fig, key="promo_curve")
    st.subheader("Featured vs not-featured weeks (raw, unadjusted)")
    ui.plot(px.histogram(comp, x="raw_ratio_featured_vs_not", nbins=40, labels={"raw_ratio_featured_vs_not": "Average weekly units, featured ÷ not featured"}), key="promo_ratio")
    st.caption("Raw comparison (Observed): not adjusted for product, week or the retailer's selection of items to feature.")
    q = st.text_input("Find a commodity", "")
    t = est.merge(comp[["PRODUCT_ID", "raw_ratio_featured_vs_not"]], on="PRODUCT_ID", how="left")
    if q:
        t = t[t["COMMODITY_DESC"].str.contains(q, case=False, na=False)]
    ui.show_df(t[["PRODUCT_ID", "COMMODITY_DESC", "weeks_with_sales", "price_cv", "elasticity", "ci_low", "ci_high", "q_value_fdr", "raw_ratio_featured_vs_not"]].round(3), "product_price_associations")

with tabs[4]:
    ui.badges("Observed")
    depts = sorted(csum["DEPARTMENT"].unique())
    pick = st.multiselect("Departments", depts, default=[], placeholder="All departments")
    d = csum[~csum["is_fuel"]]
    if pick:
        d = d[d["DEPARTMENT"].isin(pick)]
    min_sales = st.slider("Minimum commodity sales ($)", 0, int(d["sales"].max()) if len(d) else 0, 5000, step=1000)
    d = d[d["sales"] >= min_sales]
    if d.empty:
        ui.empty_state("No commodities match.")
    else:
        top = d.sort_values("discount_share", ascending=False).head(20)
        ui.plot(px.bar(top, x="discount_share", y="COMMODITY_DESC", color="DEPARTMENT", orientation="h", labels={"discount_share": "Loyalty/coupon-match discount ÷ gross value", "COMMODITY_DESC": ""}).update_yaxes(autorange="reversed"), key="promo_disc", height=520)
        ui.show_df(d[["DEPARTMENT", "COMMODITY_DESC", "sales", "discount_share", "coupon_line_share", "share_of_panel_sales_in_promoted_weeks", "panel_products"]].round(3).sort_values("sales", ascending=False), "commodity_promo_summary")
ui.footer()
