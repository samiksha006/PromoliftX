"""Independent value-level fidelity validation for the Module 05 model.

This validator is deliberately separate from ``model_validator``. The pipeline
validator proves row counts, key uniqueness and referential integrity; this
module re-reads the raw CSVs and compares *every value* of the processed
Parquet outputs against them, using exact ``Decimal`` equality (never floats).

It also independently recomputes the household-to-dimension mapping from
``hh_demographic.csv`` instead of trusting ``household_dim_key``.

Memory use is bounded: the CSV and Parquet files are streamed in lock-step.

Usage (explicit paths; nothing is discovered or overwritten)::

    python -m src.data.module05.fidelity_validator \
        --transactions <transaction_data.csv> --product <product.csv> \
        --household <hh_demographic.csv> --fact <fact_transactions.parquet> \
        --dim-product <dim_product.parquet> --dim-household <dim_household.parquet> \
        --out-json <report.json> --out-md <report.md>
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import sys
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any, Iterator

import pyarrow.parquet as pq

UNKNOWN_HOUSEHOLD_KEY = "__UNKNOWN__"
TEXT_COLUMNS = ("household_key", "BASKET_ID", "PRODUCT_ID", "STORE_ID", "TRANS_TIME")
INT_COLUMNS = ("DAY", "QUANTITY", "WEEK_NO")
DECIMAL_COLUMNS = ("SALES_VALUE", "RETAIL_DISC", "COUPON_DISC", "COUPON_MATCH_DISC")
MAX_EXAMPLES = 10


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _csv_rows(path: Path) -> tuple[list[str], Iterator[list[str]]]:
    f = path.open("r", encoding="utf-8-sig", errors="strict", newline="")
    reader = csv.reader(f, strict=True)
    header = next(reader)

    def gen() -> Iterator[list[str]]:
        try:
            yield from reader
        finally:
            f.close()

    return header, gen()


class _Mismatches:
    """Counts mismatches per check and keeps a bounded set of examples."""

    def __init__(self) -> None:
        self.counts: dict[str, int] = {}
        self.examples: dict[str, list[dict[str, Any]]] = {}

    def add(self, check: str, **detail: Any) -> None:
        self.counts[check] = self.counts.get(check, 0) + 1
        bucket = self.examples.setdefault(check, [])
        if len(bucket) < MAX_EXAMPLES:
            bucket.append({k: str(v) for k, v in detail.items()})


def _households_from_csv(path: Path) -> set[str]:
    header, rows = _csv_rows(path)
    idx = header.index("household_key")
    return {row[idx] for row in rows if row[idx] != ""}


def _compare_fact(source: Path, fact: Path, demographic_households: set[str],
                  batch_size: int) -> dict[str, Any]:
    header, rows = _csv_rows(source)
    col = {name: header.index(name) for name in header}
    mism = _Mismatches()
    parquet = pq.ParquetFile(fact)
    ordinal = 0
    sums = {grp: {c: Decimal(0) for c in DECIMAL_COLUMNS} for grp in ("with_demographic_record", "no_demographic_record")}
    row_counts = {"with_demographic_record": 0, "no_demographic_record": 0}
    households: dict[str, set[str]] = {"with_demographic_record": set(), "no_demographic_record": set()}
    source_exhausted_early = False

    for batch in parquet.iter_batches(batch_size=batch_size):
        data = batch.to_pydict()
        for i in range(batch.num_rows):
            ordinal += 1
            try:
                src = next(rows)
            except StopIteration:
                source_exhausted_early = True
                break
            if len(src) != len(header):
                mism.add("malformed_source_record", ordinal=ordinal)
                continue
            if data["source_row_id"][i] != f"txn_srcrow_{ordinal:010d}":
                mism.add("source_row_id", ordinal=ordinal, got=data["source_row_id"][i])
            for name in TEXT_COLUMNS:
                expected = None if src[col[name]] == "" else src[col[name]]
                if data[name][i] != expected:
                    mism.add(f"text:{name}", ordinal=ordinal, expected=expected, got=data[name][i])
            for name in INT_COLUMNS:
                raw = src[col[name]]
                expected_int = None if raw == "" else int(raw)
                if data[name][i] != expected_int:
                    mism.add(f"int:{name}", ordinal=ordinal, expected=expected_int, got=data[name][i])
            for name in DECIMAL_COLUMNS:
                raw = src[col[name]]
                expected_dec = None if raw == "" else Decimal(raw)
                if data[name][i] != expected_dec:
                    mism.add(f"decimal:{name}", ordinal=ordinal, expected=expected_dec, got=data[name][i])

            hh = src[col["household_key"]]
            expected_dim = hh if hh in demographic_households else UNKNOWN_HOUSEHOLD_KEY
            if data["household_dim_key"][i] != expected_dim:
                mism.add("household_dim_key", ordinal=ordinal, expected=expected_dim, got=data["household_dim_key"][i])
            grp = "with_demographic_record" if hh in demographic_households else "no_demographic_record"
            row_counts[grp] += 1
            households[grp].add(hh)
            for name in DECIMAL_COLUMNS:
                raw = src[col[name]]
                if raw != "":
                    sums[grp][name] += Decimal(raw)
        if source_exhausted_early:
            break

    extra_source_rows = sum(1 for _ in rows)
    if source_exhausted_early:
        mism.add("fact_has_more_rows_than_source", fact_rows=ordinal)
    if extra_source_rows:
        mism.add("source_has_more_rows_than_fact", extra=extra_source_rows)

    return {
        "rows_compared": ordinal,
        "mismatch_counts": mism.counts,
        "mismatch_examples": mism.examples,
        "group_row_counts": row_counts,
        "group_distinct_households": {k: len(v) for k, v in households.items()},
        "group_exact_sums_from_source": {
            g: {c: str(v) for c, v in cols.items()} for g, cols in sums.items()
        },
    }


def _compare_dimension(source: Path, parquet_path: Path, key: str, *, unknown_member: bool) -> dict[str, Any]:
    header, rows = _csv_rows(source)
    table = pq.read_table(parquet_path).to_pydict()
    mism = _Mismatches()
    n = 0
    for n, src in enumerate(rows, start=1):
        for name in header:
            expected = None if src[header.index(name)] == "" else src[header.index(name)]
            if n - 1 >= len(table[name]) or table[name][n - 1] != expected:
                mism.add(f"text:{name}", ordinal=n)
    total = len(table[key])
    expected_total = n + (1 if unknown_member else 0)
    if total != expected_total:
        mism.add("row_count", expected=expected_total, got=total)
    if unknown_member:
        last = total - 1
        if table[key][last] != UNKNOWN_HOUSEHOLD_KEY or table["is_unknown_member"][last] is not True:
            mism.add("unknown_member_row")
        if any(table[c][last] is not None for c in header if c != key):
            mism.add("unknown_member_has_fabricated_attributes")
        if sum(1 for v in table["is_unknown_member"] if v) != 1:
            mism.add("unknown_member_count")
    return {"rows_compared": n, "dimension_rows": total, "mismatch_counts": mism.counts,
            "mismatch_examples": mism.examples}


def validate_value_fidelity(*, transactions_csv: str | Path, product_csv: str | Path,
                            household_csv: str | Path, fact_parquet: str | Path,
                            dim_product_parquet: str | Path, dim_household_parquet: str | Path,
                            batch_size: int = 65_536) -> dict[str, Any]:
    paths = {k: Path(v).resolve() for k, v in {
        "transactions_csv": transactions_csv, "product_csv": product_csv,
        "household_csv": household_csv, "fact_parquet": fact_parquet,
        "dim_product_parquet": dim_product_parquet, "dim_household_parquet": dim_household_parquet,
    }.items()}
    for p in paths.values():
        if not p.is_file():
            raise FileNotFoundError(p)

    before = {k: _sha256(p) for k, p in paths.items()}
    demographic = _households_from_csv(paths["household_csv"])
    fact = _compare_fact(paths["transactions_csv"], paths["fact_parquet"], demographic, batch_size)
    product = _compare_dimension(paths["product_csv"], paths["dim_product_parquet"], "PRODUCT_ID", unknown_member=False)
    household = _compare_dimension(paths["household_csv"], paths["dim_household_parquet"], "household_key", unknown_member=True)
    after = {k: _sha256(p) for k, p in paths.items()}

    failures = []
    for name, part in (("fact", fact), ("dim_product", product), ("dim_household", household)):
        for check, count in part["mismatch_counts"].items():
            failures.append(f"{name}:{check}={count}")
    if before != after:
        failures.append("input_or_output_file_changed_during_validation")

    return {
        "validator": "module05_value_fidelity",
        "generated_utc": datetime.now(timezone.utc).isoformat(),
        "method": "Exact value comparison of every row against raw CSV; Decimal equality for money fields; "
                  "household_dim_key recomputed independently from hh_demographic.csv.",
        "files": {k: {"name": paths[k].name, "sha256": before[k], "size_bytes": paths[k].stat().st_size} for k in paths},
        "demographic_household_count_in_source": len(demographic),
        "fact": fact, "dim_product": product, "dim_household": household,
        "status": "PASS" if not failures else "FAIL",
        "failures": failures,
    }


def render_markdown(result: dict[str, Any]) -> str:
    f = result["fact"]
    rc, hh = f["group_row_counts"], f["group_distinct_households"]
    lines = [
        "# Module 05 — Independent Value-Fidelity Validation Report", "",
        f"**Status: {result['status']}**  ", f"Generated (UTC): {result['generated_utc']}", "",
        "## Method", "", result["method"], "",
        "This report supplements, and does not replace, the pipeline validation recorded in "
        "`module05_metadata.json`. File paths are recorded by name only.", "",
        "## Inputs and outputs (hash-verified unchanged during validation)", "",
        "| Role | File | Size (bytes) | SHA-256 |", "|---|---|---:|---|",
    ]
    for role, info in result["files"].items():
        lines.append(f"| {role} | `{info['name']}` | {info['size_bytes']:,} | `{info['sha256']}` |")
    lines += ["", "## Results", "",
              f"- Fact rows compared: {f['rows_compared']:,}; mismatches: {sum(f['mismatch_counts'].values())}",
              f"- `dim_product` rows compared: {result['dim_product']['rows_compared']:,}; mismatches: {sum(result['dim_product']['mismatch_counts'].values())}",
              f"- `dim_household` source rows compared: {result['dim_household']['rows_compared']:,} "
              f"(+1 unknown member); mismatches: {sum(result['dim_household']['mismatch_counts'].values())}",
              "", "## Demographic-record coverage (recomputed independently)", "",
              "| Group | Fact rows | Distinct `household_key` |", "|---|---:|---:|",
              f"| With demographic record | {rc['with_demographic_record']:,} | {hh['with_demographic_record']:,} |",
              f"| No demographic record (mapped to `__UNKNOWN__`) | {rc['no_demographic_record']:,} | {hh['no_demographic_record']:,} |",
              "", "Exact `SALES_VALUE` sums computed from the raw CSV:", ""]
    for grp, sums in f["group_exact_sums_from_source"].items():
        lines.append(f"- {grp}: {sums['SALES_VALUE']}")
    lines += ["", "## Failures", ""]
    lines += [f"- {x}" for x in result["failures"]] or ["None."]
    return "\n".join(lines) + "\n"


def _write_new(path: Path, text: str) -> None:
    if path.exists():
        raise FileExistsError(f"Refusing to overwrite existing report: {path}")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    for name in ("transactions", "product", "household", "fact", "dim-product", "dim-household", "out-json", "out-md"):
        p.add_argument(f"--{name}", required=True)
    a = p.parse_args(argv)
    result = validate_value_fidelity(
        transactions_csv=a.transactions, product_csv=a.product, household_csv=a.household,
        fact_parquet=a.fact, dim_product_parquet=a.dim_product, dim_household_parquet=a.dim_household)
    _write_new(Path(a.out_json), json.dumps(result, indent=2) + "\n")
    _write_new(Path(a.out_md), render_markdown(result))
    print(result["status"])
    return 0 if result["status"] == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
