"""Discover and validate the integrity and schemas of the raw CSV sources."""

from __future__ import annotations

import argparse
import csv
import hashlib
import itertools
import json
import logging
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

if __package__ in (None, ""):
    # Allow direct execution by file path as well as ``python -m``.
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from src.config import (  # noqa: E402
    DEFAULT_CHUNK_SIZE,
    EXPECTED_COLUMNS,
    PROJECT_ROOT,
    RAW_DATA_DIR,
    VALIDATION_REPORT_DIR,
    VALIDATION_REPORT_NAME,
)

LOGGER = logging.getLogger(__name__)
HASH_CHUNK_SIZE = 1024 * 1024


def _sha256_file(path: Path) -> str:
    """Return a file's SHA-256 digest while reading bounded byte chunks."""
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(HASH_CHUNK_SIZE), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _validate_csv(
    path: Path,
    expected_columns: tuple[str, ...] | None,
    chunk_size: int,
) -> dict[str, Any]:
    """Read the CSV in bounded row batches, validate structure, and inspect its header."""
    result: dict[str, Any] = {
        "header": None,
        "number_of_columns": None,
        "readability_status": "failed",
        "readability_error": None,
        "is_empty": True,
        "schema_validation": {
            "status": "not_applicable" if expected_columns is None else "failed",
            "expected_columns": list(expected_columns) if expected_columns is not None else None,
            "missing_columns": [],
            "unexpected_columns": [],
            "duplicate_columns": [],
            "column_order_matches": None,
        },
    }

    try:
        with path.open(
            "r", encoding="utf-8-sig", errors="strict", newline="", buffering=HASH_CHUNK_SIZE
        ) as source:
            reader = csv.reader(source, strict=True)
            try:
                header = next(reader)
            except StopIteration:
                result["readability_error"] = "CSV file is empty and has no header."
                return result

            result["header"] = header
            result["number_of_columns"] = len(header)

            seen: set[str] = set()
            duplicate_columns: list[str] = []
            for column in header:
                if column in seen and column not in duplicate_columns:
                    duplicate_columns.append(column)
                seen.add(column)

            if expected_columns is not None:
                expected_set = set(expected_columns)
                actual_set = set(header)
                missing = [column for column in expected_columns if column not in actual_set]
                unexpected = [column for column in header if column not in expected_set]
                order_matches = tuple(header) == expected_columns
                schema_status = (
                    "passed"
                    if not missing and not unexpected and not duplicate_columns and order_matches
                    else "failed"
                )
                result["schema_validation"] = {
                    "status": schema_status,
                    "expected_columns": list(expected_columns),
                    "missing_columns": missing,
                    "unexpected_columns": unexpected,
                    "duplicate_columns": duplicate_columns,
                    "column_order_matches": order_matches,
                }
            else:
                result["schema_validation"]["duplicate_columns"] = duplicate_columns

            has_data_records = False
            record_number = 1  # The header is CSV record 1.
            while True:
                batch = list(itertools.islice(reader, chunk_size))
                if not batch:
                    break
                for row in batch:
                    record_number += 1
                    if not row:
                        continue
                    has_data_records = True
                    result["is_empty"] = False
                    if len(row) != len(header):
                        raise csv.Error(
                            f"Record {record_number} has {len(row)} fields; "
                            f"the header has {len(header)}."
                        )

            result["is_empty"] = not has_data_records
            result["readability_status"] = "passed"
            if result["is_empty"]:
                result["readability_error"] = "CSV contains a header but no data records."
    except (OSError, UnicodeError, csv.Error) as error:
        if result["header"] is not None:
            result["is_empty"] = False
        result["readability_error"] = f"{type(error).__name__}: {error}"

    return result


def _file_metadata(
    path: Path,
    raw_data_dir: Path,
    expected_columns: tuple[str, ...] | None,
    chunk_size: int,
) -> dict[str, Any]:
    """Collect metadata, hash the file, and validate CSV readability and schema."""
    relative_path = path.relative_to(raw_data_dir).as_posix()
    record: dict[str, Any] = {
        "file_name": path.name,
        "relative_path": relative_path,
        "file_size_bytes": None,
        "last_modified_utc": None,
        "sha256": None,
        "sha256_after_validation": None,
        "integrity_status": "failed",
        "header": None,
        "number_of_columns": None,
        "readability_status": "not_checked",
        "readability_error": None,
        "is_empty": None,
        "schema_validation": {
            "status": "not_applicable" if expected_columns is None else "not_checked",
            "expected_columns": list(expected_columns) if expected_columns is not None else None,
            "missing_columns": [],
            "unexpected_columns": [],
            "duplicate_columns": [],
            "column_order_matches": None,
        },
    }

    try:
        before = path.stat()
        record["file_size_bytes"] = before.st_size
        record["last_modified_utc"] = datetime.fromtimestamp(
            before.st_mtime, tz=timezone.utc
        ).isoformat()
        record["sha256"] = _sha256_file(path)

        validation = _validate_csv(path, expected_columns, chunk_size)
        record.update(validation)

        after = path.stat()
        record["sha256_after_validation"] = _sha256_file(path)
        unchanged = (
            before.st_size == after.st_size
            and before.st_mtime_ns == after.st_mtime_ns
            and record["sha256"] == record["sha256_after_validation"]
        )
        record["integrity_status"] = "passed" if unchanged else "failed"
        if not unchanged:
            record["readability_error"] = (
                "File metadata or SHA-256 changed while validation was running."
            )
    except OSError as error:
        record["readability_status"] = "failed"
        record["readability_error"] = f"{type(error).__name__}: {error}"

    if record["file_size_bytes"] == 0:
        record["is_empty"] = True
        record["readability_status"] = "failed"
        record["readability_error"] = "CSV file has zero bytes."

    return record


def validate_sources(
    project_root: Path = PROJECT_ROOT,
    raw_data_dir: Path | None = None,
    report_path: Path | None = None,
    chunk_size: int = DEFAULT_CHUNK_SIZE,
) -> dict[str, Any]:
    """Validate all CSV files under the raw directory and write a JSON report."""
    project_root = project_root.resolve()
    default_raw_dir = (
        RAW_DATA_DIR if project_root == PROJECT_ROOT else project_root / "data" / "raw"
    )
    raw_data_dir = (raw_data_dir or default_raw_dir).resolve()
    default_report_dir = (
        VALIDATION_REPORT_DIR
        if project_root == PROJECT_ROOT
        else project_root / "reports" / "validation"
    )
    report_path = (
        report_path
        or default_report_dir / VALIDATION_REPORT_NAME
    ).resolve()
    if chunk_size <= 0:
        raise ValueError("chunk_size must be greater than zero.")

    discovered_paths: list[Path] = []
    discovery_error: str | None = None
    try:
        if raw_data_dir.is_dir():
            discovered_paths = sorted(
                (
                    path
                    for path in raw_data_dir.rglob("*")
                    if path.is_file() and path.suffix.casefold() == ".csv"
                ),
                key=lambda path: path.relative_to(raw_data_dir).as_posix().casefold(),
            )
        else:
            discovery_error = f"Raw data directory does not exist: {raw_data_dir}"
    except OSError as error:
        discovery_error = f"Unable to scan raw data directory: {type(error).__name__}: {error}"

    paths_by_name: dict[str, list[Path]] = {}
    for path in discovered_paths:
        paths_by_name.setdefault(path.name, []).append(path)

    missing_files = [name for name in EXPECTED_COLUMNS if name not in paths_by_name]
    ambiguous_files = {
        name: [
            path.relative_to(raw_data_dir).as_posix()
            for path in paths_by_name[name]
        ]
        for name in EXPECTED_COLUMNS
        if len(paths_by_name.get(name, [])) > 1
    }
    unexpected_files = sorted(
        name for name in paths_by_name if name not in EXPECTED_COLUMNS
    )

    file_records: list[dict[str, Any]] = []
    for path in discovered_paths:
        LOGGER.info("Validating %s", path.relative_to(raw_data_dir).as_posix())
        file_records.append(
            _file_metadata(
                path,
                raw_data_dir,
                EXPECTED_COLUMNS.get(path.name),
                chunk_size,
            )
        )

    expected_file_statuses: dict[str, str] = {}
    for name in EXPECTED_COLUMNS:
        if name in ambiguous_files:
            expected_file_statuses[name] = "ambiguous"
        elif name in missing_files:
            expected_file_statuses[name] = "missing"
        else:
            matched_record = next(
                record for record in file_records if record["file_name"] == name
            )
            expected_file_statuses[name] = (
                "validated"
                if matched_record["integrity_status"] == "passed"
                and matched_record["readability_status"] == "passed"
                and matched_record["is_empty"] is False
                and matched_record["schema_validation"]["status"] == "passed"
                else "invalid"
            )

    invalid_records = [
        record
        for record in file_records
        if record["file_name"] in EXPECTED_COLUMNS
        and (
            record["integrity_status"] != "passed"
            or record["readability_status"] != "passed"
            or record["is_empty"] is True
            or record["schema_validation"]["status"] != "passed"
        )
    ]

    if discovery_error or missing_files or ambiguous_files or invalid_records:
        overall_status = "failed"
    elif unexpected_files:
        overall_status = "passed_with_warnings"
    else:
        overall_status = "passed"

    report: dict[str, Any] = {
        "validation_timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "dataset_root": str(raw_data_dir),
        "project_root": str(project_root),
        "expected_files": list(EXPECTED_COLUMNS),
        "expected_file_statuses": expected_file_statuses,
        "file_metadata": file_records,
        "missing_files": missing_files,
        "ambiguous_files": ambiguous_files,
        "unexpected_files": unexpected_files,
        "discovery_error": discovery_error,
        "overall_status": overall_status,
        "row_counting_performed": False,
    }

    try:
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(
            json.dumps(report, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
    except OSError as error:
        LOGGER.error("Unable to write validation report %s: %s", report_path, error)
        raise

    LOGGER.info("Validation status: %s", overall_status)
    LOGGER.info("JSON report written to %s", report_path)
    report["report_path"] = str(report_path)
    return report


def main(argv: list[str] | None = None) -> int:
    """Run the validator from the command line."""
    parser = argparse.ArgumentParser(
        description="Discover and validate PromoLift X raw CSV sources."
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
        help="Report path; relative paths are resolved from project root.",
    )
    parser.add_argument(
        "--chunk-size",
        type=int,
        default=DEFAULT_CHUNK_SIZE,
        help=f"CSV data records to validate per batch (default: {DEFAULT_CHUNK_SIZE}).",
    )
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    project_root = args.project_root.resolve()
    raw_data_dir = args.raw_data_dir
    if raw_data_dir is not None and not raw_data_dir.is_absolute():
        raw_data_dir = project_root / raw_data_dir
    report_path = args.report
    if report_path is not None and not report_path.is_absolute():
        report_path = project_root / report_path

    try:
        report = validate_sources(
            project_root=project_root,
            raw_data_dir=raw_data_dir,
            report_path=report_path,
            chunk_size=args.chunk_size,
        )
    except (OSError, ValueError) as error:
        LOGGER.error("Source validation could not complete: %s", error)
        return 2

    print(
        json.dumps(
            {
                "overall_status": report["overall_status"],
                "expected_files": len(report["expected_files"]),
                "validated_csv_files": len(report["file_metadata"]),
                "missing_files": report["missing_files"],
                "ambiguous_files": report["ambiguous_files"],
                "unexpected_files": report["unexpected_files"],
                "report_path": report["report_path"],
            },
            indent=2,
        )
    )
    return 0 if report["overall_status"] in {"passed", "passed_with_warnings"} else 1


if __name__ == "__main__":
    raise SystemExit(main())
