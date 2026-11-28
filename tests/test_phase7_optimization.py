import itertools
import json
from dataclasses import replace

import numpy as np
import pandas as pd
import pytest

from src.optimization import model as O
from src.pipeline.run import run_pipeline
from tests.synth import make_world, synthetic_settings


def _inputs(eps=(-3.0, -2.0, -0.5)):
    segs = pd.DataFrame({"segment_label": ["S1", "S2"], "households": [100, 50], "weekly_spend_per_household": [10.0, 8.0]})
    rows = []
    for s, base in (("S1", 1.0), ("S2", 0.6)):
        for c, w in zip(("A", "B", "C"), (4.0, 3.0, 2.0)):
            rows.append({"segment_label": s, "COMMODITY_DESC": c, "weekly_spend_per_household": w * base})
    el = pd.DataFrame({"COMMODITY_DESC": ["A", "B", "C"], "elasticity": list(eps), "source": "test"})
    return O.Inputs(segs, pd.DataFrame(rows), el)


def _a(**kw):
    base = dict(margin=0.4, contact_cost=0.05, promo_weeks=4.0, budget=1e9, discount_levels=(0.1, 0.2), max_commodities=2)
    base.update(kw)
    return O.Assumptions(**base)


# ---------------- formulas ----------------
def test_response_multiplier_and_breakeven_are_consistent():
    assert O.response_multiplier(0.2, -1.0) == pytest.approx(1 / 0.8)
    for m, d in ((0.25, 0.10), (0.4, 0.2), (0.5, 0.05)):
        e = O.breakeven_elasticity(m, d)
        u = float(O.response_multiplier(d, e))
        assert u * (m - d) == pytest.approx(m, rel=1e-9)                       # profit change is exactly zero at the break-even elasticity
        assert float(O.response_multiplier(d, e * 1.1)) * (m - d) > m          # stronger response -> profitable
    assert O.breakeven_elasticity(0.25, 0.30) == float("-inf")                 # discount deeper than the margin can never break even


def test_no_default_margin_or_costs():
    with pytest.raises(TypeError):
        O.Assumptions(contact_cost=0.1, promo_weeks=4, budget=1, discount_levels=(0.1,), max_commodities=1)   # margin is required
    for bad in ({"margin": 1.2}, {"margin": 0.0}, {"discount_levels": (1.0,)}, {"budget": -1.0}, {"objective": "profit_actual"}, {"max_commodities": 0}):
        with pytest.raises(ValueError):
            _a(**bad).validate()


def test_evaluate_allocations_hand_computed():
    inp = _inputs()
    alloc = pd.DataFrame([{"segment_label": "S1", "COMMODITY_DESC": "A", "discount": 0.2, "share": 0.5}])
    r = O.evaluate_allocations(inp, _a(), alloc)["plan"].iloc[0]
    R0 = 4 * 4.0                                   # weekly spend 4 x 4 weeks
    u = 0.8 ** -3.0
    n = 100 * 0.5
    assert r["households"] == 50 and r["unit_multiplier"] == pytest.approx(u)
    assert r["incremental_revenue"] == pytest.approx(n * R0 * (u * 0.8 - 1))
    assert r["incremental_profit"] == pytest.approx(n * (R0 * (u * (0.4 - 0.2) - 0.4) - 0.05))
    assert r["promotion_cost"] == pytest.approx(n * (R0 * u * 0.2 + 0.05)) and r["evidence_label"].startswith("Simulated")
    assert O.evaluate_allocations(inp, _a(elasticity_multiplier=0.0), alloc)["plan"].iloc[0]["unit_multiplier"] == 1.0


# ---------------- optimiser vs brute force / analytic solutions ----------------
def _brute_force(inp, a):
    segs, comms, n, w, eps, d = O._grid(inp, a)
    inc_p, inc_r, cost, obj = O._coefficients(n, w, eps, d, a)
    S, C, D = obj.shape
    best = 0.0
    options = [None] + list(range(D))
    for choice in itertools.product(options, repeat=S * C):
        ch = np.array(choice, dtype=object).reshape(S, C)
        used = {c for s in range(S) for c in range(C) if ch[s, c] is not None}
        if len(used) > a.max_commodities:
            continue
        val = sum(obj[s, c, ch[s, c]] for s in range(S) for c in range(C) if ch[s, c] is not None)
        spend = sum(cost[s, c, ch[s, c]] for s in range(S) for c in range(C) if ch[s, c] is not None)
        if spend <= a.budget + 1e-9:
            best = max(best, val)
    return best


def test_matches_brute_force_when_budget_is_not_binding():
    inp, a = _inputs(), _a()
    res = O.optimise(inp, a)
    assert res["status"] == "optimal" and res["objective_value"] > 0
    assert res["objective_value"] == pytest.approx(_brute_force(inp, a), rel=1e-6)
    assert res["plan"]["COMMODITY_DESC"].nunique() <= 2


def test_binding_budget_dominates_01_brute_force_and_respects_every_constraint():
    inp = _inputs()
    full = O.optimise(inp, _a())["totals"]["promotion_cost"]
    a = _a(budget=full * 0.4, max_share_per_segment=0.8)
    res = O.optimise(inp, a)
    assert res["totals"]["promotion_cost"] <= a.budget + 1e-6
    plan = res["plan"]
    assert plan["COMMODITY_DESC"].nunique() <= a.max_commodities
    assert (plan["share"] <= a.max_share_per_segment + 1e-9).all()
    assert (plan.groupby(["segment_label", "COMMODITY_DESC"])["share"].sum() <= a.max_share_per_segment + 1e-9).all()
    a01 = replace(a, max_share_per_segment=1.0)
    assert O.optimise(inp, replace(a01, max_share_per_segment=1.0))["objective_value"] >= _brute_force(inp, a01) - 1e-6   # continuous relaxation can only help
    assert res["objective_value"] == pytest.approx(res["plan"]["incremental_profit"].sum(), rel=1e-9)                       # plan evaluates to the objective


def test_single_discount_level_equals_fractional_knapsack():
    inp = _inputs()
    a = _a(discount_levels=(0.1,), max_commodities=3, budget=2500.0, margin=0.5)
    segs, comms, n, w, eps, d = O._grid(inp, a)
    _, _, cost, obj = O._coefficients(n, w, eps, d, a)
    items = sorted(((obj[s, c, 0] / cost[s, c, 0], obj[s, c, 0], cost[s, c, 0]) for s in range(len(segs)) for c in range(len(comms)) if obj[s, c, 0] > 0), reverse=True)
    left, value = a.budget, 0.0
    for ratio, o, c in items:
        take = min(1.0, left / c)
        value += take * o
        left -= take * c
        if left <= 0:
            break
    assert O.optimise(inp, a)["objective_value"] == pytest.approx(value, rel=1e-6)


def test_zero_budget_and_unprofitable_assumptions_give_an_empty_plan():
    inp = _inputs()
    assert len(O.optimise(inp, _a(budget=0.0))["plan"]) == 0
    weak = O.optimise(inp, _a(elasticity_multiplier=0.05))                     # almost no response: every discount loses money
    assert weak["status"] == "optimal" and len(weak["plan"]) == 0 and weak["objective_value"] == 0.0


def test_selection_filters_and_monotonic_sensitivities():
    inp = _inputs()
    only = O.optimise(inp, _a(segments=("S2",), commodities=("A", "B")))["plan"]
    assert set(only["segment_label"]) <= {"S2"} and set(only["COMMODITY_DESC"]) <= {"A", "B"}
    base = _a(budget=3000.0)
    vals = lambda **kw: O.optimise(inp, replace(base, **kw))["objective_value"]
    assert vals(margin=0.3) <= vals(margin=0.4) <= vals(margin=0.5)
    assert vals(budget=1000.0) <= vals(budget=3000.0) <= vals(budget=9000.0)
    assert vals(elasticity_multiplier=0.8) <= vals(elasticity_multiplier=1.0) <= vals(elasticity_multiplier=1.5)
    assert vals(contact_cost=0.2) <= vals(contact_cost=0.05) <= vals(contact_cost=0.0)


def test_revenue_objective_ignores_margin_and_tornado_and_grid_are_labelled():
    inp = _inputs()
    r1 = O.optimise(inp, _a(objective="incremental_revenue", margin=0.2, budget=3000.0))["objective_value"]
    r2 = O.optimise(inp, _a(objective="incremental_revenue", margin=0.6, budget=3000.0))["objective_value"]
    assert r1 == pytest.approx(r2)
    t = O.tornado(inp, _a(budget=3000.0), {"margin": (0.3, 0.5), "elasticity_multiplier": (0.5, 1.5)})
    assert t["swing"].is_monotonic_decreasing and (t["objective_at_high"] >= t["objective_at_low"] - 1e-9).all() and t["evidence_label"].str.startswith("Simulated").all()
    g = O.scenario_grid(inp, _a(budget=3000.0), [0.3, 0.5], [0.5, 1.5])
    assert len(g) == 4 and g["evidence_label"].str.contains("assumption-based").all()


# ---------------- inputs from data ----------------
def test_build_inputs_hand_computed_and_shrinkage():
    lines = pd.DataFrame({"household_key": ["a", "a", "b", "c", "a"], "COMMODITY_DESC": ["X", "Y", "X", "X", "X"], "WEEK_NO": [80, 80, 90, 95, 10],
                          "SALES_VALUE": [26.0, 52.0, 26.0, 13.0, 999.0], "is_fuel": [False] * 5})
    seg = pd.DataFrame({"household_key": ["a", "b", "c"], "segment_label": ["S1", "S1", "S2"]})
    by_p = pd.DataFrame({"COMMODITY_DESC": ["X", "X", "X", "Y"], "status": ["estimated"] * 3 + ["not estimated"], "elasticity": [-3.0, -3.0, -3.0, np.nan]})
    pooled = pd.DataFrame({"term": ["log_price"], "coef": [-1.0]})
    cfg = {"baseline_trailing_weeks": 26, "min_commodity_spend_share": 0.0, "elasticity_shrinkage_k": 3}
    inp, prov = O.build_inputs(lines, seg, by_p, pooled, cfg, 102)
    sp = inp.spend.set_index(["segment_label", "COMMODITY_DESC"])["weekly_spend_per_household"]
    assert sp[("S1", "X")] == pytest.approx((26 + 26) / (2 * 26)) and sp[("S2", "X")] == pytest.approx(13 / 26)      # week 10 is outside the trailing window
    assert inp.segments.set_index("segment_label").loc["S1", "households"] == 2
    el = inp.elasticity.set_index("COMMODITY_DESC")["elasticity"]
    assert el["X"] == pytest.approx(0.5 * -3.0 + 0.5 * -1.0)                       # w = 3/(3+3)
    assert el["Y"] == -1.0 and (el <= 0).all()
    assert {"Observed", "Estimated (association)", "Assumption"} <= set(prov["kind"])


# ---------------- stage integration ----------------
def test_optimization_stage_outputs_are_labelled_and_use_config_assumptions(tmp_path):
    s, w = synthetic_settings(tmp_path, make_world(n_hh=200, seed=8))
    run = run_pipeline(s, ["marts", "customer", "promotions", "optimization"], run_id="o1")
    sc = json.loads((run / "optimization/default_scenario.json").read_text())
    cfg = s.cfg["optimization"]
    assert sc["assumptions"]["margin"] == cfg["margin"] and sc["evidence_label"].startswith("Simulated")
    for t in ("sensitivity_tornado", "scenario_grid", "breakeven"):
        df = pd.read_parquet(run / "optimization" / f"{t}.parquet")
        assert df["evidence_label"].str.startswith("Simulated").all(), t
    assert (pd.read_parquet(run / "optimization/inputs_provenance.parquet")["kind"] == "Assumption").sum() >= 5
    assert pd.read_parquet(run / "optimization/inputs_elasticity.parquet")["evidence_label"].str.contains("not a causal").all()
    assert "optimization_default" in json.loads((run / "run_metadata.json").read_text())["notes"]
