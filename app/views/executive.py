import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import numpy as np
import pandas as pd
import plotly.express as px
import streamlit as st

from app import ui

ui.header("Executive Dashboard", "Sales, customers and promotion evidence at a glance — every figure comes from the published pipeline run.", "Observed", "Estimated")

weekly = ui.table("marts/weekly")
hh = ui.table("marts/household")
product = ui.table("marts/product", ["PRODUCT_ID", "sales"])
dept = ui.table("marts/department")
camp = ui.table("promotions/campaign_overview", required=False)
did = ui.table("promotions/did_campaign", required=False)
quality = ui.table("quality/checks", required=False)

include_fuel = st.toggle("Include fuel lines in sales totals", value=True, help="Fuel lines are flagged (they carry extreme, unit-undocumented quantities) and reported separately.")
col = "sales" if include_fuel else "sales_nonfuel"
total_sales = weekly[col].sum()
baskets = int(weekly["baskets"].sum())
disc_share = weekly["loyalty_discount"].sum() / weekly["gross_value"].sum()

c = st.columns(5)
c[0].metric("Net sales", ui.money(total_sales), help="Sum of SALES_VALUE: already net of loyalty and coupon-match discounts (never subtracted again).")
c[1].metric("Baskets", f"{baskets:,}", help="Distinct (household, basket) pairs.")
c[2].metric("Households", f"{len(hh):,}", help="All transacting households, identified by household_key. Only a subset has a demographic record.")
c[3].metric("Products purchased", f"{len(product):,}")
c[4].metric("Avg basket value", ui.money(total_sales / baskets, 2))

st.subheader("Promotion KPIs")
p = st.columns(4)
p[0].metric("Loyalty/coupon-match discount rate", ui.pct(disc_share), help="Discount given as a share of pre-discount (gross) value, all lines.")
if camp is not None:
    assigned = int(camp["households_assigned"].sum())
    redeemed = int(camp["redeeming_households"].sum())
    p[1].metric("Campaigns in data", f"{len(camp)}")
    p[2].metric("Assignment redemption rate", ui.pct(redeemed / assigned), help="Household-campaign assignments with ≥1 coupon redemption ÷ all assignments (observed, descriptive).")
if did is not None and (did["status"] == "ok").any():
    ok = did[did["status"] == "ok"]
    excl = int(ok["ci_excludes_zero"].sum())
    p[3].metric("Campaigns with a clear DiD signal", f"{excl} of {len(ok)}", help="Estimated (observational DiD): 95% interval excludes zero. Not proof of causal impact.")

left, right = st.columns([3, 2])
with left:
    st.subheader("Weekly net sales")
    w = weekly.assign(kind=np.where(weekly["is_partial_week"], "partial week", "full week"))
    fig = px.line(w, x="WEEK_NO", y=col, labels={"WEEK_NO": "Week number (no calendar anchor)", col: "Net sales ($)"})
    fig.add_scatter(x=w.loc[w["is_partial_week"], "WEEK_NO"], y=w.loc[w["is_partial_week"], col], mode="markers", name="partial week (days 1-5 / 706-711)", marker=dict(size=10, color=ui.PALETTE["warn"]))
    ui.plot(fig, key="exec_trend")
with right:
    st.subheader("Sales by department")
    d = dept.loc[~dept["is_fuel"] | include_fuel].head(8)
    ui.plot(px.bar(d, x="sales", y="DEPARTMENT", orientation="h", labels={"sales": "Net sales ($)", "DEPARTMENT": ""}).update_yaxes(autorange="reversed"), key="exec_dept")

st.subheader("Key insights (computed from this run)")
ins: list[str] = []
top = dept.loc[~dept["is_fuel"]].iloc[0]
ins.append(f"**{top['DEPARTMENT']}** is the largest non-fuel department with {ui.pct(top['sales'] / dept.loc[~dept['is_fuel'], 'sales'].sum())} of non-fuel sales.")
prof = ui.table("customer/segment_profiles", required=False)
if prof is not None:
    parts = "; ".join(f"{r.segment_label} ({ui.pct(r.household_share, 0)} of households, {ui.pct(r.sales_share, 0)} of sales)" for r in prof.sort_values("sales_share", ascending=False).itertuples())
    ins.append(f"Behavioural segmentation: {parts}.")
clv = ui.table("customer/clv", ["inactive_at_window_end_operational"], required=False)
if clv is not None:
    ins.append(f"**{int(clv['inactive_at_window_end_operational'].sum()):,} households ({ui.pct(clv['inactive_at_window_end_operational'].mean())})** made no purchase in the last 8 weeks of the window (operational inactivity, not observed churn).")
if did is not None and (did["status"] == "ok").any():
    ok = did[did["status"] == "ok"]
    ins.append(f"Campaign effect (Estimated, observational): {int(ok['ci_excludes_zero'].sum())} of {len(ok)} estimable campaigns have a DiD interval excluding zero; {int(ok['pretrend_concern'].fillna(False).sum())} show pre-trend concerns. "
               "Assigned households already spent much more before campaigns, so assignment was not random — **no reliable causal lift can be claimed**.")
pooled = ui.table("promotions/elasticity_pooled", required=False)
if pooled is not None:
    e = pooled.set_index("term").loc["log_price"]
    ins.append(f"Price association (Estimated): pooled log-log coefficient **{e['coef']:.2f}** (95% CI {e['ci_low']:.2f} to {e['ci_high']:.2f}); an association, not a causal elasticity.")
scen = ui.run_json("optimization/default_scenario")
if scen is not None:
    if scen["totals"].get("promotion_cost", 0) == 0:
        ins.append("Simulated (assumption-based): under the default assumptions **no discount improves incremental profit** — see the Simulator page for break-even analysis and what would need to be true.")
    else:
        ins.append(f"Simulated default scenario: incremental profit {ui.money(scen['totals']['incremental_profit'])} (assumption-based).")
for i in ins:
    st.markdown(f"- {i}")

st.subheader("Data quality warnings")
if quality is not None:
    issues = quality[quality["status"].isin(["FAIL", "WARN"])]
    if issues.empty:
        st.success(f"All {int((quality['status'] == 'PASS').sum())} contract and reconciliation checks passed; no warnings.")
    else:
        st.warning(f"{len(issues)} checks need attention")
        st.dataframe(issues[["check_id", "status", "value", "detail"]], hide_index=True, width="stretch")
    with st.expander("Documented anomalies (kept, flagged, never silently removed)"):
        st.dataframe(quality[quality["category"].isin(["anomaly", "coverage"])][["description", "value", "detail"]], hide_index=True, width="stretch")
ui.footer()
