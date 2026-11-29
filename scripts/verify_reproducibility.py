"""Compare two published pipeline runs table by table (reproducibility check).

    python scripts/verify_reproducibility.py <run_id_a> <run_id_b> --out <new .json>
"""

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import pandas as pd

from src.settings import load_settings


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("run_a")
    ap.add_argument("run_b")
    ap.add_argument("--out", type=Path)
    a = ap.parse_args(argv)
    base = load_settings().analytics_dir
    ra, rb = base / a.run_a, base / a.run_b
    ta = {p.relative_to(ra).as_posix(): p for p in sorted(ra.rglob("*.parquet"))}
    tb = {p.relative_to(rb).as_posix(): p for p in sorted(rb.rglob("*.parquet"))}
    diffs, identical = [], 0
    for name in sorted(set(ta) | set(tb)):
        if name not in ta or name not in tb:
            diffs.append({"table": name, "problem": "present in only one run"})
            continue
        try:
            pd.testing.assert_frame_equal(pd.read_parquet(ta[name]), pd.read_parquet(tb[name]))
            identical += 1
        except AssertionError as exc:
            diffs.append({"table": name, "problem": str(exc)[:200]})
    ma = json.loads((ra / "run_metadata.json").read_text(encoding="utf-8"))
    mb = json.loads((rb / "run_metadata.json").read_text(encoding="utf-8"))
    report = {"run_a": a.run_a, "run_b": a.run_b, "tables_compared": len(set(ta) | set(tb)), "identical": identical, "different": diffs,
              "same_params_hash": ma["params_hash"] == mb["params_hash"], "same_code_hash": ma["code_hash"] == mb["code_hash"], "same_inputs": ma["inputs"] == mb["inputs"],
              "status": "REPRODUCIBLE" if not diffs else "DIFFERENCES FOUND"}
    text = json.dumps(report, indent=2) + "\n"
    if a.out:
        if a.out.exists():
            sys.exit(f"refusing to overwrite {a.out}")
        a.out.write_text(text, encoding="utf-8")
    print(text)
    return 0 if not diffs else 1


if __name__ == "__main__":
    sys.exit(main())
