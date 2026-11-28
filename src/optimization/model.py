"""Promotion scenario simulation and optimisation (ASSUMPTION-BASED; not a profit forecast).

Decision: share z[s,c,d] of segment s offered discount depth d on commodity c, for a promotion lasting T weeks.
Response (per household): baseline revenue over the promotion R0 = T * w[s,c] (observed weekly spend), unit multiplier
u(d) = (1 - d)^eps with eps the ESTIMATED price association of the commodity (negative; common shrinkage toward the pooled estimate).
Margin m (share of regular price) is an ASSUMPTION; cost per unit is held at (1-m) * regular price.

    incremental revenue  = R0 * (u(d) * (1 - d) - 1)
    incremental profit   = R0 * (u(d) * (m - d) - m) - kappa         (kappa = fixed contact cost per household offer)
    promotion cost       = R0 * u(d) * d + kappa                      (discount value given on all promoted units + contact cost)

Not modelled: halo or cannibalisation effects, stockpiling, competitor response, lasting changes, existing discounts in the baseline.
Elasticities are observational associations (Phase 5), not causal effects. Outputs are scenarios.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Any

import numpy as np
import pandas as pd
from scipy import sparse
from scipy.optimize import Bounds, LinearConstraint, milp

LABEL = "Simulated (assumption-based): depends on assumed margin, costs and the estimated price association"
OBJECTIVES = ("incremental_profit", "incremental_revenue")


@dataclass(frozen=True)
class Assumptions:
    margin: float
    contact_cost: float
    promo_weeks: float
    budget: float
    discount_levels: tuple[float, ...]
    max_commodities: int
    max_share_per_segment: float = 1.0
    elasticity_multiplier: float = 1.0
    objective: str = "incremental_profit"
    segments: tuple[str, ...] | None = None        # target segment selection (None = all)
    commodities: tuple[str, ...] | None = None     # product selection (None = all eligible)

    def validate(self) -> None:
        if not (0 < self.margin < 1):
            raise ValueError("margin must be between 0 and 1")
        if self.contact_cost < 0 or self.promo_weeks <= 0 or self.budget < 0:
            raise ValueError("contact_cost, budget must be >= 0 and promo_weeks > 0")
        if not self.discount_levels or any(not (0 < d < 1) for d in self.discount_levels):
            raise ValueError("discount levels must be in (0, 1)")
        if self.objective not in OBJECTIVES:
            raise ValueError(f"objective must be one of {OBJECTIVES}")
        if not (0 < self.max_share_per_segment <= 1) or self.max_commodities < 1:
            raise ValueError("invalid reach or commodity limit")


@dataclass
class Inputs:
    segments: pd.DataFrame          # segment_label, households, weekly_spend_per_household (observed)
    spend: pd.DataFrame             # segment_label, COMMODITY_DESC, weekly_spend_per_household (observed)
    elasticity: pd.DataFrame        # COMMODITY_DESC, elasticity (estimated, <= 0), source


def response_multiplier(d: float | np.ndarray, eps: float | np.ndarray) -> np.ndarray:
    return (1.0 - np.asarray(d, dtype=float)) ** np.asarray(eps, dtype=float)


def breakeven_elasticity(margin: float, d: float) -> float:
    """Elasticity at or below which a discount of depth d breaks even on profit (ignoring contact costs): (1-d)^e (m-d) = m."""
    if d >= margin:
        return float("-inf")                    # selling below cost: profit falls on every unit; no elasticity can compensate
    return float(np.log(margin / (margin - d)) / np.log(1.0 - d))


def _eps(inputs: Inputs, commodity: str, mult: float) -> float:
    e = inputs.elasticity.set_index("COMMODITY_DESC")["elasticity"]
    return float(min(0.0, e.get(commodity, e.median()) * mult))


def _grid(inputs: Inputs, a: Assumptions) -> tuple[list[str], list[str], np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    segs = inputs.segments if a.segments is None else inputs.segments[inputs.segments["segment_label"].isin(a.segments)]
    seg_names = segs["segment_label"].tolist()
    sp = inputs.spend[inputs.spend["segment_label"].isin(seg_names)]
    comms = sorted(sp["COMMODITY_DESC"].unique()) if a.commodities is None else sorted(set(a.commodities) & set(sp["COMMODITY_DESC"]))
    n = segs.set_index("segment_label").loc[seg_names, "households"].to_numpy(dtype=float)
    w = sp.pivot_table(index="segment_label", columns="COMMODITY_DESC", values="weekly_spend_per_household", aggfunc="sum", fill_value=0.0).reindex(index=seg_names, columns=comms, fill_value=0.0).to_numpy()
    eps = np.array([_eps(inputs, c, a.elasticity_multiplier) for c in comms])
    d = np.array(a.discount_levels, dtype=float)
    return seg_names, comms, n, w, eps, d


def _coefficients(n: np.ndarray, w: np.ndarray, eps: np.ndarray, d: np.ndarray, a: Assumptions) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Arrays [segment, commodity, discount] of per-segment totals: incremental profit, revenue, promotion cost, objective coefficient."""
    R0 = a.promo_weeks * w                                             # per household
    u = response_multiplier(d[None, :], eps[:, None])                  # [commodity, discount]
    inc_rev = R0[:, :, None] * (u[None] * (1 - d)[None, None, :] - 1.0)
    inc_profit = R0[:, :, None] * (u[None] * (a.margin - d)[None, None, :] - a.margin) - a.contact_cost
    cost = R0[:, :, None] * u[None] * d[None, None, :] + a.contact_cost
    scale = n[:, None, None]
    inc_rev, inc_profit, cost = inc_rev * scale, inc_profit * scale, cost * scale
    obj = inc_profit if a.objective == "incremental_profit" else inc_rev
    return inc_profit, inc_rev, cost, obj


def evaluate_allocations(inputs: Inputs, a: Assumptions, alloc: pd.DataFrame) -> dict[str, Any]:
    """Evaluate a user-specified plan. ``alloc`` columns: segment_label, COMMODITY_DESC, discount, share (0-1)."""
    a.validate()
    rows = []
    seg = inputs.segments.set_index("segment_label")["households"]
    for r in alloc.itertuples():
        w = inputs.spend[(inputs.spend["segment_label"] == r.segment_label) & (inputs.spend["COMMODITY_DESC"] == r.COMMODITY_DESC)]["weekly_spend_per_household"]
        w = float(w.iloc[0]) if len(w) else 0.0
        eps = _eps(inputs, r.COMMODITY_DESC, a.elasticity_multiplier)
        u = float(response_multiplier(r.discount, eps))
        R0 = a.promo_weeks * w
        n = float(seg[r.segment_label]) * float(r.share)
        rows.append({"segment_label": r.segment_label, "COMMODITY_DESC": r.COMMODITY_DESC, "discount": float(r.discount), "share": float(r.share), "households": n,
                     "elasticity_used": eps, "unit_multiplier": u, "baseline_revenue": n * R0,
                     "incremental_revenue": n * R0 * (u * (1 - r.discount) - 1.0),
                     "incremental_profit": n * (R0 * (u * (a.margin - r.discount) - a.margin) - a.contact_cost),
                     "promotion_cost": n * (R0 * u * r.discount + a.contact_cost)})
    plan = pd.DataFrame(rows, columns=["segment_label", "COMMODITY_DESC", "discount", "share", "households", "elasticity_used", "unit_multiplier",
                                       "baseline_revenue", "incremental_revenue", "incremental_profit", "promotion_cost"])
    plan["evidence_label"] = LABEL
    tot = {k: float(plan[k].sum()) for k in ("households", "baseline_revenue", "incremental_revenue", "incremental_profit", "promotion_cost")}
    tot["incremental_profit_per_cost"] = tot["incremental_profit"] / tot["promotion_cost"] if tot["promotion_cost"] > 0 else float("nan")
    return {"plan": plan, "totals": tot}


def optimise(inputs: Inputs, a: Assumptions) -> dict[str, Any]:
    """Maximise the chosen objective subject to budget, <= max_commodities promoted, per-segment reach cap and one discount per (segment, commodity)."""
    a.validate()
    seg_names, comms, n, w, eps, d = _grid(inputs, a)
    S, C, D = len(seg_names), len(comms), len(d)
    if S == 0 or C == 0:
        return {"status": "no eligible segments or commodities", "plan": pd.DataFrame(), "totals": {}, "objective_value": 0.0}
    inc_profit, inc_rev, cost, obj = _coefficients(n, w, eps, d, a)
    nz = S * C * D
    c_vec = np.concatenate([-obj.reshape(-1), np.zeros(C)])           # minimise negative objective
    rows, cols, vals, ub = [], [], [], []
    r = 0
    zi = lambda s, c, k: (s * C + c) * D + k
    for s in range(S):
        for c in range(C):
            for k in range(D):
                rows.append(r); cols.append(zi(s, c, k)); vals.append(1.0)
            rows.append(r); cols.append(nz + c); vals.append(-a.max_share_per_segment)    # sum_d z <= cap * u_c
            ub.append(0.0); r += 1
    for c in range(C):
        rows.append(r); cols.append(nz + c); vals.append(1.0)
    ub.append(float(a.max_commodities)); r += 1
    A_mat = sparse.csr_matrix((vals, (rows, cols)), shape=(r, nz + C))
    cons = [LinearConstraint(A_mat, -np.inf, np.array(ub))]
    bud = sparse.csr_matrix((cost.reshape(-1), (np.zeros(nz, int), np.arange(nz))), shape=(1, nz + C))
    cons.append(LinearConstraint(bud, -np.inf, a.budget))
    integrality = np.concatenate([np.zeros(nz), np.ones(C)])
    bounds = Bounds(np.zeros(nz + C), np.concatenate([np.full(nz, a.max_share_per_segment), np.ones(C)]))
    res = milp(c_vec, constraints=cons, integrality=integrality, bounds=bounds, options={"time_limit": 60})
    if res.x is None:
        return {"status": f"solver failed: {res.message}", "plan": pd.DataFrame(), "totals": {}, "objective_value": float("nan")}
    z = res.x[:nz].reshape(S, C, D)
    z[z < 1e-9] = 0.0
    recs = [{"segment_label": seg_names[s], "COMMODITY_DESC": comms[c], "discount": float(d[k]), "share": float(z[s, c, k])}
            for s, c, k in zip(*np.nonzero(z))]
    alloc = pd.DataFrame(recs, columns=["segment_label", "COMMODITY_DESC", "discount", "share"])
    ev = evaluate_allocations(inputs, a, alloc)
    return {"status": {0: "optimal", 1: "iteration/time limit", 2: "infeasible", 3: "unbounded"}.get(res.status, res.message), "plan": ev["plan"], "totals": ev["totals"],
            "objective_value": float(-res.fun) + 0.0, "budget": a.budget, "budget_used": ev["totals"].get("promotion_cost", 0.0)}


def tornado(inputs: Inputs, a: Assumptions, spec: dict[str, tuple[float, float]]) -> pd.DataFrame:
    """One-at-a-time sensitivity: for each parameter re-optimise at its low/high value. ``spec``: name -> (low, high)."""
    base = optimise(inputs, a)["objective_value"]
    rows = []
    for name, (lo, hi) in spec.items():
        vals = []
        for v in (lo, hi):
            vals.append(optimise(inputs, replace(a, **{name: v}))["objective_value"])
        rows.append({"parameter": name, "low_value": lo, "high_value": hi, "objective_at_low": vals[0], "objective_at_high": vals[1],
                     "base_objective": base, "swing": abs(vals[1] - vals[0])})
    out = pd.DataFrame(rows).sort_values("swing", ascending=False).reset_index(drop=True)
    out["objective"] = a.objective
    out["evidence_label"] = LABEL
    return out


def scenario_grid(inputs: Inputs, a: Assumptions, margins: list[float], multipliers: list[float]) -> pd.DataFrame:
    rows = []
    for m in margins:
        for k in multipliers:
            res = optimise(inputs, replace(a, margin=m, elasticity_multiplier=k))
            rows.append({"margin": m, "elasticity_multiplier": k, "objective_value": res["objective_value"], "objective": a.objective,
                         "commodities_promoted": int(res["plan"]["COMMODITY_DESC"].nunique()) if len(res["plan"]) else 0,
                         "promotion_cost": res["totals"].get("promotion_cost", 0.0)})
    out = pd.DataFrame(rows)
    out["evidence_label"] = LABEL
    return out


def build_inputs(lines: pd.DataFrame, assignments: pd.DataFrame, by_product: pd.DataFrame, pooled: pd.DataFrame, cfg: dict[str, Any], last_week: int) -> tuple[Inputs, pd.DataFrame]:
    """Observed baselines (last N weeks) and estimated commodity elasticities (shrunk toward the pooled estimate)."""
    trailing = int(cfg["baseline_trailing_weeks"])
    seg = assignments.set_index("household_key")["segment_label"]
    n_hh = assignments.groupby("segment_label").size()
    recent = lines.loc[(~lines["is_fuel"]) & (lines["WEEK_NO"] > last_week - trailing), ["household_key", "COMMODITY_DESC", "SALES_VALUE"]].copy()
    recent["segment_label"] = recent["household_key"].map(seg)
    spend = recent.groupby(["segment_label", "COMMODITY_DESC"], observed=True)["SALES_VALUE"].sum().reset_index()
    spend["weekly_spend_per_household"] = spend["SALES_VALUE"] / (spend["segment_label"].map(n_hh) * trailing)
    total = spend["SALES_VALUE"].sum()
    share = spend.groupby("COMMODITY_DESC")["SALES_VALUE"].sum() / total
    keep = share[share >= float(cfg["min_commodity_spend_share"])].index
    spend = spend[spend["COMMODITY_DESC"].isin(keep) & (spend["weekly_spend_per_household"] > 0)].drop(columns="SALES_VALUE")
    seg_tbl = pd.DataFrame({"segment_label": n_hh.index, "households": n_hh.to_numpy()})
    seg_tbl["weekly_spend_per_household"] = seg_tbl["segment_label"].map(spend.groupby("segment_label")["weekly_spend_per_household"].sum())
    pe = float(pooled.set_index("term").loc["log_price", "coef"])
    est = by_product[by_product["status"] == "estimated"]
    g = est.groupby("COMMODITY_DESC")["elasticity"].agg(median_product_elasticity="median", n_products="size").reset_index()
    k = float(cfg["elasticity_shrinkage_k"])
    el = pd.DataFrame({"COMMODITY_DESC": sorted(keep)}).merge(g, on="COMMODITY_DESC", how="left")
    w = el["n_products"].fillna(0) / (el["n_products"].fillna(0) + k)
    el["elasticity"] = (w * el["median_product_elasticity"].fillna(pe) + (1 - w) * pe).clip(upper=0.0)
    el["source"] = np.where(el["n_products"].fillna(0) > 0, "shrunk commodity median of per-product price associations", "pooled price association")
    el["pooled_elasticity"] = pe
    el["evidence_label"] = "Estimated association (observational); not a causal elasticity"
    return Inputs(seg_tbl, spend.reset_index(drop=True), el[["COMMODITY_DESC", "elasticity", "source", "n_products", "median_product_elasticity", "pooled_elasticity", "evidence_label"]]), \
        pd.DataFrame({"input": ["segment households", "weekly spend per household (segment x commodity)", "commodity elasticity", "margin", "contact cost per offer", "promotion length", "budget",
                                "discount levels", "max commodities promoted"],
                      "kind": ["Observed", "Observed", "Estimated (association)", "Assumption", "Assumption", "Assumption", "Assumption", "Assumption", "Assumption"]})
