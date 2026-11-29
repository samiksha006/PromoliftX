"""Data-quality report: contract checks (PASS/FAIL), anomaly documentation (WARN/INFO), reconciliation.

Anomalies are *documented, not removed*. A FAIL aborts the pipeline run (nothing is published).
"""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from src.analytics.loaders import exact_decimal_sum
from src.common.io import read_json, sha256_file

TOL = 0.01  # dollars; float64 aggregates vs exact decimal sums


def _row(check_id: str, category: str, description: str, status: str, value: Any = "", expected: Any = "", detail: str = "") -> dict[str, str]:
    return {"check_id": check_id, "category": category, "description": description, "status": status,
            "value": str(value), "expected": str(expected), "detail": detail}


def build_quality_report(lines: pd.DataFrame, marts: dict[str, pd.DataFrame], run_dir: Path,
                         dim_household: pd.DataFrame, cfg: dict[str, Any],
                         staged_meta: dict[str, Any] | None, evidence_status: dict[str, Any] | None) -> pd.DataFrame:
    rows: list[dict[str, str]] = []
    meta = read_json(Path(run_dir) / "module05_metadata.json")
    outs = meta["outputs"]

    # -- input contract ---------------------------------------------------
    for name in ("fact_transactions", "dim_product", "dim_household"):
        ok = sha256_file(Path(run_dir) / f"{name}.parquet") == outs[name]["sha256"]
        rows.append(_row(f"input_hash_{name}", "input", f"{name}.parquet hash equals Module 05 metadata", "PASS" if ok else "FAIL"))
    rows.append(_row("fact_row_count", "input", "fact rows equal Module 05 metadata", "PASS" if len(lines) == outs["fact_transactions"]["row_count"] else "FAIL",
                     len(lines), outs["fact_transactions"]["row_count"]))
    key_nulls = int(lines[["household_key", "BASKET_ID", "PRODUCT_ID", "DAY", "WEEK_NO"]].isna().sum().sum())
    rows.append(_row("null_keys", "input", "no nulls in key columns", "PASS" if key_nulls == 0 else "FAIL", key_nulls, 0))
    rows.append(_row("product_join", "input", "every fact row matched a product", "PASS" if lines["COMMODITY_DESC"].notna().all() else "FAIL"))
    wk_bad = int((lines["WEEK_NO"] != ((lines["DAY"] + 1) // 7 + 1)).sum())
    rows.append(_row("week_formula", "semantics", "WEEK_NO == floor((DAY+1)/7)+1 (week 1 = days 1-5)", "PASS" if wk_bad == 0 else "FAIL", wk_bad, 0))
    in_range = lines["WEEK_NO"].between(cfg["analysis"]["first_week"], cfg["analysis"]["last_week"]).all()
    rows.append(_row("week_range", "semantics", "weeks within configured range", "PASS" if in_range else "FAIL"))

    # -- grain ------------------------------------------------------------
    hh = marts["marts/household"]
    n_hh = lines["household_key"].nunique()
    rows.append(_row("household_count", "grain", "household mart has one row per transacting household", "PASS" if len(hh) == n_hh and hh["household_key"].is_unique else "FAIL", len(hh), n_hh))
    b = marts["marts/basket"]
    multi = int((b.groupby("BASKET_ID", observed=True)["household_key"].nunique() > 1).sum())
    rows.append(_row("basket_grain", "grain", "no BASKET_ID belongs to more than one household", "PASS" if multi == 0 else "FAIL", multi, 0))
    rows.append(_row("basket_unique", "grain", "basket mart unique on (household_key, BASKET_ID)", "PASS" if not b.duplicated(["household_key", "BASKET_ID"]).any() else "FAIL"))
    has = int(hh["has_demographic_record"].sum())
    rows.append(_row("demographic_coverage", "coverage", "households with / without a demographic record (missing records stay missing)", "INFO",
                     f"{has} with, {len(hh) - has} without", "", "Unknown demographic records are not households; analysis uses household_key"))
    known = int((~dim_household["is_unknown_member"]).sum())
    rows.append(_row("demographic_dim_consistency", "coverage", "households flagged with a record equal dim_household non-unknown rows", "PASS" if has == known else "FAIL", has, known))

    # -- reconciliation to exact decimal sums -------------------------------
    exact_sales = float(exact_decimal_sum(run_dir, "SALES_VALUE"))
    for key in ("marts/basket", "marts/household", "marts/weekly", "marts/product", "marts/commodity", "marts/department", "marts/manufacturer", "marts/household_week", "marts/commodity_week"):
        col = "monetary" if key == "marts/household" else "sales"
        s = float(marts[key][col].sum())
        rows.append(_row(f"reconcile_sales_{key.split('/')[1]}", "reconciliation", f"sum of sales in {key} equals exact fact total", "PASS" if abs(s - exact_sales) <= TOL else "FAIL",
                         round(s, 4), round(exact_sales, 4), f"tolerance {TOL}"))
    qty = int(lines["QUANTITY"].sum())
    for key in ("marts/product", "marts/commodity", "marts/department", "marts/manufacturer"):
        q = int(marts[key]["quantity"].sum())
        rows.append(_row(f"reconcile_qty_{key.split('/')[1]}", "reconciliation", f"quantity in {key} equals fact total", "PASS" if q == qty else "FAIL", q, qty))
    wk_b = int(marts["marts/weekly"]["baskets"].sum())
    rows.append(_row("reconcile_baskets_weekly", "reconciliation", "weekly baskets equal basket mart rows", "PASS" if wk_b == len(b) else "FAIL", wk_b, len(b)))

    # -- anomalies (documented, never removed) ------------------------------
    n = len(lines)
    big = lines["QUANTITY"] > 10_000
    rows.append(_row("extreme_quantity", "anomaly", "lines with QUANTITY > 10,000", "PASS" if bool((big & lines["is_fuel"]).sum() == big.sum()) else "WARN", int(big.sum()),
                     "", f"{int((big & lines['is_fuel']).sum())} are flagged fuel; units are undocumented; kept and flagged"))
    fuel_sales = float(lines.loc[lines["is_fuel"], "SALES_VALUE"].sum())
    rows.append(_row("fuel_lines", "anomaly", "fuel lines flagged (reported separately in KPIs)", "INFO", int(lines["is_fuel"].sum()), "", f"fuel sales {fuel_sales:,.2f} of {exact_sales:,.2f}"))
    rows.append(_row("zero_sales_lines", "anomaly", "lines with SALES_VALUE = 0", "INFO", int((lines["SALES_VALUE"] == 0).sum()), "", f"of {n:,} lines; kept"))
    rows.append(_row("negative_sales_lines", "anomaly", "lines with SALES_VALUE < 0", "INFO", int((lines["SALES_VALUE"] < 0).sum())))
    rows.append(_row("zero_quantity_lines", "anomaly", "lines with QUANTITY = 0", "INFO", int((lines["QUANTITY"] == 0).sum()), "", f"{int(((lines['QUANTITY'] == 0) & (lines['SALES_VALUE'] != 0)).sum())} have nonzero sales; unit price undefined there"))
    rows.append(_row("positive_retail_disc", "anomaly", "lines where RETAIL_DISC > 0 (discounts are stored as negatives)", "INFO", int((lines["RETAIL_DISC"] > 0).sum()), "", "kept as recorded; not sign-flipped"))
    rows.append(_row("discount_exceeds_sales", "anomaly", "lines where |RETAIL_DISC| > SALES_VALUE", "INFO", int((lines["RETAIL_DISC"].abs() > lines["SALES_VALUE"]).sum()), "", "consistent with SALES_VALUE being net of discounts"))

    # -- staged promotion sources & external evidence -------------------------
    if staged_meta:
        for name, info in staged_meta["tables"].items():
            rows.append(_row(f"staged_{name}", "staging", f"staged {name} available", "INFO", info["rows"]))
    else:
        rows.append(_row("staged_promotions", "staging", "staged promotion sources", "WARN", "absent", "", "run python -m src.pipeline.stage_sources with PROMOLIFTX_RAW_DIR set"))
    if evidence_status is not None:
        rows.append(_row("external_evidence", "external", "Module 04 evidence (external, optional)", "INFO", evidence_status["status"], "", evidence_status["message"]))
    return pd.DataFrame(rows)


def summarize(report: pd.DataFrame) -> dict[str, int]:
    return {s: int((report["status"] == s).sum()) for s in ("PASS", "FAIL", "WARN", "INFO")}
