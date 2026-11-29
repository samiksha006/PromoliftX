import sys
from dataclasses import replace
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import numpy as np
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

from app import ui
from src.optimization import model as O

ui.header("Promotion Optimization & Simulator", "Explore promotion scenarios and let an optimiser allocate a budget — every profit figure is a simulation built on assumptions you control.", "Simulated", "Assumption", "Estimated", "Observed")
ui.caveat("The dataset contains **no product costs, margins or promotion costs**. Margin, contact cost, budget and promotion length are **assumptions** (adjustable in the sidebar). "
          "Response to price uses *estimated associations* from observational data, not causal elasticities. Results are scenarios — **not forecasts of actual profit**.")

segments = ui.table("optimization/inputs_segments")
spend = ui.table("optimization/inputs_segment_commodity_spend")
elast = ui.table("optimization/inputs_elasticity")
prov = ui.table("optimization/inputs_provenance")
commodity = ui.table("marts/commodity", ["DEPARTMENT", "COMMODITY_DESC"])
defaults = (ui.run_json("optimization/default_scenario") or {}).get("assumptions", {})
base_weekly = float((segments["households"] * segments["weekly_spend_per_household"]).sum())


@st.cache_data(show_spinner="Optimising…")
def solve(run_path: str, p: tuple):
    margin, contact, weeks, budget_share, levels, k, cap, mult, objective, segs, comms = p
    inp = O.Inputs(ui._read(run_path, "optimization/inputs_segments", None), ui._read(run_path, "optimization/inputs_segment_commodity_spend", None),
                   ui._read(run_path, "optimization/inputs_elasticity", None))
    base = float((inp.segments["households"] * inp.segments["weekly_spend_per_household"]).sum()) * weeks
    a = O.Assumptions(margin=margin, contact_cost=contact, promo_weeks=weeks, budget=budget_share * base, discount_levels=tuple(levels), max_commodities=k,
                      max_share_per_segment=cap, elasticity_multiplier=mult, objective=objective, segments=tuple(segs) if segs else None, commodities=tuple(comms) if comms else None)
    res = O.optimise(inp, a)
    return res, a


@st.cache_data(show_spinner="Running sensitivity analysis…")
def sensitivity(run_path: str, p: tuple):
    res, a = solve(run_path, p)
    inp = O.Inputs(ui._read(run_path, "optimization/inputs_segments", None), ui._read(run_path, "optimization/inputs_segment_commodity_spend", None), ui._read(run_path, "optimization/inputs_elasticity", None))
    tor = O.tornado(inp, a, {"margin": (max(0.05, a.margin - 0.10), min(0.9, a.margin + 0.10)), "elasticity_multiplier": (max(0.1, a.elasticity_multiplier * 0.5), a.elasticity_multiplier * 1.5),
                             "contact_cost": (a.contact_cost * 0.5, a.contact_cost * 2.0), "budget": (a.budget * 0.5, a.budget * 2.0)})
    grid = O.scenario_grid(inp, a, [0.10, 0.20, 0.30, 0.40, 0.50, 0.60], [0.5, 1.0, 2.0, 3.0, 4.0])
    return tor, grid


with st.sidebar:
    st.markdown("#### Scenario inputs")
    st.markdown(ui.badge("Assumption") + " margin & costs", unsafe_allow_html=True)
    margin = st.slider("Gross margin (share of regular price)", 0.05, 0.60, float(defaults.get("margin", 0.25)), 0.01, help="ASSUMPTION — not in the data.")
    contact = st.number_input("Contact cost per household offer ($)", 0.0, 5.0, float(defaults.get("contact_cost", 0.02)), 0.01, help="ASSUMPTION.")
    weeks = st.slider("Promotion length (weeks)", 1, 12, int(defaults.get("promo_weeks", 4)))
    budget_share = st.slider("Budget (% of baseline spend of all households during the promotion)", 0.0, 10.0, 2.0, 0.5, help="Budget covers discount value given plus contact costs. ASSUMPTION.") / 100
    levels = st.multiselect("Discount depths allowed", [0.05, 0.10, 0.15, 0.20, 0.30, 0.40, 0.50], default=[0.05, 0.10, 0.15, 0.20, 0.30], format_func=lambda x: f"{int(x * 100)}%")
    k = st.slider("Max commodities promoted", 1, 40, int(defaults.get("max_commodities", 10)))
    cap = st.slider("Max share of a segment reached", 0.1, 1.0, 1.0, 0.1)
    st.markdown(ui.badge("Estimated") + " price response", unsafe_allow_html=True)
    mult = st.slider("Response strength × estimated elasticity", 0.5, 4.0, 1.0, 0.25, help="1.0 = estimated association. Larger values explore 'what if customers responded more strongly'.")
    objective = st.radio("Objective", ["incremental_profit", "incremental_revenue"], format_func=lambda x: "Incremental profit (assumption-based)" if x == "incremental_profit" else "Incremental revenue (estimated)")
    st.markdown("#### Targeting")
    segs = st.multiselect("Target segments", segments["segment_label"].tolist(), default=[], placeholder="All segments")
    dept_pick = st.multiselect("Restrict to departments", sorted(commodity["DEPARTMENT"].dropna().unique()), default=[], placeholder="All departments")
    avail = sorted(set(elast["COMMODITY_DESC"]) & set(commodity.loc[commodity["DEPARTMENT"].isin(dept_pick) if dept_pick else slice(None), "COMMODITY_DESC"]))
    comms = st.multiselect("Restrict to commodities", avail, default=[], placeholder="All eligible commodities")

if not levels:
    ui.empty_state("Select at least one discount depth.")
    st.stop()
run_path = str(ui.current_run().path)
params = (margin, contact, weeks, budget_share, tuple(sorted(levels)), k, cap, mult, objective, tuple(segs), tuple(comms))
res, a = solve(run_path, params)
plan, tot = res["plan"], res["totals"]

tabs = st.tabs(["Optimised plan", "Manual scenario", "Compare scenarios", "Sensitivity", "Break-even", "Inputs & assumptions"])

with tabs[0]:
    ui.badges("Simulated")
    c = st.columns(5)
    c[0].metric("Solver status", res["status"])
    c[1].metric("Incremental profit (simulated)", ui.money(tot.get("incremental_profit", 0)))
    c[2].metric("Incremental revenue (simulated)", ui.money(tot.get("incremental_revenue", 0)))
    c[3].metric("Promotion cost", ui.money(tot.get("promotion_cost", 0)), help=f"Budget {ui.money(a.budget)}")
    c[4].metric("Commodities promoted", f"{plan['COMMODITY_DESC'].nunique() if len(plan) else 0}")
    if plan.empty:
        st.success("**No promotion improves the objective under these assumptions.** That is a result, not an error.")
        e = elast.set_index("COMMODITY_DESC")["elasticity"] * mult
        d0 = min(levels)
        be = O.breakeven_elasticity(margin, d0)
        st.markdown(f"- At a {int(margin * 100)}% margin, a {int(d0 * 100)}% discount breaks even only if the price elasticity is at or below **{be:.2f}** (ignoring contact costs).  \n"
                    f"- The strongest estimated elasticity among eligible commodities is **{e.min():.2f}** (median {e.median():.2f}).  \n"
                    "- Try a higher margin, a larger response strength, a lower contact cost or the Break-even tab to see what would need to be true. Promotions can also pay through traffic, loyalty or halo effects that this model does not represent.")
    else:
        ui.plot(px.bar(plan.sort_values("incremental_profit"), x="incremental_profit", y="COMMODITY_DESC", color="segment_label", orientation="h",
                       labels={"incremental_profit": "Simulated incremental profit ($)", "COMMODITY_DESC": ""}), key="sim_plan", height=max(320, 30 * len(plan)))
        seg_tot = plan.groupby("segment_label", as_index=False)[["households", "incremental_revenue", "incremental_profit", "promotion_cost"]].sum()
        ui.show_df(seg_tot.round(1), "plan_by_segment", key="dl_seg")
        ui.show_df(plan.drop(columns="evidence_label").round(3), "optimised_plan")
        st.caption(f"Plan evidence label: {plan['evidence_label'].iloc[0]}")
        if st.button("Save this plan for comparison"):
            st.session_state.setdefault("scenarios", []).append({"name": f"Optimised #{len(st.session_state.get('scenarios', [])) + 1}", "kind": "optimised", **{k_: tot[k_] for k_ in ("households", "incremental_revenue", "incremental_profit", "promotion_cost")},
                                                                 "margin": margin, "response_x": mult})
            st.toast("Scenario saved")

with tabs[1]:
    st.markdown("Specify your own allocation: choose segments, commodities and one discount depth; the model reports the simulated outcome.")
    inp = O.Inputs(segments, spend, elast)
    c1, c2, c3, c4 = st.columns(4)
    ms = c1.multiselect("Segments", segments["segment_label"].tolist(), default=segments["segment_label"].tolist()[:1], key="man_seg")
    top_c = spend.groupby("COMMODITY_DESC")["weekly_spend_per_household"].sum().sort_values(ascending=False).index.tolist()
    mc = c2.multiselect("Commodities", top_c, default=top_c[:3], key="man_comm")
    md = c3.select_slider("Discount depth", options=sorted(levels), value=sorted(levels)[0], format_func=lambda x: f"{int(x * 100)}%")
    msh = c4.slider("Share of each segment offered", 0.05, 1.0, 1.0, 0.05)
    if ms and mc:
        alloc = pd.DataFrame([{"segment_label": s_, "COMMODITY_DESC": c_, "discount": md, "share": msh} for s_ in ms for c_ in mc])
        ev = O.evaluate_allocations(inp, a, alloc)
        t = ev["totals"]
        c = st.columns(4)
        c[0].metric("Incremental profit (simulated)", ui.money(t["incremental_profit"]))
        c[1].metric("Incremental revenue (simulated)", ui.money(t["incremental_revenue"]))
        c[2].metric("Promotion cost", ui.money(t["promotion_cost"]), help="Within budget" if t["promotion_cost"] <= a.budget else f"Exceeds the {ui.money(a.budget)} budget")
        c[3].metric("Households reached", f"{int(t['households']):,}")
        ui.show_df(ev["plan"].drop(columns="evidence_label").round(3), "manual_scenario")
        name = st.text_input("Scenario name", f"Manual {md:.0%} on {len(mc)} commodities")
        if st.button("Save manual scenario"):
            st.session_state.setdefault("scenarios", []).append({"name": name, "kind": "manual", **{k_: t[k_] for k_ in ("households", "incremental_revenue", "incremental_profit", "promotion_cost")}, "margin": margin, "response_x": mult})
            st.toast("Scenario saved")
    else:
        ui.empty_state("Pick at least one segment and one commodity.")

with tabs[2]:
    sc = st.session_state.get("scenarios", [])
    if not sc:
        ui.empty_state("No saved scenarios yet. Save an optimised or manual scenario from the other tabs.")
    else:
        df = pd.DataFrame(sc)
        ui.plot(px.bar(df, x="name", y=["incremental_profit", "incremental_revenue", "promotion_cost"], barmode="group", labels={"value": "$ (simulated)", "name": "", "variable": ""}), key="sim_cmp")
        ui.show_df(df.round(2), "scenario_comparison")
        st.caption("Scenarios are stored in this browser session only and use the margin / response strength active when saved.")
        if st.button("Clear saved scenarios"):
            st.session_state["scenarios"] = []
            st.rerun()

with tabs[3]:
    ui.badges("Simulated")
    tor, grid = sensitivity(run_path, params)
    st.subheader("One-at-a-time sensitivity of the optimised objective")
    long = tor.melt(id_vars=["parameter", "base_objective"], value_vars=["objective_at_low", "objective_at_high"], var_name="case", value_name="objective_value")
    fig = px.bar(long, x="objective_value", y="parameter", color="case", barmode="group", orientation="h", labels={"objective_value": f"Optimised {objective.replace('_', ' ')} ($)", "parameter": ""})
    fig.add_vline(x=float(tor["base_objective"].iloc[0]), line_dash="dash")
    ui.plot(fig, key="sim_tornado", height=320)
    ui.show_df(tor.drop(columns="evidence_label").round(2), "sensitivity_tornado")
    st.subheader("Optimised objective across margin and response strength")
    piv = grid.pivot(index="margin", columns="elasticity_multiplier", values="objective_value")
    ui.plot(px.imshow(piv.sort_index(ascending=False), text_auto=".0f", aspect="auto", color_continuous_scale="RdYlGn", labels=dict(x="Response strength × estimated elasticity", y="Assumed margin", color="Objective ($)")), key="sim_grid", height=380)
    st.caption("Zeros mean the optimiser chooses no promotion (none pays off). The pattern shows how strong the response would have to be for promotions to add value.")

with tabs[4]:
    ui.badges("Simulated")
    c1, c2 = st.columns(2)
    m = c1.slider("Margin", 0.05, 0.80, margin, 0.01, key="be_m")
    d = c2.slider("Discount depth", 0.02, 0.60, 0.10, 0.01, key="be_d")
    be = O.breakeven_elasticity(m, d)
    e = elast["elasticity"] * mult
    if np.isinf(be):
        st.warning(f"A {int(d * 100)}% discount is at or below a {int(m * 100)}% margin's break-even limit: it sells below cost, so no response can recover the profit per unit.")
    else:
        st.metric("Break-even elasticity", f"{be:.2f}", help="At or below this value (more negative = more price-responsive) the discount increases profit, before contact costs.")
        st.markdown(f"**{int((e <= be).sum())} of {len(e)}** eligible commodities have an estimated elasticity at or below this threshold at the current response strength.")
        fig = px.histogram(elast.assign(elasticity_scaled=e), x="elasticity_scaled", nbins=40, labels={"elasticity_scaled": "Estimated commodity price association × response strength"})
        fig.add_vline(x=be, line_dash="dash", line_color=ui.PALETTE["bad"], annotation_text="break-even")
        ui.plot(fig, key="sim_be")
    rows = [{"margin": mm, "discount": dd, "breakeven_elasticity": O.breakeven_elasticity(mm, dd)} for mm in (0.15, 0.25, 0.35, 0.45, 0.60) for dd in (0.05, 0.10, 0.20, 0.30)]
    t = pd.DataFrame(rows).replace(-np.inf, np.nan).pivot(index="margin", columns="discount", values="breakeven_elasticity")
    st.dataframe(t.round(2), width="stretch")
    st.caption("Blank = discount deeper than the margin (never breaks even).")

with tabs[5]:
    st.markdown("Every input to the simulation, labelled by its evidence type.")
    p = prov.copy()
    p["current value"] = p["input"].map({"margin": f"{margin:.0%}", "contact cost per offer": f"${contact:.2f}", "promotion length": f"{weeks} weeks", "budget": f"{ui.money(a.budget)} ({budget_share:.1%} of baseline)",
                                          "discount levels": ", ".join(f"{int(x * 100)}%" for x in sorted(levels)), "max commodities promoted": str(k)}).fillna("data-derived")
    st.dataframe(p, hide_index=True, width="stretch")
    st.subheader("Observed segment baselines (last 26 weeks)")
    ui.badges("Observed")
    ui.show_df(segments.round(2), "inputs_segments", key="dl_in_seg")
    st.subheader("Estimated commodity price associations")
    ui.badges("Estimated")
    q = st.text_input("Filter commodity", "", key="el_q")
    e2 = elast[elast["COMMODITY_DESC"].str.contains(q, case=False)] if q else elast
    ui.show_df(e2.drop(columns="evidence_label").round(2), "inputs_elasticity", key="dl_in_el")
    st.caption("Commodity values are shrunk toward the pooled estimate (more weight with more estimated products) and capped at zero. They are observational associations, not causal effects.")
ui.footer()
