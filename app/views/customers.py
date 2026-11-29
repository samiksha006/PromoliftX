import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import numpy as np
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

from app import ui

ui.header("Customer Intelligence", "RFM, behavioural segments, value estimate and operational inactivity — all at household_key level.", "Observed", "Estimated", "Predicted", "Assumption")
hh = ui.table("marts/household")
rfm = ui.table("customer/rfm")
seg = ui.table("customer/segments")
prof = ui.table("customer/segment_profiles")
ev = ui.table("customer/segmentation_evaluation")
sens = ui.table("customer/segmentation_sensitivity")
clv = ui.table("customer/clv")
coh = ui.table("customer/cohorts")
cat = ui.table("customer/segment_category_index")
scores = ui.table("ml/inactivity_scores", required=False)
meta = ui.run_json("run_metadata")

tabs = st.tabs(["Segments", "RFM", "Value (CLV)", "Inactivity & activity", "Cohorts", "Household lookup"])

with tabs[0]:
    notes = (ui.current_run().metadata().get("notes", {}) or {}).get("segmentation", {})
    k = len(prof)
    st.markdown(f"**{k} behavioural segments** (k-means on standardised, log-scaled behaviour). Selection rule: {notes.get('reason', 'see methodology')}.")
    ui.caveat("Segments partition a continuum rather than reveal natural clusters. The selected solution has a low silhouette score and is sensitive to preprocessing (table below). Use them as operational groupings, not as discovered customer types.")
    c = st.columns(3)
    for col, r in zip(c, prof.sort_values("sales_share", ascending=False).itertuples()):
        col.metric(r.segment_label, f"{int(r.households):,} households", help=f"{ui.pct(r.household_share)} of households · {ui.pct(r.sales_share)} of non-fuel sales")
    p = prof.melt(id_vars="segment_label", value_vars=["household_share", "sales_share"], var_name="measure", value_name="share")
    ui.plot(px.bar(p, x="segment_label", y="share", color="measure", barmode="group", labels={"segment_label": "", "share": "Share"}, text_auto=".0%"), key="cust_share")
    st.subheader("Segment profiles")
    show = prof[["segment_label", "households", "household_share", "sales_share", "median_frequency", "median_monetary_nonfuel", "median_avg_basket_value", "median_recency_weeks",
                 "mean_discount_share", "share_with_demographic_record", "distinguishing_features"]]
    ui.show_df(show.round(3), "segment_profiles")
    st.subheader("Suggested actions")
    ui.badges("Assumption")
    st.caption("Rule-based suggestions keyed to each segment's measured value and recency tiers; descriptive, not tested for effect.")
    st.dataframe(prof[["segment_label", "suggested_action", "action_rationale"]], hide_index=True, width="stretch")
    st.subheader("Over-indexed commodities by segment")
    pick = st.selectbox("Segment", prof["segment_label"].tolist(), key="seg_pick")
    sid = int(prof.loc[prof["segment_label"] == pick, "segment_id"].iloc[0])
    ci = cat[cat["segment_id"] == sid].sort_values("index", ascending=False)
    ui.plot(px.bar(ci, x="index", y="COMMODITY_DESC", orientation="h", labels={"index": "Index vs all households (1.0 = average)", "COMMODITY_DESC": ""}).update_yaxes(autorange="reversed"), key="cust_cat", height=320)
    st.subheader("Validation: algorithm comparison, stability and sensitivity")
    e = ev.copy()
    e["noise_share"] = e["noise_share"].round(3)
    ui.show_df(e[["algorithm", "k", "silhouette", "davies_bouldin", "calinski_harabasz", "min_cluster_share", "stability_ari_mean", "noise_share"]].round(3), "segmentation_evaluation")
    st.caption("Silhouette ↑, Davies–Bouldin ↓, Calinski–Harabasz ↑; stability = mean adjusted Rand index over bootstrap refits. DBSCAN is a diagnostic only (large noise share).")
    ui.show_df(sens.round(3), "segmentation_sensitivity")

with tabs[1]:
    st.markdown("RFM: recency (days since last purchase at window end), frequency (distinct baskets) and monetary (non-fuel net sales), each scored 1-5 by quintile.")
    heat = rfm.groupby(["R", "F"]).size().reset_index(name="households").pivot(index="R", columns="F", values="households").sort_index(ascending=False)
    ui.plot(px.imshow(heat, text_auto=True, aspect="auto", labels=dict(x="Frequency score", y="Recency score", color="Households")), key="cust_heat")
    counts = rfm["rfm_segment"].value_counts().reset_index()
    ui.plot(px.bar(counts, x="count", y="rfm_segment", orientation="h", labels={"count": "Households", "rfm_segment": ""}).update_yaxes(autorange="reversed"), key="cust_rfmseg", height=300)
    with st.expander("RFM segment rules"):
        from src.customer.rfm import RFM_RULES
        st.text(RFM_RULES)

with tabs[2]:
    notes = (ui.current_run().metadata().get("notes", {}) or {}).get("clv_assumptions", {})
    col = "clv_52w_revenue_estimate"
    ui.caveat(f"CLV is a **revenue-based estimate under stated assumptions**: horizon {notes.get('horizon_weeks')} weeks, trailing run-rate over {notes.get('run_rate_weeks')} weeks, "
              f"annual discount rate {notes.get('annual_discount_rate')} (assumption), survival from observed state-based inactivity rates. No margin exists in the data.")
    margin = st.slider("Scenario margin (Assumption — not in the data)", 0.0, 0.6, 0.0, 0.05, help="0 = show revenue only. Any value above 0 produces a profit SCENARIO.")
    d = clv.merge(seg[["household_key", "segment_label"]], on="household_key")
    metric = d[col] * (margin if margin > 0 else 1.0)
    label = "scenario profit" if margin > 0 else "revenue"
    c = st.columns(3)
    c[0].metric(f"Total 52-week {label} estimate", ui.money(metric.sum()))
    c[1].metric("Median per household", ui.money(metric.median(), 2))
    c[2].metric("Observed non-fuel sales to date", ui.money(d["observed_total_sales_nonfuel"].sum()), help="Actual observed data.")
    g = d.assign(value=metric).groupby("segment_label", as_index=False).agg(households=("household_key", "size"), mean_value=("value", "mean"), total_value=("value", "sum"))
    ui.plot(px.bar(g, x="segment_label", y="total_value", text_auto=".3s", labels={"segment_label": "", "total_value": f"52-week {label} estimate ($)"}), key="cust_clv")
    ui.plot(px.histogram(d.assign(value=metric), x="value", nbins=50, log_y=True, labels={"value": f"Estimated 52-week {label} per household ($)"}), key="cust_clvhist")
    ui.show_df(g.round(2), "clv_by_segment")

with tabs[3]:
    st.markdown("**Operational inactivity** = no purchase in the next 8 weeks. It is *not* observed churn: households can return after any gap.")
    d = hh[["household_key", "frequency", "monetary_nonfuel", "recency_weeks", "active_weeks"]].merge(seg[["household_key", "segment_label"]], on="household_key")
    c1, c2 = st.columns(2)
    with c1:
        ui.plot(px.histogram(d, x="frequency", nbins=50, log_y=True, labels={"frequency": "Baskets per household"}, title="Purchase frequency (Observed)"), key="cust_freq")
    with c2:
        ui.plot(px.histogram(d, x="recency_weeks", nbins=50, color="segment_label", labels={"recency_weeks": "Weeks since last purchase at window end"}, title="Recency (Observed)"), key="cust_rec")
    if scores is not None:
        s = scores.dropna(subset=["p_inactive_next_horizon"])
        thr = st.slider("High-risk threshold (predicted probability)", 0.05, 0.95, float(np.round(s["p_inactive_next_horizon"].quantile(0.9), 2)), 0.05)
        c = st.columns(3)
        c[0].metric("Scored households", f"{len(s):,}", help="Households with a purchase in the trailing 26 weeks.")
        c[1].metric("Flagged high-risk", f"{int((s['p_inactive_next_horizon'] >= thr).sum()):,}")
        c[2].metric("Already inactive (not scored)", f"{int(scores['p_inactive_next_horizon'].isna().sum()):,}")
        ui.badges("Predicted")
        ui.plot(px.histogram(s, x="p_inactive_next_horizon", nbins=40, labels={"p_inactive_next_horizon": "Predicted probability of no purchase in the next 8 weeks"}), key="cust_risk")

with tabs[4]:
    ui.caveat("Cohorts use the first OBSERVED purchase week. Every household is observed from week 1, so this is left-censored: it shows when a household first appears in the data, not when it was acquired. Most households appear in the first two blocks, so cohort comparisons are limited.")
    piv = coh.pivot(index="cohort_weeks", columns="calendar_weeks", values="active_rate")
    order = coh.drop_duplicates("cohort_block").sort_values("cohort_block")["cohort_weeks"].tolist()
    ui.plot(px.imshow(piv.reindex(order), text_auto=".0%", aspect="auto", labels=dict(x="Calendar week block", y="First-observed week block", color="Active share")), key="cust_cohort")
    sizes = coh.drop_duplicates("cohort_block")[["cohort_weeks", "cohort_households"]]
    st.dataframe(sizes, hide_index=True, width="stretch")

with tabs[5]:
    st.markdown("Look up one household by its pseudonymous `household_key`. No names or addresses exist in the dataset; demographic fields are coded and incomplete.")
    options = sorted(hh["household_key"].tolist(), key=lambda x: int(x) if x.isdigit() else 0)
    key = st.selectbox("household_key", options, index=0)
    h = hh[hh["household_key"] == key].iloc[0]
    r = rfm[rfm["household_key"] == key].iloc[0]
    s_ = seg[seg["household_key"] == key].iloc[0]
    v = clv[clv["household_key"] == key].iloc[0]
    c = st.columns(4)
    c[0].metric("Segment", s_["segment_label"])
    c[1].metric("RFM score", r["rfm_score"], help=r["rfm_segment"])
    c[2].metric("Baskets / non-fuel sales", f"{int(h['frequency'])} / {ui.money(h['monetary_nonfuel'])}")
    c[3].metric("Weeks since last purchase", f"{h['recency_weeks']:.1f}")
    st.markdown(f"Demographic record: **{'yes' if h['has_demographic_record'] else 'no (missing, not imputed)'}** · 52-week revenue estimate (assumption-based): **{ui.money(v[col])}**")
    if scores is not None:
        row = scores[scores["household_key"] == key].iloc[0]
        st.markdown(f"Predicted inactivity risk (next 8 weeks): **{ui.pct(row['p_inactive_next_horizon'])}**" if pd.notna(row["p_inactive_next_horizon"]) else f"Status: {row['population_status']}")
ui.footer()
