"""Stage the promotion-related sources (reads RAW CSVs; run once, outputs are committed lightweight Parquet).

Outputs under ``data/staged/promotions/`` (existing staged files are never touched):
  campaign_desc, campaign_table, coupon, coupon_redempt, hh_demographic  - typed copies (no rows dropped)
  causal_product_week - ``causal_data`` aggregated to (PRODUCT_ID, WEEK_NO) COUNTS (store_rows, display_rows, mailer_rows)
                        for the top-N products by non-fuel sales. The source lists only FEATURED product-store-weeks
                        (verified: no record has display = 0 and mailer = 0), so a missing product-week means "not featured".
                        Repeated source keys are COUNTED, never de-duplicated. The distinct store universe is recorded.
  staging_promotions_metadata.json - source hashes, row counts, selection rule, code version.

CLI: python -m src.pipeline.stage_sources [--raw-dir <folder>]
"""

from __future__ import annotations

import argparse
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pandas as pd
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.csv as pacsv
import pyarrow.parquet as pq

from src.analytics.loaders import load_dim_product, load_fact
from src.analytics.marts import fuel_mask
from src.common.errors import MissingInputError, PipelineError
from src.common.io import sha256_file, write_json, write_parquet
from src.logging_setup import configure_logging, get_logger
from src.settings import Settings, load_settings

log = get_logger("stage_sources")

SMALL_TABLES: dict[str, dict[str, str]] = {
    "campaign_desc": {"DESCRIPTION": "str", "CAMPAIGN": "int", "START_DAY": "int", "END_DAY": "int"},
    "campaign_table": {"DESCRIPTION": "str", "household_key": "str", "CAMPAIGN": "int"},
    "coupon": {"COUPON_UPC": "str", "PRODUCT_ID": "str", "CAMPAIGN": "int"},
    "coupon_redempt": {"household_key": "str", "DAY": "int", "COUPON_UPC": "str", "CAMPAIGN": "int"},
    "hh_demographic": {},  # all text, kept exactly as in the source (columns are opaque classification_* codes)
}


def stage_small_table(raw_dir: Path, name: str, out_dir: Path) -> dict[str, Any]:
    src = Path(raw_dir) / f"{name}.csv"
    if not src.is_file():
        raise MissingInputError(f"missing raw file: {src.name}")
    df = pd.read_csv(src, dtype=str, keep_default_na=False, encoding="utf-8-sig")
    for col, kind in SMALL_TABLES[name].items():
        if col not in df.columns:
            raise PipelineError(f"{name}: expected column {col!r} not found")
        if kind == "int":
            df[col] = pd.to_numeric(df[col], errors="raise").astype("int64")
    info = write_parquet(df, out_dir / f"{name}.parquet")
    info.update(source=src.name, source_rows=int(len(df)), source_sha256=sha256_file(src))
    if info["rows"] != info["source_rows"]:
        raise PipelineError(f"{name}: row count changed during staging")
    return info


def top_products(run_dir: Path, rules: dict[str, Any], n: int) -> list[str]:
    """Top-N product ids by non-fuel net sales (deterministic tie-break on id)."""
    fact = load_fact(run_dir, ["PRODUCT_ID", "SALES_VALUE"])
    sales = fact.groupby("PRODUCT_ID", observed=True)["SALES_VALUE"].sum().reset_index()
    dim = load_dim_product(run_dir)
    sales = sales.merge(dim[["PRODUCT_ID", "DEPARTMENT", "COMMODITY_DESC", "SUB_COMMODITY_DESC"]], on="PRODUCT_ID", how="left")
    sales = sales.loc[~fuel_mask(sales, rules)]
    sales = sales.sort_values(["SALES_VALUE", "PRODUCT_ID"], ascending=[False, True]).head(n)
    return sorted(sales["PRODUCT_ID"].tolist())


def aggregate_causal(csv_path: Path, product_ids: set[str], block_mb: int = 48) -> tuple[pd.DataFrame, dict[str, Any]]:
    """Stream ``causal_data.csv`` and aggregate to (PRODUCT_ID, WEEK_NO). Memory is bounded by the block size."""
    types = {"PRODUCT_ID": pa.string(), "STORE_ID": pa.string(), "WEEK_NO": pa.int32(),
             "display": pa.string(), "mailer": pa.string()}
    reader = pacsv.open_csv(csv_path, read_options=pacsv.ReadOptions(block_size=block_mb * 1024 * 1024),
                            convert_options=pacsv.ConvertOptions(column_types=types))
    value_set = pa.array(sorted(product_ids), type=pa.string())
    partials: list[pd.DataFrame] = []
    scanned = kept = 0
    display_codes: dict[str, int] = {}
    mailer_codes: dict[str, int] = {}
    stores: set[str] = set()
    for batch in reader:
        t = pa.Table.from_batches([batch])
        scanned += t.num_rows
        stores.update(pc.unique(t["STORE_ID"]).to_pylist())
        for col, store in (("display", display_codes), ("mailer", mailer_codes)):
            vc = pc.value_counts(t[col])
            for item in vc.to_pylist():
                store[item["values"]] = store.get(item["values"], 0) + item["counts"]
        t = t.filter(pc.is_in(t["PRODUCT_ID"], value_set=value_set))
        kept += t.num_rows
        if t.num_rows == 0:
            continue
        df = t.to_pandas()
        df["on_display"] = (df["display"] != "0").astype("int64")
        df["on_mailer"] = (df["mailer"] != "0").astype("int64")
        partials.append(df.groupby(["PRODUCT_ID", "WEEK_NO"]).agg(
            store_rows=("STORE_ID", "size"), display_rows=("on_display", "sum"), mailer_rows=("on_mailer", "sum")).reset_index())
        if len(partials) >= 12:
            partials = [pd.concat(partials).groupby(["PRODUCT_ID", "WEEK_NO"], as_index=False).sum()]
    if not partials:
        raise PipelineError("no causal rows matched the selected products")
    agg = pd.concat(partials).groupby(["PRODUCT_ID", "WEEK_NO"], as_index=False).sum()
    agg["WEEK_NO"] = agg["WEEK_NO"].astype("int64")
    agg = agg.sort_values(["PRODUCT_ID", "WEEK_NO"]).reset_index(drop=True)
    if int(agg["store_rows"].sum()) != kept:
        raise PipelineError("causal aggregation lost rows (sum of store_rows != rows kept)")
    return agg, {"rows_scanned": scanned, "rows_kept": kept, "distinct_stores": len(stores), "store_ids": sorted(stores),
                 "display_code_counts": display_codes, "mailer_code_counts": mailer_codes}


def stage_promotions(settings: Settings, force: bool = False) -> Path:
    raw = settings.require_raw_dir()
    out = settings.staged_promotions_dir
    meta_path = out / "staging_promotions_metadata.json"
    if meta_path.exists() and not force:
        raise PipelineError(f"staged promotion sources already exist ({out}); they are immutable. Use a new folder or --force.")
    out.mkdir(parents=True, exist_ok=True)
    meta: dict[str, Any] = {"staged_utc": datetime.now(timezone.utc).isoformat(), "tables": {}}
    for name in SMALL_TABLES:
        log.info("staging %s", name)
        meta["tables"][name] = stage_small_table(raw, name, out)
    run_dir = settings.module05_run_dir()
    n = int(settings.get("staging", "causal_top_products", 3000))
    ids = top_products(run_dir, settings.cfg["analysis"], n)
    log.info("aggregating causal_data for %d products (streaming)", len(ids))
    causal_csv = raw / "causal_data.csv"
    agg, stats = aggregate_causal(causal_csv, set(ids), int(settings.get("staging", "causal_block_mb", 48)))
    info = write_parquet(agg, out / "causal_product_week.parquet")
    info.update(source=causal_csv.name, source_sha256=sha256_file(causal_csv), selection=f"top {n} products by non-fuel net sales",
                selected_product_count=len(ids), **stats)
    meta["tables"]["causal_product_week"] = info
    write_json(meta, meta_path)
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--raw-dir", type=Path)
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args(argv)
    configure_logging("stage")
    s = load_settings()
    if a.raw_dir:
        s = load_settings(env={"PROMOLIFTX_RAW_DIR": str(a.raw_dir)})
    try:
        print(stage_promotions(s, force=a.force))
    except PipelineError as e:
        log.error("%s", e)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
