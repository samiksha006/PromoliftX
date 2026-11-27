"""Synthetic-only tests for controlled transaction scan orchestration."""

from __future__ import annotations

import csv
import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from src.data import transaction_scan_runner as runner


HEADER = list(runner.TRANSACTION_HEADER)


class TransactionScanRunnerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary_directory = tempfile.TemporaryDirectory(
            prefix="promoliftx_scan_runner_test_"
        )
        self.root = Path(self.temporary_directory.name)
        self.raw = self.root / "raw"
        self.raw.mkdir()
        self.outputs = self.root / "reports"
        self.outputs.mkdir()
        self.scratch = self.root / "scratch"
        self.scratch.mkdir()
        self.source = self.raw / "transaction_data.csv"
        with self.source.open("w", encoding="utf-8", newline="") as stream:
            writer = csv.writer(stream, lineterminator="\n")
            writer.writerow(HEADER)
            writer.writerow(
                ["001", "basket-1", "1", "p-1", "1", "2.00", "s-1", "0", "0946", "1", "", "0"]
            )
            writer.writerow(
                ["001", "basket-1", "1", "p-1", "1", "2.00", "s-1", "0", "0946", "1", "", "0"]
            )
            writer.writerow(
                ["001", "basket-1", "1", "p-2", "1", "1.00", "s-1", "0", "946", "1", "NA", "0"]
            )
        self.baseline = self.root / "source_validation_report.json"
        self.write_baseline(self.source)

    def tearDown(self) -> None:
        self.temporary_directory.cleanup()

    def write_baseline(self, source: Path, digest: str | None = None) -> None:
        document = {
            "dataset_root": str(source.parent),
            "file_metadata": [
                {
                    "file_name": source.name,
                    "relative_path": source.name,
                    "sha256": digest or hashlib.sha256(source.read_bytes()).hexdigest(),
                    "sha256_after_validation": digest
                    or hashlib.sha256(source.read_bytes()).hexdigest(),
                    "integrity_status": "passed",
                }
            ],
        }
        self.baseline.write_text(json.dumps(document), encoding="utf-8")

    def run_plan(self) -> dict[str, object]:
        return runner.run_transaction_scan_plan(
            self.source,
            baseline_report_path=self.baseline,
            output_parent=self.outputs,
            temp_dir=self.scratch,
            chunk_size=2,
            merge_fan_in=2,
        )

    def test_runs_one_full_and_four_candidate_scans_with_provenance(self) -> None:
        original = runner.scan_csv
        calls: list[tuple[str, tuple[str, ...]]] = []

        def capture(*args: object, **kwargs: object):
            calls.append((kwargs["execution_mode"], tuple(kwargs["key_columns"])))
            return original(*args, **kwargs)

        with patch.object(runner, "scan_csv", side_effect=capture):
            manifest = self.run_plan()

        self.assertEqual(len(calls), 5)
        self.assertEqual(calls[0], ("full", ()))
        self.assertTrue(all(mode == "candidate_only" for mode, _ in calls[1:]))
        output_root = Path(manifest["output_directory"])
        self.assertTrue(output_root.is_dir())
        self.assertEqual(manifest["completion_status"], "succeeded")
        self.assertEqual(manifest["source_row_count"], 3)
        self.assertEqual(len(manifest["scan_results"]), 5)
        for result in manifest["scan_results"]:
            provenance = json.loads(
                (
                    output_root
                    / result["output_directory"]
                    / "scan_provenance.json"
                ).read_text(encoding="utf-8")
            )
            self.assertEqual(provenance["source_csv_sha256"], manifest["source_sha256_before"])
            self.assertEqual(provenance["completion_status"], "succeeded")
            if result["execution_mode"] == "candidate_only":
                self.assertIsNone(result["stats"]["distinct_row_count"])
                self.assertFalse(result["metadata"]["full_row_sort_performed"])

        self.assertEqual(list(self.scratch.iterdir()), [])

    def test_baseline_mismatch_stops_before_scanner(self) -> None:
        self.write_baseline(self.source, digest="0" * 64)
        with patch.object(runner, "scan_csv") as scan_mock:
            with self.assertRaisesRegex(ValueError, "baseline"):
                self.run_plan()
        scan_mock.assert_not_called()
        self.assertEqual(list(self.outputs.iterdir()), [])

    def test_scan_failure_does_not_publish_partial_run(self) -> None:
        calls = 0

        def fail_second_scan(*args: object, **kwargs: object):
            nonlocal calls
            calls += 1
            if calls == 2:
                raise RuntimeError("synthetic scan failure")
            return original(*args, **kwargs)

        original = runner.scan_csv
        with patch.object(runner, "scan_csv", side_effect=fail_second_scan):
            with self.assertRaisesRegex(RuntimeError, "synthetic scan failure"):
                self.run_plan()

        self.assertEqual(list(self.outputs.iterdir()), [])
        self.assertEqual(list(self.scratch.iterdir()), [])

    def test_source_change_after_snapshot_prevents_publication(self) -> None:
        original = runner.scan_csv
        changed = False

        def mutate_after_first_scan(*args: object, **kwargs: object):
            nonlocal changed
            result = original(*args, **kwargs)
            if not changed:
                with self.source.open("ab") as stream:
                    stream.write(b"\n")
                changed = True
            return result

        with patch.object(runner, "scan_csv", side_effect=mutate_after_first_scan):
            with self.assertRaisesRegex(ValueError, "changed during"):
                self.run_plan()

        self.assertEqual(list(self.outputs.iterdir()), [])
        self.assertEqual(list(self.scratch.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
