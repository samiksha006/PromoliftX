"""Validate source CSV schemas and observed values without modifying source data."""

from __future__ import annotations

import argparse
import csv
import json
import logging
import sys
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pandas as pd

if __package__ in (None, ""):
    # Allow direct execution by file path as well as ``python -m``.
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from src.config import (  # noqa: E402
    DEFAULT_CHUNK_SIZE,
    EXPECTED_COLUMNS,
    PROJECT_ROOT,
    RAW_DATA_DIR,
    VALIDATION_REPORT_DIR,
)

LOGGER = logging.getLogger(__name__)
SCHEMA_REPORT_NAME = "schema_validation_report.json"

# These are the Pandas-inferred dtypes from the first 1,000 rows (or all rows
# when a file contains fewer) in notebooks/01_data_understanding.ipynb.
PROFILED_SAMPLE_DTYPES: dict[str, dict[str, str]] = {
    "campaign_desc.csv": {
        "DESCRIPTION": "object",
        "CAMPAIGN": "int64",
        "START_DAY": "int64",
        "END_DAY": "int64",
    },
    "campaign_table.csv": {
        "DESCRIPTION": "object",
        "household_key": "int64",
        "CAMPAIGN": "int64",
    },
    "causal_data.csv": {
        "PRODUCT_ID": "int64",
        "STORE_ID": "int64",
        "WEEK_NO": "int64",
        "display": "object",
        "mailer": "object",
    },
    "coupon.csv": {
        "COUPON_UPC": "int64",
        "PRODUCT_ID": "int64",
        "CAMPAIGN": "int64",
    },
    "coupon_redempt.csv": {
        "household_key": "int64",
        "DAY": "int64",
        "COUPON_UPC": "int64",
        "CAMPAIGN": "int64",
    },
    "hh_demographic.csv": {
        "classification_1": "object",
        "classification_2": "object",
        "classification_3": "object",
        "HOMEOWNER_DESC": "object",
        "classification_5": "object",
        "classification_4": "object",
        "KID_CATEGORY_DESC": "object",
        "household_key": "int64",
    },
    "product.csv": {
        "PRODUCT_ID": "int64",
        "MANUFACTURER": "int64",
        "DEPARTMENT": "object",
        "BRAND": "object",
        "COMMODITY_DESC": "object",
        "SUB_COMMODITY_DESC": "object",
        "CURR_SIZE_OF_PRODUCT": "object",
    },
    "transaction_data.csv": {
        "household_key": "int64",
        "BASKET_ID": "int64",
        "DAY": "int64",
        "PRODUCT_ID": "int64",
        "QUANTITY": "int64",
        "SALES_VALUE": "float64",
        "STORE_ID": "int64",
        "RETAIL_DISC": "float64",
        "TRANS_TIME": "int64",
        "WEEK_NO": "int64",
        "COUPON_DISC": "float64",
        "COUPON_MATCH_DISC": "float64",
    },
}

# Keep non-empty Pandas-style NA tokens as missing while retaining empty and
# whitespace-only cells so they can be counted separately as blanks.
MISSING_VALUE_TOKENS = {
    "#N/A",
    "#N/A N/A",
    "#NA",
    "-1.#IND",
    "-1.#QNAN",
    "-NaN",
    "-nan",
    "1.#IND",
    "1.#QNAN",
    "<NA>",
    "N/A",
    "NA",
    "NULL",
    "NaN",
    "None",
    "n/a",
    "na",
    "null",
    "nan",
}


def _read_header(path: Path) -> list[str]:
    """Read the original CSV header without changing its spelling or casing."""
    with path.open("r", encoding="utf-8-sig", newline="") as source:
        reader = csv.reader(source, strict=True)
        try:
            return next(reader)
        except StopIteration as error:
            raise ValueError("CSV file is empty and has no header.") from error


def _dtype_for_values(values: pd.Series, has_missing: bool) -> str:
    """Infer a useful chunk dtype from raw cell values without changing them."""
    if values.empty:
        return "empty"

    numeric = pd.to_numeric(values, errors="coerce")
    if numeric.notna().all():
        if pd.api.types.is_integer_dtype(numeric.dtype):
            return "float64" if has_missing else "int64"
        return "float64"
    return "object"


def _invalid_numeric_count(values: pd.Series, expected_dtype: str) -> int:
    """Count values that cannot fit a previously observed numeric dtype."""
    numeric = pd.to_numeric(values, errors="coerce")
    invalid = numeric.isna()
    if expected_dtype == "int64" and not numeric.empty:
        outside_int64 = (numeric < -(2**63)) | (numeric > (2**63 - 1))
        fractional = numeric.mod(1).ne(0)
        invalid = invalid | outside_int64.fillna(False) | fractional.fillna(False)
    return int(invalid.sum())


def _new_column_stats(expected_dtype: str | None) -> dict[str, Any]:
    """Create counters for one expected or unexpected CSV column."""
    return {
        "expected_or_previously_observed_dtype": expected_dtype,
        "actual_observed_dtype": "not_observed",
        "observed_dtype_counts_by_chunk": {},
        "row_count": 0,
        "missing_value_count": 0,
        "missing_value_percentage": 0.0,
        "blank_value_count": 0,
        "blank_value_percentage": 0.0,
        "explicit_missing_token_count": 0,
        "invalid_value_count": 0,
        "invalid_value_percentage": 0.0,
        "invalid_check": "not_applicable",
    }


def _scan_file(
    path: Path,
    file_name: str,
    expected_columns: tuple[str, ...],
    chunk_size: int,
    raw_data_dir: Path,
) -> dict[str, Any]:
    """Validate a CSV header and inspect data one bounded chunk at a time."""
    expected_types = PROFILED_SAMPLE_DTYPES.get(file_name, {})
    record: dict[str, Any] = {
        "file_name": file_name,
        "relative_path": path.relative_to(raw_data_dir).as_posix(),
        "schema_validation": {
            "status": "failed",
            "expected_columns": list(expected_columns),
            "actual_columns": [],
            "missing_columns": [],
            "unexpected_columns": [],
            "duplicate_columns": [],
            "column_order_matches": False,
        },
        "columns": {},
        "data_rows_processed": 0,
        "chunks_processed": 0,
        "readability_status": "not_checked",
        "readability_error": None,
        "file_validation_status": "failed",
        "issues": [],
    }

    try:
        header = _read_header(path)
        expected_set = set(expected_columns)
        actual_set = set(header)
        duplicate_columns = [
            column for column, count in Counter(header).items() if count > 1
        ]
        missing_columns = [
            column for column in expected_columns if column not in actual_set
        ]
        unexpected_columns = [
            column for column in header if column not in expected_set
        ]
        column_order_matches = tuple(header) == expected_columns
        schema_passed = (
            not missing_columns
            and not unexpected_columns
            and not duplicate_columns
            and column_order_matches
        )
        record["schema_validation"] = {
            "status": "passed" if schema_passed else "failed",
            "expected_columns": list(expected_columns),
            "actual_columns": header,
            "missing_columns": missing_columns,
            "unexpected_columns": unexpected_columns,
            "duplicate_columns": duplicate_columns,
            "column_order_matches": column_order_matches,
        }

        column_stats = {
            column: _new_column_stats(expected_types.get(column))
            for column in header
        }
        for column in missing_columns:
            column_stats[column] = _new_column_stats(expected_types.get(column))

        internal_names = [f"__source_column_{index}" for index in range(len(header))]
        column_positions = {column: index for index, column in enumerate(header)}
        expected_names = set(expected_columns)

        LOGGER.info("Starting schema scan for %s", record["relative_path"])
        chunks = pd.read_csv(
            path,
            chunksize=chunk_size,
            keep_default_na=False,
            na_filter=False,
            names=internal_names,
            header=0,
            encoding="utf-8-sig",
            on_bad_lines="error",
        )
        for chunk_number, chunk in enumerate(chunks, start=1):
            row_count = len(chunk)
            record["chunks_processed"] = chunk_number
            record["data_rows_processed"] += row_count
            LOGGER.info(
                "Scanning %s: chunk %d (%d rows; %d total)",
                record["relative_path"],
                chunk_number,
                row_count,
                record["data_rows_processed"],
            )

            for column, position in column_positions.items():
                raw_values = chunk.iloc[:, position]
                expected_dtype = expected_types.get(column)
                is_documented_numeric = expected_dtype in {"int64", "float64"}
                if pd.api.types.is_object_dtype(raw_values.dtype):
                    values = raw_values.astype("string")
                    blank_mask = values.str.strip().eq("")
                    explicit_missing_mask = values.isin(MISSING_VALUE_TOKENS)
                    missing_mask = blank_mask | explicit_missing_mask
                    nonmissing_values = values[~missing_mask].astype(str)
                else:
                    blank_mask = pd.Series(False, index=raw_values.index)
                    explicit_missing_mask = pd.Series(False, index=raw_values.index)
                    missing_mask = blank_mask
                    nonmissing_values = raw_values

                if is_documented_numeric and pd.api.types.is_object_dtype(
                    raw_values.dtype
                ):
                    numeric_values = pd.to_numeric(nonmissing_values, errors="coerce")
                    actual_dtype = (
                        "object"
                        if numeric_values.isna().any()
                        else _dtype_for_values(
                            nonmissing_values,
                            has_missing=bool(missing_mask.any()),
                        )
                    )
                else:
                    actual_dtype = str(raw_values.dtype)
                stats = column_stats[column]
                stats["row_count"] += row_count
                stats["missing_value_count"] += int(missing_mask.sum())
                stats["blank_value_count"] += int(blank_mask.sum())
                stats["explicit_missing_token_count"] += int(
                    explicit_missing_mask.sum()
                )
                if row_count:
                    dtype_counts = stats["observed_dtype_counts_by_chunk"]
                    dtype_counts[actual_dtype] = dtype_counts.get(actual_dtype, 0) + 1

                if is_documented_numeric:
                    stats["invalid_check"] = "numeric_parseability"
                    stats["invalid_value_count"] += _invalid_numeric_count(
                        nonmissing_values, expected_dtype
                    )
                elif expected_dtype is not None:
                    stats["invalid_check"] = "not_applicable_for_documented_type"

        record["readability_status"] = "passed"
        record["columns"] = column_stats
    except (OSError, UnicodeError, csv.Error, pd.errors.ParserError, ValueError) as error:
        record["readability_status"] = "failed"
        record["readability_error"] = f"{type(error).__name__}: {error}"
        record["columns"] = locals().get("column_stats", {})

    failures: list[str] = []
    warnings: list[str] = []
    informational: list[str] = []

    if record["schema_validation"]["status"] != "passed":
        failures.append("CSV header does not match the configured schema.")
    if record["readability_status"] != "passed":
        failures.append(record["readability_error"] or "CSV could not be read.")

    for column, stats in record["columns"].items():
        expected_dtype = stats["expected_or_previously_observed_dtype"]
        dtype_counts = stats["observed_dtype_counts_by_chunk"]
        observed_types = sorted(
            dtype for dtype in dtype_counts if dtype != "empty"
        )
        if observed_types:
            stats["actual_observed_dtype"] = (
                observed_types[0]
                if len(observed_types) == 1
                else f"mixed: {', '.join(observed_types)}"
            )
        elif stats["row_count"]:
            stats["actual_observed_dtype"] = "empty"
        else:
            stats["actual_observed_dtype"] = "not_observed"

        row_count = stats["row_count"]
        if row_count:
            stats["missing_value_percentage"] = round(
                stats["missing_value_count"] * 100.0 / row_count, 6
            )
            stats["blank_value_percentage"] = round(
                stats["blank_value_count"] * 100.0 / row_count, 6
            )
            stats["invalid_value_percentage"] = round(
                stats["invalid_value_count"] * 100.0 / row_count, 6
            )

        if stats["invalid_value_count"]:
            failures.append(
                f"{column}: {stats['invalid_value_count']} value(s) cannot be "
                f"parsed as the previously observed {expected_dtype} type."
            )
        if len(observed_types) > 1:
            warnings.append(
                f"{column}: observed dtype varies across chunks "
                f"({', '.join(observed_types)})."
            )
        if (
            expected_dtype is not None
            and observed_types
            and any(dtype != expected_dtype for dtype in observed_types)
        ):
            warnings.append(
                f"{column}: chunk dtype(s) {', '.join(observed_types)} differ "
                f"from the profiled sample dtype {expected_dtype}."
            )
        if stats["missing_value_count"]:
            informational.append(
                f"{column}: {stats['missing_value_count']} missing value(s), "
                f"including {stats['blank_value_count']} blank value(s)."
            )

    for message in failures:
        record["issues"].append({"severity": "confirmed_failure", "message": message})
    for message in warnings:
        record["issues"].append({"severity": "warning", "message": message})
    for message in informational:
        record["issues"].append(
            {"severity": "informational_observation", "message": message}
        )

    if failures:
        record["file_validation_status"] = "failed"
    elif warnings:
        record["file_validation_status"] = "passed_with_warnings"
    else:
        record["file_validation_status"] = "passed"
    return record


def validate_schemas(
    project_root: Path = PROJECT_ROOT,
    raw_data_dir: Path | None = None,
    report_path: Path | None = None,
    chunk_size: int = DEFAULT_CHUNK_SIZE,
) -> dict[str, Any]:
    """Validate configured CSV schemas and data types and write a JSON report."""
    started_at = time.perf_counter()
    project_root = project_root.resolve()
    default_raw_data_dir = (
        RAW_DATA_DIR if project_root == PROJECT_ROOT else project_root / "data" / "raw"
    )
    raw_data_dir = (raw_data_dir or default_raw_data_dir).resolve()
    default_report_dir = (
        VALIDATION_REPORT_DIR
        if project_root == PROJECT_ROOT
        else project_root / "reports" / "validation"
    )
    report_path = (
        report_path
        or default_report_dir / SCHEMA_REPORT_NAME
    ).resolve()
    if chunk_size <= 0:
        raise ValueError("chunk_size must be greater than zero.")

    paths_by_name: dict[str, list[Path]] = {name: [] for name in EXPECTED_COLUMNS}
    discovery_error: str | None = None
    try:
        if not raw_data_dir.is_dir():
            discovery_error = f"Raw data directory does not exist: {raw_data_dir}"
        else:
            for path in raw_data_dir.rglob("*.csv"):
                if path.is_file() and path.name in paths_by_name:
                    paths_by_name[path.name].append(path)
    except OSError as error:
        discovery_error = (
            f"Unable to locate expected CSV files: {type(error).__name__}: {error}"
        )

    files: list[dict[str, Any]] = []
    for file_name, expected_columns in EXPECTED_COLUMNS.items():
        matches = paths_by_name[file_name]
        if len(matches) != 1:
            message = (
                f"Expected exactly one {file_name}; found {len(matches)} "
                f"under {raw_data_dir}."
            )
            files.append(
                {
                    "file_name": file_name,
                    "relative_path": None,
                    "schema_validation": {
                        "status": "failed",
                        "expected_columns": list(expected_columns),
                        "actual_columns": None,
                        "missing_columns": [],
                        "unexpected_columns": [],
                        "duplicate_columns": [],
                        "column_order_matches": False,
                    },
                    "columns": {
                        column: _new_column_stats(
                            PROFILED_SAMPLE_DTYPES.get(file_name, {}).get(column)
                        )
                        for column in expected_columns
                    },
                    "data_rows_processed": 0,
                    "chunks_processed": 0,
                    "readability_status": "failed",
                    "readability_error": message,
                    "file_validation_status": "failed",
                    "issues": [
                        {"severity": "confirmed_failure", "message": message}
                    ],
                }
            )
            continue

        try:
            files.append(
                _scan_file(
                    matches[0],
                    file_name,
                    expected_columns,
                    chunk_size,
                    raw_data_dir,
                )
            )
        except Exception:
            LOGGER.exception("Unexpected validation error for %s", file_name)
            raise

    confirmed_failures = [
        {"file_name": file["file_name"], **issue}
        for file in files
        for issue in file["issues"]
        if issue["severity"] == "confirmed_failure"
    ]
    warnings = [
        {"file_name": file["file_name"], **issue}
        for file in files
        for issue in file["issues"]
        if issue["severity"] == "warning"
    ]
    informational_observations = [
        {"file_name": file["file_name"], **issue}
        for file in files
        for issue in file["issues"]
        if issue["severity"] == "informational_observation"
    ]

    if discovery_error:
        confirmed_failures.append(
            {"file_name": None, "message": discovery_error}
        )
    if any(file["file_validation_status"] == "failed" for file in files) or discovery_error:
        overall_status = "failed"
    elif warnings:
        overall_status = "passed_with_warnings"
    else:
        overall_status = "passed"

    report: dict[str, Any] = {
        "validation_timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "project_root": str(project_root),
        "dataset_root": str(raw_data_dir),
        "chunk_size_rows": chunk_size,
        "profiled_dtype_source": (
            "notebooks/01_data_understanding.ipynb: Pandas sample_inferred_dtypes "
            "(first 1,000 rows, or all rows when fewer)"
        ),
        "expected_files": list(EXPECTED_COLUMNS),
        "files": files,
        "confirmed_failures": confirmed_failures,
        "warnings": warnings,
        "informational_observations": informational_observations,
        "discovery_error": discovery_error,
        "overall_validation_status": overall_status,
        "execution_time_seconds": round(time.perf_counter() - started_at, 3),
    }

    try:
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(
            json.dumps(report, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
    except OSError:
        LOGGER.exception("Unable to write schema validation report %s", report_path)
        raise

    LOGGER.info(
        "Schema validation status: %s (%.3f seconds)",
        overall_status,
        report["execution_time_seconds"],
    )
    LOGGER.info("JSON report written to %s", report_path)
    report["report_path"] = str(report_path)
    return report


def main(argv: list[str] | None = None) -> int:
    """Run schema validation from the command line."""
    parser = argparse.ArgumentParser(
        description="Validate PromoLift X source CSV schemas and data types."
    )
    parser.add_argument(
        "--project-root",
        type=Path,
        default=PROJECT_ROOT,
        help="Project root (defaults to the root inferred from this module).",
    )
    parser.add_argument(
        "--raw-data-dir",
        type=Path,
        help="Raw data directory; relative paths are resolved from project root.",
    )
    parser.add_argument(
        "--report",
        type=Path,
        help="JSON report path; relative paths are resolved from project root.",
    )
    parser.add_argument(
        "--chunk-size",
        type=int,
        default=DEFAULT_CHUNK_SIZE,
        help=f"Rows per Pandas chunk (default: {DEFAULT_CHUNK_SIZE:,}).",
    )
    arguments = parser.parse_args(argv)
    if arguments.chunk_size <= 0:
        parser.error("--chunk-size must be greater than zero.")

    project_root = arguments.project_root.resolve()
    raw_data_dir = arguments.raw_data_dir
    if raw_data_dir is not None and not raw_data_dir.is_absolute():
        raw_data_dir = project_root / raw_data_dir
    report_path = arguments.report
    if report_path is not None and not report_path.is_absolute():
        report_path = project_root / report_path

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    report = validate_schemas(
        project_root=project_root,
        raw_data_dir=raw_data_dir,
        report_path=report_path,
        chunk_size=arguments.chunk_size,
    )
    return 1 if report["overall_validation_status"] == "failed" else 0


if __name__ == "__main__":
    raise SystemExit(main())
