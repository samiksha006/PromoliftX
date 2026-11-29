import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import numpy as np
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

from app import ui

ui.header("Product Intelligence", "Rankings, trends, promotion associations, cross-selling patterns and co-purchase recommendations.", "Observed", "Estimated", "Predicted")
prod = ui.table("marts/product")
man = ui.table("marts/manufacturer")
cw = ui.table("marts/commodity_week")
panel = ui.table("promotions/product_week_panel", required=False)
byp = ui.table("promotions/elasticity_by_product", required=False)
comp = ui.table("promotions/product_promo_comparison", required=False)
pairs = ui.table("ml/market_basket_pairs", required=False)
recs = ui.table("ml/recommendations", required=False)
rec_ev = ui.table("ml/recommendation_evaluation", required=False)

tabs = st.tabs(["Rankings", "Trends & promotion", "Cross-selling", "Recommendations"])

with tabs[0]:
    c1, c2, c3, c4 = st.columns(4)
    include_fuel = c1.checkbox("Include fuel products", value=False, help="Fuel lines carry extreme, unit-undocumented quantities.")
    metric = c2.selectbox("Rank by", ["sales", "quantity", "households", "baskets"])
    depts = sorted(prod["DEPARTMENT"].dropna().unique())
    sel = c3.multiselect("Departments", depts, placeholder="All departments", key="prod_dept")
    topn = c4.slider("Top N", 5, 50, 20)
    min_hh = st.slider("Minimum households that bought the product", 1, 200, 1)
    d = prod if include_fuel else prod[~prod["is_fuel"]]
    if sel:
        d = d[d["DEPARTMENT"].isin(sel)]
    d = d[d["households"] >= min_hh]
    if d.empty:
        ui.empty_state("No products match the filters.")
    else:
        top = d.sort_values(metric, ascending=False).head(topn).copy()
        top["label"] = top["COMMODITY_DESC"] + " · " + top["PRODUCT_ID"].astype(str)
        k = st.columns(3)
        k[0].metric("Products in selection", f"{len(d):,}")
        k[1].metric("Top-N share of selection sales", ui.pct(top["sales"].sum() / d["sales"].sum()))
        s = d.sort_values("sales", ascending=False)["sales"].cumsum() / d["sales"].sum()
        k[2].metric("Products making 80% of sales", f"{int((s < 0.8).sum() + 1):,}", help="Pareto: sales are highly concentrated.")
        ui.plot(px.bar(top, x=metric, y="label", color="DEPARTMENT", orientation="h", labels={metric: metric.title(), "label": ""}).update_yaxes(autorange="reversed"), key="prod_rank", height=520)
        pr = pd.DataFrame({"rank": np.arange(1, len(s) + 1), "cumulative_share": s.to_numpy()})
        ui.plot(px.line(pr, x="rank", y="cumulative_share", log_x=True, labels={"rank": "Product rank by sales (log scale)", "cumulative_share": "Cumulative share of sales"}, title="Contribution (Pareto) curve"), key="prod_pareto")
        ui.show_df(top[["PRODUCT_ID", "DEPARTMENT", "COMMODITY_DESC", "SUB_COMMODITY_DESC", "MANUFACTURER", "BRAND", "sales", "quantity", "households", "baskets", "discount_share"]].round(3), "product_ranking")
    st.subheader("Manufacturers (identified by code only)")
    m = man if include_fuel else man[~man["is_fuel"]]
    ui.plot(px.bar(m.head(15), x="sales", y="MANUFACTURER", orientation="h", labels={"sales": "Net sales ($)", "MANUFACTURER": "Manufacturer code"}).update_yaxes(autorange="reversed", type="category"), key="prod_man", height=420)

with tabs[1]:
    st.subheader("Commodity trend")
    comms = sorted(cw.loc[~cw["is_fuel"], "COMMODITY_DESC"].unique())
    pick = st.multiselect("Commodities", comms, default=comms[:1] if comms else [])
    if pick:
        t = cw[cw["COMMODITY_DESC"].isin(pick) & cw["WEEK_NO"].between(2, 101)].groupby(["COMMODITY_DESC", "WEEK_NO"], as_index=False)["sales"].sum()
        ui.plot(px.line(t, x="WEEK_NO", y="sales", color="COMMODITY_DESC", labels={"WEEK_NO": "Week", "sales": "Net sales ($)"}), key="prod_trend")
    st.subheader("Product weekly performance and promotion history")
    if panel is None:
        ui.empty_state("Product-week promotion panel is not part of this run.")
    else:
        ids = panel.drop_duplicates("PRODUCT_ID")[["PRODUCT_ID", "COMMODITY_DESC"]].merge(prod[["PRODUCT_ID", "sales"]].rename(columns={"sales": "total_sales"}), on="PRODUCT_ID").sort_values("total_sales", ascending=False)
        label = lambda r: f"{r.COMMODITY_DESC} · {r.PRODUCT_ID}"
        opts = {label(r): r.PRODUCT_ID for r in ids.itertuples()}
        choice = st.selectbox("Product (top products with promotion-calendar data)", list(opts))
        p = panel[panel["PRODUCT_ID"] == opts[choice]]
        fig = go.Figure()
        fig.add_bar(x=p["WEEK_NO"], y=p["units"], name="units", marker_color=np.where(p["featured"], ui.PALETTE["secondary"], ui.PALETTE["muted"]))
        fig.update_layout(title="Weekly units (purple = featured in ≥1 covered store, grey = not featured)", xaxis_title="Week", yaxis_title="Units")
        ui.plot(fig, key="prod_week")
        c = st.columns(3)
        c[0].metric("Weeks featured", f"{int(p['featured'].sum())} of {len(p)}", help="Observed; a missing calendar record means not featured.")
        c[1].metric("Weeks with sales", f"{int(p['has_sale'].sum())}")
        e = byp[(byp["PRODUCT_ID"] == opts[choice])] if byp is not None else pd.DataFrame()
        if len(e) and e.iloc[0]["status"] == "estimated":
            c[2].metric("Price association (Estimated)", f"{e.iloc[0]['elasticity']:.2f}", help=f"95% CI {e.iloc[0]['ci_low']:.2f} to {e.iloc[0]['ci_high']:.2f}; association, not causal.")
        else:
            c[2].metric("Price association", "not estimated", help="Insufficient weeks or price variation.")

with tabs[2]:
    ui.badges("Observed")
    st.markdown("Commodity pairs that appear together in the same basket more often than chance (lift > 1). Co-occurrence is descriptive — it does not show that promoting one item causes sales of the other.")
    if pairs is None or pairs.empty:
        ui.empty_state("No market-basket pairs in this run.")
    else:
        c = st.columns(4)
        q = c[0].text_input("Commodity contains", "")
        min_lift = c[1].slider("Minimum lift", float(pairs["lift"].min()), float(min(20, pairs["lift"].max())), float(max(1.5, pairs["lift"].min())))
        min_b = c[2].slider("Minimum baskets together", int(pairs["baskets_both"].min()), int(min(5000, pairs["baskets_both"].max())), int(pairs["baskets_both"].min()))
        cross = c[3].checkbox("Cross-department only", value=False)
        f = pairs[(pairs["lift"] >= min_lift) & (pairs["baskets_both"] >= min_b)]
        if q:
            f = f[f["commodity_a"].str.contains(q, case=False) | f["commodity_b"].str.contains(q, case=False)]
        if cross:
            f = f[f["cross_department"]]
        st.metric("Pairs shown", f"{len(f):,}")
        if f.empty:
            ui.empty_state("No pairs match the filters.")
        else:
            f = f.assign(pair=f["commodity_a"] + " + " + f["commodity_b"])
            ui.plot(px.scatter(f.head(400), x="support_both", y="lift", size="baskets_both", hover_name="pair", log_x=True, labels={"support_both": "Support (share of baskets)", "lift": "Lift"}), key="prod_pairs")
            ui.show_df(f[["commodity_a", "commodity_b", "baskets_both", "support_both", "confidence_a_to_b", "confidence_b_to_a", "lift", "cross_department"]].head(300).round(4), "market_basket_pairs")

with tabs[3]:
    ui.badges("Predicted")
    ui.caveat("Recommendations are predicted co-purchase affinities at commodity level. On held-out later weeks, the selected method beats plain popularity only marginally for new commodities (see table), so treat these as a starting list, not a proven uplift.")
    if recs is None or recs.empty:
        ui.empty_state("No recommendations in this run.")
    else:
        hhs = sorted(recs["household_key"].unique(), key=lambda x: int(x) if x.isdigit() else 0)
        h = st.selectbox("household_key", hhs)
        r = recs[recs["household_key"] == h]
        st.dataframe(r[["rank", "commodity", "score", "because_you_buy", "method"]].round(3), hide_index=True, width="stretch")
        agg = recs.groupby("commodity").size().sort_values(ascending=False).head(15).reset_index(name="households_recommended")
        ui.plot(px.bar(agg, x="households_recommended", y="commodity", orientation="h").update_yaxes(autorange="reversed"), key="prod_recagg", height=420)
    if rec_ev is not None:
        st.subheader("Evaluation (temporal holdout)")
        sc = st.radio("Scope", sorted(rec_ev["scope"].unique()), horizontal=True, index=1)
        e = rec_ev[(rec_ev["scope"] == sc)]
        ui.show_df(e[["split", "recommender", "users", "history_weeks", "evaluation_weeks", "recall@5", "ndcg@5", "recall@10", "hit_rate@10"]].round(3), "recommendation_evaluation")
ui.footer()
