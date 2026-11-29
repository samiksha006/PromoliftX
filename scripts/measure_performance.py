"""Measure page-load and interaction performance on the latest published run (read-only).

    python scripts/measure_performance.py --out <new .json>
"""

import argparse
import json
import platform
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import pandas as pd
from streamlit.testing.v1 import AppTest

from src.optimization import model as O
from src.settings import load_settings

PAGES = ["executive", "sales", "customers", "promotions", "products", "predictive", "simulator", "monitoring", "about"]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path, required=True)
    a = ap.parse_args(argv)
    if a.out.exists():
        sys.exit(f"refusing to overwrite {a.out}")
    s = load_settings()
    run = s.project_root / json.loads((s.analytics_dir / "latest.json").read_text(encoding="utf-8"))["path"]
    meta = json.loads((run / "run_metadata.json").read_text(encoding="utf-8"))
    out = {"run_id": run.name, "platform": platform.platform(), "python": platform.python_version(),
           "pipeline_stage_seconds": {x["stage"]: x["seconds"] for x in meta["stages"]}, "pipeline_total_seconds": round(sum(x["seconds"] for x in meta["stages"]), 1),
           "page_load_seconds": {}}
    for name in PAGES:
        t = time.perf_counter()
        at = AppTest.from_file(str(ROOT / "app" / "views" / f"{name}.py"), default_timeout=300).run()
        out["page_load_seconds"][name] = {"first_run_s": round(time.perf_counter() - t, 2), "exceptions": len(at.exception)}
        t = time.perf_counter()
        at.run()
        out["page_load_seconds"][name]["rerun_cached_s"] = round(time.perf_counter() - t, 2)
    inp = O.Inputs(*(pd.read_parquet(run / f"optimization/{n}.parquet") for n in ("inputs_segments", "inputs_segment_commodity_spend", "inputs_elasticity")))
    asm = O.Assumptions(margin=0.4, contact_cost=0.02, promo_weeks=4, budget=6000.0, discount_levels=(0.05, 0.1, 0.2, 0.3), max_commodities=10, elasticity_multiplier=3.0)
    t = time.perf_counter()
    O.optimise(inp, asm)
    out["optimiser_solve_seconds"] = round(time.perf_counter() - t, 3)
    t = time.perf_counter()
    O.scenario_grid(inp, asm, [0.1, 0.25, 0.4, 0.5, 0.6], [1.0, 2.0, 3.0, 4.0])
    out["scenario_grid_20_solves_seconds"] = round(time.perf_counter() - t, 2)
    out["output_size_mb"] = round(sum(p.stat().st_size for p in run.rglob("*") if p.is_file()) / 1e6, 1)
    a.out.write_text(json.dumps(out, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(out, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
