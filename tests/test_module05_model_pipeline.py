import csv
from pathlib import Path

import pyarrow.parquet as pq

from src.data.module05.model_pipeline import run_module05


def write_csv(path: Path, header: list[str], rows: list[list[str]]) -> None:
    with path.open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(header)
        w.writerows(rows)


def test_synthetic_pipeline_is_deterministic_and_safe(tmp_path: Path):
    raw = tmp_path / "data" / "raw"
    raw.mkdir(parents=True)
    transaction = raw / "transaction_data.csv"
    write_csv(transaction,
        ["household_key", "BASKET_ID", "DAY", "PRODUCT_ID", "QUANTITY", "SALES_VALUE", "STORE_ID", "RETAIL_DISC", "TRANS_TIME", "WEEK_NO", "COUPON_DISC", "COUPON_MATCH_DISC"],
        [["1", "10", "41", "100", "1", "3.25", "7", "-0.25", "0946", "7", "0", "0"], ["2", "11", "42", "100", "2", "6.50", "7", "0", "1010", "8", "0", "0"]])
    write_csv(raw / "product.csv",
        ["PRODUCT_ID", "MANUFACTURER", "DEPARTMENT", "BRAND", "COMMODITY_DESC", "SUB_COMMODITY_DESC", "CURR_SIZE_OF_PRODUCT"],
        [["100", "1", "GROCERY", "A", "C", "S", "16 OZ"]])
    write_csv(raw / "hh_demographic.csv",
        ["classification_1", "classification_2", "classification_3", "HOMEOWNER_DESC", "classification_5", "classification_4", "KID_CATEGORY_DESC", "householder_key"],
        [])

    # Fix the final header deliberately; an earlier synthetic typo should fail if not corrected.
    (raw / "hh_demographic.csv").unlink()
    write_csv(raw / "hh_demographic.csv",
        ["classification_1", "classification_2", "classification_3", "HOMEOWNER_DESC", "classification_5", "classification_4", "KID_CATEGORY_DESC", "household_key"],
        [["A", "B", "C", "Owner", "E", "F", "G", "1"]])

    output_root = tmp_path / "data" / "processed" / "module05"
    meta = run_module05(tmp_path, output_root=output_root, chunk_size=1)
    target = Path(meta["output_directory"])
    assert meta["status"] == "PASS"
    assert pq.ParquetFile(target / "fact_transactions.parquet").metadata.num_rows == 2
    assert pq.ParquetFile(target / "dim_product.parquet").metadata.num_rows == 1
    assert pq.ParquetFile(target / "dim_household.parquet").metadata.num_rows == 2
    fact = pq.read_table(target / "fact_transactions.parquet").to_pylist()
    assert len({r["source_row_id"] for r in fact}) == 2
    assert sum(r["household_dim_key"] == "__UNKNOWN__" for r in fact) == 1
