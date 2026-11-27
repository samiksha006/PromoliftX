from __future__ import annotations

import csv
import hashlib
import json
import os
import tempfile
import uuid
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Iterator

import pyarrow as pa
import pyarrow.csv as arrow_csv
import pyarrow.parquet as pq


FACT_COLUMNS = (
    "source_row_id", "household_key", "household_dim_key", "BASKET_ID", "DAY",
    "PRODUCT_ID", "QUANTITY", "SALES_VALUE", "STORE_ID", "RETAIL_DISC",
    "TRANS_TIME", "WEEK_NO", "COUPON_DISC", "COUPON_MATCH_DISC",
)
SOURCE_COLUMNS = (
    "household_key", "BASKET_ID", "DAY", "PRODUCT_ID", "QUANTITY", "SALES_VALUE",
    "STORE_ID", "RETAIL_DISC", "TRANS_TIME", "WEEK_NO", "COUPON_DISC",
    "COUPON_MATCH_DISC",
)
DECIMAL_TYPE = pa.decimal128(38, 24)
UNKNOWN_HOUSEHOLD_KEY = "__UNKNOWN__"


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _text(value: str) -> str | None:
    return None if value == "" else value


def _int(value: str, column: str, ordinal: int) -> int:
    try:
        result = int(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"Invalid integer in {column} at source ordinal {ordinal}: {value!r}") from exc
    return result


def _decimal(value: str, column: str, ordinal: int) -> Decimal | None:
    if value == "":
        return None
    try:
        result = Decimal(value)
    except InvalidOperation as exc:
        raise ValueError(f"Invalid decimal in {column} at source ordinal {ordinal}: {value!r}") from exc
    if not result.is_finite():
        raise ValueError(f"Non-finite decimal in {column} at source ordinal {ordinal}: {value!r}")
    return result


def fact_schema(source_sha256: str) -> pa.Schema:
    fields = [
        pa.field("source_row_id", pa.string(), nullable=False),
        pa.field("household_key", pa.string(), nullable=True),
        pa.field("household_dim_key", pa.string(), nullable=False),
        pa.field("BASKET_ID", pa.string(), nullable=True),
        pa.field("DAY", pa.int64(), nullable=True),
        pa.field("PRODUCT_ID", pa.string(), nullable=True),
        pa.field("QUANTITY", pa.int64(), nullable=True),
        pa.field("SALES_VALUE", DECIMAL_TYPE, nullable=True),
        pa.field("STORE_ID", pa.string(), nullable=True),
        pa.field("RETAIL_DISC", DECIMAL_TYPE, nullable=True),
        pa.field("TRANS_TIME", pa.string(), nullable=True),
        pa.field("WEEK_NO", pa.int64(), nullable=True),
        pa.field("COUPON_DISC", DECIMAL_TYPE, nullable=True),
        pa.field("COUPON_MATCH_DISC", DECIMAL_TYPE, nullable=True),
    ]
    return pa.schema(fields, metadata={
        "promoliftx.source_sha256": source_sha256,
        "promoliftx.source_row_id_format": "txn_srcrow_<10-digit-ordinal>",
        "promoliftx.module": "05",
    })


def _chunks(reader: csv.DictReader, chunk_size: int) -> Iterator[list[dict[str, str]]]:
    chunk: list[dict[str, str]] = []
    for row in reader:
        chunk.append(row)
        if len(chunk) >= chunk_size:
            yield chunk
            chunk = []
    if chunk:
        yield chunk


def build_fact(
    transaction_source: str | Path,
    output_path: str | Path,
    *,
    household_keys: set[str] | None = None,
    chunk_size: int = 100_000,
) -> dict:
    source = Path(transaction_source).resolve()
    target = Path(output_path).resolve()
    if chunk_size < 1:
        raise ValueError("chunk_size must be positive")
    if not source.is_file():
        raise FileNotFoundError(source)
    if target.exists():
        raise FileExistsError(f"Refusing to overwrite existing fact output: {target}")
    target.parent.mkdir(parents=True, exist_ok=True)

    source_hash = _sha256(source)
    temp_path = target.with_name(f".{target.name}.{uuid.uuid4().hex}.tmp.parquet")
    row_count = 0
    unmatched_households = 0
    try:
        with source.open("r", encoding="utf-8-sig", errors="strict", newline="") as f:
            reader = csv.DictReader(f, strict=True)
            if tuple(reader.fieldnames or ()) != SOURCE_COLUMNS:
                raise ValueError(f"Unexpected transaction header: {reader.fieldnames}")
            schema = fact_schema(source_hash)
            with pq.ParquetWriter(temp_path, schema, compression="zstd", use_dictionary=True) as writer:
                for chunk in _chunks(reader, chunk_size):
                    arrays: dict[str, list] = {name: [] for name in FACT_COLUMNS}
                    for row in chunk:
                        ordinal = row_count + 1
                        household = _text(row["household_key"])
                        dim_key = household if household_keys is None or household in household_keys else UNKNOWN_HOUSEHOLD_KEY
                        if household_keys is not None and dim_key == UNKNOWN_HOUSEHOLD_KEY:
                            unmatched_households += 1
                        arrays["source_row_id"].append(f"txn_srcrow_{ordinal:010d}")
                        arrays["household_key"].append(household)
                        arrays["household_dim_key"].append(dim_key if dim_key is not None else UNKNOWN_HOUSEHOLD_KEY)
                        arrays["BASKET_ID"].append(_text(row["BASKET_ID"]))
                        arrays["DAY"].append(_int(row["DAY"], "DAY", ordinal) if row["DAY"] != "" else None)
                        arrays["PRODUCT_ID"].append(_text(row["PRODUCT_ID"]))
                        arrays["QUANTITY"].append(_int(row["QUANTITY"], "QUANTITY", ordinal) if row["QUANTITY"] != "" else None)
                        arrays["SALES_VALUE"].append(_decimal(row["SALES_VALUE"], "SALES_VALUE", ordinal))
                        arrays["STORE_ID"].append(_text(row["STORE_ID"]))
                        arrays["RETAIL_DISC"].append(_decimal(row["RETAIL_DISC"], "RETAIL_DISC", ordinal))
                        arrays["TRANS_TIME"].append(_text(row["TRANS_TIME"]))
                        arrays["WEEK_NO"].append(_int(row["WEEK_NO"], "WEEK_NO", ordinal) if row["WEEK_NO"] != "" else None)
                        arrays["COUPON_DISC"].append(_decimal(row["COUPON_DISC"], "COUPON_DISC", ordinal))
                        arrays["COUPON_MATCH_DISC"].append(_decimal(row["COUPON_MATCH_DISC"], "COUPON_MATCH_DISC", ordinal))
                        row_count += 1
                    table = pa.Table.from_pydict(arrays, schema=schema)
                    writer.write_table(table)

        pf = pq.ParquetFile(temp_path)
        metadata_rows = pf.metadata.num_rows
        pf.close()
        if metadata_rows != row_count:
            raise ValueError("Fact metadata row count mismatch")
        if pq.read_schema(temp_path).names != list(FACT_COLUMNS):
            raise ValueError("Fact output schema mismatch")

        os.replace(temp_path, target)
    except Exception:
        temp_path.unlink(missing_ok=True)
        raise

    return {
        "source_path": str(source), "source_sha256": source_hash,
        "output_path": str(target), "row_count": row_count,
        "unmatched_household_rows": unmatched_households,
        "technical_identifier_format": "txn_srcrow_<10-digit-ordinal>",
        "source_row_ordinal_convention": "1-based data row; header excluded",
    }
