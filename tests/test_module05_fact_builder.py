import csv
import hashlib
from decimal import Decimal
from pathlib import Path

import pyarrow.parquet as pq

from src.data.module05.fact_builder import build_fact


def write_source(path: Path, rows: list[list[str]]) -> None:
    header = ["household_key", "BASKET_ID", "DAY", "PRODUCT_ID", "QUANTITY", "SALES_VALUE", "STORE_ID", "RETAIL_DISC", "TRANS_TIME", "WEEK_NO", "COUPON_DISC", "COUPON_MATCH_DISC"]
    with path.open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(header)
        w.writerows(rows)


def test_fact_preserves_rows_order_null_na_and_leading_zero(tmp_path: Path):
    source = tmp_path / "transaction_data.csv"
    write_source(source, [
        ["001", "900", "41", "1001", "1", "3.25", "323", "-0.25", "0946", "7", "0", "0"],
        ["NA", "901", "42", "1002", "2", "5.551115E-17", "", "", "1305", "8", "", ""],
    ])
    output = tmp_path / "fact.parquet"
    result = build_fact(source, output, household_keys={"001"}, chunk_size=1)

    pf = pq.ParquetFile(output)
    assert pf.metadata.num_rows == 2
    assert result["row_count"] == 2
    table = pf.read()
    data = table.to_pylist()
    assert data[0]["source_row_id"] == "txn_srcrow_0000000001"
    assert data[1]["source_row_id"] == "txn_srcrow_0000000002"
    assert data[0]["TRANS_TIME"] == "0946"
    assert data[0]["SALES_VALUE"] == Decimal("3.25")
    assert data[1]["SALES_VALUE"] == Decimal("5.551115E-17")
    assert data[1]["COUPON_MATCH_DISC"] is None
    assert data[1]["household_key"] == "NA"
    assert data[1]["household_dim_key"] == "__UNKNOWN__"


def test_fact_rebuild_is_deterministic(tmp_path: Path):
    source = tmp_path / "transaction_data.csv"
    write_source(source, [["1", "2", "3", "4", "1", "1.25", "5", "-0.25", "0946", "1", "0", "0"]])
    one = tmp_path / "one.parquet"
    two = tmp_path / "two.parquet"
    build_fact(source, one)
    build_fact(source, two)

    assert pq.read_table(one).to_pydict() == pq.read_table(two).to_pydict()
    assert one.read_bytes() == two.read_bytes()


def test_fact_refuses_overwrite(tmp_path: Path):
    source = tmp_path / "transaction_data.csv"
    write_source(source, [])
    output = tmp_path / "fact.parquet"
    build_fact(source, output)
    try:
        build_fact(source, output)
    except FileExistsError:
        return
    raise AssertionError("Expected no-overwrite protection")
