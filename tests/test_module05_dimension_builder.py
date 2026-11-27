from pathlib import Path

import csv
import pyarrow.parquet as pq

from src.data.module05.dimension_builder import build_dim_product, build_dim_household


def test_product_dimension_preserves_unique_keys_and_upc(tmp_path: Path):
    source = tmp_path / "product.csv"
    header = ["PRODUCT_ID", "MANUFACTURER", "DEPARTMENT", "BRAND", "COMMODITY_DESC", "SUB_COMMODITY_DESC", "CURR_SIZE_OF_PRODUCT", "UPC"]
    with source.open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(header)
        w.writerows([
            ["001", "12", "D1", "B1", "C1", "S1", "16 OZ", "000123"],
            ["002", "12", "D1", "B1", "C1", "S2", "", "000123"],
        ])
    output = tmp_path / "dim_product.parquet"
    meta = build_dim_product(source, output)
    rows = pq.read_table(output).to_pylist()
    assert meta["row_count"] == 2
    assert len({r["UPC"] for r in rows}) == 1
    assert rows[0]["UPC"] == "000123"
    assert rows[1]["CURR_SIZE_OF_PRODUCT"] is None


def test_product_dimension_rejects_duplicate_product_id(tmp_path: Path):
    source = tmp_path / "product.csv"
    with source.open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(["PRODUCT_ID", "MANUFACTURER", "DEPARTMENT", "BRAND", "COMMODITY_DESC", "SUB_COMMODITY_DESC", "CURR_SIZE_OF_PRODUCT"])
        w.writerows([["1", "2", "D", "B", "C", "S", "X"], ["1", "3", "D", "B", "C", "S", "Y"]])
    try:
        build_dim_product(source, tmp_path / "dim_product.parquet")
    except ValueError:
        return
    raise AssertionError("Duplicate PRODUCT_ID should fail")


def test_household_dimension_unknown_member_and_missing_attributes(tmp_path: Path):
    source = tmp_path / "hh_demographic.csv"
    header = ["classification_1", "classification_2", "classification_3", "HOMEOWNER_DESC", "classification_5", "classification_4", "KID_CATEGORY_DESC", "household_key"]
    with source.open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(header)
        w.writerow(["A", "B", "C", "Owner", "E", "F", "G", "001"])
    output = tmp_path / "dim_household.parquet"
    meta = build_dim_household(source, output)
    rows = pq.read_table(output).to_pylist()
    assert meta["row_count"] == 2
    assert rows[0]["household_key"] == "001"
    unknown = [r for r in rows if r["is_unknown_member"]][0]
    assert unknown["household_key"] == "__UNKNOWN__"
    assert unknown["classification_1"] is None
