"""Memory-bounded, read-only basket and transaction-context aggregation."""

from __future__ import annotations

import csv
import hashlib
import io
import json
import os
import shutil
import sqlite3
import struct
import tempfile
import time
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Generator, Iterable, Sequence

from src.data.transaction_scan_runner import TRANSACTION_HEADER


_FRAME = struct.Struct(">Q")
_PAGE_SIZE = 4096
_MIN_TEMP_BYTES = 1024 * 1024
_LEXICAL_FIELDS = (
    "household_key",
    "BASKET_ID",
    "DAY",
    "PRODUCT_ID",
    "STORE_ID",
    "TRANS_TIME",
    "WEEK_NO",
)
_BASKET_DIMENSIONS = ("household_key", "STORE_ID", "DAY", "TRANS_TIME")


class BasketScanError(RuntimeError):
    """Raised when a basket consistency scan cannot complete safely."""


class BasketStorageBudgetError(BasketScanError):
    """Raised when the configured disk-storage budget cannot be honored."""


@dataclass(frozen=True)
class BasketScanStats:
    """Scalar results returned only after output publication succeeds."""

    row_count: int
    complete_basket_rows: int
    incomplete_basket_rows: int
    distinct_baskets: int
    repeated_product_groups: int
    repeated_product_extra_rows: int
    output_directory: Path
    source_sha256: str


def _canonical(values: Sequence[str | None]) -> bytes:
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
def _hashed_text(path: Path, encoding: str) -> Generator[tuple[Any, Any], None, None]:
    digest = hashlib.sha256()
    raw = path.open("rb", buffering=0)
    text = io.TextIOWrapper(
        io.BufferedReader(_HashingRawReader(raw, digest)),
        encoding=encoding,
        errors="strict",
        newline="",
    )
    try:
        yield text, digest
    finally:
        text.close()


def _read_manifest(path: Path, source: Path) -> tuple[str, int]:
    try:
        manifest = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as error:
        raise BasketScanError(f"Could not read transaction scan manifest: {error}") from error
    if not isinstance(manifest, dict) or manifest.get("completion_status") != "succeeded":
        raise BasketScanError("Transaction scan manifest is not successfully complete.")
    if manifest.get("source_path") != str(source):
        raise BasketScanError("Scan manifest source path does not match the requested source.")
    source_hash = manifest.get("source_sha256_before")
    if (
        not isinstance(source_hash, str)
        or len(source_hash) != 64
        or any(character not in "0123456789abcdef" for character in source_hash)
        or manifest.get("source_sha256_after") != source_hash
        or manifest.get("source_sha256_baseline") != source_hash
    ):
        raise BasketScanError("Scan manifest source hashes are invalid or inconsistent.")
    row_count = manifest.get("source_row_count")
    if not isinstance(row_count, int) or isinstance(row_count, bool) or row_count < 0:
        raise BasketScanError("Scan manifest source row count is invalid.")
    return source_hash, row_count


def _budget_partitions(max_temp_bytes: int) -> tuple[int, int, int]:
    if max_temp_bytes < _MIN_TEMP_BYTES:
        raise BasketStorageBudgetError(
            f"max_temp_bytes must be at least {_MIN_TEMP_BYTES}."
        )
    database_limit = max_temp_bytes // 4
    journal_limit = max_temp_bytes // 2
    staging_limit = max_temp_bytes - database_limit - journal_limit
    journal_bound = (
        database_limit
        + (database_limit // _PAGE_SIZE) * 32
        + 64 * 1024
    )
    if journal_bound > journal_limit or staging_limit < 64 * 1024:
        raise BasketStorageBudgetError(
            "max_temp_bytes cannot reserve a bounded database, rollback journal, "
            "and output staging partition."
        )
    return database_limit, journal_limit, staging_limit


def _check_storage(
    scratch: Path,
    staging: Path,
    max_temp_bytes: int,
    database_limit: int,
    journal_limit: int,
    staging_limit: int,
) -> None:
    database_size = 0
    journal_size = 0
    for path in scratch.rglob("*"):
        if path.is_file():
            if path.name == "basket.sqlite":
                database_size += path.stat().st_size
            else:
                journal_size += path.stat().st_size
    staging_size = sum(
        path.stat().st_size for path in staging.rglob("*") if path.is_file()
    )
    if database_size > database_limit:
        raise BasketStorageBudgetError("SQLite database exceeded its reservation.")
    if journal_size > journal_limit:
        raise BasketStorageBudgetError("SQLite journal exceeded its reservation.")
    if staging_size > staging_limit:
        raise BasketStorageBudgetError("Staged output exceeded its reservation.")
    if database_size + journal_size + staging_size > max_temp_bytes:
        raise BasketStorageBudgetError("Combined temporary storage budget exceeded.")


class _BudgetWriter:
    def __init__(
        self,
        stream: Any,
        staging: Path,
        scratch: Path,
        max_temp_bytes: int,
        database_limit: int,
        journal_limit: int,
        staging_limit: int,
        staging_counter: list[int],
    ) -> None:
        self._stream = stream
        self._staging = staging
        self._scratch = scratch
        self._max_temp_bytes = max_temp_bytes
        self._database_limit = database_limit
        self._journal_limit = journal_limit
        self._staging_limit = staging_limit
        self._staging_counter = staging_counter
        self._since_check = 0
        self._csv_writer = csv.writer(self, lineterminator="\n")

    def writerow(self, row: Sequence[Any]) -> None:
        self._csv_writer.writerow(row)

    def write(self, text: str) -> int:
        size = len(text.encode("utf-8"))
        if self._staging_counter[0] + size > self._staging_limit:
            raise BasketStorageBudgetError("Staged output write exceeds its reservation.")
        written = self._stream.write(text)
        self._staging_counter[0] += size
        self._since_check += size
        if self._since_check >= 1024 * 1024:
            self.flush()
        return written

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
        self._since_check = 0


def _open_csv_writer(
    staging: Path,
    scratch: Path,
    name: str,
    limits: tuple[int, int, int, int],
    staging_counter: list[int],
) -> tuple[Any, Any]:
    stream = (staging / name).open("w", encoding="utf-8", newline="")
    writer = _BudgetWriter(stream, staging, scratch, *limits, staging_counter)
    return stream, writer


def _flush_batches(
    connection: sqlite3.Connection,
    *,
    baskets: dict[bytes, tuple[str, str, int]],
    basket_ids: dict[bytes, tuple[str, int]],
    products: dict[tuple[bytes, bytes], tuple[str, str, int]],
    mappings: dict[tuple[bytes, str, bytes], tuple[str, str, int]],
    missing_mappings: dict[tuple[bytes, str], tuple[str, int]],
    day_weeks: dict[tuple[bytes, bytes], tuple[str, str, int]],
    field_values: dict[tuple[str, bytes], tuple[str, int]],
    missing_fields: dict[str, int],
) -> None:
    connection.executemany(
        "INSERT INTO baskets VALUES (?, ?, ?, ?) "
        "ON CONFLICT(basket_blob) DO UPDATE SET row_count=row_count+excluded.row_count",
        ((sqlite3.Binary(key), household, basket, count) for key, (household, basket, count) in baskets.items()),
    )
    connection.executemany(
        "INSERT INTO basket_ids VALUES (?, ?, ?) "
        "ON CONFLICT(basket_blob) DO UPDATE SET row_count=row_count+excluded.row_count",
        ((sqlite3.Binary(key), basket, count) for key, (basket, count) in basket_ids.items()),
    )
    connection.executemany(
        "INSERT INTO products VALUES (?, ?, ?, ?, ?) "
        "ON CONFLICT(basket_blob, product_blob) DO UPDATE SET row_count=row_count+excluded.row_count",
        (
            (sqlite3.Binary(basket_key), sqlite3.Binary(product_key), basket_json, product, count)
            for (basket_key, product_key), (basket_json, product, count) in products.items()
        ),
    )
    connection.executemany(
        "INSERT INTO mappings VALUES (?, ?, ?, ?, ?, ?) "
        "ON CONFLICT(basket_blob, dimension, value_blob) DO UPDATE "
        "SET row_count=row_count+excluded.row_count",
        (
            (
                sqlite3.Binary(basket_key),
                dimension,
                sqlite3.Binary(value_key),
                basket_id,
                value,
                count,
            )
            for (basket_key, dimension, value_key), (basket_id, value, count) in mappings.items()
        ),
    )
    connection.executemany(
        "INSERT INTO missing_mappings VALUES (?, ?, ?, ?) "
        "ON CONFLICT(basket_blob, dimension) DO UPDATE "
        "SET row_count=row_count+excluded.row_count",
        (
            (sqlite3.Binary(key), dimension, basket_id, count)
            for (key, dimension), (basket_id, count) in missing_mappings.items()
        ),
    )
    connection.executemany(
        "INSERT INTO day_weeks VALUES (?, ?, ?, ?, ?) "
        "ON CONFLICT(day_blob, week_blob) DO UPDATE "
        "SET row_count=row_count+excluded.row_count",
        (
            (sqlite3.Binary(day_key), sqlite3.Binary(week_key), day, week, count)
            for (day_key, week_key), (day, week, count) in day_weeks.items()
        ),
    )
    connection.executemany(
        "INSERT INTO field_values VALUES (?, ?, ?, ?) "
        "ON CONFLICT(field, value_blob) DO UPDATE "
        "SET row_count=row_count+excluded.row_count",
        (
            (field, sqlite3.Binary(key), value, count)
            for (field, key), (value, count) in field_values.items()
        ),
    )
    connection.executemany(
        "INSERT INTO missing_fields VALUES (?, ?) "
        "ON CONFLICT(field) DO UPDATE SET row_count=row_count+excluded.row_count",
        missing_fields.items(),
    )


def _write_json(
    staging: Path,
    scratch: Path,
    limits: tuple[int, int, int, int],
    value: dict[str, Any],
    staging_counter: list[int],
) -> None:
    stream = (staging / "basket_scan_metadata.json").open(
        "w", encoding="utf-8", newline=""
    )
    try:
        writer = _BudgetWriter(stream, staging, scratch, *limits, staging_counter)
        writer.write(json.dumps(value, sort_keys=True, indent=2) + "\n")
        writer.flush()
    finally:
        stream.close()


def _write_day_week_summary(
    connection: sqlite3.Connection,
    staging: Path,
    scratch: Path,
    limits: tuple[int, int, int, int],
    staging_counter: list[int],
) -> None:
    stream, writer = _open_csv_writer(
        staging, scratch, "day_week_consistency.csv", limits, staging_counter
    )
    try:
        writer.writerow(
            [
                "direction",
                "lexical_value",
                "associated_value_count",
                "missing_association_rows",
                "multi_value",
            ]
        )
        for direction, sql, missing_dimension in (
            (
                "DAY_TO_WEEK",
                "SELECT day_blob, day, COUNT(*) FROM day_weeks "
                "GROUP BY day_blob, day ORDER BY day_blob",
                "DAY",
            ),
            (
                "WEEK_TO_DAY",
                "SELECT week_blob, week, COUNT(*) FROM day_weeks "
                "GROUP BY week_blob, week ORDER BY week_blob",
                "WEEK_NO",
            ),
        ):
            associations = iter(connection.execute(sql))
            missing = iter(
                connection.execute(
                    "SELECT value_blob, value, row_count FROM day_week_missing "
                    "WHERE dimension=? ORDER BY value_blob",
                    (missing_dimension,),
                )
            )
            association = next(associations, None)
            missing_value = next(missing, None)
            while association is not None or missing_value is not None:
                association_key = (
                    bytes(association[0]) if association is not None else None
                )
                missing_key = (
                    bytes(missing_value[0]) if missing_value is not None else None
                )
                if missing_key is None or (
                    association_key is not None and association_key < missing_key
                ):
                    writer.writerow(
                        [
                            direction,
                            association[1],
                            int(association[2]),
                            0,
                            str(int(association[2]) > 1).lower(),
                        ]
                    )
                    association = next(associations, None)
                elif association_key is None or missing_key < association_key:
                    writer.writerow(
                        [direction, missing_value[1], 0, int(missing_value[2]), "false"]
                    )
                    missing_value = next(missing, None)
                else:
                    writer.writerow(
                        [
                            direction,
                            association[1],
                            int(association[2]),
                            int(missing_value[2]),
                            str(int(association[2]) > 1).lower(),
                        ]
                    )
                    association = next(associations, None)
                    missing_value = next(missing, None)
        writer.flush()
    finally:
        stream.close()


def scan_basket_consistency(
    source_path: str | Path,
    *,
    scan_manifest_path: str | Path,
    output_dir: str | Path,
    temp_dir: str | Path,
    chunk_size: int = 50_000,
    max_temp_bytes: int,
    encoding: str = "utf-8-sig",
) -> BasketScanStats:
    """Aggregate basket relationships without retaining transaction rows."""
    source = Path(source_path).resolve()
    manifest_path = Path(scan_manifest_path).resolve()
    target = Path(output_dir).resolve()
    temporary_parent = Path(temp_dir).resolve()
    if not source.is_file() or not os.access(source, os.R_OK):
        raise FileNotFoundError(f"Transaction source is not readable: {source}")
    if target.exists():
        raise FileExistsError(f"Output directory already exists: {target}")
    if not target.parent.is_dir():
        raise FileNotFoundError(f"Output parent does not exist: {target.parent}")
    if not temporary_parent.is_dir():
        raise FileNotFoundError(f"Temporary directory does not exist: {temporary_parent}")
    if chunk_size < 1:
        raise ValueError("chunk_size must be greater than zero.")
    if (
        target == source.parent
        or source.parent in target.parents
        or target in source.parents
        or temporary_parent == source.parent
        or source.parent in temporary_parent.parents
        or temporary_parent in source.parents
    ):
        raise ValueError("Output and temporary paths must be outside the raw source tree.")
    database_limit, journal_limit, staging_limit = _budget_partitions(max_temp_bytes)
    limits = (max_temp_bytes, database_limit, journal_limit, staging_limit)
    expected_hash, expected_rows = _read_manifest(manifest_path, source)
    manifest_hash_before = _sha256_file(manifest_path)
    source_hash_before = _sha256_file(source)
    if source_hash_before != expected_hash:
        raise BasketScanError("Source SHA-256 does not match the completed scan manifest.")

    started = time.monotonic()
    scratch = Path(tempfile.mkdtemp(prefix="promoliftx_basket_", dir=temporary_parent))
    staging: Path | None = None
    database_path = scratch / "basket.sqlite"
    connection: sqlite3.Connection | None = None
    published = False
    row_count = 0
    complete_basket_rows = 0
    incomplete_basket_rows = 0
    distinct_baskets = 0
    repeated_product_groups = 0
    repeated_product_extra_rows = 0
    source_hash_during = ""
    source_hash_after = ""
    output_files: dict[str, dict[str, Any]] = {}

    try:
        staging = Path(
            tempfile.mkdtemp(prefix=f".{target.name}.tmp-", dir=target.parent)
        )
        temporary_free = shutil.disk_usage(temporary_parent).free
        output_free = shutil.disk_usage(target.parent).free
        if temporary_parent.drive.lower() == target.parent.drive.lower():
            if temporary_free < max_temp_bytes:
                raise BasketStorageBudgetError(
                    "Temporary volume lacks free space for max_temp_bytes."
                )
        elif (
            temporary_free < database_limit + journal_limit
            or output_free < staging_limit
        ):
            raise BasketStorageBudgetError(
                "Temporary or output volume lacks free space for its reserved partition."
            )
        connection = sqlite3.connect(database_path)
        connection.execute("PRAGMA page_size=4096")
        connection.execute("PRAGMA journal_mode=DELETE")
        connection.execute("PRAGMA synchronous=FULL")
        connection.execute("PRAGMA cache_size=-8192")
        connection.execute("PRAGMA temp_store=MEMORY")
        max_pages = database_limit // _PAGE_SIZE
        connection.execute(f"PRAGMA max_page_count={max_pages}")
        connection.executescript(
            """
            CREATE TABLE baskets (
                basket_blob BLOB PRIMARY KEY,
                household_key TEXT NOT NULL,
                basket_id TEXT NOT NULL,
                row_count INTEGER NOT NULL
            ) WITHOUT ROWID;
            CREATE TABLE product_stats (
                basket_blob BLOB PRIMARY KEY,
                distinct_products INTEGER NOT NULL,
                repeated_groups INTEGER NOT NULL,
                extra_rows INTEGER NOT NULL
            ) WITHOUT ROWID;
            CREATE TABLE basket_ids (
                basket_blob BLOB PRIMARY KEY,
                basket_id TEXT NOT NULL,
                row_count INTEGER NOT NULL
            ) WITHOUT ROWID;
            CREATE TABLE products (
                basket_blob BLOB NOT NULL,
                product_blob BLOB NOT NULL,
                basket_json TEXT NOT NULL,
                product_id TEXT NOT NULL,
                row_count INTEGER NOT NULL,
                PRIMARY KEY (basket_blob, product_blob)
            ) WITHOUT ROWID;
            CREATE TABLE mappings (
                basket_blob BLOB NOT NULL,
                dimension TEXT NOT NULL,
                value_blob BLOB NOT NULL,
                basket_id TEXT NOT NULL,
                value TEXT NOT NULL,
                row_count INTEGER NOT NULL,
                PRIMARY KEY (basket_blob, dimension, value_blob)
            ) WITHOUT ROWID;
            CREATE TABLE missing_mappings (
                basket_blob BLOB NOT NULL,
                dimension TEXT NOT NULL,
                basket_id TEXT NOT NULL,
                row_count INTEGER NOT NULL,
                PRIMARY KEY (basket_blob, dimension)
            ) WITHOUT ROWID;
            CREATE TABLE day_weeks (
                day_blob BLOB NOT NULL,
                week_blob BLOB NOT NULL,
                day TEXT NOT NULL,
                week TEXT NOT NULL,
                row_count INTEGER NOT NULL,
                PRIMARY KEY (day_blob, week_blob)
            ) WITHOUT ROWID;
            CREATE INDEX day_weeks_reverse_order
                ON day_weeks(week_blob, day_blob);
            CREATE TABLE day_week_missing (
                dimension TEXT NOT NULL,
                value_blob BLOB NOT NULL,
                value TEXT NOT NULL,
                row_count INTEGER NOT NULL,
                PRIMARY KEY (dimension, value_blob)
            ) WITHOUT ROWID;
            CREATE TABLE field_values (
                field TEXT NOT NULL,
                value_blob BLOB NOT NULL,
                value TEXT NOT NULL,
                row_count INTEGER NOT NULL,
                PRIMARY KEY (field, value_blob)
            ) WITHOUT ROWID;
            CREATE TABLE missing_fields (
                field TEXT PRIMARY KEY,
                row_count INTEGER NOT NULL
            ) WITHOUT ROWID;
            """
        )
        connection.commit()
        _check_storage(scratch, staging, *limits)

        header_indexes: dict[str, int] = {}
        batch_size = min(chunk_size, 10_000)
        rows_since_flush = 0
        baskets: dict[bytes, tuple[str, str, int]] = {}
        basket_ids: dict[bytes, tuple[str, int]] = {}
        products: dict[tuple[bytes, bytes], tuple[str, str, int]] = {}
        mappings: dict[tuple[bytes, str, bytes], tuple[str, str, int]] = {}
        missing_mappings: dict[tuple[bytes, str], tuple[str, int]] = {}
        day_weeks: dict[tuple[bytes, bytes], tuple[str, str, int]] = {}
        day_week_missing: dict[tuple[str, bytes], tuple[str, int]] = {}
        field_values: dict[tuple[str, bytes], tuple[str, int]] = {}
        missing_fields: dict[str, int] = {}

        def flush() -> None:
            nonlocal rows_since_flush
            if rows_since_flush == 0:
                return
            try:
                _flush_batches(
                    connection,
                    baskets=baskets,
                    basket_ids=basket_ids,
                    products=products,
                    mappings=mappings,
                    missing_mappings=missing_mappings,
                    day_weeks=day_weeks,
                    field_values=field_values,
                    missing_fields=missing_fields,
                )
                connection.executemany(
                    "INSERT INTO day_week_missing VALUES (?, ?, ?, ?) "
                    "ON CONFLICT(dimension, value_blob) DO UPDATE "
                    "SET row_count=row_count+excluded.row_count",
                    (
                        (
                            dimension,
                            sqlite3.Binary(value_blob),
                            value,
                            count,
                        )
                        for (dimension, value_blob), (value, count) in day_week_missing.items()
                    ),
                )
                connection.commit()
            except sqlite3.OperationalError as error:
                if "full" in str(error).casefold():
                    raise BasketStorageBudgetError(
                        "SQLite reached its configured database/journal storage limit."
                    ) from error
                raise
            _check_storage(scratch, staging, *limits)
            baskets.clear()
            basket_ids.clear()
            products.clear()
            mappings.clear()
            missing_mappings.clear()
            day_weeks.clear()
            day_week_missing.clear()
            field_values.clear()
            missing_fields.clear()
            rows_since_flush = 0

        with _hashed_text(source, encoding) as (text_stream, parse_digest):
            reader = csv.reader(text_stream, strict=True)
            try:
                header = next(reader)
            except StopIteration as error:
                raise BasketScanError("Transaction CSV has no header.") from error
            if tuple(header) != TRANSACTION_HEADER:
                raise BasketScanError("Transaction CSV header does not match the expected schema.")
            header_indexes = {column: index for index, column in enumerate(header)}

            for ordinal, values in enumerate(reader, start=2):
                if len(values) != len(header):
                    raise BasketScanError(
                        f"CSV record {ordinal} has {len(values)} fields; "
                        f"expected {len(header)}."
                    )
                row = [value if value != "" else None for value in values]
                row_count += 1
                rows_since_flush += 1

                for field in _LEXICAL_FIELDS:
                    value = row[header_indexes[field]]
                    if value is not None:
                        key = (field, _canonical((value,)))
                        stored = field_values.get(key)
                        field_values[key] = (value, 1 if stored is None else stored[1] + 1)
                for field in TRANSACTION_HEADER:
                    if row[header_indexes[field]] is None:
                        missing_fields[field] = missing_fields.get(field, 0) + 1

                household = row[header_indexes["household_key"]]
                basket_id = row[header_indexes["BASKET_ID"]]
                product = row[header_indexes["PRODUCT_ID"]]
                day = row[header_indexes["DAY"]]
                week = row[header_indexes["WEEK_NO"]]

                if household is not None and basket_id is not None:
                    complete_basket_rows += 1
                    basket_blob = _canonical((household, basket_id))
                    basket_json = json.dumps(
                        [household, basket_id], ensure_ascii=False, separators=(",", ":")
                    )
                    stored_basket = baskets.get(basket_blob)
                    baskets[basket_blob] = (
                        household,
                        basket_id,
                        1 if stored_basket is None else stored_basket[2] + 1,
                    )
                    if product is not None:
                        product_blob = _canonical((product,))
                        product_key = (basket_blob, product_blob)
                        stored_product = products.get(product_key)
                        products[product_key] = (
                            basket_json,
                            product,
                            1 if stored_product is None else stored_product[2] + 1,
                        )
                else:
                    incomplete_basket_rows += 1

                if basket_id is not None:
                    basket_id_blob = _canonical((basket_id,))
                    stored_id = basket_ids.get(basket_id_blob)
                    basket_ids[basket_id_blob] = (
                        basket_id,
                        1 if stored_id is None else stored_id[1] + 1,
                    )
                    for dimension in _BASKET_DIMENSIONS:
                        value = row[header_indexes[dimension]]
                        if value is None:
                            missing_key = (basket_id_blob, dimension)
                            stored_missing = missing_mappings.get(missing_key)
                            missing_mappings[missing_key] = (
                                basket_id,
                                1 if stored_missing is None else stored_missing[1] + 1,
                            )
                        else:
                            value_blob = _canonical((value,))
                            mapping_key = (basket_id_blob, dimension, value_blob)
                            stored_mapping = mappings.get(mapping_key)
                            mappings[mapping_key] = (
                                basket_id,
                                value,
                                1 if stored_mapping is None else stored_mapping[2] + 1,
                            )

                if day is not None and week is not None:
                    pair = (_canonical((day,)), _canonical((week,)))
                    stored_pair = day_weeks.get(pair)
                    day_weeks[pair] = (
                        day,
                        week,
                        1 if stored_pair is None else stored_pair[2] + 1,
                    )
                elif day is not None:
                    key = ("DAY", _canonical((day,)))
                    prior = day_week_missing.get(key)
                    day_week_missing[key] = (day, 1 if prior is None else prior[1] + 1)
                elif week is not None:
                    key = ("WEEK_NO", _canonical((week,)))
                    prior = day_week_missing.get(key)
                    day_week_missing[key] = (
                        week,
                        1 if prior is None else prior[1] + 1,
                    )

                if rows_since_flush >= batch_size:
                    flush()

            flush()
            source_hash_during = parse_digest.hexdigest()

        if row_count != expected_rows:
            raise BasketScanError("Parsed source row count differs from scan manifest.")
        source_hash_after = _sha256_file(source)
        manifest_hash_after = _sha256_file(manifest_path)
        if manifest_hash_before != manifest_hash_after:
            raise BasketScanError("Transaction scan manifest changed during basket scan.")
        if not (
            source_hash_before
            == source_hash_during
            == source_hash_after
            == expected_hash
        ):
            raise BasketScanError("Source SHA-256 changed before, during, or after parsing.")

        database_row_count = int(
            connection.execute("SELECT COUNT(*) FROM baskets").fetchone()[0]
        )
        distinct_baskets = database_row_count

        product_cursor = connection.execute(
            "SELECT basket_blob, row_count FROM products "
            "ORDER BY basket_blob, product_blob"
        )
        current_basket: bytes | None = None
        product_count = repeated_count = extra_count = 0
        product_stats_batch: list[tuple[Any, ...]] = []

        def flush_product_stats() -> None:
            if not product_stats_batch:
                return
            try:
                connection.executemany(
                    "INSERT INTO product_stats VALUES (?, ?, ?, ?)",
                    product_stats_batch,
                )
                connection.commit()
            except sqlite3.OperationalError as error:
                if "full" in str(error).casefold():
                    raise BasketStorageBudgetError(
                        "SQLite reached its configured database/journal storage limit."
                    ) from error
                raise
            product_stats_batch.clear()
            _check_storage(scratch, staging, *limits)

        for basket_blob, occurrences in product_cursor:
            basket_key = bytes(basket_blob)
            if current_basket is not None and basket_key != current_basket:
                product_stats_batch.append(
                    (
                        sqlite3.Binary(current_basket),
                        product_count,
                        repeated_count,
                        extra_count,
                    )
                )
                if len(product_stats_batch) >= batch_size:
                    flush_product_stats()
                product_count = repeated_count = extra_count = 0
            if basket_key != current_basket:
                current_basket = basket_key
            product_count += 1
            if occurrences > 1:
                repeated_count += 1
                extra_count += int(occurrences) - 1
        product_cursor.close()
        if current_basket is not None:
            product_stats_batch.append(
                (
                    sqlite3.Binary(current_basket),
                    product_count,
                    repeated_count,
                    extra_count,
                )
            )
        flush_product_stats()

        repeated_product_groups = int(
            connection.execute(
                "SELECT COUNT(*) FROM products WHERE row_count > 1"
            ).fetchone()[0]
        )
        repeated_product_extra_rows = int(
            connection.execute(
                "SELECT COALESCE(SUM(row_count - 1), 0) FROM products "
                "WHERE row_count > 1"
            ).fetchone()[0]
        )

        staging_counter = [0]
        stream, writer = _open_csv_writer(
            staging, scratch, "basket_summary.csv", limits, staging_counter
        )
        try:
            writer.writerow(
                [
                    "household_key",
                    "BASKET_ID",
                    "source_row_count",
                    "distinct_product_count",
                    "repeated_product_groups",
                    "repeated_product_extra_rows",
                ]
            )
            for household, basket_id, count, products_count, repeats, extras in connection.execute(
                "SELECT b.household_key, b.basket_id, b.row_count, "
                "COALESCE(p.distinct_products, 0), "
                "COALESCE(p.repeated_groups, 0), COALESCE(p.extra_rows, 0) "
                "FROM baskets b LEFT JOIN product_stats p USING (basket_blob) "
                "ORDER BY b.basket_blob"
            ):
                writer.writerow([household, basket_id, count, products_count, repeats, extras])
            writer.flush()
        finally:
            stream.close()

        stream, writer = _open_csv_writer(
            staging, scratch, "repeated_products.csv", limits, staging_counter
        )
        try:
            writer.writerow(
                ["household_key", "BASKET_ID", "PRODUCT_ID", "row_count", "extra_rows"]
            )
            for household, basket_id, product, count in connection.execute(
                "SELECT b.household_key, b.basket_id, p.product_id, p.row_count "
                "FROM products p JOIN baskets b USING (basket_blob) "
                "WHERE p.row_count > 1 ORDER BY p.basket_blob, p.product_blob"
            ):
                writer.writerow([household, basket_id, product, count, int(count) - 1])
            writer.flush()
        finally:
            stream.close()

        stream, writer = _open_csv_writer(
            staging, scratch, "basket_id_mappings.csv", limits, staging_counter
        )
        try:
            writer.writerow(["BASKET_ID", "dimension", "value", "row_count"])
            for basket_id, dimension, value, count in connection.execute(
                "SELECT basket_id, dimension, value, row_count FROM mappings "
                "ORDER BY basket_blob, dimension, value_blob"
            ):
                writer.writerow([basket_id, dimension, value, count])
            writer.flush()
        finally:
            stream.close()

        stream, writer = _open_csv_writer(
            staging,
            scratch,
            "basket_id_relationships.csv",
            limits,
            staging_counter,
        )
        try:
            dimensions = _BASKET_DIMENSIONS
            multi_value_counts = {dimension: 0 for dimension in dimensions}
            writer.writerow(
                [
                    "BASKET_ID",
                    "row_count",
                    *[f"distinct_{name}" for name in dimensions],
                    *[f"missing_{name}_rows" for name in dimensions],
                    *[f"{name}_multi_value" for name in dimensions],
                ]
            )
            for basket_blob, basket_id, count in connection.execute(
                "SELECT basket_blob, basket_id, row_count FROM basket_ids "
                "ORDER BY basket_blob"
            ):
                cardinalities = {
                    dimension: 0
                    for dimension in dimensions
                }
                for dimension, cardinality in connection.execute(
                    "SELECT dimension, COUNT(*) FROM mappings "
                    "WHERE basket_blob=? GROUP BY dimension",
                    (basket_blob,),
                ):
                    cardinalities[dimension] = int(cardinality)
                missing = {
                    dimension: 0
                    for dimension in dimensions
                }
                for dimension, rows_missing in connection.execute(
                    "SELECT dimension, row_count FROM missing_mappings "
                    "WHERE basket_blob=?",
                    (basket_blob,),
                ):
                    missing[dimension] = int(rows_missing)
                for dimension in dimensions:
                    if cardinalities[dimension] > 1:
                        multi_value_counts[dimension] += 1
                writer.writerow(
                    [
                        basket_id,
                        count,
                        *[cardinalities[name] for name in dimensions],
                        *[missing[name] for name in dimensions],
                        *[str(cardinalities[name] > 1).lower() for name in dimensions],
                    ]
                )
            writer.flush()
        finally:
            stream.close()

        stream, writer = _open_csv_writer(
            staging, scratch, "day_week_mappings.csv", limits, staging_counter
        )
        try:
            writer.writerow(["DAY", "WEEK_NO", "row_count"])
            for day, week, count in connection.execute(
                "SELECT day, week, row_count FROM day_weeks "
                "ORDER BY day_blob, week_blob"
            ):
                writer.writerow([day, week, count])
            writer.flush()
        finally:
            stream.close()
        _write_day_week_summary(
            connection, staging, scratch, limits, staging_counter
        )

        stream, writer = _open_csv_writer(
            staging, scratch, "field_value_frequencies.csv", limits, staging_counter
        )
        try:
            writer.writerow(["field", "value", "row_count"])
            for field, value, count in connection.execute(
                "SELECT field, value, row_count FROM field_values "
                "ORDER BY field, value_blob"
            ):
                writer.writerow([field, value, count])
            writer.flush()
        finally:
            stream.close()

        stream, writer = _open_csv_writer(
            staging, scratch, "missingness_summary.csv", limits, staging_counter
        )
        try:
            writer.writerow(["field", "missing_row_count", "total_rows"])
            for field in TRANSACTION_HEADER:
                row = connection.execute(
                    "SELECT row_count FROM missing_fields WHERE field=?", (field,)
                ).fetchone()
                writer.writerow([field, int(row[0]) if row else 0, row_count])
            writer.flush()
        finally:
            stream.close()

        stream, writer = _open_csv_writer(
            staging,
            scratch,
            "trans_time_format_summary.csv",
            limits,
            staging_counter,
        )
        try:
            writer.writerow(["format_category", "distinct_values", "row_count"])
            categories: dict[str, list[int]] = {}
            for value, count in connection.execute(
                "SELECT value, row_count FROM field_values "
                "WHERE field='TRANS_TIME' ORDER BY value_blob"
            ):
                category = (
                    f"digits_length_{len(value)}"
                    if value.isascii() and value.isdigit()
                    else "non_digit"
                )
                aggregate = categories.setdefault(category, [0, 0])
                aggregate[0] += 1
                aggregate[1] += int(count)
            missing_time = connection.execute(
                "SELECT row_count FROM missing_fields WHERE field='TRANS_TIME'"
            ).fetchone()
            if missing_time:
                categories["missing"] = [0, int(missing_time[0])]
            for category in sorted(categories):
                writer.writerow([category, *categories[category]])
            writer.flush()
        finally:
            stream.close()

        _check_storage(scratch, staging, *limits)
        output_files = {
            path.name: {
                "bytes": path.stat().st_size,
                "sha256": _sha256_file(path),
            }
            for path in sorted(staging.iterdir())
            if path.is_file()
        }
        repeated_baskets = int(
            connection.execute(
                "SELECT COUNT(*) FROM baskets WHERE row_count > 1"
            ).fetchone()[0]
        )
        metadata = {
            "schema_version": 1,
            "status": "succeeded",
            "source_path": str(source),
            "source_sha256": expected_hash,
            "source_sha256_before": source_hash_before,
            "source_sha256_during_parse": source_hash_during,
            "source_sha256_after": source_hash_after,
            "scan_manifest_path": str(manifest_path),
            "source_row_count": row_count,
            "complete_basket_rows": complete_basket_rows,
            "incomplete_basket_rows": incomplete_basket_rows,
            "distinct_household_baskets": distinct_baskets,
            "baskets_with_multiple_source_rows": repeated_baskets,
            "repeated_product_groups": repeated_product_groups,
            "repeated_product_extra_rows": repeated_product_extra_rows,
            "basket_id_multi_value_counts": multi_value_counts,
            "chunk_size": chunk_size,
            "effective_batch_size": batch_size,
            "max_temp_bytes": max_temp_bytes,
            "sqlite_database_limit_bytes": database_limit,
            "sqlite_journal_limit_bytes": journal_limit,
            "output_staging_limit_bytes": staging_limit,
            "encoding": encoding,
            "runtime_seconds": round(time.monotonic() - started, 6),
            "output_files": output_files,
            "limitations": [
                "Observed repetitions and multi-valued mappings are not error classifications.",
                "No calendar date or week rule is inferred from DAY and WEEK_NO.",
                "TRANS_TIME is compared and reported as exact source text.",
            ],
        }
        _write_json(staging, scratch, limits, metadata, staging_counter)
        _check_storage(scratch, staging, *limits)
        connection.close()
        connection = None
        shutil.rmtree(scratch)
        if target.exists():
            raise FileExistsError(f"Output directory already exists: {target}")
        os.replace(staging, target)
        published = True
        return BasketScanStats(
            row_count=row_count,
            complete_basket_rows=complete_basket_rows,
            incomplete_basket_rows=incomplete_basket_rows,
            distinct_baskets=distinct_baskets,
            repeated_product_groups=repeated_product_groups,
            repeated_product_extra_rows=repeated_product_extra_rows,
            output_directory=target,
            source_sha256=expected_hash,
        )
    except Exception:
        if connection is not None:
            connection.close()
        raise
    finally:
        if scratch.exists():
            shutil.rmtree(scratch)
        if not published and staging is not None and staging.exists():
            shutil.rmtree(staging)


__all__ = [
    "BasketScanError",
    "BasketScanStats",
    "BasketStorageBudgetError",
    "scan_basket_consistency",
]
