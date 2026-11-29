import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import numpy as np
import pandas as pd
import plotly.express as px
import streamlit as st

from app import ui

ui.header("Sales Analytics", "Weekly trends, department and commodity performance, basket distribution. Week numbers only — the data has no calendar anchor.", "Observed")

cw = ui.table("marts/commodity_week")
weekly = ui.table("marts/weekly")
basket = ui.table("marts/basket", ["household_key", "week", "sales", "sales_nonfuel", "n_lines"])

with st.sidebar:
    st.markdown("#### Sales filters")
    lo, hi = st.slider("Week range", 1, 102, (2, 101), help="Weeks 1 and 102 are partial (days 1-5 and 706-711).")
    include_fuel = st.checkbox("Include fuel lines", value=False)
    depts = sorted(cw.loc[include_fuel | ~cw["is_fuel"], "DEPARTMENT"].unique())
    sel_d = st.multiselect("Departments", depts, default=[], placeholder="All departments")
    comms = sorted(cw[cw["DEPARTMENT"].isin(sel_d) if sel_d else slice(None)]["COMMODITY_DESC"].unique())
    sel_c = st.multiselect("Commodities", comms, default=[], placeholder="All commodities")

f = cw[cw["WEEK_NO"].between(lo, hi)]
if not include_fuel:
    f = f[~f["is_fuel"]]
if sel_d:
    f = f[f["DEPARTMENT"].isin(sel_d)]
if sel_c:
    f = f[f["COMMODITY_DESC"].isin(sel_c)]
if f.empty:
    ui.empty_state("No sales match the selected filters.")
    st.stop()

tot_all = cw[cw["WEEK_NO"].between(lo, hi) & (include_fuel | ~cw["is_fuel"])]["sales"].sum()
k = st.columns(4)
k[0].metric("Net sales in selection", ui.money(f["sales"].sum()), help="SALES_VALUE, net of discounts.")
k[1].metric("Share of all sales in range", ui.pct(f["sales"].sum() / tot_all))
k[2].metric("Units (quantity)", f"{int(f['quantity'].sum()):,}")
k[3].metric("Weeks in range", f"{hi - lo + 1}")

wk = f.groupby("WEEK_NO", as_index=False).agg(sales=("sales", "sum"), quantity=("quantity", "sum"))
wk["partial"] = wk["WEEK_NO"].isin([1, 102])
c1, c2 = st.columns(2)
with c1:
    st.subheader("Net sales over time")
    fig = px.line(wk, x="WEEK_NO", y="sales", labels={"WEEK_NO": "Week", "sales": "Net sales ($)"})
    fig.add_scatter(x=wk.loc[wk["partial"], "WEEK_NO"], y=wk.loc[wk["partial"], "sales"], mode="markers", name="partial week", marker=dict(size=10, color=ui.PALETTE["warn"]))
    ui.plot(fig, key="sales_trend")
with c2:
    st.subheader("Sales by department (selection)")
    dd = f.groupby("DEPARTMENT", as_index=False)["sales"].sum().sort_values("sales", ascending=False).head(12)
    ui.plot(px.bar(dd, x="sales", y="DEPARTMENT", orientation="h", labels={"sales": "Net sales ($)", "DEPARTMENT": ""}).update_yaxes(autorange="reversed"), key="sales_dept")

c3, c4 = st.columns(2)
with c3:
    st.subheader("Top commodities")
    n = st.slider("Show top N", 5, 30, 15, key="topn_comm")
    cc = f.groupby(["DEPARTMENT", "COMMODITY_DESC"], as_index=False)["sales"].sum().sort_values("sales", ascending=False).head(n)
    ui.plot(px.bar(cc, x="sales", y="COMMODITY_DESC", color="DEPARTMENT", orientation="h", labels={"sales": "Net sales ($)", "COMMODITY_DESC": ""}).update_yaxes(autorange="reversed"), key="sales_comm", height=460)
with c4:
    st.subheader("Transactions and households (all departments)")
    w2 = weekly[weekly["WEEK_NO"].between(lo, hi)]
    fig = px.line(w2, x="WEEK_NO", y=["baskets", "households"], labels={"WEEK_NO": "Week", "value": "count", "variable": ""})
    ui.plot(fig, key="sales_hh")
    st.caption("Counts are for the whole assortment: baskets and households cannot be split by department without double counting.")

st.subheader("Basket value distribution")
b = basket[basket["week"].between(lo, hi)]
col = "sales" if include_fuel else "sales_nonfuel"
b = b[b[col] > 0]
logx = st.checkbox("Log scale (basket values are heavy-tailed)", value=True)
ui.plot(px.histogram(b, x=col, nbins=60, log_x=logx, labels={col: "Basket net sales ($)"}), key="sales_hist")
q = b[col].quantile([0.1, 0.25, 0.5, 0.75, 0.9, 0.99]).rename("basket value").reset_index().rename(columns={"index": "quantile"})
st.dataframe(q.assign(**{"basket value": q["basket value"].round(2)}), hide_index=True, width="stretch")

st.subheader("Household purchasing trend")
w3 = weekly[weekly["WEEK_NO"].between(lo, hi)].assign(baskets_per_active_household=lambda d: d["baskets"] / d["households"])
ui.plot(px.line(w3, x="WEEK_NO", y="baskets_per_active_household", labels={"WEEK_NO": "Week", "baskets_per_active_household": "Baskets per active household"}), key="sales_bph")
with st.expander("Weekly table"):
    ui.show_df(wk.drop(columns="partial"), "weekly_sales_selection")
ui.footer()
