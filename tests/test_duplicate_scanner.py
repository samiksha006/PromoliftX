"""Synthetic-only tests for the reusable CSV duplicate scanner."""

from __future__ import annotations

import csv
import json
import tempfile
import unittest
from pathlib import Path
from typing import Literal, cast
from unittest.mock import patch

from src.data import duplicate_scanner
from src.data.duplicate_scanner import scan_csv


class DuplicateScannerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary_directory = tempfile.TemporaryDirectory(
            prefix="promoliftx_scanner_test_"
        )
        self.root = Path(self.temporary_directory.name)
        self.scratch = self.root / "scratch"
        self.scratch.mkdir()

    def tearDown(self) -> None:
        self.temporary_directory.cleanup()

    def write_csv(
        self, name: str, header: list[str], rows: list[list[str]]
    ) -> Path:
        path = self.root / name
        with path.open("w", encoding="utf-8", newline="") as output:
            writer = csv.writer(output, lineterminator="\n")
            if header:
                writer.writerow(header)
            writer.writerows(rows)
        return path

    def test_exact_and_near_duplicate_rows_and_key_counts(self) -> None:
        source = self.write_csv(
            "synthetic.csv",
            ["household", "product", "week", "amount"],
            [
                ["h1", "p1", "1", "2.00"],
                ["h1", "p1", "1", "2.00"],
                ["h1", "p1", "1", "2.01"],
                ["h2", "p1", "1", "2.00"],
            ],
        )
        output = self.root / "result"
        stats = scan_csv(
            source,
            key_columns=["product", "week"],
            chunk_size=2,
            temp_dir=self.scratch,
            output_dir=output,
        )

        self.assertEqual(stats.row_count, 4)
        self.assertEqual(stats.distinct_row_count, 3)
        self.assertEqual(stats.duplicate_row_groups, 1)
        self.assertEqual(stats.duplicate_extra_rows, 1)
        self.assertEqual(stats.maximum_row_multiplicity, 2)
        self.assertEqual(stats.complete_key_rows, 4)
        self.assertEqual(stats.distinct_complete_keys, 1)
        self.assertEqual(stats.repeated_complete_keys, 1)
        self.assertEqual(stats.rows_with_repeated_complete_keys, 4)
        with (output / "duplicate_groups.csv").open(
            encoding="utf-8", newline=""
        ) as input_file:
            duplicates = list(csv.DictReader(input_file))
        self.assertEqual(len(duplicates), 1)
        self.assertEqual(int(duplicates[0]["occurrence_count"]), 2)
        self.assertEqual(
            json.loads(duplicates[0]["row_json"]),
            ["h1", "p1", "1", "2.00"],
        )
        with (output / "candidate_key_frequencies.csv").open(
            encoding="utf-8", newline=""
        ) as input_file:
            frequencies = list(csv.DictReader(input_file))
        self.assertEqual(len(frequencies), 1)
        self.assertEqual(json.loads(frequencies[0]["key_json"]), ["p1", "1"])
        self.assertEqual(int(frequencies[0]["row_count"]), 4)

    def test_missing_key_components_are_reported_not_grouped(self) -> None:
        source = self.write_csv(
            "missing.csv",
            ["left", "right", "value"],
            [
                ["a", "b", "1"],
                ["a", "", "2"],
                ["", "b", "3"],
                ["", "", "4"],
            ],
        )
        stats = scan_csv(
            source, key_columns=["left", "right"], chunk_size=1, temp_dir=self.scratch
        )
        self.assertEqual(stats.complete_key_rows, 1)
        self.assertEqual(stats.incomplete_key_rows, 3)
        self.assertEqual(stats.incomplete_key_pattern_count, 3)
        output = self.root / "missing_result"
        scan_csv(
            source,
            key_columns=["left", "right"],
            chunk_size=2,
            temp_dir=self.scratch,
            output_dir=output,
        )
        with (output / "incomplete_key_patterns.csv").open(
            encoding="utf-8", newline=""
        ) as input_file:
            patterns = list(csv.DictReader(input_file))
        self.assertEqual(
            {tuple(json.loads(row["missing_key_columns_json"])) for row in patterns},
            {("left",), ("right",), ("left", "right")},
        )

    def test_empty_and_header_only_csv_are_valid(self) -> None:
        empty = self.root / "empty.csv"
        empty.write_bytes(b"")
        empty_stats = scan_csv(
            empty,
            key_columns=["missing-but-no-header"],
            temp_dir=self.scratch,
        )
        self.assertEqual(empty_stats.row_count, 0)
        self.assertEqual(empty_stats.distinct_row_count, 0)
        self.assertEqual(empty_stats.key_columns, ("missing-but-no-header",))

        header_only = self.write_csv("header.csv", ["key", "value"], [])
        header_stats = scan_csv(
            header_only, key_columns=["key"], temp_dir=self.scratch
        )
        self.assertEqual(header_stats.row_count, 0)
        self.assertEqual(header_stats.complete_key_rows, 0)
        self.assertEqual(header_stats.distinct_complete_keys, 0)

    def test_mixed_lexical_values_are_preserved_without_normalization(self) -> None:
        source = self.write_csv(
            "mixed.csv",
            ["key", "value"],
            [
                ["001", "numeric-looking"],
                ["1", "numeric-looking"],
                ["1.0", "numeric-looking"],
                ["NA", "literal"],
                ["", "missing"],
            ],
        )
        stats = scan_csv(source, key_columns=["key"], chunk_size=2)
        self.assertEqual(stats.complete_key_rows, 4)
        self.assertEqual(stats.incomplete_key_rows, 1)
        self.assertEqual(stats.distinct_complete_keys, 4)

    def test_output_is_deterministic_across_chunk_sizes(self) -> None:
        source = self.write_csv(
            "ordering.csv",
            ["a", "b"],
            [["z", "2"], ["a", "1"], ["z", "2"], ["b", "1"], ["a", "1"]],
        )
        first = self.root / "first"
        second = self.root / "second"
        scan_csv(
            source,
            key_columns=["a", "b"],
            chunk_size=1,
            merge_fan_in=2,
            temp_dir=self.scratch,
            output_dir=first,
        )
        scan_csv(
            source,
            key_columns=["a", "b"],
            chunk_size=3,
            merge_fan_in=3,
            temp_dir=self.scratch,
            output_dir=second,
        )
        for name in (
            "duplicate_groups.csv",
            "candidate_key_frequencies.csv",
            "incomplete_key_patterns.csv",
        ):
            self.assertEqual(
                (first / name).read_bytes(),
                (second / name).read_bytes(),
                name,
            )
        first_metadata = json.loads((first / "scan_metadata.json").read_text())
        second_metadata = json.loads((second / "scan_metadata.json").read_text())
        self.assertEqual(first_metadata["execution_mode"], "full")
        self.assertEqual(second_metadata["execution_mode"], "full")
        self.assertEqual(first_metadata["chunk_size"], 1)
        self.assertEqual(second_metadata["chunk_size"], 3)

    def test_multiple_chunks_and_merge_passes(self) -> None:
        rows = [[f"k{index % 7}", str(index % 3)] for index in range(53)]
        source = self.write_csv("many.csv", ["key", "value"], rows)
        stats = scan_csv(
            source,
            key_columns=["key"],
            chunk_size=2,
            merge_fan_in=2,
            temp_dir=self.scratch,
        )
        self.assertEqual(stats.row_count, len(rows))
        self.assertEqual(stats.distinct_row_count, 21)
        self.assertEqual(stats.duplicate_extra_rows, 32)
        self.assertEqual(stats.distinct_complete_keys, 7)

    def test_temp_files_are_cleaned_after_success(self) -> None:
        source = self.write_csv("clean.csv", ["key"], [["x"], ["x"]])
        output = self.root / "clean_result"
        scan_csv(
            source,
            key_columns=["key"],
            chunk_size=1,
            temp_dir=self.scratch,
            output_dir=output,
        )
        self.assertEqual(list(self.scratch.iterdir()), [])
        self.assertTrue((output / "duplicate_groups.csv").is_file())

    def test_temp_and_staging_files_are_cleaned_after_failure(self) -> None:
        source = self.write_csv(
            "malformed.csv", ["key", "value"], [["a", "1"], ["b"]]
        )
        output = self.root / "must_not_publish"
        with self.assertRaisesRegex(ValueError, "CSV record 3"):
            scan_csv(
                source,
                key_columns=["key"],
                chunk_size=1,
                temp_dir=self.scratch,
                output_dir=output,
            )
        self.assertEqual(list(self.scratch.iterdir()), [])
        self.assertFalse(output.exists())
        self.assertEqual(
            list(self.root.glob(".must_not_publish.tmp-*")),
            [],
        )

    def test_digest_collisions_do_not_merge_distinct_rows(self) -> None:
        class ConstantDigest:
            def hexdigest(self) -> str:
                return "0" * 64

        source = self.write_csv(
            "collision.csv",
            ["key"],
            [["alpha"], ["alpha"], ["beta"], ["beta"]],
        )
        output = self.root / "collision_result"
        with patch.object(
            duplicate_scanner.hashlib, "sha256", return_value=ConstantDigest()
        ):
            stats = scan_csv(
                source, chunk_size=1, temp_dir=self.scratch, output_dir=output
            )
        self.assertEqual(stats.duplicate_row_groups, 2)
        with (output / "duplicate_groups.csv").open(
            encoding="utf-8", newline=""
        ) as input_file:
            duplicates = list(csv.DictReader(input_file))
        self.assertEqual(len(duplicates), 2)
        self.assertEqual(
            {row["row_sha256"] for row in duplicates}, {"0" * 64}
        )
        self.assertEqual(
            {tuple(json.loads(row["row_json"])) for row in duplicates},
            {("alpha",), ("beta",)},
        )

    def test_invalid_configuration_and_missing_key_header_fail_explicitly(self) -> None:
        source = self.write_csv("invalid.csv", ["key"], [["v"]])
        with self.assertRaisesRegex(ValueError, "chunk_size"):
            scan_csv(source, chunk_size=0)
        with self.assertRaisesRegex(ValueError, "merge_fan_in"):
            scan_csv(source, merge_fan_in=1)
        with self.assertRaisesRegex(ValueError, "missing from the CSV header"):
            scan_csv(source, key_columns=["absent"])

    def test_candidate_only_matches_full_frequency_outputs_and_skips_sort(self) -> None:
        source = self.write_csv(
            "candidate_only.csv",
            ["key", "context"],
            [["b", "1"], ["a", "1"], ["b", "2"], ["a", "1"], ["", "3"]],
        )
        full_output = self.root / "full_mode"
        candidate_output = self.root / "candidate_mode"
        full_stats = scan_csv(
            source,
            key_columns=["key"],
            chunk_size=2,
            temp_dir=self.scratch,
            output_dir=full_output,
        )
        with (
            patch.object(
                duplicate_scanner,
                "_write_run_record",
                side_effect=AssertionError("row sort write must be skipped"),
            ),
            patch.object(
                duplicate_scanner,
                "_merge_run_group",
                side_effect=AssertionError("row sort merge must be skipped"),
            ),
        ):
            candidate_stats = scan_csv(
                source,
                key_columns=["key"],
                chunk_size=2,
                temp_dir=self.scratch,
                output_dir=candidate_output,
                execution_mode="candidate_only",
            )

        self.assertEqual(
            (full_output / "candidate_key_frequencies.csv").read_bytes(),
            (candidate_output / "candidate_key_frequencies.csv").read_bytes(),
        )
        self.assertEqual(
            (full_output / "incomplete_key_patterns.csv").read_bytes(),
            (candidate_output / "incomplete_key_patterns.csv").read_bytes(),
        )
        self.assertEqual(candidate_stats.row_count, full_stats.row_count)
        self.assertEqual(candidate_stats.distinct_complete_keys, 2)
        self.assertIsNone(candidate_stats.distinct_row_count)
        self.assertIsNone(candidate_stats.duplicate_row_groups)
        self.assertIsNone(candidate_stats.duplicate_extra_rows)
        self.assertIsNone(candidate_stats.maximum_row_multiplicity)
        self.assertFalse((candidate_output / "duplicate_groups.csv").exists())
        metadata = json.loads(
            (candidate_output / "scan_metadata.json").read_text(encoding="utf-8")
        )
        self.assertEqual(metadata["execution_mode"], "candidate_only")
        self.assertFalse(metadata["full_row_sort_performed"])
        self.assertEqual(metadata["chunk_size"], 2)
        self.assertEqual(metadata["merge_fan_in"], 32)
        self.assertEqual(metadata["encoding"], "utf-8-sig")
        self.assertIsNone(metadata["duplicate_row_groups"])
        self.assertEqual(list(self.scratch.iterdir()), [])

    def test_candidate_only_preserves_lexical_values_and_order_across_chunks(self) -> None:
        values = ["001", "1", "1.0", "0946", "946", "001", "0946"]
        source = self.write_csv("lexical.csv", ["key"], [[value] for value in values])
        first = self.root / "candidate_chunk_1"
        second = self.root / "candidate_chunk_4"
        first_stats = scan_csv(
            source,
            key_columns=["key"],
            execution_mode="candidate_only",
            chunk_size=1,
            temp_dir=self.scratch,
            output_dir=first,
        )
        second_stats = scan_csv(
            source,
            key_columns=["key"],
            execution_mode="candidate_only",
            chunk_size=4,
            temp_dir=self.scratch,
            output_dir=second,
        )
        self.assertEqual(first_stats.distinct_complete_keys, 5)
        self.assertEqual(second_stats.distinct_complete_keys, 5)
        self.assertEqual(
            (first / "candidate_key_frequencies.csv").read_bytes(),
            (second / "candidate_key_frequencies.csv").read_bytes(),
        )
        with (first / "candidate_key_frequencies.csv").open(
            encoding="utf-8", newline=""
        ) as input_file:
            frequencies = list(csv.DictReader(input_file))
        observed = {
            tuple(json.loads(row["key_json"])): int(row["row_count"])
            for row in frequencies
        }
        self.assertEqual(
            observed,
            {
                ("001",): 2,
                ("1",): 1,
                ("1.0",): 1,
                ("0946",): 2,
                ("946",): 1,
            },
        )

    def test_candidate_only_batches_sqlite_counts_without_row_sort(self) -> None:
        rows = [[f"k{index % 11}"] for index in range(137)]
        source = self.write_csv("candidate_many.csv", ["key"], rows)
        output = self.root / "candidate_many_result"
        with patch.object(
            duplicate_scanner,
            "_write_run_record",
            side_effect=AssertionError("candidate-only must not sort rows"),
        ):
            stats = scan_csv(
                source,
                key_columns=["key"],
                execution_mode="candidate_only",
                chunk_size=2,
                temp_dir=self.scratch,
                output_dir=output,
            )
        self.assertEqual(stats.row_count, 137)
        self.assertEqual(stats.distinct_complete_keys, 11)
        self.assertEqual(stats.repeated_complete_keys, 11)
        self.assertEqual(stats.rows_with_repeated_complete_keys, 137)
        self.assertEqual(list(self.scratch.iterdir()), [])

    def test_candidate_only_rejects_invalid_modes_and_empty_keys(self) -> None:
        source = self.write_csv("mode_invalid.csv", ["key"], [["v"]])
        with self.assertRaisesRegex(ValueError, "execution_mode"):
            scan_csv(
                source,
                execution_mode=cast(Literal["full", "candidate_only"], "unsupported"),
            )
        with self.assertRaisesRegex(ValueError, "requires at least one key"):
            scan_csv(source, execution_mode="candidate_only")

    def test_candidate_only_cleans_staging_and_scratch_after_publish_failure(self) -> None:
        source = self.write_csv("candidate_failure.csv", ["key"], [["a"], ["b"]])
        output = self.root / "candidate_publish_failure"
        with patch.object(
            duplicate_scanner.os,
            "replace",
            side_effect=OSError("simulated publication failure"),
        ):
            with self.assertRaisesRegex(OSError, "simulated publication failure"):
                scan_csv(
                    source,
                    key_columns=["key"],
                    execution_mode="candidate_only",
                    chunk_size=1,
                    temp_dir=self.scratch,
                    output_dir=output,
                )
        self.assertFalse(output.exists())
        self.assertEqual(list(self.scratch.iterdir()), [])
        self.assertEqual(
            list(self.root.glob(".candidate_publish_failure.tmp-*")),
            [],
        )


if __name__ == "__main__":
    unittest.main()
