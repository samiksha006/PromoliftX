"""Synthetic-only tests for read-only basket consistency aggregation."""

from __future__ import annotations

import csv
import hashlib
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from src.data import basket_consistency as basket
from src.data.transaction_scan_runner import TRANSACTION_HEADER


HEADER = list(TRANSACTION_HEADER)


def row(
    household: str,
    basket_id: str,
    day: str,
    product: str,
    *,
    store: str = "s1",
    trans_time: str = "0946",
    week: str = "1",
    quantity: str = "1",
    coupon_disc: str = "",
) -> list[str]:
    return [
        household,
        basket_id,
        day,
        product,
        quantity,
        "2.00",
        store,
        "0",
        trans_time,
        week,
        coupon_disc,
        "0",
    ]


class BasketConsistencyTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary_directory = tempfile.TemporaryDirectory(
            prefix="promoliftx_basket_test_"
        )
        self.root = Path(self.temporary_directory.name)
        self.raw = self.root / "raw"
        self.raw.mkdir()
        self.outputs = self.root / "reports"
        self.outputs.mkdir()
        self.scratch = self.root / "scratch"
        self.scratch.mkdir()
        self.source = self.raw / "synthetic_transactions.csv"
        self.write_rows(
            [
                row("h1", "b1", "1", "p1"),
                row("h1", "b1", "1", "p1"),
                row("h1", "b1", "1", "p2"),
                row("h2", "b1", "1", "p1", store="s2", trans_time="946"),
                row("h1", "b2", "2", "p3", week="2"),
                row("h1", "b2", "2", "p3", week="2", quantity="2"),
                row("", "b3", "1", "p4", store="s3", trans_time="NA", week="2"),
                row("h3", "", "", "p5", store="s3", trans_time="", week=""),
                row("h1", "b4", "3", "p6", week=""),
                row("h3", "b5", "", "p7", week="3"),
            ],
            self.source,
        )
        self.manifest_path = self.root / "transaction_scan_manifest.json"
        self.write_manifest()

    def tearDown(self) -> None:
        self.temporary_directory.cleanup()

    @staticmethod
    def write_rows(rows: list[list[str]], path: Path) -> None:
        with path.open("w", encoding="utf-8", newline="") as stream:
            writer = csv.writer(stream, lineterminator="\n")
            writer.writerow(HEADER)
            writer.writerows(rows)

    def source_hash(self) -> str:
        return hashlib.sha256(self.source.read_bytes()).hexdigest()

    def write_manifest(self, *, digest: str | None = None, rows: int = 10) -> None:
        value = digest or self.source_hash()
        self.manifest_path.write_text(
            json.dumps(
                {
                    "completion_status": "succeeded",
                    "source_path": str(self.source.resolve()),
                    "source_sha256_baseline": value,
                    "source_sha256_before": value,
                    "source_sha256_after": value,
                    "source_row_count": rows,
                }
            ),
            encoding="utf-8",
        )

    def run_scan(
        self,
        name: str,
        *,
        chunk_size: int = 3,
        max_temp_bytes: int = 8 * 1024 * 1024,
    ) -> basket.BasketScanStats:
        return basket.scan_basket_consistency(
            self.source,
            scan_manifest_path=self.manifest_path,
            output_dir=self.outputs / name,
            temp_dir=self.scratch,
            chunk_size=chunk_size,
            max_temp_bytes=max_temp_bytes,
        )

    def read_csv(self, output: Path, name: str) -> list[dict[str, str]]:
        with (output / name).open(encoding="utf-8", newline="") as stream:
            return list(csv.DictReader(stream))

    def test_counts_baskets_repeated_products_and_conflicting_mappings(self) -> None:
        source_before = self.source.read_bytes()
        stats = self.run_scan("result")
        self.assertEqual(stats.row_count, 10)
        self.assertEqual(stats.complete_basket_rows, 8)
        self.assertEqual(stats.incomplete_basket_rows, 2)
        self.assertEqual(stats.distinct_baskets, 5)
        self.assertEqual(stats.repeated_product_groups, 2)
        self.assertEqual(stats.repeated_product_extra_rows, 2)

        output = stats.output_directory
        baskets = self.read_csv(output, "basket_summary.csv")
        h1_b1 = next(
            item
            for item in baskets
            if item["household_key"] == "h1" and item["BASKET_ID"] == "b1"
        )
        self.assertEqual(h1_b1["source_row_count"], "3")
        self.assertEqual(h1_b1["distinct_product_count"], "2")
        self.assertEqual(h1_b1["repeated_product_groups"], "1")
        self.assertEqual(h1_b1["repeated_product_extra_rows"], "1")

        relationships = self.read_csv(output, "basket_id_relationships.csv")
        b1 = next(item for item in relationships if item["BASKET_ID"] == "b1")
        self.assertEqual(b1["distinct_household_key"], "2")
        self.assertEqual(b1["distinct_STORE_ID"], "2")
        self.assertEqual(b1["distinct_TRANS_TIME"], "2")
        self.assertEqual(b1["household_key_multi_value"], "true")
        self.assertEqual(b1["STORE_ID_multi_value"], "true")
        self.assertEqual(b1["TRANS_TIME_multi_value"], "true")

        day_week = self.read_csv(output, "day_week_consistency.csv")
        day_one = next(
            item
            for item in day_week
            if item["direction"] == "DAY_TO_WEEK" and item["lexical_value"] == "1"
        )
        week_two = next(
            item
            for item in day_week
            if item["direction"] == "WEEK_TO_DAY" and item["lexical_value"] == "2"
        )
        self.assertEqual(day_one["associated_value_count"], "2")
        self.assertEqual(day_one["multi_value"], "true")
        self.assertEqual(week_two["associated_value_count"], "2")
        day_three = next(
            item
            for item in day_week
            if item["direction"] == "DAY_TO_WEEK" and item["lexical_value"] == "3"
        )
        week_three = next(
            item
            for item in day_week
            if item["direction"] == "WEEK_TO_DAY" and item["lexical_value"] == "3"
        )
        self.assertEqual(day_three["associated_value_count"], "0")
        self.assertEqual(day_three["missing_association_rows"], "1")
        self.assertEqual(week_three["associated_value_count"], "0")
        self.assertEqual(week_three["missing_association_rows"], "1")

        times = self.read_csv(output, "field_value_frequencies.csv")
        time_counts = {
            item["value"]: item["row_count"]
            for item in times
            if item["field"] == "TRANS_TIME"
        }
        self.assertEqual(time_counts["0946"], "7")
        self.assertEqual(time_counts["946"], "1")
        self.assertEqual(time_counts["NA"], "1")

        missing = {
            item["field"]: item["missing_row_count"]
            for item in self.read_csv(output, "missingness_summary.csv")
        }
        self.assertEqual(missing["household_key"], "1")
        self.assertEqual(missing["BASKET_ID"], "1")
        self.assertEqual(missing["DAY"], "2")
        self.assertEqual(missing["WEEK_NO"], "2")
        self.assertEqual(missing["TRANS_TIME"], "1")
        self.assertEqual(self.source.read_bytes(), source_before)
        self.assertEqual(list(self.scratch.iterdir()), [])

    def test_outputs_are_deterministic_across_chunk_sizes(self) -> None:
        first = self.run_scan("first", chunk_size=1).output_directory
        second = self.run_scan("second", chunk_size=7).output_directory
        data_files = {
            "basket_summary.csv",
            "repeated_products.csv",
            "basket_id_relationships.csv",
            "basket_id_mappings.csv",
            "day_week_mappings.csv",
            "day_week_consistency.csv",
            "field_value_frequencies.csv",
            "missingness_summary.csv",
            "trans_time_format_summary.csv",
        }
        for name in data_files:
            self.assertEqual((first / name).read_bytes(), (second / name).read_bytes(), name)

    def test_header_only_csv_produces_empty_counts(self) -> None:
        header_only = self.raw / "header_only.csv"
        self.write_rows([], header_only)
        digest = hashlib.sha256(header_only.read_bytes()).hexdigest()
        manifest = self.root / "header_only_manifest.json"
        manifest.write_text(
            json.dumps(
                {
                    "completion_status": "succeeded",
                    "source_path": str(header_only.resolve()),
                    "source_sha256_baseline": digest,
                    "source_sha256_before": digest,
                    "source_sha256_after": digest,
                    "source_row_count": 0,
                }
            ),
            encoding="utf-8",
        )
        stats = basket.scan_basket_consistency(
            header_only,
            scan_manifest_path=manifest,
            output_dir=self.outputs / "header_only_result",
            temp_dir=self.scratch,
            chunk_size=2,
            max_temp_bytes=8 * 1024 * 1024,
        )
        self.assertEqual(stats.row_count, 0)
        self.assertEqual(stats.distinct_baskets, 0)

    def test_provenance_hash_mismatch_fails_without_publication(self) -> None:
        self.write_manifest(digest="0" * 64)
        with self.assertRaisesRegex(basket.BasketScanError, "SHA-256"):
            self.run_scan("mismatch")
        self.assertFalse((self.outputs / "mismatch").exists())
        self.assertEqual(list(self.scratch.iterdir()), [])

    def test_source_change_after_parse_prevents_publication(self) -> None:
        original_hash = basket._sha256_file
        source_hash_calls = 0

        def mutate_before_post_hash(path: Path) -> str:
            nonlocal source_hash_calls
            if path == self.source.resolve():
                source_hash_calls += 1
                if source_hash_calls == 2:
                    content = self.source.read_bytes()
                    self.source.write_bytes(content.replace(b"0946", b"1946", 1))
            return original_hash(path)

        with patch.object(basket, "_sha256_file", side_effect=mutate_before_post_hash):
            with self.assertRaisesRegex(basket.BasketScanError, "changed"):
                self.run_scan("source_changed")
        self.assertFalse((self.outputs / "source_changed").exists())
        self.assertEqual(list(self.scratch.iterdir()), [])

    def test_malformed_width_fails_and_cleans_owned_paths(self) -> None:
        with self.source.open("a", encoding="utf-8", newline="") as stream:
            stream.write("short,row\n")
        self.write_manifest(rows=9)
        with self.assertRaisesRegex(basket.BasketScanError, "record"):
            self.run_scan("malformed")
        self.assertFalse((self.outputs / "malformed").exists())
        self.assertEqual(list(self.scratch.iterdir()), [])

    def test_sqlite_and_publication_failures_do_not_publish(self) -> None:
        with patch.object(basket.sqlite3, "connect", side_effect=sqlite3.OperationalError("synthetic")):
            with self.assertRaisesRegex(sqlite3.OperationalError, "synthetic"):
                self.run_scan("sqlite_failure")
        self.assertFalse((self.outputs / "sqlite_failure").exists())
        self.assertEqual(list(self.scratch.iterdir()), [])

        with patch.object(basket.os, "replace", side_effect=OSError("publish failure")):
            with self.assertRaisesRegex(OSError, "publish failure"):
                self.run_scan("publish_failure")
        self.assertFalse((self.outputs / "publish_failure").exists())
        self.assertEqual(list(self.scratch.iterdir()), [])
        self.assertEqual(
            [path for path in self.outputs.iterdir() if path.name.startswith(".")],
            [],
        )

    def test_output_write_failure_cleans_owned_paths(self) -> None:
        with patch.object(
            basket._BudgetWriter, "write", side_effect=OSError("synthetic write failure")
        ):
            with self.assertRaisesRegex(OSError, "synthetic write failure"):
                self.run_scan("write_failure")
        self.assertFalse((self.outputs / "write_failure").exists())
        self.assertEqual(list(self.scratch.iterdir()), [])
        self.assertEqual(
            [path for path in self.outputs.iterdir() if path.name.startswith(".")],
            [],
        )

    def test_actual_database_budget_exhaustion_is_not_published(self) -> None:
        rows = [
            row("household", f"basket-{index}", str(index), f"product-{index}")
            for index in range(1200)
        ]
        self.write_rows(rows, self.source)
        self.write_manifest(rows=len(rows))
        with self.assertRaises(basket.BasketStorageBudgetError):
            self.run_scan("database_budget", chunk_size=1000, max_temp_bytes=1024 * 1024)
        self.assertFalse((self.outputs / "database_budget").exists())
        self.assertEqual(list(self.scratch.iterdir()), [])

    def test_budget_and_existing_output_are_rejected(self) -> None:
        with self.assertRaises(basket.BasketStorageBudgetError):
            self.run_scan("too_small", max_temp_bytes=1024)
        self.assertFalse((self.outputs / "too_small").exists())

        existing = self.outputs / "existing"
        existing.mkdir()
        marker = existing / "keep.txt"
        marker.write_text("unchanged", encoding="utf-8")
        with self.assertRaises(FileExistsError):
            self.run_scan("existing")
        self.assertEqual(marker.read_text(encoding="utf-8"), "unchanged")


if __name__ == "__main__":
    unittest.main()
