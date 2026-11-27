"""Memory-bounded exact duplicate and candidate-key scans for CSV files."""

from __future__ import annotations

import csv
import hashlib
import heapq
import json
import os
import shutil
import sqlite3
import struct
import tempfile
from contextlib import ExitStack, closing
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal, Sequence


_FRAME = struct.Struct(">Q")


@dataclass(frozen=True)
class DuplicateScanStats:
    """Scalar scan results; detailed rows are streamed to optional output files."""

    row_count: int
    distinct_row_count: int | None
    duplicate_row_groups: int | None
    duplicate_extra_rows: int | None
    maximum_row_multiplicity: int | None
    key_columns: tuple[str, ...]
    complete_key_rows: int
    incomplete_key_rows: int
    distinct_complete_keys: int
    repeated_complete_keys: int
    rows_with_repeated_complete_keys: int
    incomplete_key_pattern_count: int
    output_directory: Path | None


def _canonical_fields(values: Sequence[str | None]) -> bytes:
    """Encode fields unambiguously, preserving text and null positions."""
    encoded = bytearray(_FRAME.pack(len(values)))
    for value in values:
        if value is None:
            encoded.extend(b"\x00")
            continue
        raw = value.encode("utf-8")
        encoded.extend(b"\x01")
        encoded.extend(_FRAME.pack(len(raw)))
        encoded.extend(raw)
    return bytes(encoded)


def _write_run_record(
    stream: Any, canonical: bytes, row_json: bytes
) -> None:
    stream.write(_FRAME.pack(len(canonical)))
    stream.write(canonical)
    stream.write(_FRAME.pack(len(row_json)))
    stream.write(row_json)


def _read_run_record(stream: Any) -> tuple[bytes, bytes] | None:
    prefix = stream.read(_FRAME.size)
    if not prefix:
        return None
    if len(prefix) != _FRAME.size:
        raise OSError("Truncated external-sort run length.")
    canonical_length = _FRAME.unpack(prefix)[0]
    canonical = stream.read(canonical_length)
    if len(canonical) != canonical_length:
        raise OSError("Truncated external-sort canonical row.")
    prefix = stream.read(_FRAME.size)
    if len(prefix) != _FRAME.size:
        raise OSError("Truncated external-sort row payload length.")
    payload_length = _FRAME.unpack(prefix)[0]
    payload = stream.read(payload_length)
    if len(payload) != payload_length:
        raise OSError("Truncated external-sort row payload.")
    return canonical, payload


def _merge_run_group(run_paths: Sequence[Path], output_path: Path) -> None:
    """Merge a bounded group of sorted runs without loading a run into memory."""
    with output_path.open("wb") as output:
        with ExitStack() as stack:
            streams = [stack.enter_context(path.open("rb")) for path in run_paths]
            heap: list[tuple[bytes, int, bytes]] = []
            for index, stream in enumerate(streams):
                record = _read_run_record(stream)
                if record is not None:
                    heapq.heappush(heap, (record[0], index, record[1]))
            while heap:
                canonical, index, payload = heapq.heappop(heap)
                _write_run_record(output, canonical, payload)
                record = _read_run_record(streams[index])
                if record is not None:
                    heapq.heappush(heap, (record[0], index, record[1]))


def scan_csv(
    source_path: str | Path,
    *,
    key_columns: Sequence[str] = (),
    chunk_size: int = 100_000,
    temp_dir: str | Path | None = None,
    merge_fan_in: int = 32,
    output_dir: str | Path | None = None,
    encoding: str = "utf-8-sig",
    execution_mode: Literal["full", "candidate_only"] = "full",
) -> DuplicateScanStats:
    """Scan a CSV with bounded memory and disk-backed distinct-key counts.

    Empty fields are treated as null; all other fields remain their original
    text. Incomplete candidate keys are counted by missing-component pattern
    and excluded from complete-key frequencies. ``execution_mode="full"``
    performs exact full-row sorting; ``"candidate_only"`` skips that work and
    requires at least one candidate key. Detailed deterministic CSVs are
    written only when ``output_dir`` is supplied.
    """
    source = Path(source_path).resolve()
    if not source.is_file():
        raise FileNotFoundError(f"CSV source does not exist or is not a file: {source}")
    if chunk_size < 1:
        raise ValueError("chunk_size must be greater than zero.")
    if merge_fan_in < 2:
        raise ValueError("merge_fan_in must be at least two.")
    if execution_mode not in ("full", "candidate_only"):
        raise ValueError(
            "execution_mode must be either 'full' or 'candidate_only'."
        )

    requested_keys = tuple(key_columns)
    if len(set(requested_keys)) != len(requested_keys):
        raise ValueError("key_columns must not contain duplicate names.")
    if execution_mode == "candidate_only" and not requested_keys:
        raise ValueError(
            "candidate_only execution requires at least one key column."
        )

    target = Path(output_dir).resolve() if output_dir is not None else None
    if target is not None:
        if target == source:
            raise ValueError("output_dir must not be the source file.")
        if target.exists():
            raise FileExistsError(f"output_dir already exists: {target}")
        if not target.parent.is_dir():
            raise FileNotFoundError(
                f"output_dir parent directory does not exist: {target.parent}"
            )

    scratch_parent = Path(temp_dir).resolve() if temp_dir is not None else None
    if scratch_parent is not None and not scratch_parent.is_dir():
        raise FileNotFoundError(
            f"Temporary directory does not exist: {scratch_parent}"
        )

    staging_dir: Path | None = None
    published = False
    try:
        with tempfile.TemporaryDirectory(
            prefix="promoliftx_duplicate_scan_",
            dir=str(scratch_parent) if scratch_parent is not None else None,
        ) as scratch_name:
            scratch = Path(scratch_name)
            database_path = scratch / "key_counts.sqlite"
            run_paths: list[Path] = []
            row_count = 0
            incomplete_key_rows = 0
            key_columns_resolved: tuple[str, ...] = requested_keys
            key_indexes: tuple[int, ...] = ()
            key_batch: dict[bytes, list[Any]] = {}
            missing_batch: dict[bytes, list[Any]] = {}
            row_batch: list[tuple[bytes, bytes]] = []

            with closing(sqlite3.connect(database_path)) as connection:
                connection.execute(
                    "CREATE TABLE key_counts ("
                    "key_blob BLOB PRIMARY KEY, key_json TEXT NOT NULL, "
                    "row_count INTEGER NOT NULL) WITHOUT ROWID"
                )
                connection.execute(
                    "CREATE TABLE missing_patterns ("
                    "pattern_blob BLOB PRIMARY KEY, pattern_json TEXT NOT NULL, "
                    "row_count INTEGER NOT NULL) WITHOUT ROWID"
                )

                def flush_key_batch() -> None:
                    if not key_batch:
                        return
                    connection.executemany(
                        "INSERT INTO key_counts VALUES (?, ?, ?) "
                        "ON CONFLICT(key_blob) DO UPDATE SET "
                        "row_count = row_count + excluded.row_count",
                        (
                            (sqlite3.Binary(encoded), data[0], data[1])
                            for encoded, data in key_batch.items()
                        ),
                    )
                    connection.commit()
                    key_batch.clear()

                def flush_missing_batch() -> None:
                    if not missing_batch:
                        return
                    connection.executemany(
                        "INSERT INTO missing_patterns VALUES (?, ?, ?) "
                        "ON CONFLICT(pattern_blob) DO UPDATE SET "
                        "row_count = row_count + excluded.row_count",
                        (
                            (sqlite3.Binary(encoded), data[0], data[1])
                            for encoded, data in missing_batch.items()
                        ),
                    )
                    connection.commit()
                    missing_batch.clear()

                def flush_row_batch() -> None:
                    if not row_batch:
                        return
                    row_batch.sort(key=lambda item: item[0])
                    run_path = scratch / f"rows-{len(run_paths):08d}.bin"
                    with run_path.open("wb") as run:
                        for canonical, row_json in row_batch:
                            _write_run_record(run, canonical, row_json)
                    run_paths.append(run_path)
                    row_batch.clear()

                with source.open(
                    "r", encoding=encoding, errors="strict", newline=""
                ) as input_stream:
                    reader = csv.reader(input_stream, strict=True)
                    try:
                        header = next(reader)
                    except StopIteration:
                        header = []
                    else:
                        if not header:
                            raise ValueError("CSV header contains no columns.")

                    if len(set(header)) != len(header):
                        raise ValueError("CSV header contains duplicate column names.")
                    missing_headers = [
                        column for column in requested_keys if column not in header
                    ]
                    if header and missing_headers:
                        raise ValueError(
                            "Candidate key columns are missing from the CSV header: "
                            + ", ".join(missing_headers)
                        )
                    if header:
                        key_indexes = tuple(header.index(name) for name in requested_keys)
                    else:
                        key_columns_resolved = requested_keys

                    for row_number, raw_row in enumerate(reader, start=2):
                        if len(raw_row) != len(header):
                            raise ValueError(
                                f"CSV record {row_number} has {len(raw_row)} fields; "
                                f"expected {len(header)}."
                            )
                        row = [value if value != "" else None for value in raw_row]
                        row_count += 1
                        if execution_mode == "full":
                            canonical_row = _canonical_fields(row)
                            row_json = (
                                json.dumps(
                                    row, ensure_ascii=False, separators=(",", ":")
                                ).encode("utf-8")
                                if target is not None
                                else b""
                            )
                            row_batch.append((canonical_row, row_json))
                            if len(row_batch) >= chunk_size:
                                flush_row_batch()

                        if requested_keys:
                            key = [row[index] for index in key_indexes]
                            if any(value is None for value in key):
                                incomplete_key_rows += 1
                                missing_names = [
                                    requested_keys[position]
                                    for position, value in enumerate(key)
                                    if value is None
                                ]
                                pattern = _canonical_fields(
                                    [str(position) for position, value in enumerate(key) if value is None]
                                )
                                pattern_json = json.dumps(
                                    missing_names,
                                    ensure_ascii=False,
                                    separators=(",", ":"),
                                )
                                entry = missing_batch.setdefault(
                                    pattern, [pattern_json, 0]
                                )
                                entry[1] += 1
                                if len(missing_batch) >= chunk_size:
                                    flush_missing_batch()
                            else:
                                key_blob = _canonical_fields(key)
                                key_json = json.dumps(
                                    key, ensure_ascii=False, separators=(",", ":")
                                )
                                entry = key_batch.setdefault(
                                    key_blob, [key_json, 0]
                                )
                                entry[1] += 1
                                if len(key_batch) >= chunk_size:
                                    flush_key_batch()

                    if execution_mode == "full":
                        flush_row_batch()
                    flush_key_batch()
                    flush_missing_batch()
                    connection.commit()

                if execution_mode == "full":
                    # Bound open run files with multi-pass merge.
                    merge_round = 0
                    while len(run_paths) > merge_fan_in:
                        merged_paths: list[Path] = []
                        for group_number, start in enumerate(
                            range(0, len(run_paths), merge_fan_in)
                        ):
                            group = run_paths[start : start + merge_fan_in]
                            merged_path = scratch / (
                                f"merge-{merge_round:04d}-{group_number:08d}.bin"
                            )
                            _merge_run_group(group, merged_path)
                            for old_path in group:
                                old_path.unlink()
                            merged_paths.append(merged_path)
                        run_paths = merged_paths
                        merge_round += 1

                if target is not None:
                    staging_dir = Path(
                        tempfile.mkdtemp(
                            prefix=f".{target.name}.tmp-",
                            dir=str(target.parent),
                        )
                    )

                duplicate_groups: int | None = 0 if execution_mode == "full" else None
                duplicate_extra_rows: int | None = (
                    0 if execution_mode == "full" else None
                )
                distinct_row_count: int | None = 0 if execution_mode == "full" else None
                maximum_row_multiplicity: int | None = (
                    0 if execution_mode == "full" else None
                )

                def emit_duplicate(
                    writer: csv.writer | None,
                    canonical: bytes | None,
                    row_json: bytes | None,
                    count: int,
                ) -> None:
                    nonlocal duplicate_groups, duplicate_extra_rows
                    nonlocal distinct_row_count, maximum_row_multiplicity
                    if canonical is None:
                        return
                    assert (
                        distinct_row_count is not None
                        and maximum_row_multiplicity is not None
                        and duplicate_groups is not None
                        and duplicate_extra_rows is not None
                    )
                    distinct_row_count += 1
                    maximum_row_multiplicity = max(maximum_row_multiplicity, count)
                    if count > 1:
                        duplicate_groups += 1
                        duplicate_extra_rows += count - 1
                        if writer is not None and row_json is not None:
                            writer.writerow(
                                [
                                    hashlib.sha256(canonical).hexdigest(),
                                    count,
                                    row_json.decode("utf-8"),
                                ]
                            )

                if execution_mode == "full":
                    duplicate_file = (
                        (staging_dir / "duplicate_groups.csv").open(
                            "w", encoding="utf-8", newline=""
                        )
                        if staging_dir is not None
                        else None
                    )
                    try:
                        duplicate_writer = (
                            csv.writer(duplicate_file, lineterminator="\n")
                            if duplicate_file is not None
                            else None
                        )
                        if duplicate_writer is not None:
                            duplicate_writer.writerow(
                                ["row_sha256", "occurrence_count", "row_json"]
                            )

                        previous_key: bytes | None = None
                        previous_payload: bytes | None = None
                        current_count = 0
                        if run_paths:
                            with ExitStack() as stack:
                                streams = [
                                    stack.enter_context(path.open("rb"))
                                    for path in run_paths
                                ]
                                heap: list[tuple[bytes, int, bytes]] = []
                                for index, stream in enumerate(streams):
                                    record = _read_run_record(stream)
                                    if record is not None:
                                        heapq.heappush(
                                            heap, (record[0], index, record[1])
                                        )
                                while heap:
                                    canonical, index, payload = heapq.heappop(heap)
                                    if (
                                        previous_key is not None
                                        and canonical != previous_key
                                    ):
                                        emit_duplicate(
                                            duplicate_writer,
                                            previous_key,
                                            previous_payload,
                                            current_count,
                                        )
                                        current_count = 0
                                    if canonical == previous_key:
                                        current_count += 1
                                    else:
                                        previous_key = canonical
                                        previous_payload = payload
                                        current_count = 1
                                    record = _read_run_record(streams[index])
                                    if record is not None:
                                        heapq.heappush(
                                            heap, (record[0], index, record[1])
                                        )
                        emit_duplicate(
                            duplicate_writer,
                            previous_key,
                            previous_payload,
                            current_count,
                        )
                    finally:
                        if duplicate_file is not None:
                            duplicate_file.close()

                key_summary = connection.execute(
                    "SELECT COUNT(*), "
                    "COALESCE(SUM(CASE WHEN row_count > 1 THEN 1 ELSE 0 END), 0), "
                    "COALESCE(SUM(CASE WHEN row_count > 1 THEN row_count ELSE 0 END), 0) "
                    "FROM key_counts"
                ).fetchone()
                distinct_complete_keys = int(key_summary[0])
                repeated_complete_keys = int(key_summary[1])
                rows_with_repeated_complete_keys = int(key_summary[2])
                complete_key_rows = int(
                    connection.execute(
                        "SELECT COALESCE(SUM(row_count), 0) FROM key_counts"
                    ).fetchone()[0]
                )

                incomplete_key_pattern_count = int(
                    connection.execute(
                        "SELECT COUNT(*) FROM missing_patterns"
                    ).fetchone()[0]
                )

                if staging_dir is not None:
                    with (staging_dir / "candidate_key_frequencies.csv").open(
                        "w", encoding="utf-8", newline=""
                    ) as output:
                        writer = csv.writer(output, lineterminator="\n")
                        writer.writerow(["key_json", "row_count"])
                        writer.writerows(
                            connection.execute(
                                "SELECT key_json, row_count FROM key_counts "
                                "ORDER BY key_blob"
                            )
                        )
                    with (staging_dir / "incomplete_key_patterns.csv").open(
                        "w", encoding="utf-8", newline=""
                    ) as output:
                        writer = csv.writer(output, lineterminator="\n")
                        writer.writerow(["missing_key_columns_json", "row_count"])
                        writer.writerows(
                            connection.execute(
                                "SELECT pattern_json, row_count FROM missing_patterns "
                                "ORDER BY pattern_blob"
                            )
                        )
                    (staging_dir / "scan_metadata.json").write_text(
                        json.dumps(
                            {
                                "source_name": source.name,
                                "execution_mode": execution_mode,
                                "chunk_size": chunk_size,
                                "merge_fan_in": merge_fan_in,
                                "encoding": encoding,
                                "row_count": row_count,
                                "distinct_row_count": distinct_row_count,
                                "duplicate_row_groups": duplicate_groups,
                                "duplicate_extra_rows": duplicate_extra_rows,
                                "maximum_row_multiplicity": maximum_row_multiplicity,
                                "full_row_sort_performed": execution_mode == "full",
                                "key_columns": list(key_columns_resolved),
                                "complete_key_rows": complete_key_rows,
                                "incomplete_key_rows": incomplete_key_rows,
                                "distinct_complete_keys": distinct_complete_keys,
                                "repeated_complete_keys": repeated_complete_keys,
                                "rows_with_repeated_complete_keys": rows_with_repeated_complete_keys,
                            },
                            sort_keys=True,
                            indent=2,
                        )
                        + "\n",
                        encoding="utf-8",
                    )

            if target is not None and staging_dir is not None:
                os.replace(staging_dir, target)
                staging_dir = None
                published = True

            return DuplicateScanStats(
                row_count=row_count,
                distinct_row_count=distinct_row_count,
                duplicate_row_groups=duplicate_groups,
                duplicate_extra_rows=duplicate_extra_rows,
                maximum_row_multiplicity=maximum_row_multiplicity,
                key_columns=key_columns_resolved,
                complete_key_rows=complete_key_rows,
                incomplete_key_rows=incomplete_key_rows,
                distinct_complete_keys=distinct_complete_keys,
                repeated_complete_keys=repeated_complete_keys,
                rows_with_repeated_complete_keys=rows_with_repeated_complete_keys,
                incomplete_key_pattern_count=incomplete_key_pattern_count,
                output_directory=target if published else None,
            )
    except Exception:
        if staging_dir is not None and staging_dir.exists():
            shutil.rmtree(staging_dir)
        raise


__all__ = ["DuplicateScanStats", "scan_csv"]
