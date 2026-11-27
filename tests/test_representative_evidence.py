"""Synthetic-only tests for representative transaction evidence extraction."""

from __future__ import annotations

import csv
import hashlib
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from src.data import representative_evidence as evidence
from src.data.duplicate_scanner import scan_csv


HEADER = [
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
]
KEY_B = ["household_key", "BASKET_ID", "PRODUCT_ID"]
KEY_C = ["BASKET_ID", "PRODUCT_ID", "STORE_ID"]
KEY_D = ["household_key", "BASKET_ID"]
KEY_E = [
    "household_key",
    "BASKET_ID",
    "DAY",
    "STORE_ID",
    "TRANS_TIME",
    "PRODUCT_ID",
]


def transaction_row(
    household: str,
    basket: str,
    product: str,
    *,
    quantity: str = "1",
    day: str = "1",
    store: str = "2",
    trans_time: str = "0946",
    coupon_disc: str = "",
) -> list[str]:
    return [
        household,
        basket,
        day,
        product,
        quantity,
        "3.25",
        store,
        "0.00",
        trans_time,
        "1",
        coupon_disc,
        "0.00",
    ]


class RepresentativeEvidenceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary_directory = tempfile.TemporaryDirectory(
            prefix="promoliftx_evidence_test_"
        )
        self.root = Path(self.temporary_directory.name)
        self.scratch = self.root / "scratch"
        self.scratch.mkdir()

    def tearDown(self) -> None:
        self.temporary_directory.cleanup()

    def write_source(self, rows: list[list[str]], name: str = "synthetic.csv") -> Path:
        path = self.root / name
        with path.open("w", encoding="utf-8", newline="") as stream:
            writer = csv.writer(stream, lineterminator="\n")
            writer.writerow(HEADER)
            writer.writerows(rows)
        return path

    @staticmethod
    def sha256(path: Path) -> str:
        return hashlib.sha256(path.read_bytes()).hexdigest()

    def create_scan_outputs(
        self,
        source: Path,
        key_columns: list[str] = KEY_B,
        name: str = "scan",
    ) -> tuple[Path, Path]:
        scan_dir = self.root / name
        scan_csv(
            source,
            key_columns=key_columns,
            execution_mode="candidate_only",
            chunk_size=2,
            output_dir=scan_dir,
            temp_dir=self.scratch,
        )
        metadata_path = scan_dir / "scan_metadata.json"
        frequency_path = scan_dir / "candidate_key_frequencies.csv"
        metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
        provenance = {
            "schema_version": 1,
            "completion_status": "succeeded",
            "source_path": str(source.resolve()),
            "source_csv_sha256": self.sha256(source),
            "candidate_frequency_file": "candidate_key_frequencies.csv",
            "candidate_frequency_sha256": self.sha256(frequency_path),
            "scanner_metadata_file": "scan_metadata.json",
            "scanner_metadata_sha256": self.sha256(metadata_path),
            "key_columns": key_columns,
            "execution_mode": "candidate_only",
            "source_row_count": metadata["row_count"],
            "scanner_version": "synthetic-test",
            "scan_configuration": {
                "chunk_size": 2,
                "merge_fan_in": 32,
                "encoding": "utf-8-sig",
            },
        }
        provenance_path = scan_dir / "scan_provenance.json"
        provenance_path.write_text(
            json.dumps(provenance, sort_keys=True, indent=2) + "\n",
            encoding="utf-8",
        )
        return scan_dir, provenance_path

    def extract(
        self,
        source: Path,
        scan_dir: Path,
        provenance_path: Path,
        *,
        key_columns: list[str] = KEY_B,
        output_name: str = "evidence",
        selected_keys_path: Path | None = None,
        max_selected_keys: int = 20,
        max_per_key: int = 20,
        max_total: int = 100,
        chunk_size: int = 2,
        max_temp_bytes: int = 8 * 1024 * 1024,
    ) -> evidence.EvidenceExtractionStats:
        return evidence.extract_representative_rows(
            source,
            frequency_output_dir=scan_dir,
            key_columns=key_columns,
            output_dir=self.root / output_name,
            provenance_manifest_path=provenance_path,
            selected_keys_path=selected_keys_path,
            max_selected_keys=max_selected_keys,
            max_representative_rows_per_key=max_per_key,
            max_total_representative_rows=max_total,
            chunk_size=chunk_size,
            temp_dir=self.scratch,
            sqlite_cache_kib=256,
            max_temp_bytes=max_temp_bytes,
        )

    def read_evidence(self, output: Path) -> list[dict[str, object]]:
        return [
            json.loads(line)
            for line in (output / "evidence_records.jsonl")
            .read_text(encoding="utf-8")
            .splitlines()
        ]

    def test_exact_repeated_rows_and_candidate_variants_are_classified(self) -> None:
        source = self.write_source(
            [
                transaction_row("h1", "b1", "p1"),
                transaction_row("h1", "b1", "p1"),
                transaction_row("h1", "b1", "p2", quantity="2"),
                transaction_row("h1", "b1", "p2", quantity="3"),
            ]
        )
        scan_dir, provenance = self.create_scan_outputs(source)
        stats = self.extract(source, scan_dir, provenance)
        output = stats.output_directory
        with (output / "key_evidence_summary.csv").open(
            encoding="utf-8", newline=""
        ) as stream:
            summary = list(csv.DictReader(stream))
        by_key = {
            tuple(json.loads(row["key_json"])): row for row in summary
        }
        self.assertEqual(by_key[("h1", "b1", "p1")]["classification"], "all_rows_identical")
        self.assertEqual(by_key[("h1", "b1", "p1")]["exact_duplicate_extra_rows"], "1")
        self.assertEqual(
            by_key[("h1", "b1", "p2")]["classification"],
            "multiple_full_row_values",
        )
        self.assertEqual(stats.emitted_representative_count, 3)
        self.assertEqual(
            {
                "selected_keys.jsonl",
                "evidence_records.jsonl",
                "key_evidence_summary.csv",
                "extraction_metadata.json",
            },
            {path.name for path in output.iterdir()},
        )
        metadata = json.loads(
            (output / "extraction_metadata.json").read_text(encoding="utf-8")
        )
        self.assertEqual(metadata["status"], "succeeded")
        self.assertEqual(metadata["source_sha256"], self.sha256(source))
        self.assertEqual(metadata["execution_mode"], "candidate_only")
        self.assertEqual(metadata["key_columns"], KEY_B)
        self.assertEqual(metadata["selected_key_count"], 2)

    def test_text_null_na_and_leading_zero_values_are_preserved(self) -> None:
        source = self.write_source(
            [
                transaction_row("001", "1", "1.0", trans_time="0946", coupon_disc=""),
                transaction_row("001", "1", "1.0", trans_time="0946", coupon_disc=""),
                transaction_row("NA", "1.0", "001", trans_time="946", coupon_disc="NA"),
                transaction_row("NA", "1.0", "001", trans_time="946", coupon_disc="NA"),
                transaction_row("", "b", "p"),
            ]
        )
        scan_dir, provenance = self.create_scan_outputs(source)
        stats = self.extract(source, scan_dir, provenance)
        rows = self.read_evidence(stats.output_directory)
        by_household = {row["fields"]["household_key"]: row["fields"] for row in rows}
        first = by_household["001"]
        second = by_household["NA"]
        self.assertEqual(first["TRANS_TIME"], "0946")
        self.assertIsNone(first["COUPON_DISC"])
        self.assertEqual(second["COUPON_DISC"], "NA")
        self.assertEqual(second["TRANS_TIME"], "946")
        self.assertEqual(stats.source_row_count, 5)
        self.assertEqual(stats.selected_key_count, 2)

    def test_all_candidate_key_configurations_work(self) -> None:
        source = self.write_source(
            [
                transaction_row("h1", "b1", "p1"),
                transaction_row("h1", "b1", "p1", quantity="2"),
            ]
        )
        for index, key_columns in enumerate((KEY_B, KEY_C, KEY_D, KEY_E)):
            with self.subTest(key_columns=key_columns):
                scan_dir, provenance = self.create_scan_outputs(
                    source, key_columns, f"scan-{index}"
                )
                stats = self.extract(
                    source,
                    scan_dir,
                    provenance,
                    key_columns=key_columns,
                    output_name=f"evidence-{index}",
                )
                self.assertEqual(stats.selected_key_count, 1)

    def test_top_key_ties_use_canonical_key_order(self) -> None:
        source = self.write_source(
            [
                transaction_row("b", "basket", "p"),
                transaction_row("b", "basket", "p", quantity="2"),
                transaction_row("a", "basket", "p"),
                transaction_row("a", "basket", "p", quantity="2"),
            ]
        )
        scan_dir, provenance = self.create_scan_outputs(source)
        stats = self.extract(
            source, scan_dir, provenance, max_selected_keys=1
        )
        selected = json.loads(
            (stats.output_directory / "selected_keys.jsonl")
            .read_text(encoding="utf-8")
            .splitlines()[0]
        )
        self.assertEqual(selected["key"], ["a", "basket", "p"])

    def test_outputs_are_deterministic_across_chunk_sizes(self) -> None:
        source = self.write_source(
            [
                transaction_row("z", "b", "p", quantity="2"),
                transaction_row("a", "b", "p"),
                transaction_row("z", "b", "p", quantity="3"),
                transaction_row("a", "b", "p", quantity="2"),
                transaction_row("a", "b", "p"),
            ]
        )
        scan_dir, provenance = self.create_scan_outputs(source)
        first = self.extract(
            source, scan_dir, provenance, output_name="evidence-chunk-1", chunk_size=1
        )
        second = self.extract(
            source, scan_dir, provenance, output_name="evidence-chunk-4", chunk_size=4
        )
        for filename in (
            "selected_keys.jsonl",
            "evidence_records.jsonl",
            "key_evidence_summary.csv",
        ):
            self.assertEqual(
                (first.output_directory / filename).read_bytes(),
                (second.output_directory / filename).read_bytes(),
            )

    def test_per_key_and_global_caps_count_all_omissions(self) -> None:
        rows = [
            transaction_row("a", "b", "p", quantity="1"),
            transaction_row("a", "b", "p", quantity="1"),
            transaction_row("a", "b", "p", quantity="2"),
            transaction_row("a", "b", "p", quantity="3"),
            transaction_row("b", "b", "p", quantity="1"),
            transaction_row("b", "b", "p", quantity="2"),
            transaction_row("b", "b", "p", quantity="3"),
        ]
        source = self.write_source(rows)
        scan_dir, provenance = self.create_scan_outputs(source)
        stats = self.extract(
            source,
            scan_dir,
            provenance,
            max_per_key=2,
            max_total=2,
        )
        self.assertEqual(stats.emitted_representative_count, 2)
        self.assertEqual(stats.omitted_representative_count, 4)
        with (stats.output_directory / "key_evidence_summary.csv").open(
            encoding="utf-8", newline=""
        ) as stream:
            summary = list(csv.DictReader(stream))
        by_key = {tuple(json.loads(row["key_json"])): row for row in summary}
        self.assertEqual(
            by_key[("a", "b", "p")]["representatives_omitted"], "1"
        )
        self.assertEqual(
            by_key[("a", "b", "p")]["representative_occurrences_omitted"], "1"
        )
        self.assertEqual(
            by_key[("b", "b", "p")]["representatives_omitted"], "3"
        )
        self.assertEqual(
            by_key[("b", "b", "p")]["representative_occurrences_omitted"], "3"
        )

    def test_explicit_selected_key_manifest_is_validated(self) -> None:
        source = self.write_source(
            [
                transaction_row("h", "b", "p"),
                transaction_row("h", "b", "p", quantity="2"),
                transaction_row("x", "b", "p"),
                transaction_row("x", "b", "p", quantity="2"),
            ]
        )
        scan_dir, provenance = self.create_scan_outputs(source)
        provenance_hash = self.sha256(provenance)
        selected_path = self.root / "selection.jsonl"
        selected_path.write_text(
            json.dumps(
                {
                    "manifest": {
                        "schema_version": 1,
                        "key_columns": KEY_B,
                        "provenance_sha256": provenance_hash,
                        "frequency_output_dir": str(scan_dir.resolve()),
                    }
                }
            )
            + "\n"
            + json.dumps(
                {"key": ["x", "b", "p"], "reported_row_count": 2}
            )
            + "\n",
            encoding="utf-8",
        )
        stats = self.extract(
            source,
            scan_dir,
            provenance,
            selected_keys_path=selected_path,
        )
        self.assertEqual(stats.selected_key_count, 1)
        selected = json.loads(
            (stats.output_directory / "selected_keys.jsonl")
            .read_text(encoding="utf-8")
            .splitlines()[0]
        )
        self.assertEqual(selected["key"], ["x", "b", "p"])

    def test_provenance_hash_mismatch_fails_without_publication(self) -> None:
        source = self.write_source(
            [transaction_row("h", "b", "p"), transaction_row("h", "b", "p")]
        )
        scan_dir, provenance = self.create_scan_outputs(source)
        with (scan_dir / "candidate_key_frequencies.csv").open(
            "a", encoding="utf-8"
        ) as stream:
            stream.write("")
        (scan_dir / "candidate_key_frequencies.csv").write_bytes(
            (scan_dir / "candidate_key_frequencies.csv").read_bytes() + b"\n"
        )
        with self.assertRaisesRegex(evidence.ProvenanceError, "SHA-256"):
            self.extract(source, scan_dir, provenance)
        self.assertFalse((self.root / "evidence").exists())
        self.assertEqual(list(self.scratch.iterdir()), [])

    def test_source_hash_mismatch_fails_before_extraction(self) -> None:
        source = self.write_source(
            [transaction_row("h", "b", "p"), transaction_row("h", "b", "p")]
        )
        scan_dir, provenance = self.create_scan_outputs(source)
        source.write_bytes(source.read_bytes() + b"\n")
        with self.assertRaisesRegex(evidence.ProvenanceError, "Source CSV SHA-256"):
            self.extract(source, scan_dir, provenance)
        self.assertFalse((self.root / "evidence").exists())

    def test_source_hash_change_detected_after_parse(self) -> None:
        source = self.write_source(
            [transaction_row("h", "b", "p"), transaction_row("h", "b", "p")]
        )
        scan_dir, provenance = self.create_scan_outputs(source)
        original_hash = evidence._sha256_file
        source_calls = 0

        def altered_hash(path: Path) -> str:
            nonlocal source_calls
            result = original_hash(path)
            if path == source.resolve():
                source_calls += 1
                if source_calls == 2:
                    return "0" * 64
            return result

        with patch.object(evidence, "_sha256_file", side_effect=altered_hash):
            with self.assertRaisesRegex(evidence.ProvenanceError, "changed"):
                self.extract(source, scan_dir, provenance)
        self.assertFalse((self.root / "evidence").exists())
        self.assertEqual(list(self.scratch.iterdir()), [])

    def test_malformed_record_width_fails_and_cleans_owned_paths(self) -> None:
        source = self.write_source(
            [transaction_row("h", "b", "p"), transaction_row("h", "b", "p")]
        )
        scan_dir, provenance = self.create_scan_outputs(source)
        malformed = source.read_text(encoding="utf-8").replace(
            "h,b,1,p,1,3.25,2,0.00,0946,1,,0.00",
            "h,b,1,p,1,3.25,2,0.00,0946,1,",
            1,
        )
        source.write_text(malformed, encoding="utf-8", newline="")
        provenance_data = json.loads(provenance.read_text(encoding="utf-8"))
        provenance_data["source_csv_sha256"] = self.sha256(source)
        provenance.write_text(json.dumps(provenance_data), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "CSV record"):
            self.extract(source, scan_dir, provenance)
        self.assertFalse((self.root / "evidence").exists())
        self.assertEqual(list(self.scratch.iterdir()), [])
        self.assertEqual(list(self.root.glob(".evidence.tmp-*")), [])

    def test_sqlite_failure_cleans_owned_paths(self) -> None:
        source = self.write_source(
            [transaction_row("h", "b", "p"), transaction_row("h", "b", "p")]
        )
        scan_dir, provenance = self.create_scan_outputs(source)
        with patch.object(
            evidence.sqlite3,
            "connect",
            side_effect=sqlite3.OperationalError("synthetic sqlite failure"),
        ):
            with self.assertRaisesRegex(
                sqlite3.OperationalError, "synthetic sqlite failure"
            ):
                self.extract(source, scan_dir, provenance)
        self.assertFalse((self.root / "evidence").exists())
        self.assertEqual(list(self.scratch.iterdir()), [])
        self.assertEqual(list(self.root.glob(".evidence.tmp-*")), [])

    def test_small_temporary_budget_fails_explicitly(self) -> None:
        source = self.write_source(
            [transaction_row("h", "b", "p"), transaction_row("h", "b", "p")]
        )
        scan_dir, provenance = self.create_scan_outputs(source)
        with self.assertRaisesRegex(evidence.StorageBudgetError, "at least"):
            self.extract(
                source, scan_dir, provenance, max_temp_bytes=128 * 1024
            )

    def test_staging_writer_refuses_write_past_partition(self) -> None:
        staging = self.root / "staging-limit"
        staging.mkdir()
        scratch = self.root / "scratch-limit"
        scratch.mkdir()
        maximum = 1024 * 1024
        database_limit, journal_limit, staging_limit = evidence._budget_partitions(
            maximum
        )
        output_path = staging / "bounded.txt"
        with output_path.open("w", encoding="utf-8") as stream:
            writer = evidence._BudgetTextWriter(
                stream,
                staging,
                scratch,
                maximum,
                database_limit,
                journal_limit,
                staging_limit,
            )
            with self.assertRaises(evidence.StorageBudgetError):
                writer.write("x" * (staging_limit + 1))

    def test_temporary_database_budget_exhaustion_does_not_publish(self) -> None:
        large = "x" * 110_000
        rows = [
            transaction_row("h", "b", "p", quantity="1"),
            transaction_row("h", "b", "p", quantity="2"),
            transaction_row("h", "b", "p", quantity="3"),
        ]
        rows[0][5] = large
        rows[1][5] = large + "y"
        rows[2][5] = large + "z"
        source = self.write_source(rows)
        scan_dir, provenance = self.create_scan_outputs(source)
        with self.assertRaisesRegex(evidence.StorageBudgetError, "reservation"):
            self.extract(
                source, scan_dir, provenance, max_temp_bytes=1024 * 1024
            )
        self.assertFalse((self.root / "evidence").exists())
        self.assertEqual(list(self.scratch.iterdir()), [])
        self.assertEqual(list(self.root.glob(".evidence.tmp-*")), [])

    def test_output_write_failure_does_not_publish(self) -> None:
        source = self.write_source(
            [transaction_row("h", "b", "p"), transaction_row("h", "b", "p")]
        )
        scan_dir, provenance = self.create_scan_outputs(source)
        with patch.object(
            evidence._BudgetTextWriter,
            "write",
            side_effect=OSError("synthetic output write failure"),
        ):
            with self.assertRaisesRegex(OSError, "synthetic output write failure"):
                self.extract(source, scan_dir, provenance)
        self.assertFalse((self.root / "evidence").exists())
        self.assertEqual(list(self.scratch.iterdir()), [])
        self.assertEqual(list(self.root.glob(".evidence.tmp-*")), [])

    def test_atomic_publication_failure_cleans_staging_and_scratch(self) -> None:
        source = self.write_source(
            [transaction_row("h", "b", "p"), transaction_row("h", "b", "p")]
        )
        scan_dir, provenance = self.create_scan_outputs(source)
        actual_publish = evidence._publish_directory
        publish_calls = 0

        def fail_final_publish(source_path: Path, target_path: Path) -> None:
            nonlocal publish_calls
            publish_calls += 1
            if publish_calls == 2:
                raise OSError("synthetic publish failure")
            actual_publish(source_path, target_path)

        with patch.object(
            evidence,
            "_publish_directory",
            side_effect=fail_final_publish,
        ):
            with self.assertRaisesRegex(OSError, "synthetic publish failure"):
                self.extract(source, scan_dir, provenance)
        self.assertFalse((self.root / "evidence").exists())
        self.assertEqual(list(self.scratch.iterdir()), [])
        self.assertEqual(list(self.root.glob(".evidence.tmp-*")), [])

    def test_existing_output_directory_is_never_overwritten(self) -> None:
        source = self.write_source(
            [transaction_row("h", "b", "p"), transaction_row("h", "b", "p")]
        )
        scan_dir, provenance = self.create_scan_outputs(source)
        existing = self.root / "evidence"
        existing.mkdir()
        sentinel = existing / "keep.txt"
        sentinel.write_text("unchanged", encoding="utf-8")
        with self.assertRaises(FileExistsError):
            self.extract(source, scan_dir, provenance)
        self.assertEqual(sentinel.read_text(encoding="utf-8"), "unchanged")

    def test_source_is_unchanged_after_successful_extraction(self) -> None:
        source = self.write_source(
            [transaction_row("h", "b", "p"), transaction_row("h", "b", "p")]
        )
        before = source.read_bytes()
        scan_dir, provenance = self.create_scan_outputs(source)
        self.extract(source, scan_dir, provenance)
        self.assertEqual(source.read_bytes(), before)
        self.assertEqual(list(self.scratch.iterdir()), [])

    def test_canonical_equality_encoding_distinguishes_text_and_null(self) -> None:
        self.assertNotEqual(
            evidence._canonical_fields(["001"]),
            evidence._canonical_fields(["1"]),
        )
        self.assertNotEqual(
            evidence._canonical_fields(["0946"]),
            evidence._canonical_fields(["946"]),
        )
        self.assertNotEqual(
            evidence._canonical_fields([None]),
            evidence._canonical_fields([""]),
        )


if __name__ == "__main__":
    unittest.main()
