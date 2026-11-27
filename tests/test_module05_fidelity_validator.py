import csv
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

from src.data.module05.dimension_builder import build_dim_household, build_dim_product
from src.data.module05.fact_builder import build_fact
from src.data.module05.fidelity_validator import (
    _write_new, render_markdown, validate_value_fidelity)

TX_HEADER = ["household_key", "BASKET_ID", "DAY", "PRODUCT_ID", "QUANTITY", "SALES_VALUE",
             "STORE_ID", "RETAIL_DISC", "TRANS_TIME", "WEEK_NO", "COUPON_DISC", "COUPON_MATCH_DISC"]
PRODUCT_HEADER = ["PRODUCT_ID", "MANUFACTURER", "DEPARTMENT", "BRAND", "COMMODITY_DESC",
                  "SUB_COMMODITY_DESC", "CURR_SIZE_OF_PRODUCT"]
HH_HEADER = ["classification_1", "classification_2", "classification_3", "HOMEOWNER_DESC",
             "classification_5", "classification_4", "KID_CATEGORY_DESC", "household_key"]


def _write(path: Path, header, rows):
    with path.open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(header)
        w.writerows(rows)


def _build(tmp: Path):
    tx, pr, hh = tmp / "tx.csv", tmp / "product.csv", tmp / "hh.csv"
    _write(tx, TX_HEADER, [
        ["1", "100", "1", "10", "1", "1.39", "364", "-0.60", "0946", "1", "0", "0"],
        ["1", "100", "1", "11", "2", "5.551115E-17", "364", "0", "0946", "1", "0", "0"],
        ["2", "200", "2", "10", "0", "0", "364", "", "1631", "1", "-1.5", "0"],
        ["3", "300", "9", "11", "4", "8.00", "5", "-0.1", "0005", "2", "0", "0"],
    ])
    _write(pr, PRODUCT_HEADER, [["10", "1", "GROCERY", "National", "MILK", "WHOLE", "1 GA"],
                                ["11", "2", "DRUG", "Private", "", "", ""]])
    _write(hh, HH_HEADER, [["Age Group4", "X", "Level5", "Unknown", "Group1", "2", "None/Unknown", "1"]])
    fact, dprod, dhh = tmp / "fact.parquet", tmp / "dp.parquet", tmp / "dh.parquet"
    build_dim_product(pr, dprod)
    build_dim_household(hh, dhh)
    build_fact(tx, fact, household_keys={"1"})
    return dict(transactions_csv=tx, product_csv=pr, household_csv=hh, fact_parquet=fact,
                dim_product_parquet=dprod, dim_household_parquet=dhh)


def _rewrite_column(path: Path, name: str, index: int, value):
    table = pq.read_table(path)
    values = table[name].to_pylist()
    values[index] = value
    idx = table.schema.get_field_index(name)
    table = table.set_column(idx, table.schema.field(name), pa.array(values, type=table.schema.field(name).type))
    path.unlink()
    pq.write_table(table.replace_schema_metadata(None), path)


def test_clean_model_passes_and_reports_coverage(tmp_path):
    result = validate_value_fidelity(**_build(tmp_path))
    assert result["status"] == "PASS", result["failures"]
    assert result["fact"]["rows_compared"] == 4
    assert result["fact"]["group_row_counts"] == {"with_demographic_record": 2, "no_demographic_record": 2}
    assert result["fact"]["group_distinct_households"]["no_demographic_record"] == 2
    assert result["fact"]["group_exact_sums_from_source"]["with_demographic_record"]["SALES_VALUE"] == "1.39000000000000005551115"
    text = render_markdown(result)
    assert "PASS" in text and str(tmp_path) not in text  # names only, no absolute paths


def test_tampered_decimal_is_detected(tmp_path):
    kw = _build(tmp_path)
    from decimal import Decimal
    _rewrite_column(kw["fact_parquet"], "SALES_VALUE", 0, Decimal("1.40"))
    result = validate_value_fidelity(**kw)
    assert result["status"] == "FAIL"
    assert result["fact"]["mismatch_counts"]["decimal:SALES_VALUE"] == 1


def test_wrong_household_dim_key_is_detected(tmp_path):
    kw = _build(tmp_path)
    _rewrite_column(kw["fact_parquet"], "household_dim_key", 3, "1")
    result = validate_value_fidelity(**kw)
    assert result["status"] == "FAIL"
    assert result["fact"]["mismatch_counts"]["household_dim_key"] == 1


def test_leading_zero_time_and_row_id_tampering_detected(tmp_path):
    kw = _build(tmp_path)
    _rewrite_column(kw["fact_parquet"], "TRANS_TIME", 3, "5")
    _rewrite_column(kw["fact_parquet"], "source_row_id", 1, "txn_srcrow_0000000099")
    result = validate_value_fidelity(**kw)
    assert result["fact"]["mismatch_counts"]["text:TRANS_TIME"] == 1
    assert result["fact"]["mismatch_counts"]["source_row_id"] == 1


def test_row_count_difference_is_detected(tmp_path):
    kw = _build(tmp_path)
    table = pq.read_table(kw["fact_parquet"]).slice(0, 3)
    kw["fact_parquet"].unlink()
    pq.write_table(table, kw["fact_parquet"])
    result = validate_value_fidelity(**kw)
    assert result["fact"]["mismatch_counts"]["source_has_more_rows_than_fact"] == 1


def test_unknown_member_with_fabricated_attribute_is_detected(tmp_path):
    kw = _build(tmp_path)
    _rewrite_column(kw["dim_household_parquet"], "HOMEOWNER_DESC", 1, "Homeowner")
    result = validate_value_fidelity(**kw)
    assert "unknown_member_has_fabricated_attributes" in result["dim_household"]["mismatch_counts"]


def test_report_writer_refuses_overwrite(tmp_path):
    target = tmp_path / "r.json"
    _write_new(target, "{}")
    try:
        _write_new(target, "{}")
    except FileExistsError:
        return
    raise AssertionError("expected FileExistsError")
