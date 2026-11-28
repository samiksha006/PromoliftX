import hashlib
import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from src.analytics import marts as M
from src.common.errors import MissingInputError, PipelineError
from src.common.io import publish_run
from src.pipeline.run import run_pipeline
from src.pipeline.stage_sources import aggregate_causal, stage_small_table
from src.settings import DEFAULT_CONFIG, load_settings
from tests.synth import make_world, synthetic_settings

RULES = {"fuel_departments": ["KIOSK-GAS"], "fuel_commodities": ["FUEL"], "fuel_sub_commodity_contains": ["GASOLINE"]}


def _tiny():
    fact = pd.DataFrame({
        "household_key": ["a", "a", "a", "b", "b"], "BASKET_ID": ["1", "1", "2", "3", "3"], "DAY": [10, 10, 20, 700, 700],
        "PRODUCT_ID": ["p1", "p2", "p1", "p1", "fuel"], "QUANTITY": [2, 1, 0, 1, 20000], "SALES_VALUE": [3.0, 5.0, 0.0, 2.0, 40.0],
        "STORE_ID": ["s"] * 5, "RETAIL_DISC": [-1.0, 0.0, 0.0, 0.5, 0.0], "WEEK_NO": [2, 2, 3, 101, 101],
        "COUPON_DISC": [0.0, -0.3, 0.0, 0.0, 0.0], "COUPON_MATCH_DISC": [-0.5, 0.0, 0.0, 0.0, 0.0]})
    dim = pd.DataFrame({"PRODUCT_ID": ["p1", "p2", "fuel"], "DEPARTMENT": ["D", "D", "KIOSK-GAS"], "COMMODITY_DESC": ["X", "Y", "FUEL"],
                        "SUB_COMMODITY_DESC": ["s1", "s2", "GASOLINE-REG UNLEADED"], "MANUFACTURER": ["1", "1", "9"], "BRAND": ["N", "N", "P"]})
    return M.prepare_lines(fact, dim, RULES)


def test_line_semantics_follow_the_user_guide():
    L = _tiny()
    r0 = L.iloc[0]   # SALES 3.0, RETAIL -1.0, MATCH -0.5 -> discount 1.5, gross 4.5, unit price 2.25, depth 1.5/4.5
    assert r0["loyalty_discount"] == pytest.approx(1.5) and r0["gross_value"] == pytest.approx(4.5)
    assert r0["unit_price"] == pytest.approx(2.25) and r0["discount_depth"] == pytest.approx(1.5 / 4.5)
    assert L.iloc[1]["has_coupon"] and not L.iloc[0]["has_coupon"]
    assert np.isnan(L.iloc[2]["unit_price"])                       # QUANTITY = 0 -> undefined, not 0
    assert L.iloc[3]["loyalty_discount"] == pytest.approx(-0.5)    # positive RETAIL_DISC kept, not sign-flipped
    assert L["is_fuel"].tolist() == [False, False, False, False, True]
    assert L.loc[4, "sales_nonfuel"] == 0.0 and L["SALES_VALUE"].sum() == pytest.approx(50.0)  # sales never reduced by discounts


def test_prepare_lines_rejects_unmatched_products():
    fact = _tiny()[["household_key", "BASKET_ID", "DAY", "PRODUCT_ID", "QUANTITY", "SALES_VALUE", "STORE_ID", "RETAIL_DISC", "WEEK_NO", "COUPON_DISC", "COUPON_MATCH_DISC"]]
    with pytest.raises(PipelineError):
        M.prepare_lines(fact, pd.DataFrame({"PRODUCT_ID": ["zzz"], "DEPARTMENT": ["D"], "COMMODITY_DESC": ["X"], "SUB_COMMODITY_DESC": ["s"], "MANUFACTURER": ["1"], "BRAND": ["N"]}), RULES)


def test_basket_and_household_marts_hand_computed():
    L = _tiny()
    b = M.basket_mart(L)
    assert len(b) == 3 and b.set_index(["household_key", "BASKET_ID"]).loc[("a", "1"), "sales"] == 8.0
    hc = M.household_commodity(L)
    h = M.household_mart(b, L, hc, {"a"}, 711).set_index("household_key")
    assert h.loc["a", "frequency"] == 2 and h.loc["a", "monetary"] == 8.0 and h.loc["a", "recency_days"] == 691
    assert h.loc["a", "avg_basket_value"] == 4.0 and h.loc["a", "shop_days"] == 2 and h.loc["a", "mean_days_between_shop_days"] == 10.0
    assert h.loc["b", "frequency"] == 1 and h.loc["b", "recency_days"] == 11
    assert h.loc["b", "fuel_sales_share"] == pytest.approx(40 / 42) and h.loc["a", "fuel_sales_share"] == 0
    assert bool(h.loc["a", "has_demographic_record"]) and not bool(h.loc["b", "has_demographic_record"])
    assert h.loc["a", "n_commodities"] == 2 and 0 < h.loc["a", "category_entropy_norm"] <= 1


def test_weekly_mart_flags_partial_weeks_and_covers_all_weeks():
    L = _tiny()
    w = M.weekly_mart(M.basket_mart(L), L, 1, 102, [1, 102])
    assert len(w) == 102 and w.loc[w.WEEK_NO == 1, "is_partial_week"].item() and w.loc[w.WEEK_NO == 102, "is_partial_week"].item()
    assert not w.loc[w.WEEK_NO == 50, "is_partial_week"].item()
    assert w["sales"].sum() == pytest.approx(50.0)


def test_entity_marts_reconcile_and_shares_sum_to_one():
    L = _tiny()
    for m in (M.product_mart(L), M.commodity_mart(L), M.department_mart(L), M.manufacturer_mart(L)):
        assert m["sales"].sum() == pytest.approx(50.0) and m["sales_share"].sum() == pytest.approx(1.0)
        assert m["cumulative_sales_share"].iloc[-1] == pytest.approx(1.0)


def test_basket_grain_violation_is_detected():
    L = _tiny()
    L.loc[1, "DAY"] = 11                    # same basket, different day
    with pytest.raises(PipelineError):
        M.basket_mart(L)


# ---------------- settings / io ----------------
def test_settings_env_override_and_helpful_errors(tmp_path):
    s = load_settings(DEFAULT_CONFIG, env={"PROMOLIFTX_RAW_DIR": str(tmp_path)}, project_root=tmp_path)
    assert s.raw_dir == tmp_path and s.analytics_dir == tmp_path / "data/processed/analytics"
    s2 = load_settings(DEFAULT_CONFIG, env={}, project_root=tmp_path)
    with pytest.raises(MissingInputError, match="PROMOLIFTX_RAW_DIR"):
        s2.require_raw_dir()
    with pytest.raises(MissingInputError, match="exactly one Module 05 run"):
        s2.module05_run_dir()


def test_params_hash_ignores_paths_but_tracks_parameters(tmp_path):
    a = load_settings(DEFAULT_CONFIG, env={}, project_root=tmp_path)
    b = load_settings(DEFAULT_CONFIG, env={"PROMOLIFTX_ANALYTICS_DIR": str(tmp_path / "x")}, project_root=tmp_path)
    assert a.params_hash() == b.params_hash()


def test_publish_run_never_overwrites(tmp_path):
    (tmp_path / "t").mkdir(); (tmp_path / "f").mkdir()
    with pytest.raises(PipelineError):
        publish_run(tmp_path / "t", tmp_path / "f")


# ---------------- staging ----------------
def test_stage_small_table_preserves_rows_and_types(tmp_path):
    raw = tmp_path / "raw"; raw.mkdir()
    (raw / "campaign_desc.csv").write_text("DESCRIPTION,CAMPAIGN,START_DAY,END_DAY\nTypeB,24,659,719\nTypeC,15,547,615\n", encoding="utf-8")
    info = stage_small_table(raw, "campaign_desc", tmp_path / "out")
    df = pd.read_parquet(tmp_path / "out/campaign_desc.parquet")
    assert info["rows"] == 2 and df["START_DAY"].dtype == np.int64 and df.loc[0, "CAMPAIGN"] == 24


def test_causal_aggregation_counts_repeated_keys_and_filters_products(tmp_path):
    csv = tmp_path / "causal.csv"
    csv.write_text("PRODUCT_ID,STORE_ID,WEEK_NO,display,mailer\n"
                   "1,100,10,0,0\n1,100,10,3,A\n1,101,10,0,A\n1,100,11,0,0\n2,100,10,5,0\n9,100,10,1,1\n", encoding="utf-8")
    agg, stats = aggregate_causal(csv, {"1", "2"}, block_mb=1)
    a = agg.set_index(["PRODUCT_ID", "WEEK_NO"])
    assert stats["rows_scanned"] == 6 and stats["rows_kept"] == 5
    assert a.loc[("1", 10), "store_rows"] == 3                       # repeated (product, store, week) key counted, not de-duplicated
    assert a.loc[("1", 10), "display_rows"] == 1 and a.loc[("1", 10), "mailer_rows"] == 2
    assert a["store_rows"].sum() == 5 and ("9", 10) not in a.index
    assert "display_share" not in agg.columns and "mailer_share" not in agg.columns          # shares are computed later against the store universe
    assert stats["distinct_stores"] == 2 and stats["store_ids"] == ["100", "101"]            # store universe recorded from ALL scanned rows


# ---------------- pipeline integration ----------------
def _tree_hashes(root: Path) -> dict[str, str]:
    return {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(root.rglob("*")) if p.is_file()}


def test_pipeline_end_to_end_synthetic_and_runs_are_immutable(tmp_path):
    s, w = synthetic_settings(tmp_path)
    run = run_pipeline(s, ["marts", "quality"], run_id="r1")
    latest = json.loads((s.analytics_dir / "latest.json").read_text())
    assert latest["run_id"] == "r1" and run.is_dir() and not list(s.analytics_dir.glob(".tmp_*"))
    meta = json.loads((run / "run_metadata.json").read_text())
    assert meta["status"] == "success" and set(meta["outputs"]) >= {"marts/household", "quality/checks"}
    hh = pd.read_parquet(run / "marts/household.parquet")
    assert len(hh) == w.fact["household_key"].nunique()
    q = pd.read_parquet(run / "quality/checks.parquet")
    assert (q["status"] == "FAIL").sum() == 0 and (q["status"] == "PASS").sum() >= 20
    before = _tree_hashes(run)
    run2 = run_pipeline(s, ["marts", "quality"], run_id="r2")
    assert _tree_hashes(run) == before and run2 != run                # earlier run untouched
    assert json.loads((s.analytics_dir / "latest.json").read_text())["run_id"] == "r2"
    with pytest.raises(PipelineError):
        run_pipeline(s, ["marts"], run_id="r1")                        # run ids are never reused


def test_failed_run_is_quarantined_and_never_published(tmp_path):
    s, w = synthetic_settings(tmp_path)
    run_dir = s.module05_run_dir()
    fact = run_dir / "fact_transactions.parquet"
    fact.write_bytes(fact.read_bytes() + b"\0")                        # corrupt: hash no longer matches the metadata
    with pytest.raises(Exception):
        run_pipeline(s, ["marts", "quality"], run_id="bad")
    assert not (s.analytics_dir / "latest.json").exists() and not (s.analytics_dir / "bad").exists()
    assert (s.analytics_dir / "_failed" / "bad" / "error.json").is_file()


def test_pipeline_reproducible_on_same_inputs(tmp_path):
    s, _ = synthetic_settings(tmp_path)
    a = run_pipeline(s, ["marts"], run_id="a"); b = run_pipeline(s, ["marts"], run_id="b")
    for name in ("marts/household", "marts/weekly", "marts/product", "marts/basket"):
        pd.testing.assert_frame_equal(pd.read_parquet(a / f"{name}.parquet"), pd.read_parquet(b / f"{name}.parquet"))


# ---------------- real data (skipped when no published run exists) ----------------
def _latest_real_run():
    s = load_settings()
    p = s.analytics_dir / "latest.json"
    if not p.is_file():
        pytest.skip("no published analytics run; run: python -m src.pipeline.run")
    return s.project_root / json.loads(p.read_text())["path"]


def test_real_run_reconciles_and_has_no_failed_checks():
    run = _latest_real_run()
    q = pd.read_parquet(run / "quality/checks.parquet")
    assert (q["status"] == "FAIL").sum() == 0
    assert len(pd.read_parquet(run / "marts/household.parquet")) == 2500
    w = pd.read_parquet(run / "marts/weekly.parquet")
    assert len(w) == 102 and w["is_partial_week"].sum() == 2
