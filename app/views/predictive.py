import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import numpy as np
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

from app import ui

ui.header("Predictive Insights", "Models validated on later time periods, compared with simple baselines. Predictions are not observed outcomes.", "Predicted")
tabs = st.tabs(["Inactivity risk", "Campaign response", "Demand forecast", "Model cards & limits"])


def model_section(prefix: str, title: str, pred_name: str, key_cols: list[str]) -> None:
    metrics = ui.table(f"ml/{prefix}_metrics")
    cal = ui.table(f"ml/{prefix}_calibration")
    imp = ui.table(f"ml/{prefix}_importance")
    disj = ui.table(f"ml/{prefix}_household_disjoint")
    preds = ui.table(f"ml/{pred_name}")
    test = metrics[metrics["split"] == "test"].copy()
    st.subheader(f"{title}: test-period performance vs baselines")
    best = test[~test["model"].str.startswith("baseline")].sort_values("pr_auc", ascending=False).iloc[0]
    c = st.columns(4)
    c[0].metric("Best model", best["model"].split(" [")[0])
    c[1].metric("ROC-AUC", f"{best['roc_auc']:.3f}")
    c[2].metric("PR-AUC", f"{best['pr_auc']:.3f}", help=f"Base rate (random ranking) = {best['base_rate']:.3f}")
    c[3].metric("Top-decile lift", f"{best['lift_top_decile']:.1f}×")
    long = test.melt(id_vars="model", value_vars=["roc_auc", "pr_auc"], var_name="metric", value_name="value")
    ui.plot(px.bar(long, x="value", y="model", color="metric", barmode="group", orientation="h", labels={"value": "", "model": ""}), key=f"{prefix}_bars", height=360)
    ui.show_df(test[["model", "roc_auc", "pr_auc", "brier", "f1", "lift_top_decile", "n", "base_rate"]].round(3), f"{prefix}_metrics")
    st.caption("Brier score is shown only for models whose scores are probabilities; rule-based baselines produce ranking scores.")

    st.subheader("Decision threshold (interactive, on held-out predictions)")
    thr = st.slider("Classify as positive when predicted probability ≥", 0.01, 0.99, float(np.clip(best["threshold"], 0.01, 0.99)), 0.01, key=f"{prefix}_thr")
    y, p = preds["y"].to_numpy(), preds["p"].to_numpy()
    pos = p >= thr
    tp, fp, fn, tn = int((pos & (y == 1)).sum()), int((pos & (y == 0)).sum()), int((~pos & (y == 1)).sum()), int((~pos & (y == 0)).sum())
    prec, rec = tp / max(1, tp + fp), tp / max(1, tp + fn)
    c = st.columns(4)
    c[0].metric("Precision", ui.pct(prec)); c[1].metric("Recall", ui.pct(rec)); c[2].metric("F1", f"{(2 * prec * rec / (prec + rec)) if prec + rec else 0:.3f}"); c[3].metric("Flagged", f"{int(pos.sum()):,} of {len(y):,}")
    ui.plot(px.imshow([[tn, fp], [fn, tp]], text_auto=True, x=["Predicted negative", "Predicted positive"], y=["Actual negative", "Actual positive"], aspect="auto", title="Confusion matrix"), key=f"{prefix}_cm", height=300)

    c1, c2 = st.columns(2)
    with c1:
        fig = go.Figure()
        fig.add_scatter(x=[0, max(cal["mean_predicted"].max(), cal["observed_rate"].max())], y=[0, max(cal["mean_predicted"].max(), cal["observed_rate"].max())], mode="lines", name="perfect", line=dict(dash="dash"))
        fig.add_scatter(x=cal["mean_predicted"], y=cal["observed_rate"], mode="lines+markers", name="model")
        fig.update_layout(title="Calibration (reliability)", xaxis_title="Mean predicted probability", yaxis_title="Observed rate")
        ui.plot(fig, key=f"{prefix}_cal", height=340)
    with c2:
        ui.plot(px.bar(imp.head(10), x="pr_auc_drop_mean", y="feature", orientation="h", error_x="pr_auc_drop_sd", title="Permutation importance (PR-AUC drop)", labels={"pr_auc_drop_mean": "", "feature": ""}).update_yaxes(autorange="reversed"), key=f"{prefix}_imp", height=340)
    st.caption("Importance is predictive, not causal: it shows which inputs the model relies on, not what would change an outcome.")
    with st.expander("Robustness: household-disjoint evaluation (trained on one set of households, tested on unseen households)"):
        ui.show_df(disj[["model", "roc_auc", "pr_auc", "base_rate", "n"]].round(3), f"{prefix}_household_disjoint")


with tabs[0]:
    ui.caveat("**Inactivity** = no purchase in the next 8 weeks (operational definition). It is not observed churn: the data contain no account-closure signal and households can return.")
    model_section("inactivity", "Inactivity risk", "inactivity_test_predictions", [])
    sub = ui.table("ml/inactivity_subgroups", required=False)
    if sub is not None:
        st.subheader("Performance by subgroup (test period)")
        ui.show_df(sub[["subgroup", "value", "n", "base_rate", "roc_auc", "pr_auc"]].round(3), "inactivity_subgroups")
        st.caption("Households with a demographic record are far less likely to lapse; subgroup differences reflect different populations, not demographic effects.")
    sc = ui.table("ml/inactivity_scores", required=False)
    hh = ui.table("marts/household", ["household_key", "monetary_nonfuel"], required=False)
    if sc is not None and hh is not None:
        st.subheader("Highest-risk active households (window-end scoring)")
        n = st.slider("Show top N", 10, 200, 25)
        t = sc.dropna(subset=["p_inactive_next_horizon"]).merge(hh, on="household_key").sort_values("p_inactive_next_horizon", ascending=False).head(n)
        ui.show_df(t[["household_key", "p_inactive_next_horizon", "weeks_since_last", "active_weeks_26", "monetary_nonfuel"]].round(3), "high_risk_households")
        ui.badges("Predicted")

with tabs[1]:
    ui.caveat("Predicts **coupon redemption among households already assigned to a campaign**, using only information from before the campaign start. It does not predict incremental sales, and assignment itself was not random.")
    model_section("campaign_response", "Campaign response", "campaign_response_test_predictions", [])
    run_meta = ui.current_run().metadata()
    sz = run_meta.get("notes", {}).get("campaign_response", {})
    if sz:
        st.caption("Split sizes (rows / campaigns / positives): " + "; ".join(f"{k}: {v['rows']:,} / {v['campaigns']} / {v['positives']}" for k, v in sz.items() if isinstance(v, dict) and "rows" in v))

with tabs[2]:
    ui.caveat("Weekly forecasts are statistical extrapolations of the observed window. The data has no calendar anchor, so **no seasonality is modelled or claimed**. Week 102 is partial and excluded from fitting.")
    fe = ui.table("ml/forecast_evaluation")
    fc = ui.table("ml/forecast")
    weekly = ui.table("marts/weekly")
    cw = ui.table("marts/commodity_week")
    series = st.selectbox("Series", sorted(fc["series"].unique()))
    if series.startswith("total"):
        actual = weekly[~weekly["is_partial_week"]][["WEEK_NO", "sales_nonfuel"]].rename(columns={"sales_nonfuel": "actual"})
    else:
        dep = series.split(": ", 1)[1]
        actual = cw[(cw["DEPARTMENT"] == dep) & cw["WEEK_NO"].between(2, 101)].groupby("WEEK_NO", as_index=False)["sales"].sum().rename(columns={"sales": "actual"})
    f = fc[fc["series"] == series]
    fig = go.Figure()
    fig.add_scatter(x=actual["WEEK_NO"], y=actual["actual"], name="Observed", line=dict(color=ui.PALETTE["primary"]))
    fig.add_scatter(x=f["WEEK_NO"], y=f["hi95"], line=dict(width=0), showlegend=False)
    fig.add_scatter(x=f["WEEK_NO"], y=f["lo95"], fill="tonexty", fillcolor="rgba(130,80,223,0.15)", line=dict(width=0), name="95% interval")
    fig.add_scatter(x=f["WEEK_NO"], y=f["forecast"], name=f"Forecast ({f['model'].iloc[0]})", line=dict(color="#8250DF", dash="dash"))
    fig.update_layout(xaxis_title="Week", yaxis_title="Net sales ($)")
    ui.plot(fig, key="pred_fc")
    e = fe[fe["series"] == series]
    st.subheader("Rolling-origin evaluation (lower is better)")
    ui.show_df(e[["model", "mae", "rmse", "mape_pct", "mase", "origins", "selected"]].round(2), "forecast_evaluation")
    st.caption("MASE below 1 beats a one-step naive forecast measured in-sample. Simple averages often win on noisy weekly retail series; the selected model is whichever has the lowest rolling MAE.")

with tabs[3]:
    for name in ("inactivity_model_card", "campaign_response_model_card"):
        card = ui.run_json(f"models/{name}")
        if card is None:
            ui.empty_state(f"{name} not found in this run.")
            continue
        with st.expander(name.replace("_", " ").title(), expanded=True):
            st.markdown(f"**Task:** {card['task']}  \n**Model:** {card['model']}  \n**Seed:** {card['seed']}  \n**Intended use:** {card['intended_use']}")
            st.markdown("**Features:** " + ", ".join(card["features"]))
            st.markdown("**Limitations:**\n" + "\n".join(f"- {x}" for x in card["limitations"]))
            st.json({"splits": card["splits"], "threshold_f1_on_validation": card["threshold_f1_on_validation"]}, expanded=False)
ui.footer()
