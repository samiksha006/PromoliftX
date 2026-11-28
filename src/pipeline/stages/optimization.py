"""Stage ``optimization``: observed inputs, default assumption-based optimisation, sensitivity analysis. All outputs are labelled simulated."""

from __future__ import annotations

import pandas as pd

from src.common.errors import PipelineError
from src.common.io import RunContext
from src.logging_setup import get_logger
from src.optimization import model as O
from src.settings import Settings

log = get_logger("stage.optimization")


def assumptions_from_config(cfg: dict, inputs: O.Inputs) -> O.Assumptions:
    promo_weeks = float(cfg["promo_weeks"])
    baseline = float((inputs.segments["households"] * inputs.segments["weekly_spend_per_household"]).sum()) * promo_weeks
    return O.Assumptions(margin=float(cfg["margin"]), contact_cost=float(cfg["contact_cost_per_offer"]), promo_weeks=promo_weeks,
                         budget=float(cfg["budget_share_of_baseline"]) * baseline, discount_levels=tuple(cfg["discount_levels"]),
                         max_commodities=int(cfg["max_commodities"]), max_share_per_segment=float(cfg["max_share_per_segment"]),
                         elasticity_multiplier=float(cfg["elasticity_multiplier"]), objective=str(cfg["objective"]))


def run(ctx: RunContext, state: dict, settings: Settings) -> None:
    for key in ("segments", "elasticity_pooled", "elasticity_by_product"):
        if key not in state:
            raise PipelineError(f"optimization needs the '{key}' output of an earlier stage (run customer and promotions first)")
    cfg = settings.cfg["optimization"]
    inputs, provenance = O.build_inputs(state["lines"], state["segments"], state["elasticity_by_product"], state["elasticity_pooled"], cfg, int(settings.cfg["analysis"]["last_week"]))
    ctx.save_table("optimization/inputs_segments", inputs.segments)
    ctx.save_table("optimization/inputs_segment_commodity_spend", inputs.spend)
    ctx.save_table("optimization/inputs_elasticity", inputs.elasticity)
    ctx.save_table("optimization/inputs_provenance", provenance)
    a = assumptions_from_config(cfg, inputs)
    res = O.optimise(inputs, a)
    log.info("default scenario: %s, objective %.2f", res["status"], res["objective_value"])
    plan = res["plan"] if len(res["plan"]) else pd.DataFrame({"note": ["no promotion improves the objective under the default assumptions"]})
    ctx.save_table("optimization/default_plan", plan)
    ctx.save_json("optimization/default_scenario", {"assumptions": a.__dict__ | {"discount_levels": list(a.discount_levels)}, "status": res["status"], "objective_value": res["objective_value"],
                                                    "totals": res["totals"], "evidence_label": O.LABEL})
    ctx.save_table("optimization/sensitivity_tornado", O.tornado(inputs, a, {"margin": (max(0.05, a.margin - 0.10), min(0.9, a.margin + 0.10)), "elasticity_multiplier": (0.5, 1.5),
                                                                              "contact_cost": (a.contact_cost * 0.5, a.contact_cost * 2.0), "budget": (a.budget * 0.5, a.budget * 2.0)}))
    ctx.save_table("optimization/scenario_grid", O.scenario_grid(inputs, a, [0.10, 0.15, 0.20, 0.25, 0.30, 0.40], [0.5, 1.0, 1.5, 2.0, 3.0]))
    be = pd.DataFrame([{"margin": m, "discount": d, "breakeven_elasticity": O.breakeven_elasticity(m, d)} for m in (0.15, 0.25, 0.35, 0.45) for d in (0.05, 0.10, 0.20, 0.30)])
    be["evidence_label"] = "Simulated (assumption-based): analytic break-even, ignoring contact costs"
    ctx.save_table("optimization/breakeven", be)
    ctx.notes["optimization_default"] = {"status": res["status"], "objective": a.objective, "objective_value": res["objective_value"],
                                         "commodities_promoted": int(res["plan"]["COMMODITY_DESC"].nunique()) if len(res["plan"]) else 0}
