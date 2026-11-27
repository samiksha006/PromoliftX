from __future__ import annotations

import csv
import hashlib
import os
import uuid
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq


PRODUCT_COLUMNS = (
    "PRODUCT_ID", "MANUFACTURER", "DEPARTMENT", "BRAND",
    "COMMODITY_DESC", "SUB_COMMODITY_DESC", "CURR_SIZE_OF_PRODUCT",
)
HOUSEHOLD_COLUMNS = (
    "classification_1", "classification_2", "classification_3", "HOMEOWNER_DESC",
    "classification_5", "classification_4", "KID_CATEGORY_DESC", "household_key",
)
UNKNOWN_HOUSEHOLD_KEY = "__UNKNOWN__"


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _text(value: str) -> str | None:
    return None if value == "" else value


def _build_product_schema(source_sha256: str, optional_columns: tuple[str, ...]) -> pa.Schema:
    fields = [pa.field("PRODUCT_ID", pa.string(), nullable=False)]
    for name in optional_columns:
        if name == "MANUFACTURER":
            fields.append(pa.field(name, pa.string(), nullable=True))
        else:
            fields.append(pa.field(name, pa.string(), nullable=True))
    return pa.schema(fields, metadata={
        "promoliftx.source_sha256": source_sha256,
        "promoliftx.key_strategy": "natural-product-id",
        "promoliftx.module": "05",
    })


def build_dim_product(source: str | Path, output: str | Path, *, chunk_size: int = 100_000) -> dict:
    source = Path(source).resolve()
    target = Path(output).resolve()
    if not source.is_file():
        raise FileNotFoundError(source)
    if target.exists():
        raise FileExistsError(f"Refusing to overwrite existing product dimension: {target}")
    target.parent.mkdir(parents=True, exist_ok=True)
    source_hash = _sha256(source)
    temp_path = target.with_name(f".{target.name}.{uuid.uuid4().hex}.tmp.parquet")
    row_count = 0
    seen: set[str] = set()

    try:
        with source.open("r", encoding="utf-8-sig", errors="strict", newline="") as f:
            reader = csv.DictReader(f, strict=True)
            header = tuple(reader.fieldnames or ())
            if header[:7] != PRODUCT_COLUMNS:
                raise ValueError(f"Unexpected product header: {header}")
            optional = tuple(name for name in header if name not in PRODUCT_COLUMNS)
            allowed_extra = {"UPC"}
            if set(optional) - allowed_extra:
                raise ValueError(f"Unsupported product columns: {set(optional) - allowed_extra}")
            schema = _build_product_schema(source_hash, tuple(name for name in header if name != "PRODUCT_ID"))
            with pq.ParquetWriter(temp_path, schema, compression="zstd", use_dictionary=True) as writer:
                arrays: dict[str, list] = {name: [] for name in header}
                for ordinal, row in enumerate(reader, start=1):
                    product_id = row["PRODUCT_ID"]
                    if product_id == "":
                        raise ValueError(f"Missing PRODUCT_ID at source ordinal {ordinal}")
                    if product_id in seen:
                        raise ValueError(f"Duplicate PRODUCT_ID in product dimension: {product_id}")
                    seen.add(product_id)
                    for name in header:
                        arrays[name].append(_text(row[name]) if name != "MANUFACTURER" else _text(row[name]))
                    row_count += 1
                    if row_count % chunk_size == 0:
                        writer.write_table(pa.Table.from_pydict(arrays, schema=schema))
                        arrays = {name: [] for name in header}
                if arrays[header[0]]:
                    writer.write_table(pa.Table.from_pydict(arrays, schema=schema))

        pf = pq.ParquetFile(temp_path)
        metadata_rows = pf.metadata.num_rows
        pf.close()
        if metadata_rows != row_count:
            raise ValueError("Product dimension metadata row count mismatch")
        os.replace(temp_path, target)
    except Exception:
        temp_path.unlink(missing_ok=True)
        raise

    return {
        "source_path": str(source), "source_sha256": source_hash,
        "output_path": str(target), "row_count": row_count,
        "business_key": "PRODUCT_ID", "distinct_business_keys": len(seen),
        "schema_columns": list(header),
    }


def _household_schema(source_sha256: str) -> pa.Schema:
    fields = [pa.field(name, pa.string(), nullable=True) for name in HOUSEHOLD_COLUMNS]
    fields.append(pa.field("is_unknown_member", pa.bool_(), nullable=False))
    fields.sort(key=lambda f: 0 if f.name == "household_key" else 1)
    return pa.schema(fields, metadata={
        "promoliftx.source_sha256": source_sha256,
        "promoliftx.key_strategy": "natural-household-key-plus-unknown-member",
        "promoliftx.module": "05",
    })


def build_dim_household(source: str | Path, output: str | Path, *, chunk_size: int = 100_000) -> dict:
    source = Path(source).resolve()
    target = Path(output).resolve()
    if not source.is_file():
        raise FileNotFoundError(source)
    if target.exists():
        raise FileExistsError(f"Refusing to overwrite existing household dimension: {target}")
    target.parent.mkdir(parents=True, exist_ok=True)
    source_hash = _sha256(source)
    temp_path = target.with_name(f".{target.name}.{uuid.uuid4().hex}.tmp.parquet")
    row_count = 0
    seen: set[str] = set()

    try:
        with source.open("r", encoding="utf-8-sig", errors="strict", newline="") as f:
            reader = csv.DictReader(f, strict=True)
            if tuple(reader.fieldnames or ()) != HOUSEHOLD_COLUMNS:
                raise ValueError(f"Unexpected household header: {reader.fieldnames}")
            schema = _household_schema(source_hash)
            output_names = [field.name for field in schema]
            arrays: dict[str, list] = {name: [] for name in output_names}
            for ordinal, row in enumerate(reader, start=1):
                household_key = row["household_key"]
                if household_key == "":
                    raise ValueError(f"Missing household_key at source ordinal {ordinal}")
                if household_key in seen:
                    raise ValueError(f"Duplicate household_key in household dimension: {household_key}")
                seen.add(household_key)
                for name in HOUSEHOLD_COLUMNS:
                    arrays[name].append(_text(row[name]))
                arrays["is_unknown_member"].append(False)
                row_count += 1
            # Explicit unknown member has no fabricated demographic attributes.
            for name in HOUSEHOLD_COLUMNS:
                arrays[name].append(None)
            arrays["household_key"][-1] = UNKNOWN_HOUSEHOLD_KEY
            arrays["is_unknown_member"].append(True)
            row_count += 1

            table = pa.Table.from_pydict(arrays, schema=schema)
            with pq.ParquetWriter(temp_path, schema, compression="zstd", use_dictionary=True) as writer:
                writer.write_table(table)

        pf = pq.ParquetFile(temp_path)
        metadata_rows = pf.metadata.num_rows
        pf.close()
        if metadata_rows != row_count:
            raise ValueError("Household dimension metadata row count mismatch")
        os.replace(temp_path, target)
    except Exception:
        temp_path.unlink(missing_ok=True)
        raise

    return {
        "source_path": str(source), "source_sha256": source_hash,
        "output_path": str(target), "row_count": row_count,
        "source_household_count": len(seen),
        "business_key": "household_key",
        "unknown_member_key": UNKNOWN_HOUSEHOLD_KEY,
    }
