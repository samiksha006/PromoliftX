"""Controlled, snapshot-based orchestration for Module 04 transaction scans."""

from __future__ import annotations

import csv
import hashlib
import json
import os
import shutil
import stat
import tempfile
import time
import uuid
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Sequence

from src.data.duplicate_scanner import DuplicateScanStats, scan_csv


TRANSACTION_HEADER = (
    "household_key",
    "BASKET_ID",
    "DAY",
    "PRODUCT_ID",
    "QUANTITY",
    "SALES_VALUE",
    "STORE_ID",
    "RETAIL_DISC",
    "TRANS_TIME",
    "WEEK_NO",
    "COUPON_DISC",
    "COUPON_MATCH_DISC",
)

CANDIDATE_SCANS: tuple[tuple[str, tuple[str, ...]], ...] = (
    (
        "transaction_key_household_basket_product",
        ("household_key", "BASKET_ID", "PRODUCT_ID"),
    ),
    (
        "transaction_key_basket_product_store",
        ("BASKET_ID", "PRODUCT_ID", "STORE_ID"),
    ),
    ("transaction_key_household_basket", ("household_key", "BASKET_ID")),
    (
        "transaction_key_context_product",
        (
            "household_key",
            "BASKET_ID",
            "DAY",
            "STORE_ID",
            "TRANS_TIME",
            "PRODUCT_ID",
        ),
    ),
)


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while chunk := stream.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def _load_baseline(source: Path, baseline_path: Path) -> tuple[str, str]:
    try:
        report = json.loads(baseline_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as error:
        raise ValueError(f"Could not read source-validation baseline: {error}") from error

    entries = [
        item
        for item in report.get("file_metadata", [])
        if isinstance(item, dict) and item.get("file_name") == source.name
    ]
    if len(entries) != 1:
        raise ValueError(
            f"Expected exactly one baseline entry for {source.name}; found {len(entries)}."
        )
    entry = entries[0]
    if entry.get("integrity_status") != "passed":
        raise ValueError("The Module 01 source-integrity baseline did not pass.")
    baseline_hash = entry.get("sha256")
    if (
        not isinstance(baseline_hash, str)
        or len(baseline_hash) != 64
        or any(character not in "0123456789abcdef" for character in baseline_hash)
    ):
        raise ValueError("The Module 01 baseline does not contain a valid SHA-256.")
    if entry.get("sha256_after_validation", baseline_hash) != baseline_hash:
        raise ValueError("The baseline pre/post-validation SHA-256 values differ.")

    dataset_root = report.get("dataset_root")
    relative_path = entry.get("relative_path")
    if not isinstance(dataset_root, str) or not isinstance(relative_path, str):
        raise ValueError("The baseline does not identify the source path.")
    expected_source = (Path(dataset_root) / Path(relative_path)).resolve()
    if expected_source != source:
        raise ValueError(
            f"Baseline source path does not match the requested source: "
            f"{expected_source}"
        )
    return baseline_hash, str(Path(relative_path))


def _validate_header(source: Path, encoding: str) -> None:
    with source.open("r", encoding=encoding, errors="strict", newline="") as stream:
        reader = csv.reader(stream, strict=True)
        try:
            header = next(reader)
        except StopIteration as error:
            raise ValueError("Transaction source has no CSV header.") from error
    if tuple(header) != TRANSACTION_HEADER:
        raise ValueError("Transaction CSV header does not match the approved schema.")


def _create_snapshot(source: Path, snapshot: Path, expected_hash: str) -> str:
    digest = hashlib.sha256()
    with source.open("rb") as input_stream, snapshot.open("xb") as output_stream:
        while chunk := input_stream.read(1024 * 1024):
            digest.update(chunk)
            output_stream.write(chunk)
        output_stream.flush()
        os.fsync(output_stream.fileno())
    snapshot_hash = digest.hexdigest()
    if snapshot_hash != expected_hash:
        raise ValueError("Source changed while creating the scan snapshot.")
    snapshot.chmod(stat.S_IREAD)
    return snapshot_hash


def _sum_csv_column(path: Path, column: str) -> tuple[int, int, int]:
    row_count = 0
    total = 0
    maximum = 0
    with path.open("r", encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream, strict=True)
        if reader.fieldnames is None or column not in reader.fieldnames:
            raise ValueError(f"{path.name} is missing the {column!r} column.")
        for record_number, row in enumerate(reader, start=2):
            value = row.get(column)
            if value is None:
                raise ValueError(f"{path.name} record {record_number} is malformed.")
            count = int(value)
            if count < 0:
                raise ValueError(f"{path.name} has a negative count.")
            row_count += 1
            total += count
            maximum = max(maximum, count)
    return row_count, total, maximum


def _validate_scan_output(
    output_dir: Path,
    stats: DuplicateScanStats,
    *,
    key_columns: Sequence[str],
    execution_mode: str,
) -> dict[str, Any]:
    try:
        metadata = json.loads(
            (output_dir / "scan_metadata.json").read_text(encoding="utf-8")
        )
    except (OSError, UnicodeError, json.JSONDecodeError) as error:
        raise ValueError(f"Scanner metadata is invalid: {error}") from error

    if metadata.get("execution_mode") != execution_mode:
        raise ValueError("Scanner execution mode does not match the requested mode.")
    if metadata.get("key_columns") != list(key_columns):
        raise ValueError("Scanner key-column order does not match the requested keys.")
    if metadata.get("row_count") != stats.row_count:
        raise ValueError("Scanner metadata row count differs from returned statistics.")
    if key_columns:
        if metadata.get("complete_key_rows", 0) + metadata.get(
            "incomplete_key_rows", 0
        ) != stats.row_count:
            raise ValueError("Complete and incomplete key rows do not reconcile.")
        _, frequency_total, _ = _sum_csv_column(
            output_dir / "candidate_key_frequencies.csv", "row_count"
        )
        if frequency_total != stats.complete_key_rows:
            raise ValueError(
                "Candidate-frequency rows do not reconcile with scanner stats."
            )
        _, incomplete_total, _ = _sum_csv_column(
            output_dir / "incomplete_key_patterns.csv", "row_count"
        )
        if incomplete_total != stats.incomplete_key_rows:
            raise ValueError(
                "Incomplete-key patterns do not reconcile with scanner stats."
            )
    elif stats.complete_key_rows != 0 or stats.incomplete_key_rows != 0:
        raise ValueError("Exact-only scan unexpectedly reports candidate-key rows.")

    if execution_mode == "full":
        if stats.distinct_row_count is None or stats.duplicate_extra_rows is None:
            raise ValueError("Full scan did not return exact duplicate statistics.")
        _, extra_total, maximum = _sum_csv_column(
            output_dir / "duplicate_groups.csv", "occurrence_count"
        )
        with (output_dir / "duplicate_groups.csv").open(
            "r", encoding="utf-8-sig", newline=""
        ) as stream:
            duplicate_group_count = sum(1 for _ in csv.DictReader(stream))
        expected_maximum = (
            maximum
            if duplicate_group_count
            else (1 if stats.row_count > 0 else 0)
        )
        if (
            duplicate_group_count != stats.duplicate_row_groups
            or extra_total - duplicate_group_count != stats.duplicate_extra_rows
            or expected_maximum != stats.maximum_row_multiplicity
            or stats.distinct_row_count + stats.duplicate_extra_rows != stats.row_count
        ):
            raise ValueError("Exact duplicate output does not reconcile with scan stats.")
    else:
        if stats.distinct_row_count is not None or any(
            metadata.get(name) is not None
            for name in (
                "distinct_row_count",
                "duplicate_row_groups",
                "duplicate_extra_rows",
                "maximum_row_multiplicity",
            )
        ):
            raise ValueError("Candidate-only output reports uncalculated exact statistics.")
        if (output_dir / "duplicate_groups.csv").exists():
            raise ValueError("Candidate-only output unexpectedly contains duplicate groups.")

    return metadata


def _stats_dict(stats: DuplicateScanStats) -> dict[str, Any]:
    value = asdict(stats)
    value.pop("output_directory", None)
    return value


def run_transaction_scan_plan(
    source_path: str | Path,
    *,
    baseline_report_path: str | Path,
    output_parent: str | Path,
    temp_dir: str | Path,
    chunk_size: int = 50_000,
    merge_fan_in: int = 16,
    encoding: str = "utf-8-sig",
) -> dict[str, Any]:
    """Run one exact scan and four candidate-only scans on an immutable snapshot.

    All five outputs are staged together and atomically published as one new
    run directory. Any scan, reconciliation, hashing, or write failure aborts
    publication and propagates to the caller.
    """
    source = Path(source_path).resolve()
    baseline = Path(baseline_report_path).resolve()
    destination_parent = Path(output_parent).resolve()
    temporary_parent = Path(temp_dir).resolve()

    if not source.is_file() or not os.access(source, os.R_OK):
        raise FileNotFoundError(f"Transaction source is not readable: {source}")
    if chunk_size < 1:
        raise ValueError("chunk_size must be greater than zero.")
    if merge_fan_in < 2:
        raise ValueError("merge_fan_in must be at least two.")
    if not destination_parent.is_dir():
        raise FileNotFoundError(f"Output parent does not exist: {destination_parent}")
    if not temporary_parent.is_dir():
        raise FileNotFoundError(f"Temporary directory does not exist: {temporary_parent}")
    if (
        destination_parent == source.parent
        or source.parent in destination_parent.parents
        or destination_parent in source.parents
    ):
        raise ValueError("Scan outputs must not be placed in the raw-data directory.")
    if (
        temporary_parent == source.parent
        or source.parent in temporary_parent.parents
        or temporary_parent in source.parents
    ):
        raise ValueError("Temporary files must not be placed in the raw-data directory.")

    source_size = source.stat().st_size
    source_hash_before = _sha256_file(source)
    baseline_hash, baseline_relative_path = _load_baseline(source, baseline)
    if source_hash_before != baseline_hash:
        raise ValueError("Source SHA-256 does not match the Module 01 baseline.")
    _validate_header(source, encoding)

    minimum_temp_free = source_size * 6
    minimum_output_free = source_size * 10
    if shutil.disk_usage(temporary_parent).free < minimum_temp_free:
        raise OSError(
            "Temporary volume does not have the required six-source-size safety margin."
        )
    if shutil.disk_usage(destination_parent).free < minimum_output_free:
        raise OSError(
            "Output volume does not have the required ten-source-size safety margin."
        )

    run_id = (
        datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        + "-"
        + uuid.uuid4().hex[:8]
    )
    final_directory = destination_parent / f"transaction_scan_{run_id}"
    if final_directory.exists():
        raise FileExistsError(f"Run output already exists: {final_directory}")

    owned_temp = Path(
        tempfile.mkdtemp(
            prefix="promoliftx_transaction_scan_", dir=temporary_parent
        )
    )
    snapshot = owned_temp / "transaction_data.snapshot.csv"
    staging: Path | None = None
    started = time.monotonic()
    try:
        staging = Path(
            tempfile.mkdtemp(
                prefix=".transaction_scan_staging_", dir=destination_parent
            )
        )
        snapshot_hash = _create_snapshot(source, snapshot, source_hash_before)
        configurations = (
            ("transaction_exact_duplicates", (), "full"),
            *(
                (name, columns, "candidate_only")
                for name, columns in CANDIDATE_SCANS
            ),
        )
        run_results: list[dict[str, Any]] = []
        expected_row_count: int | None = None

        for name, key_columns, execution_mode in configurations:
            scan_output = staging / name
            scan_started = time.monotonic()
            stats = scan_csv(
                snapshot,
                key_columns=key_columns,
                chunk_size=chunk_size,
                temp_dir=owned_temp,
                merge_fan_in=merge_fan_in,
                output_dir=scan_output,
                encoding=encoding,
                execution_mode=execution_mode,
            )
            elapsed = time.monotonic() - scan_started
            metadata = _validate_scan_output(
                scan_output,
                stats,
                key_columns=key_columns,
                execution_mode=execution_mode,
            )
            if expected_row_count is None:
                expected_row_count = stats.row_count
            elif expected_row_count != stats.row_count:
                raise ValueError("Transaction scan runs disagree on source row count.")

            provenance = {
                "schema_version": 1,
                "completion_status": "succeeded",
                "source_path": str(source),
                "source_relative_path": baseline_relative_path,
                "source_csv_sha256": source_hash_before,
                "candidate_frequency_file": "candidate_key_frequencies.csv",
                "candidate_frequency_sha256": _sha256_file(
                    scan_output / "candidate_key_frequencies.csv"
                ),
                "scanner_metadata_file": "scan_metadata.json",
                "scanner_metadata_sha256": _sha256_file(
                    scan_output / "scan_metadata.json"
                ),
                "key_columns": list(key_columns),
                "execution_mode": execution_mode,
                "source_row_count": stats.row_count,
                "scanner_version": "duplicate_scanner.py@"
                + _sha256_file(Path(__file__).with_name("duplicate_scanner.py")),
                "scan_configuration": {
                    "chunk_size": chunk_size,
                    "merge_fan_in": merge_fan_in,
                    "encoding": encoding,
                },
                "scan_runtime_seconds": round(elapsed, 6),
            }
            provenance_path = scan_output / "scan_provenance.json"
            provenance_path.write_text(
                json.dumps(provenance, sort_keys=True, indent=2) + "\n",
                encoding="utf-8",
            )

            run_results.append(
                {
                    "name": name,
                    "key_columns": list(key_columns),
                    "execution_mode": execution_mode,
                    "runtime_seconds": round(elapsed, 6),
                    "stats": _stats_dict(stats),
                    "output_directory": name,
                    "output_files": {
                        path.name: {
                            "bytes": path.stat().st_size,
                            "sha256": _sha256_file(path),
                        }
                        for path in sorted(scan_output.iterdir())
                        if path.is_file()
                    },
                    "metadata": metadata,
                }
            )

        source_hash_after = _sha256_file(source)
        if source_hash_after != source_hash_before:
            raise ValueError("Transaction source changed during the scan plan.")

        manifest = {
            "schema_version": 1,
            "completion_status": "succeeded",
            "run_id": run_id,
            "output_directory": str(final_directory),
            "source_path": str(source),
            "source_relative_path": baseline_relative_path,
            "source_sha256_baseline": baseline_hash,
            "source_sha256_before": source_hash_before,
            "source_snapshot_sha256": snapshot_hash,
            "source_sha256_after": source_hash_after,
            "source_size_bytes": source_size,
            "source_row_count": expected_row_count,
            "baseline_report_path": str(baseline),
            "chunk_size": chunk_size,
            "merge_fan_in": merge_fan_in,
            "encoding": encoding,
            "scanner_source_sha256": _sha256_file(
                Path(__file__).with_name("duplicate_scanner.py")
            ),
            "runtime_seconds": round(time.monotonic() - started, 6),
            "scan_results": run_results,
        }
        (staging / "transaction_scan_manifest.json").write_text(
            json.dumps(manifest, sort_keys=True, indent=2) + "\n",
            encoding="utf-8",
        )
        if final_directory.exists():
            raise FileExistsError(f"Run output already exists: {final_directory}")
        os.replace(staging, final_directory)
        staging = None
        return manifest
    except Exception:
        if staging is not None and staging.exists():
            shutil.rmtree(staging)
        raise
    finally:
        if snapshot.exists():
            snapshot.chmod(stat.S_IREAD | stat.S_IWRITE)
        if owned_temp.exists():
            shutil.rmtree(owned_temp)


__all__ = [
    "CANDIDATE_SCANS",
    "TRANSACTION_HEADER",
    "run_transaction_scan_plan",
]
