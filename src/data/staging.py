"""Stream selected verified source CSV files into Parquet staging outputs."""

from __future__ import annotations

import argparse
import csv
import json
import logging
import os
import sys
import tempfile
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.csv as arrow_csv
import pyarrow.parquet as parquet

if __package__ in (None, ""):
    # Allow direct execution by file path as well as ``python -m``.
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from src.config import (  # noqa: E402
    PROJECT_ROOT,
    RAW_DATA_DIR,
)
from src.data.source_validator import _sha256_file, validate_sources  # noqa: E402

LOGGER = logging.getLogger(__name__)

STAGING_FILES = ("transaction_data.csv", "product.csv")
SCHEMA_REPORT_NAME = "schema_validation_report.json"
STAGING_REPORT_NAME = "staging_report.json"
DEFAULT_BLOCK_SIZE_BYTES = 8 * 1024 * 1024
DEFAULT_VERIFY_BATCH_SIZE = 65_536
DEFAULT_COMPRESSION = "zstd"
SOURCE_VALIDATION_CHUNK_SIZE = 250_000
IDENTIFIER_COLUMNS = {"household_key", "BASKET_ID", "PRODUCT_ID", "STORE_ID"}


def _read_header(path: Path) -> list[str]:
    """Return original header names and order from a UTF-8 CSV."""
    with path.open("r", encoding="utf-8-sig", newline="") as source:
        reader = csv.reader(source, strict=True)
        try:
            return next(reader)
        except StopIteration as error:
            raise ValueError(f"CSV file has no header: {path}") from error


def _arrow_type_for_observation(
    column_name: str,
    observed_dtype: str,
) -> tuple[pa.DataType, str | None]:
    """Choose a Parquet type from Module 02's observed type without losing IDs."""
    if column_name == "TRANS_TIME":
        return (
            pa.string(),
            "Stored as text to preserve the original four-digit time representation, "
            "including leading zeros (for example, 0946).",
        )
    if column_name in IDENTIFIER_COLUMNS:
        return (
            pa.string(),
            "Stored as text to preserve the original identifier spelling, "
            "including possible leading zeros.",
        )
    if observed_dtype == "int64":
        return pa.int64(), None
    if observed_dtype == "float64":
        return pa.float64(), None
    if observed_dtype == "object":
        return pa.string(), None
    if observed_dtype.startswith("mixed:"):
        return (
            pa.string(),
            "Stored as text because Module 02 observed multiple chunk dtypes; "
            "this avoids coercing or discarding source values.",
        )
    raise ValueError(
        f"Unsupported or unobserved type {observed_dtype!r} for {column_name!r}."
    )


def _build_arrow_schema(
    columns: list[str],
    column_profiles: dict[str, dict[str, Any]],
    source_sha256: str,
) -> tuple[pa.Schema, dict[str, dict[str, str]]]:
    """Build the Arrow schema from Module 02 and describe any type decisions."""
    fields: list[pa.Field] = []
    type_decisions: dict[str, dict[str, str]] = {}
    for column in columns:
        profile = column_profiles.get(column)
        if profile is None:
            raise ValueError(
                f"Module 02 schema report has no profile for column {column!r}."
            )
        observed_dtype = profile.get("actual_observed_dtype")
        if not isinstance(observed_dtype, str):
            raise ValueError(
                f"Module 02 has no observed type for column {column!r}."
            )
        arrow_type, reason = _arrow_type_for_observation(column, observed_dtype)
        fields.append(pa.field(column, arrow_type))
        type_decisions[column] = {
            "module_02_observed_dtype": observed_dtype,
            "parquet_dtype": str(arrow_type),
        }
        if reason:
            type_decisions[column]["conversion_reason"] = reason

    metadata = {
        b"promoliftx.source_sha256": source_sha256.encode("ascii"),
        b"promoliftx.staging_format_version": b"1",
    }
    return pa.schema(fields, metadata=metadata), type_decisions


def _verify_parquet(
    parquet_path: Path,
    expected_columns: list[str],
    expected_rows: int,
    batch_size_rows: int,
    expected_schema: pa.Schema | None = None,
) -> dict[str, Any]:
    """Read the Parquet metadata and data pages to verify the completed file."""
    parquet_file = parquet.ParquetFile(parquet_path)
    actual_columns = parquet_file.schema_arrow.names
    metadata_rows = parquet_file.metadata.num_rows
    if actual_columns != expected_columns:
        raise ValueError(
            f"Parquet columns do not match the CSV header. "
            f"Expected {expected_columns!r}, found {actual_columns!r}."
        )
    if (
        expected_schema is not None
        and parquet_file.schema_arrow.remove_metadata()
        != expected_schema.remove_metadata()
    ):
        raise ValueError(
            "Parquet field types do not match the schema derived from Module 02."
        )
    if metadata_rows != expected_rows:
        raise ValueError(
            f"Parquet metadata row count mismatch: expected {expected_rows}, "
            f"found {metadata_rows}."
        )

    rows_read = 0
    for batch in parquet_file.iter_batches(batch_size=batch_size_rows):
        rows_read += batch.num_rows
    if rows_read != expected_rows:
        raise ValueError(
            f"Parquet data read row count mismatch: expected {expected_rows}, "
            f"read {rows_read}."
        )

    compression = sorted(
        {
            parquet_file.metadata.row_group(group_index)
            .column(column_index)
            .compression
            for group_index in range(parquet_file.metadata.num_row_groups)
            for column_index in range(
                parquet_file.metadata.row_group(group_index).num_columns
            )
        }
    )
    return {
        "row_count": rows_read,
        "column_names": actual_columns,
        "compression_observed": compression,
        "parquet_schema": str(parquet_file.schema_arrow),
    }


def _convert_to_temporary_parquet(
    source_path: Path,
    output_path: Path,
    columns: list[str],
    column_profiles: dict[str, dict[str, Any]],
    source_sha256: str,
    expected_rows: int,
    block_size_bytes: int,
    compression: str | None,
) -> tuple[Path, dict[str, Any]]:
    """Stream a CSV into a temporary Parquet file and verify it before promotion."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    schema, type_decisions = _build_arrow_schema(
        columns, column_profiles, source_sha256
    )
    temporary_path = output_path.with_name(
        f".{output_path.name}.{uuid.uuid4().hex}.tmp.parquet"
    )

    try:
        read_options = arrow_csv.ReadOptions(
            block_size=block_size_bytes,
            use_threads=False,
            encoding="utf8",
        )
        convert_options = arrow_csv.ConvertOptions(
            column_types={field.name: field.type for field in schema},
            null_values=[""],
            strings_can_be_null=False,
        )
        reader = arrow_csv.open_csv(
            source_path,
            read_options=read_options,
            convert_options=convert_options,
        )
        if reader.schema.names != columns:
            raise ValueError(
                f"CSV columns changed during staging. Expected {columns!r}, "
                f"found {reader.schema.names!r}."
            )

        rows_written = 0
        with parquet.ParquetWriter(
            temporary_path,
            schema,
            compression=compression,
            use_dictionary=True,
        ) as writer:
            for batch_number, batch in enumerate(reader, start=1):
                if batch.schema.names != columns:
                    raise ValueError(
                        f"CSV batch {batch_number} has unexpected column names."
                    )
                table = pa.Table.from_batches([batch])
                writer.write_table(table, row_group_size=batch.num_rows)
                rows_written += batch.num_rows
                LOGGER.info(
                    "Staging %s: batch %d (%d rows; %d total)",
                    source_path.name,
                    batch_number,
                    batch.num_rows,
                    rows_written,
                )

        if rows_written != expected_rows:
            raise ValueError(
                f"Source row count mismatch for {source_path.name}: Module 02 "
                f"reported {expected_rows}, PyArrow read {rows_written}."
            )
        verified = _verify_parquet(
            temporary_path,
            expected_columns=columns,
            expected_rows=expected_rows,
            batch_size_rows=DEFAULT_VERIFY_BATCH_SIZE,
            expected_schema=schema,
        )
        verified["rows_written"] = rows_written
        verified["type_decisions"] = type_decisions
        return temporary_path, verified
    except Exception:
        LOGGER.exception("Conversion failed for %s", source_path)
        temporary_path.unlink(missing_ok=True)
        raise


def _load_schema_profiles(
    schema_report_path: Path,
) -> dict[str, dict[str, dict[str, Any]]]:
    """Load selected file profiles from the Module 02 report."""
    if not schema_report_path.is_file():
        raise FileNotFoundError(
            f"Module 02 schema report does not exist: {schema_report_path}"
        )
    report = json.loads(schema_report_path.read_text(encoding="utf-8"))
    if report.get("overall_validation_status") not in {"passed", "passed_with_warnings"}:
        raise ValueError(
            "Module 02 schema validation did not pass; refusing to stage."
        )
    return {
        record["file_name"]: record.get("columns", {})
        for record in report.get("files", [])
        if record.get("file_name") in STAGING_FILES
        and record.get("file_validation_status") == "passed"
        and record.get("schema_validation", {}).get("status") == "passed"
    }


def _resolve_validated_sources(
    raw_data_dir: Path,
    source_validation: dict[str, Any],
) -> dict[str, dict[str, Any]]:
    """Resolve the selected source CSVs from Module 01's validated inventory."""
    if source_validation.get("overall_status") != "passed":
        raise ValueError(
            "Module 01 source validation did not pass; staging was stopped."
        )

    records = {
        record.get("file_name"): record
        for record in source_validation.get("file_metadata", [])
        if record.get("file_name") in STAGING_FILES
    }
    selected: dict[str, dict[str, Any]] = {}
    for name in STAGING_FILES:
        record = records.get(name)
        if record is None:
            raise ValueError(f"Module 01 did not validate required source {name}.")
        if (
            record.get("integrity_status") != "passed"
            or record.get("readability_status") != "passed"
            or record.get("schema_validation", {}).get("status") != "passed"
            or record.get("is_empty") is not False
        ):
            raise ValueError(
                f"Module 01 reported a source validation or integrity issue for {name}."
            )
        source_path = (raw_data_dir / record["relative_path"]).resolve()
        if not source_path.is_relative_to(raw_data_dir.resolve()):
            raise ValueError(f"Validated source path escaped data/raw: {source_path}")
        if not source_path.is_file():
            raise FileNotFoundError(f"Validated source file is missing: {source_path}")
        selected[name] = {**record, "resolved_path": source_path}
    return selected


def _stage_one_file(
    file_name: str,
    source_record: dict[str, Any],
    column_profiles: dict[str, dict[str, Any]],
    output_dir: Path,
    block_size_bytes: int,
    compression: str | None,
    overwrite_existing: bool,
) -> dict[str, Any]:
    """Convert or safely reuse one verified source file."""
    started_at = time.perf_counter()
    source_path: Path = source_record["resolved_path"]
    output_path = output_dir / f"{Path(file_name).stem}.parquet"
    expected_columns = source_record["header"]
    if not column_profiles or not expected_columns:
        raise ValueError(f"Module 02 has no usable schema profile for {file_name}.")
    column_row_counts = {
        int(profile.get("row_count", -1)) for profile in column_profiles.values()
    }
    if len(column_row_counts) != 1 or next(iter(column_row_counts)) < 0:
        raise ValueError(
            f"Module 02 column row counts disagree for {file_name}; refusing to stage."
        )
    expected_rows = next(iter(column_row_counts))
    if list(column_profiles) != expected_columns:
        raise ValueError(
            f"Module 02 column order does not match Module 01 for {file_name}."
        )

    source_sha256 = source_record["sha256"]
    current_sha256 = _sha256_file(source_path)
    if current_sha256 != source_sha256:
        raise ValueError(
            f"Source changed after Module 01 validation: {source_path}"
        )
    expected_schema, type_decisions = _build_arrow_schema(
        expected_columns, column_profiles, source_sha256
    )

    if output_path.exists() and not overwrite_existing:
        existing_metadata = parquet.ParquetFile(output_path).metadata.metadata or {}
        existing_hash = existing_metadata.get(b"promoliftx.source_sha256", b"").decode(
            "ascii", errors="replace"
        )
        verified = _verify_parquet(
            output_path,
            expected_columns,
            expected_rows,
            DEFAULT_VERIFY_BATCH_SIZE,
            expected_schema=expected_schema,
        )
        if existing_hash != source_sha256:
            raise FileExistsError(
                f"Staging output already exists and is not verified for the current "
                f"source: {output_path}. Use --overwrite-existing to replace it."
            )
        return {
            "file_name": file_name,
            "source_path": str(source_path),
            "output_path": str(output_path),
            "source_size_bytes": source_record["file_size_bytes"],
            "staged_size_bytes": output_path.stat().st_size,
            "source_row_count": expected_rows,
            "staged_row_count": verified["row_count"],
            "source_column_names": expected_columns,
            "staged_column_names": verified["column_names"],
            "schema_matches": True,
            "compression_requested": compression or "none",
            "compression_observed": verified["compression_observed"],
            "type_decisions": type_decisions,
            "conversion_status": "reused",
            "processing_time_seconds": round(time.perf_counter() - started_at, 3),
            "errors": [],
            "warnings": [],
        }

    temporary_path: Path | None = None
    try:
        temporary_path, verified = _convert_to_temporary_parquet(
            source_path=source_path,
            output_path=output_path,
            columns=expected_columns,
            column_profiles=column_profiles,
            source_sha256=source_sha256,
            expected_rows=expected_rows,
            block_size_bytes=block_size_bytes,
            compression=compression,
        )
        after_sha256 = _sha256_file(source_path)
        if after_sha256 != source_sha256:
            raise ValueError(
                f"Source integrity changed during conversion: {source_path}"
            )

        if overwrite_existing:
            os.replace(temporary_path, output_path)
        else:
            temporary_path.rename(output_path)
        temporary_path = None

        return {
            "file_name": file_name,
            "source_path": str(source_path),
            "output_path": str(output_path),
            "source_size_bytes": source_record["file_size_bytes"],
            "staged_size_bytes": output_path.stat().st_size,
            "source_row_count": expected_rows,
            "staged_row_count": verified["row_count"],
            "source_column_names": expected_columns,
            "staged_column_names": verified["column_names"],
            "schema_matches": True,
            "compression_requested": compression or "none",
            "compression_observed": verified["compression_observed"],
            "type_decisions": verified["type_decisions"],
            "conversion_status": "converted",
            "processing_time_seconds": round(time.perf_counter() - started_at, 3),
            "errors": [],
            "warnings": [
                f"{column}: {decision['conversion_reason']}"
                for column, decision in verified["type_decisions"].items()
                if "conversion_reason" in decision
            ],
        }
    except Exception:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)
        raise


def run_staging(
    project_root: Path = PROJECT_ROOT,
    raw_data_dir: Path | None = None,
    staged_data_dir: Path | None = None,
    report_path: Path | None = None,
    schema_report_path: Path | None = None,
    block_size_bytes: int = DEFAULT_BLOCK_SIZE_BYTES,
    compression: str = DEFAULT_COMPRESSION,
    overwrite_existing: bool = False,
) -> dict[str, Any]:
    """Validate sources, then stage the initial two source files."""
    started_at = time.perf_counter()
    project_root = project_root.resolve()
    default_raw_data_dir = (
        RAW_DATA_DIR if project_root == PROJECT_ROOT else project_root / "data" / "raw"
    )
    raw_data_dir = (raw_data_dir or default_raw_data_dir).resolve()
    staged_data_dir = (staged_data_dir or project_root / "data" / "staged").resolve()
    report_path = (
        report_path
        or project_root / "reports" / "staging" / STAGING_REPORT_NAME
    ).resolve()
    schema_report_path = (
        schema_report_path
        or project_root / "reports" / "validation" / SCHEMA_REPORT_NAME
    ).resolve()
    if block_size_bytes <= 0:
        raise ValueError("block_size_bytes must be greater than zero.")
    if compression not in {"zstd", "snappy", "gzip", "brotli", "lz4", "none"}:
        raise ValueError(f"Unsupported Parquet compression: {compression}")
    parquet_compression = None if compression == "none" else compression

    report: dict[str, Any] = {
        "run_timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "project_root": str(project_root),
        "source_directory": str(raw_data_dir),
        "output_directory": str(staged_data_dir),
        "schema_report_path": str(schema_report_path),
        "pyarrow_version": pa.__version__,
        "block_size_bytes": block_size_bytes,
        "compression_requested": compression,
        "overwrite_existing": overwrite_existing,
        "files": [],
        "errors": [],
        "warnings": [],
        "raw_integrity_status": "not_checked",
        "overall_status": "failed",
    }

    try:
        with tempfile.TemporaryDirectory(prefix="promoliftx-source-validation-") as temp_dir:
            validation = validate_sources(
                project_root=project_root,
                raw_data_dir=raw_data_dir,
                report_path=Path(temp_dir) / "source_validation_report.json",
                chunk_size=SOURCE_VALIDATION_CHUNK_SIZE,
            )
        report["source_validation_status"] = validation["overall_status"]
        if validation["overall_status"] != "passed":
            raise ValueError(
                "Module 01 source validation failed or reported warnings; "
                "staging was stopped."
            )

        sources = _resolve_validated_sources(raw_data_dir, validation)
        profiles = _load_schema_profiles(schema_report_path)
        missing_profiles = [name for name in STAGING_FILES if name not in profiles]
        if missing_profiles:
            raise ValueError(
                "Module 02 has no passing type profile for: "
                + ", ".join(missing_profiles)
            )

        LOGGER.info(
            "Source validation passed. Staging %s with PyArrow %s.",
            ", ".join(STAGING_FILES),
            pa.__version__,
        )
        staged_data_dir.mkdir(parents=True, exist_ok=True)
        for file_name in STAGING_FILES:
            LOGGER.info("Starting staging for %s", file_name)
            try:
                file_result = _stage_one_file(
                    file_name=file_name,
                    source_record=sources[file_name],
                    column_profiles=profiles[file_name],
                    output_dir=staged_data_dir,
                    block_size_bytes=block_size_bytes,
                    compression=parquet_compression,
                    overwrite_existing=overwrite_existing,
                )
                report["files"].append(file_result)
                report["warnings"].extend(
                    {
                        "file_name": file_result["file_name"],
                        "message": warning,
                    }
                    for warning in file_result["warnings"]
                )
            except Exception as error:
                LOGGER.exception("Staging stopped for %s", file_name)
                report["files"].append(
                    {
                        "file_name": file_name,
                        "source_path": str(sources[file_name]["resolved_path"]),
                        "output_path": str(
                            staged_data_dir / f"{Path(file_name).stem}.parquet"
                        ),
                        "conversion_status": "failed",
                        "errors": [f"{type(error).__name__}: {error}"],
                        "processing_time_seconds": None,
                    }
                )
                raise

        report["raw_integrity_status"] = "passed"
        for name in STAGING_FILES:
            record = sources[name]
            source_path = record["resolved_path"]
            unchanged = (
                source_path.stat().st_size == record["file_size_bytes"]
                and _sha256_file(source_path) == record["sha256"]
            )
            if not unchanged:
                report["raw_integrity_status"] = "failed"
                raise ValueError(f"Raw source integrity changed during staging: {name}")

        report["overall_status"] = "passed"
    except Exception as error:
        LOGGER.exception("Staging run failed")
        report["errors"].append(f"{type(error).__name__}: {error}")
        if report["raw_integrity_status"] == "not_checked":
            report["raw_integrity_status"] = "not_verified"

    report["total_processing_time_seconds"] = round(
        time.perf_counter() - started_at, 3
    )
    try:
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(
            json.dumps(report, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
    except OSError:
        LOGGER.exception("Unable to write staging report %s", report_path)
        raise

    LOGGER.info(
        "Staging status: %s (%.3f seconds); report: %s",
        report["overall_status"],
        report["total_processing_time_seconds"],
        report_path,
    )
    report["report_path"] = str(report_path)
    return report


def main(argv: list[str] | None = None) -> int:
    """Run the staging pipeline from the command line."""
    parser = argparse.ArgumentParser(
        description="Stage transaction_data.csv and product.csv as Parquet."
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
        "--staged-data-dir",
        type=Path,
        help="Staging output directory; relative paths are resolved from project root.",
    )
    parser.add_argument(
        "--report",
        type=Path,
        help="JSON report path; relative paths are resolved from project root.",
    )
    parser.add_argument(
        "--block-size-bytes",
        type=int,
        default=DEFAULT_BLOCK_SIZE_BYTES,
        help="PyArrow CSV streaming block size (default: 8 MiB).",
    )
    parser.add_argument(
        "--compression",
        choices=("zstd", "snappy", "gzip", "brotli", "lz4", "none"),
        default=DEFAULT_COMPRESSION,
        help="Parquet compression codec (default: zstd).",
    )
    parser.add_argument(
        "--overwrite-existing",
        action="store_true",
        help="Replace existing outputs only after new outputs pass verification.",
    )
    args = parser.parse_args(argv)
    if args.block_size_bytes <= 0:
        parser.error("--block-size-bytes must be greater than zero.")

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    project_root = args.project_root.resolve()

    def resolve_option(path: Path | None) -> Path | None:
        if path is not None and not path.is_absolute():
            return project_root / path
        return path

    report = run_staging(
        project_root=project_root,
        raw_data_dir=resolve_option(args.raw_data_dir),
        staged_data_dir=resolve_option(args.staged_data_dir),
        report_path=resolve_option(args.report),
        block_size_bytes=args.block_size_bytes,
        compression=args.compression,
        overwrite_existing=args.overwrite_existing,
    )
    print(
        json.dumps(
            {
                "overall_status": report["overall_status"],
                "files": [
                    {
                        "file_name": record["file_name"],
                        "conversion_status": record["conversion_status"],
                        "source_row_count": record.get("source_row_count"),
                        "staged_row_count": record.get("staged_row_count"),
                        "staged_size_bytes": record.get("staged_size_bytes"),
                    }
                    for record in report["files"]
                ],
                "total_processing_time_seconds": report[
                    "total_processing_time_seconds"
                ],
                "report_path": report["report_path"],
                "errors": report["errors"],
            },
            indent=2,
        )
    )
    return 0 if report["overall_status"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
