"""Read-only, bounded extraction of representative rows for selected CSV keys."""

from __future__ import annotations

import csv
import hashlib
import heapq
import io
import json
import os
import platform
import shutil
import sqlite3
import struct
import tempfile
import time
import uuid
from contextlib import closing, contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Generator, Sequence


_FRAME = struct.Struct(">Q")
_EXPECTED_HEADER = (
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
_FREQUENCY_NAME = "candidate_key_frequencies.csv"
_METADATA_NAME = "scan_metadata.json"
_PROVENANCE_NAME = "scan_provenance.json"
_PAGE_SIZE = 4096
_MIN_TEMP_BYTES = 1024 * 1024


class EvidenceExtractionError(RuntimeError):
    """Base error for a failed representative-evidence extraction."""


class ProvenanceError(EvidenceExtractionError):
    """Raised when source or candidate-scan provenance is invalid."""


class StorageBudgetError(EvidenceExtractionError):
    """Raised when bounded temporary storage cannot be guaranteed or is hit."""


class OutputSafetyError(EvidenceExtractionError):
    """Raised when the requested output cannot be safely published."""


@dataclass(frozen=True)
class EvidenceExtractionStats:
    """Scalar extraction result; returned only after atomic publication."""

    source_row_count: int
    selected_key_count: int
    emitted_representative_count: int
    omitted_representative_count: int
    output_directory: Path
    source_sha256: str


def _canonical_fields(values: Sequence[str | None]) -> bytes:
    encoded = bytearray(_FRAME.pack(len(values)))
    for value in values:
        if value is None:
            encoded.extend(b"\x00")
        else:
            raw = value.encode("utf-8")
            encoded.extend(b"\x01")
            encoded.extend(_FRAME.pack(len(raw)))
            encoded.extend(raw)
    return bytes(encoded)


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while chunk := stream.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


class _HashingRawReader(io.RawIOBase):
    def __init__(self, stream: Any, digest: Any) -> None:
        self._stream = stream
        self._digest = digest

    def readable(self) -> bool:
        return True

    def readinto(self, buffer: bytearray) -> int:
        count = self._stream.readinto(buffer)
        if count:
            self._digest.update(memoryview(buffer)[:count])
        return count

    def close(self) -> None:
        if not self.closed:
            self._stream.close()
        super().close()


@contextmanager
def _hashed_text(
    path: Path, encoding: str
) -> Generator[tuple[io.TextIOWrapper, Any], None, None]:
    digest = hashlib.sha256()
    raw_stream = path.open("rb", buffering=0)
    raw_reader = _HashingRawReader(raw_stream, digest)
    buffered = io.BufferedReader(raw_reader)
    text = io.TextIOWrapper(buffered, encoding=encoding, errors="strict", newline="")
    try:
        yield text, digest
    finally:
        text.close()


def _sum_tree_bytes(directory: Path) -> int:
    total = 0
    for path in directory.rglob("*"):
        if path.is_file():
            total += path.stat().st_size
    return total


def _journal_bound(database_limit: int) -> int:
    # One page image plus a page number per possible database page, with
    # generous header/sector allowance for rollback-journal framing.
    return database_limit + (database_limit // _PAGE_SIZE) * 16 + 64 * 1024


def _budget_partitions(max_temp_bytes: int) -> tuple[int, int, int]:
    if max_temp_bytes < _MIN_TEMP_BYTES:
        raise StorageBudgetError(
            f"max_temp_bytes must be at least {_MIN_TEMP_BYTES}."
        )
    database_limit = max_temp_bytes // 4
    journal_limit = max_temp_bytes // 2
    staging_limit = max_temp_bytes - database_limit - journal_limit
    if _journal_bound(database_limit) > journal_limit or staging_limit < 64 * 1024:
        raise StorageBudgetError(
            "max_temp_bytes is too small to reserve bounded SQLite database, "
            "rollback journal, and staged output partitions."
        )
    return database_limit, journal_limit, staging_limit


def _check_storage(
    scratch: Path,
    staging: Path | None,
    max_temp_bytes: int,
    database_limit: int,
    journal_limit: int,
    staging_limit: int,
) -> None:
    database_size = 0
    journal_size = 0
    for path in scratch.rglob("*"):
        if path.is_file():
            size = path.stat().st_size
            if path.name == "evidence.sqlite":
                database_size += size
            else:
                journal_size += size
    staging_size = _sum_tree_bytes(staging) if staging is not None else 0
    if database_size > database_limit:
        raise StorageBudgetError(
            f"SQLite database exceeded its {database_limit}-byte reservation."
        )
    if journal_size > journal_limit:
        raise StorageBudgetError(
            f"SQLite journal/temporary files exceeded their "
            f"{journal_limit}-byte reservation."
        )
    if staging_size > staging_limit:
        raise StorageBudgetError(
            f"Staging output exceeded its {staging_limit}-byte reservation."
        )
    if database_size + journal_size + staging_size > max_temp_bytes:
        raise StorageBudgetError("Combined temporary storage budget exceeded.")


class _BudgetTextWriter:
    def __init__(
        self,
        stream: Any,
        staging: Path,
        scratch: Path,
        max_temp_bytes: int,
        database_limit: int,
        journal_limit: int,
        staging_limit: int,
    ) -> None:
        self._stream = stream
        self._staging = staging
        self._scratch = scratch
        self._max_temp_bytes = max_temp_bytes
        self._database_limit = database_limit
        self._journal_limit = journal_limit
        self._staging_limit = staging_limit

    def write(self, text: str) -> int:
        encoded_size = len(text.encode("utf-8"))
        current_stage_size = _sum_tree_bytes(self._staging)
        if current_stage_size + encoded_size > self._staging_limit:
            raise StorageBudgetError("Staging output byte limit would be exceeded.")
        _check_storage(
            self._scratch,
            self._staging,
            self._max_temp_bytes,
            self._database_limit,
            self._journal_limit,
            self._staging_limit,
        )
        return self._stream.write(text)

    def flush(self) -> None:
        self._stream.flush()
        _check_storage(
            self._scratch,
            self._staging,
            self._max_temp_bytes,
            self._database_limit,
            self._journal_limit,
            self._staging_limit,
        )


def _validate_hash(value: Any, field: str) -> str:
    if (
        not isinstance(value, str)
        or len(value) != 64
        or any(character not in "0123456789abcdef" for character in value)
    ):
        raise ProvenanceError(f"Invalid SHA-256 value in {field}.")
    return value


def _read_json(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as error:
        raise ProvenanceError(f"Could not read JSON file {path}: {error}") from error
    if not isinstance(value, dict):
        raise ProvenanceError(f"JSON file must contain an object: {path}")
    return value


def _validate_inputs(
    source: Path,
    frequency_dir: Path,
    provenance_path: Path,
    key_columns: tuple[str, ...],
) -> tuple[Path, Path, dict[str, Any], dict[str, Any], str]:
    frequency_path = frequency_dir / _FREQUENCY_NAME
    metadata_path = frequency_dir / _METADATA_NAME
    if not source.is_file() or not os.access(source, os.R_OK):
        raise FileNotFoundError(f"Source CSV is not readable: {source}")
    if not frequency_path.is_file() or not metadata_path.is_file():
        raise ProvenanceError(
            f"Expected {_FREQUENCY_NAME} and {_METADATA_NAME} in {frequency_dir}."
        )
    if provenance_path.name != _PROVENANCE_NAME:
        raise ProvenanceError(f"Provenance file must be named {_PROVENANCE_NAME}.")
    if provenance_path.resolve().parent != frequency_dir.resolve():
        raise ProvenanceError(
            "Provenance manifest and candidate scan outputs must share a directory."
        )
    provenance = _read_json(provenance_path)
    metadata = _read_json(metadata_path)
    if provenance.get("schema_version") != 1:
        raise ProvenanceError("Unsupported provenance schema_version.")
    if provenance.get("completion_status") != "succeeded":
        raise ProvenanceError("Candidate scan provenance is not complete.")
    if provenance.get("execution_mode") != "candidate_only":
        raise ProvenanceError("Provenance execution_mode must be candidate_only.")
    if metadata.get("execution_mode") != "candidate_only":
        raise ProvenanceError("Scanner metadata execution_mode must be candidate_only.")
    if provenance.get("key_columns") != list(key_columns):
        raise ProvenanceError("Provenance key_columns do not match the request.")
    if metadata.get("key_columns") != list(key_columns):
        raise ProvenanceError("Scanner metadata key_columns do not match the request.")
    source_path_value = provenance.get("source_path")
    if not isinstance(source_path_value, str) or not Path(source_path_value).is_absolute():
        raise ProvenanceError("Provenance source_path must be an absolute path.")
    if source_path_value != str(source):
        raise ProvenanceError("Source path does not match provenance.")
    source_hash = _validate_hash(
        provenance.get("source_csv_sha256"), "source_csv_sha256"
    )
    frequency_hash = _validate_hash(
        provenance.get("candidate_frequency_sha256"),
        "candidate_frequency_sha256",
    )
    metadata_hash = _validate_hash(
        provenance.get("scanner_metadata_sha256"), "scanner_metadata_sha256"
    )
    if provenance.get("candidate_frequency_file") != _FREQUENCY_NAME:
        raise ProvenanceError("Unexpected candidate frequency filename.")
    if provenance.get("scanner_metadata_file") != _METADATA_NAME:
        raise ProvenanceError("Unexpected scanner metadata filename.")
    if _sha256_file(frequency_path) != frequency_hash:
        raise ProvenanceError("Candidate-frequency SHA-256 does not match provenance.")
    if _sha256_file(metadata_path) != metadata_hash:
        raise ProvenanceError("Scanner-metadata SHA-256 does not match provenance.")
    if _sha256_file(source) != source_hash:
        raise ProvenanceError("Source CSV SHA-256 does not match provenance.")

    row_count = metadata.get("row_count")
    complete_rows = metadata.get("complete_key_rows")
    incomplete_rows = metadata.get("incomplete_key_rows")
    if not all(
        isinstance(value, int) and not isinstance(value, bool) and value >= 0
        for value in (row_count, complete_rows, incomplete_rows)
    ):
        raise ProvenanceError("Scanner metadata row counts are invalid.")
    provenance_rows = provenance.get("source_row_count")
    if (
        not isinstance(provenance_rows, int)
        or isinstance(provenance_rows, bool)
        or provenance_rows != row_count
    ):
        raise ProvenanceError("Provenance and scanner metadata row counts differ.")
    if complete_rows + incomplete_rows != row_count:
        raise ProvenanceError("Scanner complete/incomplete counts do not reconcile.")
    if not isinstance(provenance.get("scanner_version"), str):
        raise ProvenanceError("Provenance must record scanner_version.")
    if not isinstance(provenance.get("scan_configuration"), dict):
        raise ProvenanceError("Provenance must record scan_configuration.")
    for name in ("chunk_size", "merge_fan_in", "encoding"):
        if provenance["scan_configuration"].get(name) != metadata.get(name):
            raise ProvenanceError(
                f"Provenance scan_configuration {name!r} does not match metadata."
            )
    return frequency_path, metadata_path, provenance, metadata, source_hash


def _selected_manifest(
    path: Path,
    frequency_dir: Path,
    expected_columns: tuple[str, ...],
    provenance_hash: str,
    maximum: int,
) -> dict[bytes, tuple[list[str], int]]:
    selected: dict[bytes, tuple[list[str], int]] = {}
    with path.open("r", encoding="utf-8") as stream:
        first = stream.readline()
        try:
            header = json.loads(first)
            manifest = header["manifest"]
        except (json.JSONDecodeError, KeyError, TypeError) as error:
            raise ValueError("Selected-key manifest header is invalid.") from error
        if not isinstance(manifest, dict):
            raise ValueError("Selected-key manifest metadata must be an object.")
        if manifest.get("schema_version") != 1:
            raise ValueError("Unsupported selected-key manifest schema.")
        if manifest.get("key_columns") != list(expected_columns):
            raise ValueError("Selected-key manifest key_columns do not match.")
        if manifest.get("provenance_sha256") != provenance_hash:
            raise ValueError("Selected-key manifest provenance hash does not match.")
        if manifest.get("frequency_output_dir") != str(frequency_dir):
            raise ValueError("Selected-key manifest scan-output path does not match.")
        for line_number, line in enumerate(stream, start=2):
            try:
                item = json.loads(line)
                key = item["key"]
                frequency = item["reported_row_count"]
            except (json.JSONDecodeError, KeyError, TypeError) as error:
                raise ValueError(
                    f"Selected-key manifest line {line_number} is invalid."
                ) from error
            if (
                not isinstance(key, list)
                or len(key) != len(expected_columns)
                or any(not isinstance(value, str) or value == "" for value in key)
                or not isinstance(frequency, int)
                or isinstance(frequency, bool)
                or frequency <= 1
            ):
                raise ValueError(
                    f"Selected-key manifest line {line_number} has invalid values."
                )
            encoded = _canonical_fields(key)
            if encoded in selected:
                raise ValueError("Selected-key manifest contains duplicate keys.")
            if len(selected) >= maximum:
                raise ValueError("Selected-key manifest exceeds max_selected_keys.")
            selected[encoded] = (key, frequency)
    return selected


def _select_keys(
    frequency_path: Path,
    metadata: dict[str, Any],
    key_columns: tuple[str, ...],
    max_selected_keys: int,
    explicit_path: Path | None,
    provenance_hash: str,
) -> tuple[dict[bytes, tuple[list[str], int]], str, str]:
    explicit = (
        _selected_manifest(
            explicit_path,
            frequency_path.parent,
            key_columns,
            provenance_hash,
            max_selected_keys,
        )
        if explicit_path is not None
        else None
    )
    top: list[tuple[int, bytes, bytes, list[str]]] = []
    selected_reported: dict[bytes, tuple[list[str], int]] = {}
    previous_key: bytes | None = None
    frequency_total = 0
    with _hashed_text(frequency_path, "utf-8-sig") as (stream, frequency_digest):
        reader = csv.DictReader(stream, strict=True)
        if reader.fieldnames != ["key_json", "row_count"]:
            raise ProvenanceError("Candidate-frequency CSV has an invalid header.")
        for record_number, record in enumerate(reader, start=2):
            if None in record or record.get("key_json") is None or record.get("row_count") is None:
                raise ProvenanceError(
                    f"Candidate-frequency record {record_number} has an invalid width."
                )
            try:
                values = json.loads(record["key_json"])
                count = int(record["row_count"])
            except (json.JSONDecodeError, TypeError, ValueError, KeyError) as error:
                raise ProvenanceError(
                    f"Invalid candidate-frequency record {record_number}."
                ) from error
            if (
                not isinstance(values, list)
                or len(values) != len(key_columns)
                or any(not isinstance(value, str) or value == "" for value in values)
                or count < 1
            ):
                raise ProvenanceError(
                    f"Invalid candidate-frequency record {record_number}."
                )
            encoded = _canonical_fields(values)
            if previous_key is not None and encoded <= previous_key:
                raise ProvenanceError(
                    "Candidate-frequency keys are not uniquely canonical-ordered."
                )
            previous_key = encoded
            frequency_total += count
            if explicit is not None:
                expected = explicit.get(encoded)
                if expected is not None:
                    if expected != (values, count):
                        raise ProvenanceError(
                            "Selected-key frequency differs from candidate output."
                        )
                    selected_reported[encoded] = (values, count)
            elif count > 1:
                inverse = bytes(255 - byte for byte in encoded)
                entry = (count, inverse, encoded, values)
                if len(top) < max_selected_keys:
                    heapq.heappush(top, entry)
                else:
                    worst = top[0]
                    if count > worst[0] or (
                        count == worst[0] and encoded < worst[2]
                    ):
                        heapq.heapreplace(top, entry)
        if frequency_digest.hexdigest() != _sha256_file(frequency_path):
            raise ProvenanceError(
                "Candidate-frequency file changed while being read."
            )

    if frequency_total != metadata["complete_key_rows"]:
        raise ProvenanceError(
            "Candidate-frequency counts do not reconcile with complete_key_rows."
        )
    if explicit is not None:
        if selected_reported.keys() != explicit.keys():
            raise ValueError(
                "Selected-key manifest contains a key absent from the frequency output."
            )
        return dict(explicit), "explicit_manifest", "manifest_line_order"
    for count, _, encoded, values in top:
        selected_reported[encoded] = (values, count)
    return selected_reported, "top_frequency", "frequency_desc_key_bytes_asc"


def _publish_directory(source: Path, target: Path) -> None:
    system = platform.system()
    if system == "Windows":
        os.rename(source, target)
        return
    if system == "Linux":
        try:
            import ctypes
            import errno

            libc = ctypes.CDLL(None, use_errno=True)
            renameat2 = libc.renameat2
            renameat2.argtypes = [
                ctypes.c_int,
                ctypes.c_char_p,
                ctypes.c_int,
                ctypes.c_char_p,
                ctypes.c_uint,
            ]
            renameat2.restype = ctypes.c_int
            result = renameat2(
                -100,
                os.fsencode(source),
                -100,
                os.fsencode(target),
                1,
            )
            if result == 0:
                return
            error_number = ctypes.get_errno()
            if error_number == errno.EEXIST:
                raise FileExistsError(target)
            raise OSError(error_number, os.strerror(error_number), str(target))
        except AttributeError as error:
            raise OutputSafetyError(
                "Atomic no-overwrite directory publication is unavailable."
            ) from error
    raise OutputSafetyError(
        "Atomic no-overwrite directory publication is unsupported on this platform."
    )


def _probe_atomic_publish(parent: Path) -> None:
    probe_source = Path(
        tempfile.mkdtemp(prefix=".evidence-publish-probe-", dir=parent)
    )
    probe_target = parent / f".evidence-publish-probe-{uuid.uuid4().hex}"
    if probe_target.exists():
        shutil.rmtree(probe_source)
        raise OutputSafetyError("Atomic publication probe path already exists.")
    probe_published = False
    try:
        _publish_directory(probe_source, probe_target)
        probe_published = True
        if probe_source.exists() or not probe_target.is_dir():
            raise OutputSafetyError(
                "Atomic no-overwrite directory publication probe failed."
            )
    finally:
        if probe_source.exists():
            shutil.rmtree(probe_source)
        if probe_published and probe_target.exists():
            shutil.rmtree(probe_target)


def extract_representative_rows(
    source_path: str | Path,
    *,
    frequency_output_dir: str | Path,
    key_columns: Sequence[str],
    output_dir: str | Path,
    provenance_manifest_path: str | Path,
    selected_keys_path: str | Path | None = None,
    max_selected_keys: int,
    max_representative_rows_per_key: int,
    max_total_representative_rows: int,
    chunk_size: int,
    temp_dir: str | Path,
    sqlite_cache_kib: int,
    max_temp_bytes: int,
    encoding: str = "utf-8-sig",
) -> EvidenceExtractionStats:
    """Extract deterministic representative full rows for verified repeated keys."""
    source = Path(source_path).resolve()
    frequency_dir = Path(frequency_output_dir).resolve()
    provenance_path = Path(provenance_manifest_path).resolve()
    target = Path(output_dir).resolve()
    scratch_parent = Path(temp_dir).resolve()
    keys = tuple(key_columns)
    positive = {
        "max_selected_keys": max_selected_keys,
        "max_representative_rows_per_key": max_representative_rows_per_key,
        "max_total_representative_rows": max_total_representative_rows,
        "chunk_size": chunk_size,
        "sqlite_cache_kib": sqlite_cache_kib,
        "max_temp_bytes": max_temp_bytes,
    }
    for name, value in positive.items():
        if not isinstance(value, int) or isinstance(value, bool) or value < 1:
            raise ValueError(f"{name} must be a positive integer.")
    if not keys or len(set(keys)) != len(keys):
        raise ValueError("key_columns must be non-empty and contain no duplicates.")
    if any(column not in _EXPECTED_HEADER for column in keys):
        raise ValueError("key_columns include an unsupported transaction field.")
    if not scratch_parent.is_dir():
        raise FileNotFoundError(f"Temporary directory does not exist: {scratch_parent}")
    scratch_parts = tuple(part.lower() for part in scratch_parent.parts)
    if any(
        scratch_parts[index : index + 2] in (("data", "raw"), ("data", "staged"))
        for index in range(len(scratch_parts) - 1)
    ):
        raise OutputSafetyError("Temporary directory must not be inside data/raw or data/staged.")
    if target.exists():
        raise FileExistsError(f"output_dir already exists: {target}")
    if not target.parent.is_dir():
        raise FileNotFoundError(f"output directory parent does not exist: {target.parent}")
    lowered_parts = tuple(part.lower() for part in target.parts)
    if any(
        lowered_parts[index : index + 2] in (("data", "raw"), ("data", "staged"))
        for index in range(len(lowered_parts) - 1)
    ):
        raise OutputSafetyError("Output directory must not be inside data/raw or data/staged.")
    if target == source or target == frequency_dir or frequency_dir in target.parents:
        raise OutputSafetyError("Output directory conflicts with an input.")

    database_limit, journal_limit, staging_limit = _budget_partitions(max_temp_bytes)
    _probe_atomic_publish(target.parent)
    started = time.monotonic()
    frequency_path, metadata_path, provenance, metadata, source_hash = _validate_inputs(
        source, frequency_dir, provenance_path, keys
    )
    provenance_hash = _sha256_file(provenance_path)
    selected_path = Path(selected_keys_path).resolve() if selected_keys_path else None
    selected, selection_mode, selection_order = _select_keys(
        frequency_path,
        metadata,
        keys,
        max_selected_keys,
        selected_path,
        provenance_hash,
    )
    key_indexes = tuple(_EXPECTED_HEADER.index(column) for column in keys)
    scratch: Path | None = None
    staging: Path | None = None
    emitted_count = 0
    omitted_count = 0
    source_rows = 0
    try:
        scratch = Path(tempfile.mkdtemp(prefix="promoliftx_evidence_", dir=scratch_parent))
        staging = Path(
            tempfile.mkdtemp(prefix=f".{target.name}.tmp-", dir=target.parent)
        )
        database = scratch / "evidence.sqlite"
        with closing(sqlite3.connect(database)) as connection:
            connection.execute("PRAGMA page_size=4096")
            journal_mode = connection.execute("PRAGMA journal_mode=DELETE").fetchone()[0]
            if str(journal_mode).lower() != "delete":
                raise StorageBudgetError("SQLite rollback-journal mode is unavailable.")
            connection.execute("PRAGMA synchronous=FULL")
            connection.execute("PRAGMA temp_store=MEMORY")
            connection.execute(f"PRAGMA cache_size=-{sqlite_cache_kib}")
            max_pages = database_limit // _PAGE_SIZE
            actual_max_pages = int(
                connection.execute(f"PRAGMA max_page_count={max_pages}").fetchone()[0]
            )
            if actual_max_pages > max_pages:
                raise StorageBudgetError("SQLite page limit could not be enforced.")
            connection.execute(
                "CREATE TABLE selected_keys ("
                "key_blob BLOB PRIMARY KEY, key_json TEXT NOT NULL, "
                "reported_count INTEGER NOT NULL, observed_count INTEGER NOT NULL)"
                " WITHOUT ROWID"
            )
            connection.execute(
                "CREATE TABLE row_variants ("
                "key_blob BLOB NOT NULL, row_blob BLOB NOT NULL, "
                "fields_json TEXT NOT NULL, occurrences INTEGER NOT NULL, "
                "first_ordinal INTEGER NOT NULL, "
                "PRIMARY KEY (key_blob, row_blob)) WITHOUT ROWID"
            )
            selected_items = iter(selected.items())
            while batch := [
                next(selected_items, None) for _ in range(chunk_size)
            ]:
                batch = [entry for entry in batch if entry is not None]
                if not batch:
                    break
                _check_storage(
                    scratch,
                    staging,
                    max_temp_bytes,
                    database_limit,
                    journal_limit,
                    staging_limit,
                )
                connection.executemany(
                    "INSERT INTO selected_keys VALUES (?, ?, ?, 0)",
                    (
                        (
                            sqlite3.Binary(encoded),
                            json.dumps(
                                values, ensure_ascii=False, separators=(",", ":")
                            ),
                            count,
                        )
                        for encoded, (values, count) in batch
                    ),
                )
                connection.commit()
                _check_storage(
                    scratch,
                    staging,
                    max_temp_bytes,
                    database_limit,
                    journal_limit,
                    staging_limit,
                )
            _check_storage(
                scratch, staging, max_temp_bytes, database_limit, journal_limit, staging_limit
            )

            selected_rows_in_batch = 0
            with _hashed_text(source, encoding) as (text_stream, parse_digest):
                reader = csv.reader(text_stream, strict=True)
                try:
                    header = next(reader)
                except StopIteration as error:
                    raise ValueError("Source CSV has no header.") from error
                if tuple(header) != _EXPECTED_HEADER:
                    raise ValueError("Source CSV header does not match the 12-field schema.")
                for ordinal, raw_row in enumerate(reader, start=2):
                    if len(raw_row) != len(header):
                        raise ValueError(
                            f"CSV record {ordinal} has {len(raw_row)} fields; "
                            f"expected {len(header)}."
                        )
                    source_rows += 1
                    fields: list[str | None] = [
                        value if value != "" else None for value in raw_row
                    ]
                    candidate = [fields[index] for index in key_indexes]
                    if any(value is None for value in candidate):
                        continue
                    key_blob = _canonical_fields(candidate)
                    if key_blob not in selected:
                        continue
                    if selected_rows_in_batch == 0:
                        _check_storage(
                            scratch,
                            staging,
                            max_temp_bytes,
                            database_limit,
                            journal_limit,
                            staging_limit,
                        )
                    row_blob = _canonical_fields(fields)
                    fields_json = json.dumps(
                        fields, ensure_ascii=False, separators=(",", ":")
                    )
                    connection.execute(
                        "UPDATE selected_keys SET observed_count=observed_count+1 "
                        "WHERE key_blob=?",
                        (sqlite3.Binary(key_blob),),
                    )
                    connection.execute(
                        "INSERT INTO row_variants VALUES (?, ?, ?, 1, ?) "
                        "ON CONFLICT(key_blob, row_blob) DO UPDATE SET "
                        "occurrences=occurrences+1",
                        (
                            sqlite3.Binary(key_blob),
                            sqlite3.Binary(row_blob),
                            fields_json,
                            ordinal,
                        ),
                    )
                    selected_rows_in_batch += 1
                    if selected_rows_in_batch >= chunk_size:
                        connection.commit()
                        _check_storage(
                            scratch,
                            staging,
                            max_temp_bytes,
                            database_limit,
                            journal_limit,
                            staging_limit,
                        )
                        selected_rows_in_batch = 0
                connection.commit()
                parse_hash = parse_digest.hexdigest()

            if source_rows != provenance["source_row_count"]:
                raise ProvenanceError("Extracted source row count differs from provenance.")
            after_hash = _sha256_file(source)
            if not (source_hash == parse_hash == after_hash):
                raise ProvenanceError(
                    "Source SHA-256 changed before, during, or after extraction."
                )
            if _sha256_file(frequency_path) != provenance["candidate_frequency_sha256"]:
                raise ProvenanceError("Candidate-frequency file changed during extraction.")
            if _sha256_file(metadata_path) != provenance["scanner_metadata_sha256"]:
                raise ProvenanceError("Scanner metadata changed during extraction.")
            if _sha256_file(provenance_path) != provenance_hash:
                raise ProvenanceError("Provenance manifest changed during extraction.")
            selected_counts = {
                bytes(key_blob): int(count)
                for key_blob, count in connection.execute(
                    "SELECT key_blob, observed_count FROM selected_keys"
                )
            }
            metadata["runtime_seconds"] = round(time.monotonic() - started, 6)
            for encoded, (_, reported_count) in selected.items():
                if selected_counts.get(encoded) != reported_count:
                    raise ProvenanceError(
                        "Observed selected-key count differs from scan frequency."
                    )

            summaries: list[
                tuple[str, int, int, int, int, str, int, int, int, int]
            ] = []
            emitted_count = 0
            emitted_occurrence_total = 0
            omitted_occurrence_total = 0
            for key_blob, key_json, reported_count, observed_count in connection.execute(
                "SELECT key_blob, key_json, reported_count, observed_count "
                "FROM selected_keys ORDER BY key_blob"
            ):
                variant_summary = connection.execute(
                    "SELECT COUNT(*), COALESCE(SUM(occurrences - 1), 0) "
                    "FROM row_variants WHERE key_blob=?",
                    (key_blob,),
                ).fetchone()
                distinct_count = int(variant_summary[0])
                duplicate_extra = int(variant_summary[1])
                emitted_for_key = 0
                emitted_occurrences = 0
                omitted_occurrences = 0
                variants = connection.execute(
                    "SELECT occurrences FROM row_variants "
                    "WHERE key_blob=? ORDER BY row_blob",
                    (key_blob,),
                )
                for (occurrences,) in variants:
                    can_emit = (
                        emitted_for_key < max_representative_rows_per_key
                        and emitted_count < max_total_representative_rows
                    )
                    if can_emit:
                        emitted_for_key += 1
                        emitted_count += 1
                        emitted_occurrences += int(occurrences)
                    else:
                        omitted_occurrences += int(occurrences)
                omitted_for_key = distinct_count - emitted_for_key
                omitted_count += omitted_for_key
                emitted_occurrence_total += emitted_occurrences
                omitted_occurrence_total += omitted_occurrences
                classification = (
                    "all_rows_identical"
                    if distinct_count == 1
                    else "multiple_full_row_values"
                )
                summaries.append(
                    (
                        key_json,
                        int(reported_count),
                        int(observed_count),
                        distinct_count,
                        duplicate_extra,
                        classification,
                        emitted_for_key,
                        omitted_for_key,
                        emitted_occurrences,
                        omitted_occurrences,
                    )
                )

            _write_outputs(
                staging,
                scratch,
                connection,
                summaries,
                selected,
                max_temp_bytes,
                database_limit,
                journal_limit,
                staging_limit,
                {
                    "source_path": str(source),
                    "source_sha256": source_hash,
                    "source_row_count": source_rows,
                    "key_columns": list(keys),
                    "candidate_frequency_path": str(frequency_path),
                    "candidate_frequency_sha256": provenance[
                        "candidate_frequency_sha256"
                    ],
                    "scanner_metadata_path": str(metadata_path),
                    "scanner_metadata_sha256": provenance[
                        "scanner_metadata_sha256"
                    ],
                    "provenance_manifest_path": str(provenance_path),
                    "provenance_manifest_sha256": provenance_hash,
                    "execution_mode": "candidate_only",
                    "selection_mode": selection_mode,
                    "selection_order": selection_order,
                    "selected_key_count": len(selected),
                    "limits": {
                        "max_selected_keys": max_selected_keys,
                        "max_representative_rows_per_key": max_representative_rows_per_key,
                        "max_total_representative_rows": max_total_representative_rows,
                        "chunk_size": chunk_size,
                        "sqlite_cache_kib": sqlite_cache_kib,
                        "max_temp_bytes": max_temp_bytes,
                        "temp_dir": str(scratch_parent),
                        "encoding": encoding,
                        "database_reservation_bytes": database_limit,
                        "journal_reservation_bytes": journal_limit,
                        "staging_reservation_bytes": staging_limit,
                    },
                    "scanner_version": provenance["scanner_version"],
                    "scan_configuration": provenance["scan_configuration"],
                    "sqlite_journal_mode": "DELETE",
                    "source_quiescence": (
                        "No OS-enforced read lock acquired; caller must ensure "
                        "source remains quiescent."
                    ),
                    "source_sha256_before": source_hash,
                    "source_sha256_during_csv_parse": parse_hash,
                    "source_sha256_after": after_hash,
                    "scan_source_row_count": metadata["row_count"],
                    "complete_key_rows": metadata["complete_key_rows"],
                    "incomplete_key_rows": metadata["incomplete_key_rows"],
                    "representatives_emitted": emitted_count,
                    "representatives_omitted": omitted_count,
                    "representative_occurrences_emitted": emitted_occurrence_total,
                    "representative_occurrences_omitted": omitted_occurrence_total,
                    "status": "succeeded",
                },
                started,
            )
            connection.commit()
            _check_storage(
                scratch, staging, max_temp_bytes, database_limit, journal_limit, staging_limit
            )

        # Close SQLite and remove its owned scratch tree before publishing.
        shutil.rmtree(scratch)
        scratch = None
        stage_size = _sum_tree_bytes(staging)
        if stage_size > max_temp_bytes:
            raise StorageBudgetError("Staged output exceeds max_temp_bytes.")
        _publish_directory(staging, target)
        staging = None
        return EvidenceExtractionStats(
            source_row_count=source_rows,
            selected_key_count=len(selected),
            emitted_representative_count=emitted_count,
            omitted_representative_count=omitted_count,
            output_directory=target,
            source_sha256=source_hash,
        )
    except sqlite3.OperationalError as error:
        if scratch is not None and scratch.exists():
            shutil.rmtree(scratch)
        if staging is not None and staging.exists():
            shutil.rmtree(staging)
        message = str(error).lower()
        if "full" in message and ("database" in message or "disk" in message):
            raise StorageBudgetError(
                f"SQLite exhausted its temporary-storage reservation: {error}"
            ) from error
        raise
    except Exception:
        if scratch is not None and scratch.exists():
            shutil.rmtree(scratch)
        if staging is not None and staging.exists():
            shutil.rmtree(staging)
        raise


def _write_jsonl(
    path: Path,
    value: dict[str, Any],
    scratch: Path,
    staging: Path,
    max_temp_bytes: int,
    database_limit: int,
    journal_limit: int,
    staging_limit: int,
) -> None:
    mode = "a" if path.exists() else "w"
    with path.open(mode, encoding="utf-8", newline="") as stream:
        writer = _BudgetTextWriter(
            stream,
            staging,
            scratch,
            max_temp_bytes,
            database_limit,
            journal_limit,
            staging_limit,
        )
        writer.write(
            json.dumps(value, ensure_ascii=False, separators=(",", ":")) + "\n"
        )
        writer.flush()


def _write_outputs(
    staging: Path,
    scratch: Path,
    connection: sqlite3.Connection,
    summaries: list[tuple[str, int, int, int, int, str, int, int, int, int]],
    selected: dict[bytes, tuple[list[str], int]],
    max_temp_bytes: int,
    database_limit: int,
    journal_limit: int,
    staging_limit: int,
    metadata: dict[str, Any],
    started: float,
) -> None:
    selection_entries = list(selected.items())
    if metadata["selection_mode"] == "top_frequency":
        selection_entries.sort(key=lambda item: (-item[1][1], item[0]))
    selection_rank = {
        encoded: rank
        for rank, (encoded, _) in enumerate(selection_entries, start=1)
    }
    metadata["selected_keys"] = [
        {"key": values, "reported_row_count": count}
        for _, (values, count) in selection_entries
    ]
    with (staging / "selected_keys.jsonl").open(
        "w", encoding="utf-8", newline=""
    ) as stream:
        writer = _BudgetTextWriter(
            stream, staging, scratch, max_temp_bytes, database_limit, journal_limit, staging_limit
        )
        for rank, (encoded, (values, count)) in enumerate(
            sorted(selected.items()), start=1
        ):
            writer.write(
                json.dumps(
                    {
                        "key": values,
                        "reported_row_count": count,
                        "selection_rank": selection_rank[encoded],
                        "export_order": rank,
                    },
                    ensure_ascii=False,
                    separators=(",", ":"),
                )
                + "\n"
            )
        writer.flush()

    with (staging / "key_evidence_summary.csv").open(
        "w", encoding="utf-8", newline=""
    ) as stream:
        budget_writer = _BudgetTextWriter(
            stream, staging, scratch, max_temp_bytes, database_limit, journal_limit, staging_limit
        )
        writer = csv.writer(budget_writer, lineterminator="\n")
        writer.writerow(
            [
                "key_json",
                "reported_row_count",
                "observed_row_count",
                "distinct_full_row_count",
                "exact_duplicate_extra_rows",
                "classification",
                "representatives_emitted",
                "representatives_omitted",
                "representative_occurrences_emitted",
                "representative_occurrences_omitted",
                "evidence_truncated",
            ]
        )
        for row in summaries:
            writer.writerow([*row, str(row[7] > 0).lower()])
        budget_writer.flush()

    with (staging / "evidence_records.jsonl").open(
        "w", encoding="utf-8", newline=""
    ) as stream:
        writer = _BudgetTextWriter(
            stream, staging, scratch, max_temp_bytes, database_limit, journal_limit, staging_limit
        )
        emitted_global = 0
        per_key_emitted: dict[bytes, int] = {}
        for key_blob, fields_json, occurrences, first_ordinal in connection.execute(
            "SELECT key_blob, fields_json, occurrences, first_ordinal "
            "FROM row_variants ORDER BY key_blob, row_blob"
        ):
            key_blob_bytes = bytes(key_blob)
            key_values, _ = selected[key_blob_bytes]
            current = per_key_emitted.get(key_blob_bytes, 0)
            if current >= metadata["limits"]["max_representative_rows_per_key"]:
                continue
            if emitted_global >= metadata["limits"]["max_total_representative_rows"]:
                continue
            fields = json.loads(fields_json)
            evidence = {
                "candidate_key": key_values,
                "full_row_occurrences": int(occurrences),
                "first_source_record_ordinal": int(first_ordinal),
                "fields": dict(zip(_EXPECTED_HEADER, fields, strict=True)),
            }
            writer.write(
                json.dumps(evidence, ensure_ascii=False, separators=(",", ":")) + "\n"
            )
            per_key_emitted[key_blob_bytes] = current + 1
            emitted_global += 1
        writer.flush()

    metadata["output_files"] = {
        name: {"bytes": (staging / name).stat().st_size}
        for name in (
            "selected_keys.jsonl",
            "evidence_records.jsonl",
            "key_evidence_summary.csv",
        )
    }
    metadata["runtime_seconds"] = round(time.monotonic() - started, 6)
    _write_jsonl(
        staging / "extraction_metadata.json",
        metadata,
        scratch,
        staging,
        max_temp_bytes,
        database_limit,
        journal_limit,
        staging_limit,
    )


__all__ = [
    "EvidenceExtractionError",
    "EvidenceExtractionStats",
    "OutputSafetyError",
    "ProvenanceError",
    "StorageBudgetError",
    "extract_representative_rows",
]
