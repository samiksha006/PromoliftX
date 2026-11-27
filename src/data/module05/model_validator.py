from __future__ import annotations

import csv
import hashlib
from pathlib import Path
from typing import Iterable

import pyarrow as pa
import pyarrow.parquet as pq


FACT_COLUMNS = (
    "source_row_id", "household_key", "household_dim_key", "BASKET_ID", "DAY",
    "PRODUCT_ID", "QUANTITY", "SALES_VALUE", "STORE_ID", "RETAIL_DISC",
    "TRANS_TIME", "WEEK_NO", "COUPON_DISC", "COUPON_MATCH_DISC",
)
UNKNOWN_HOUSEHOLD_KEY = "__UNKNOWN__"


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def validate_model(
    fact_path: str | Path,
    product_path: str | Path,
    household_path: str | Path,
    transaction_source: str | Path,
    expected_fact_row_count: int | None = None,
    batch_size: int = 65_536,
) -> dict:
    fact_path = Path(fact_path).resolve()
    product_path = Path(product_path).resolve()
    household_path = Path(household_path).resolve()
    transaction_source = Path(transaction_source).resolve()

    if not all(path.is_file() for path in (fact_path, product_path, household_path, transaction_source)):
        raise FileNotFoundError("One or more model inputs does not exist")

    source_row_count = 0
    with transaction_source.open("r", encoding="utf-8-sig", errors="strict", newline="") as f:
        reader = csv.reader(f, strict=True)
        header = next(reader)
        for row in reader:
            if len(row) != len(header):
                raise ValueError("Malformed source transaction record")
            source_row_count += 1

    product_keys: set[str] = set()
    product_duplicate_keys = 0
    product_rows = 0
    product_pf = pq.ParquetFile(product_path)
    if "PRODUCT_ID" not in product_pf.schema_arrow.names:
        raise ValueError("Product dimension is missing PRODUCT_ID")
    for batch in product_pf.iter_batches(batch_size=batch_size, columns=["PRODUCT_ID"]):
        for value in batch.column(0).to_pylist():
            product_rows += 1
            if value in product_keys:
                product_duplicate_keys += 1
            product_keys.add(value)
    product_pf.close()

    household_keys: set[str] = set()
    household_rows = 0
    household_duplicate_keys = 0
    unknown_members = 0
    household_pf = pq.ParquetFile(household_path)
    if "household_key" not in household_pf.schema_arrow.names:
        raise ValueError("Household dimension is missing household_key")
    household_columns = ["household_key", "is_unknown_member"] if "is_unknown_member" in household_pf.schema_arrow.names else ["household_key"]
    for batch in household_pf.iter_batches(batch_size=batch_size, columns=household_columns):
        keys = batch.column(0).to_pylist()
        unknown_flags = batch.column(1).to_pylist() if len(household_columns) == 2 else [False] * len(keys)
        for key, unknown in zip(keys, unknown_flags):
            household_rows += 1
            if key in household_keys:
                household_duplicate_keys += 1
            household_keys.add(key)
            if unknown:
                unknown_members += 1
    household_pf.close()

    fact_pf = pq.ParquetFile(fact_path)
    if fact_pf.schema_arrow.names != list(FACT_COLUMNS):
        raise ValueError(f"Unexpected fact schema: {fact_pf.schema_arrow.names}")

    fact_rows = 0
    source_ids: set[str] = set()
    duplicate_source_ids = 0
    unmatched_product_rows = 0
    unmatched_household_rows = 0
    lost_or_extra_source_rows = 0

    for batch in fact_pf.iter_batches(batch_size=batch_size):
        data = batch.to_pydict()
        ids = data["source_row_id"]
        product_ids = data["PRODUCT_ID"]
        household_dim_keys = data["household_dim_key"]
        for source_id, product_id, household_dim_key in zip(ids, product_ids, household_dim_keys):
            fact_rows += 1
            if source_id in source_ids:
                duplicate_source_ids += 1
            source_ids.add(source_id)
            if product_id not in product_keys:
                unmatched_product_rows += 1
            if household_dim_key not in household_keys:
                unmatched_household_rows += 1
    fact_pf.close()

    if expected_fact_row_count is not None:
        lost_or_extra_source_rows = fact_rows - expected_fact_row_count

    status = "PASS"
    failures: list[str] = []
    if fact_rows != source_row_count:
        failures.append("fact_row_count_differs_from_source")
    if duplicate_source_ids:
        failures.append("duplicate_source_row_ids")
    if lost_or_extra_source_rows:
        failures.append("fact_row_count_differs_from_expected")
    if product_duplicate_keys:
        failures.append("duplicate_product_keys")
    if household_duplicate_keys:
        failures.append("duplicate_household_keys")
    if unmatched_product_rows:
        failures.append("unmatched_product_foreign_keys")
    if unmatched_household_rows:
        failures.append("unmatched_household_foreign_keys")
    if unknown_members != 1:
        failures.append("expected_exactly_one_unknown_household_member")
    if failures:
        status = "FAIL"

    return {
        "status": status,
        "source_row_count": source_row_count,
        "fact_row_count": fact_rows,
        "product_dimension_row_count": product_rows,
        "household_dimension_row_count": household_rows,
        "distinct_product_keys": len(product_keys),
        "distinct_household_keys": len(household_keys),
        "duplicate_source_row_ids": duplicate_source_ids,
        "duplicate_product_keys": product_duplicate_keys,
        "duplicate_household_keys": household_duplicate_keys,
        "unmatched_product_rows": unmatched_product_rows,
        "unmatched_household_rows": unmatched_household_rows,
        "unknown_household_members": unknown_members,
        "fact_schema_columns": fact_pf.schema_arrow.names,
        "source_sha256": _sha256(transaction_source),
        "fact_sha256": _sha256(fact_path),
        "product_dimension_sha256": _sha256(product_path),
        "household_dimension_sha256": _sha256(household_path),
        "failures": failures,
    }
