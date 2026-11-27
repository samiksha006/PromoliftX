"""Load Module 05 production tables into pandas (money as float64, ids as strings)."""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq

from src.common.errors import MissingInputError

FACT_COLUMNS = ["household_key", "BASKET_ID", "DAY", "PRODUCT_ID", "QUANTITY", "SALES_VALUE", "STORE_ID",
                "RETAIL_DISC", "WEEK_NO", "COUPON_DISC", "COUPON_MATCH_DISC"]
MONEY = ["SALES_VALUE", "RETAIL_DISC", "COUPON_DISC", "COUPON_MATCH_DISC"]


def _table_path(run_dir: Path, name: str) -> Path:
    p = Path(run_dir) / f"{name}.parquet"
    if not p.is_file():
        raise MissingInputError(f"Module 05 table not found: {p}")
    return p


def load_fact(run_dir: Path, columns: list[str] | None = None) -> pd.DataFrame:
    """Read ``fact_transactions`` with only the needed columns. Decimal money becomes float64."""
    cols = columns or FACT_COLUMNS
    table = pq.read_table(_table_path(run_dir, "fact_transactions"), columns=cols)
    for name in MONEY:
        if name in table.column_names and pa.types.is_decimal(table.schema.field(name).type):
            idx = table.schema.get_field_index(name)
            table = table.set_column(idx, name, pc.cast(table[name], pa.float64()))
    return table.to_pandas()


def exact_decimal_sum(run_dir: Path, column: str):
    """Exact sum of a money column (``Decimal``), used to reconcile float aggregates."""
    table = pq.read_table(_table_path(run_dir, "fact_transactions"), columns=[column])
    return pc.sum(table[column]).as_py()


def load_dim_product(run_dir: Path) -> pd.DataFrame:
    return pq.read_table(_table_path(run_dir, "dim_product")).to_pandas()


def load_dim_household(run_dir: Path) -> pd.DataFrame:
    return pq.read_table(_table_path(run_dir, "dim_household")).to_pandas()
