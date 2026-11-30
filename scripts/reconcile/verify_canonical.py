"""Verify data integrity of a canonical PromoLift X project (reconciliation step R4).

    python scripts/reconcile/verify_canonical.py [--raw-dir <folder with the 8 raw CSVs>] [--out <new .json>]

Checks, each reported PASS/FAIL (exit code 1 if any FAIL):
  1. Module 05 production files: SHA-256, size and Parquet row counts equal the values recorded in
     module05_metadata.json (written by the original production run).
  2. The ORIGINAL staged and Module 05 files equal the hashes in docs/provenance/manifest_promoliftX_original.tsv
     (files added by later phases are not part of that manifest and are not checked here).
  3. Staged Parquet row counts are consistent with the fact and product dimension.
  4. External data are absent from the project (data/raw, reports/data_cleaning) - by design.
  5. (optional) raw input hashes equal those recorded in the production metadata.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

import pyarrow.parquet as pq

ROOT = Path(__file__).resolve().parents[2]


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(4 * 1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def check(results: list, name: str, ok: bool, detail: str = "") -> None:
    results.append({"check": name, "result": "PASS" if ok else "FAIL", "detail": detail})


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--raw-dir", type=Path)
    ap.add_argument("--out", type=Path)
    a = ap.parse_args(argv)
    res: list = []

    metas = sorted((ROOT / "data" / "processed" / "module05").glob("*/module05_metadata.json"))
    check(res, "exactly one Module 05 production run present", len(metas) == 1, f"{len(metas)} found")
    if len(metas) != 1:
        return _finish(res, a.out)
    run_dir = metas[0].parent
    meta = json.loads(metas[0].read_text(encoding="utf-8"))

    for name, info in meta["outputs"].items():
        p = run_dir / f"{name}.parquet"
        ok = p.is_file()
        check(res, f"{name}: file exists", ok)
        if not ok:
            continue
        check(res, f"{name}: size matches metadata", p.stat().st_size == info["size_bytes"], str(p.stat().st_size))
        check(res, f"{name}: SHA-256 matches metadata", sha256(p) == info["sha256"], info["sha256"][:16] + "…")
        rows = pq.ParquetFile(p).metadata.num_rows
        check(res, f"{name}: Parquet row count matches metadata", rows == info["row_count"], f"{rows:,}")

    manifest = {}
    mpath = ROOT / "docs" / "provenance" / "manifest_promoliftX_original.tsv"
    for line in mpath.read_text(encoding="utf-8").splitlines()[1:]:
        digest, size, cat, rel = line.split("\t")
        manifest[rel] = digest
    originals = [rel for rel in manifest if rel.startswith(("data/staged/", "data/processed/module05/")) and "/promotions/" not in rel]
    for rel in sorted(originals):                                   # files added by later phases (analytics runs, staged promotion sources) are not original
        p = ROOT / rel
        check(res, f"original-manifest hash: {rel}", p.is_file() and manifest[rel] == sha256(p))

    staged_tx = pq.ParquetFile(ROOT / "data/staged/transaction_data.parquet").metadata.num_rows
    staged_pr = pq.ParquetFile(ROOT / "data/staged/product.parquet").metadata.num_rows
    check(res, "staged transactions rows == fact rows", staged_tx == meta["outputs"]["fact_transactions"]["row_count"], f"{staged_tx:,}")
    check(res, "staged product rows == dim_product rows", staged_pr == meta["outputs"]["dim_product"]["row_count"], f"{staged_pr:,}")

    check(res, "raw data not inside project (external by design)", not (ROOT / "data" / "raw").exists())
    check(res, "bulk Module 04 evidence not inside project (external by design)", not (ROOT / "reports" / "data_cleaning").exists())

    if a.raw_dir:
        for name, info in meta["inputs"].items():
            p = a.raw_dir / f"{name}.csv"
            check(res, f"raw input hash: {name}.csv", p.is_file() and sha256(p) == info["sha256"])
    return _finish(res, a.out)


def _finish(res: list, out: Path | None) -> int:
    failed = [r for r in res if r["result"] == "FAIL"]
    report = {"passed": len(res) - len(failed), "failed": len(failed), "checks": res}
    text = json.dumps(report, indent=2) + "\n"
    if out:
        if out.exists():
            sys.exit(f"refusing to overwrite {out}")
        out.write_text(text, encoding="utf-8")
    print(text if failed else f"ALL {len(res)} CHECKS PASSED")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
