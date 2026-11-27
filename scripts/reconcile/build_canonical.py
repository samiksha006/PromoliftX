"""Reproducible canonical build for PromoLift X (reconciliation steps R1-R4).

Reads two ORIGINAL project folders as READ-ONLY and writes a NEW folder.

    python build_canonical.py --promoliftx <path> --promolift <path> --out <new-empty-path>

Guarantees (each is checked, and the build aborts on violation):
  * the output folder must not already contain files;
  * originals are never written: file (size, mtime_ns) snapshots are compared before/after;
  * every copied file is re-hashed and must equal its source hash;
  * overlay may replace only files whose pre-overlay content equals the original archived by the addendum;
  * raw data, virtual environments, caches and bulk Module 04 evidence are NOT copied.
Writes docs/provenance/{manifest_*.tsv, reconciliation_log.json}.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path

SKIP_DIRS = {".venv", "__pycache__", ".pytest_cache", ".git"}
# prefixes (POSIX, relative to the original project root) kept out of the canonical project
EXTERNAL_PREFIXES = ("data/raw/", "reports/data_cleaning/", "reports/promoliftx-module04-")
ARCHIVE_DIR = "docs/archive/module05_pre_addendum/"
# replaced path -> file name of its archived pre-addendum original (inside ARCHIVE_DIR)
EXPECTED_REPLACEMENTS = {
    "README.md": "README.md",
    "docs/module05_completion_report.md": "docs_module05_completion_report.md",
    "docs/module05_data_model_design.md": "docs_module05_data_model_design.md",
    "docs/module05_schema_dictionary.md": "docs_module05_schema_dictionary.md",
    "reports/data_model/module05/module05_report.md": "reports_data_model_module05_module05_report.md",
    "sql/analytical/module05_examples.sql": "sql_analytical_module05_examples.sql",
}


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(4 * 1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def walk(root: Path) -> dict[str, Path]:
    out: dict[str, Path] = {}
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
        for name in filenames:
            p = Path(dirpath) / name
            out[p.relative_to(root).as_posix()] = p
    return dict(sorted(out.items()))


def snapshot(files: dict[str, Path]) -> dict[str, tuple[int, int]]:
    return {rel: (p.stat().st_size, p.stat().st_mtime_ns) for rel, p in files.items()}


def is_external(rel: str) -> bool:
    return rel.startswith(EXTERNAL_PREFIXES)


def write_manifest(path: Path, rows: list[tuple[str, int, str, str]]) -> None:
    with path.open("w", encoding="utf-8", newline="\n") as f:
        f.write("sha256\tsize_bytes\tcategory\trelative_path\n")
        for rel, size, digest, cat in rows:
            f.write(f"{digest}\t{size}\t{cat}\t{rel}\n")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--promoliftx", required=True, type=Path)
    ap.add_argument("--promolift", required=True, type=Path)
    ap.add_argument("--out", required=True, type=Path)
    a = ap.parse_args(argv)
    X, A, OUT = a.promoliftx.resolve(), a.promolift.resolve(), a.out.resolve()
    for p in (X, A):
        if not p.is_dir():
            sys.exit(f"not a directory: {p}")
    if OUT.exists() and any(OUT.iterdir()):
        sys.exit(f"refusing: output folder not empty: {OUT}")
    if OUT == X or OUT == A or X in OUT.parents or A in OUT.parents:
        sys.exit("output folder must be separate from both originals")

    log: dict = {"started_utc": datetime.now(timezone.utc).isoformat(), "steps": {}}
    xf, af = walk(X), walk(A)
    snap_before = (snapshot(xf), snapshot(af))

    # ---- R1: manifests ------------------------------------------------------
    xrows = []
    for rel, p in xf.items():
        cat = "external_not_copied" if is_external(rel) else "copied_candidate"
        xrows.append((rel, p.stat().st_size, sha256(p), cat))
    arows = [(rel, p.stat().st_size, sha256(p), "overlay") for rel, p in af.items()]
    xh = {r[0]: r[2] for r in xrows}
    ah = {r[0]: r[2] for r in arows}
    log["steps"]["R1"] = {"promoliftx_files_hashed": len(xrows), "promolift_files_hashed": len(arows),
                          "promoliftx_external_not_copied": sum(r[3] == "external_not_copied" for r in xrows)}

    # ---- R2: copy promoliftX ------------------------------------------------
    OUT.mkdir(parents=True, exist_ok=True)
    copied, mismatches = 0, []
    for rel, p in xf.items():
        if is_external(rel):
            continue
        dst = OUT / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(p, dst)
        copied += 1
        if sha256(dst) != xh[rel]:
            mismatches.append(rel)
    log["steps"]["R2"] = {"files_copied": copied, "hash_mismatches": mismatches}
    if mismatches:
        sys.exit(f"R2 failed: hash mismatches {mismatches[:5]}")

    # ---- R3: overlay promolift ----------------------------------------------
    replaced, added, identical, problems = [], [], [], []
    for rel, p in af.items():
        dst = OUT / rel
        if dst.exists():
            if sha256(dst) == ah[rel]:
                identical.append(rel)
                continue
            if rel not in EXPECTED_REPLACEMENTS:
                problems.append(f"unexpected conflict: {rel}")
                continue
            archived = af.get(ARCHIVE_DIR + EXPECTED_REPLACEMENTS[rel])
            if archived is None or sha256(archived) != sha256(dst):
                problems.append(f"pre-overlay content != archived original: {rel}")
                continue
            shutil.copy2(p, dst)
            replaced.append(rel)
        else:
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(p, dst)
            added.append(rel)
        if sha256(dst) != ah[rel]:
            problems.append(f"post-copy hash mismatch: {rel}")
    log["steps"]["R3"] = {"replaced": replaced, "added_count": len(added), "added": added,
                          "identical_shared_skipped": identical, "problems": problems}
    if problems:
        sys.exit("R3 failed: " + "; ".join(problems))

    # ---- provenance manifests ----------------------------------------------
    prov = OUT / "docs" / "provenance"
    prov.mkdir(parents=True, exist_ok=True)
    write_manifest(prov / "manifest_promoliftX_original.tsv", sorted(xrows))
    write_manifest(prov / "manifest_promolift_original.tsv", sorted(arows))

    # ---- originals untouched? ----------------------------------------------
    xf2, af2 = walk(X), walk(A)
    unchanged = (snapshot(xf2), snapshot(af2)) == snap_before
    log["steps"]["originals_read_only_check"] = {"file_size_and_mtime_unchanged": unchanged}
    log["finished_utc"] = datetime.now(timezone.utc).isoformat()
    (prov / "reconciliation_log.json").write_text(json.dumps(log, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({k: (v if k != "R3" else {kk: vv for kk, vv in v.items() if kk != "added"}) for k, v in log["steps"].items()}, indent=1))
    return 0 if unchanged else 1


if __name__ == "__main__":
    sys.exit(main())
