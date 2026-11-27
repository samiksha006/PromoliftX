from __future__ import annotations

import csv
import hashlib
import json
import os
import platform
import shutil
import sys
import tempfile
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

import pyarrow

from .dimension_builder import build_dim_household, build_dim_product
from .fact_builder import build_fact
from .model_validator import validate_model


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _discover_raw(raw_root: Path, filename: str) -> Path:
    matches = list(raw_root.rglob(filename))
    if len(matches) != 1:
        raise FileNotFoundError(f"Expected exactly one {filename}, found {len(matches)}")
    return matches[0].resolve()


def _household_keys(path: Path) -> set[str]:
    keys: set[str] = set()
    with path.open("r", encoding="utf-8-sig", errors="strict", newline="") as f:
        reader = csv.DictReader(f, strict=True)
        if "household_key" not in (reader.fieldnames or []):
            raise ValueError("hh_demographic.csv has no household_key")
        for row in reader:
            if row["household_key"] != "":
                keys.add(row["household_key"])
    return keys


def run_module05(
    project_root: str | Path,
    *,
    output_root: str | Path | None = None,
    chunk_size: int = 100_000,
) -> dict:
    project_root = Path(project_root).resolve()
    raw_root = project_root / "data" / "raw"
    transaction_source = _discover_raw(raw_root, "transaction_data.csv")
    product_source = _discover_raw(raw_root, "product.csv")
    household_source = _discover_raw(raw_root, "hh_demographic.csv")

    output_parent = Path(output_root).resolve() if output_root is not None else project_root / "data" / "processed" / "module05"
    output_parent.mkdir(parents=True, exist_ok=True)
    run_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid.uuid4().hex[:8]
    target = output_parent / run_id
    if target.exists():
        raise FileExistsError(f"Refusing to overwrite existing Module 05 output: {target}")

    staging = Path(tempfile.mkdtemp(prefix=f".{target.name}.tmp-", dir=str(output_parent)))
    started = time.monotonic()
    try:
        fact_temp = staging / "fact_transactions.parquet"
        product_temp = staging / "dim_product.parquet"
        household_temp = staging / "dim_household.parquet"

        household_keys = _household_keys(household_source)
        product_meta = build_dim_product(product_source, product_temp, chunk_size=chunk_size)
        household_meta = build_dim_household(household_source, household_temp, chunk_size=chunk_size)
        fact_meta = build_fact(
            transaction_source,
            fact_temp,
            household_keys=household_keys,
            chunk_size=chunk_size,
        )

        validation = validate_model(
            fact_temp,
            product_temp,
            household_temp,
            transaction_source,
            expected_fact_row_count=fact_meta["row_count"],
        )
        if validation["status"] != "PASS":
            raise RuntimeError(f"Module 05 validation failed: {validation['failures']}")

        elapsed = time.monotonic() - started
        metadata = {
            "module": "05",
            "run_id": run_id,
            "timestamp_utc": datetime.now(timezone.utc).isoformat(),
            "elapsed_seconds": elapsed,
            "software_versions": {
                "python": sys.version,
                "pyarrow": pyarrow.__version__,
                "platform": platform.platform(),
            },
            "configuration": {"chunk_size": chunk_size, "compression": "zstd"},
            "inputs": {
                "transaction_data": {
                    "path": str(transaction_source), "size_bytes": transaction_source.stat().st_size,
                    "sha256": _sha256(transaction_source),
                },
                "product": {
                    "path": str(product_source), "size_bytes": product_source.stat().st_size,
                    "sha256": _sha256(product_source),
                },
                "hh_demographic": {
                    "path": str(household_source), "size_bytes": household_source.stat().st_size,
                    "sha256": _sha256(household_source),
                },
            },
            "outputs": {
                "fact_transactions": {"path": "fact_transactions.parquet", "row_count": fact_meta["row_count"], "sha256": _sha256(fact_temp), "size_bytes": fact_temp.stat().st_size},
                "dim_product": {"path": "dim_product.parquet", "row_count": product_meta["row_count"], "sha256": _sha256(product_temp), "size_bytes": product_temp.stat().st_size},
                "dim_household": {"path": "dim_household.parquet", "row_count": household_meta["row_count"], "sha256": _sha256(household_temp), "size_bytes": household_temp.stat().st_size},
            },
            "fact_lineage": fact_meta,
            "product_builder": product_meta,
            "household_builder": household_meta,
            "validation": validation,
            "status": "PASS",
        }
        fact_meta["output_path"] = str(target / "fact_transactions.parquet")
        product_meta["output_path"] = str(target / "dim_product.parquet")
        household_meta["output_path"] = str(target / "dim_household.parquet")
        (staging / "module05_metadata.json").write_text(json.dumps(metadata, indent=2) + "\n", encoding="utf-8")

        os.rename(staging, target)
        staging = None
        metadata["output_directory"] = str(target)
        (target / "module05_metadata.json").write_text(json.dumps(metadata, indent=2) + "\n", encoding="utf-8")
        return metadata
    except Exception:
        if staging is not None:
            shutil.rmtree(staging, ignore_errors=True)
        raise
