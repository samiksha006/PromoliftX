"""End-to-end integration, reproducibility and contract tests."""

import importlib.metadata as md
import json
import re
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
import pytest

from src.common.io import sha256_file
from src.pipeline.run import run_pipeline
from src.settings import load_settings
from tests.synth import make_world, synthetic_settings

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def two_runs(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("integ")
    s, w = synthetic_settings(tmp, make_world(n_hh=200, seed=33))
    s.cfg["ml"].update(campaign_val_start_day=300, campaign_test_start_day=500, permutation_repeats=2, hgb_max_iter=30)
    return s, w, run_pipeline(s, run_id="ra"), run_pipeline(s, run_id="rb")


def _tables(run: Path) -> dict[str, Path]:
    return {p.relative_to(run).as_posix(): p for p in sorted(run.rglob("*.parquet"))}


def test_full_pipeline_is_reproducible_table_by_table(two_runs):
    _, _, a, b = two_runs
    ta, tb = _tables(a), _tables(b)
    assert ta.keys() == tb.keys() and len(ta) > 50
    for name in ta:
        pd.testing.assert_frame_equal(pd.read_parquet(ta[name]), pd.read_parquet(tb[name]), obj=name)


def test_models_reproduce_identical_predictions(two_runs):
    _, _, a, b = two_runs
    X = pd.read_parquet(a / "ml/inactivity_test_predictions.parquet")
    from src.ml.inactivity import FEATURES
    for name in ("inactivity_model", "campaign_response_model"):
        ma, mb = joblib.load(a / "models" / f"{name}.joblib"), joblib.load(b / "models" / f"{name}.joblib")
        feats = FEATURES if name.startswith("inactivity") else json.loads((a / "models" / f"{name}_card.json").read_text())["features"]
        Z = np.random.default_rng(0).random((50, len(feats))) * 10
        np.testing.assert_allclose(ma.predict_proba(pd.DataFrame(Z, columns=feats))[:, 1], mb.predict_proba(pd.DataFrame(Z, columns=feats))[:, 1])
    ma, mb = json.loads((a / "run_metadata.json").read_text()), json.loads((b / "run_metadata.json").read_text())
    assert ma["params_hash"] == mb["params_hash"] and ma["code_hash"] == mb["code_hash"] and ma["inputs"] == mb["inputs"]
    assert {k: v["sha256"] for k, v in ma["outputs"].items() if k.endswith("_card")} == {k: v["sha256"] for k, v in mb["outputs"].items() if k.endswith("_card")}


def test_every_recorded_output_exists_and_matches_its_hash(two_runs):
    _, _, a, _ = two_runs
    meta = json.loads((a / "run_metadata.json").read_text())
    for name, info in meta["outputs"].items():
        p = next((a / f"{name}{ext}" for ext in (".parquet", ".json", "") if (a / f"{name}{ext}").is_file()), None)
        assert p is not None, name
        assert sha256_file(p) == info["sha256"], name
    on_disk = {p.relative_to(a).as_posix() for p in a.rglob("*") if p.is_file() and p.name != "run_metadata.json"}
    recorded = {f"{k}.parquet" if (a / f"{k}.parquet").is_file() else (f"{k}.json" if (a / f"{k}.json").is_file() else k) for k in meta["outputs"]}
    assert on_disk == recorded                                             # nothing unrecorded, nothing missing


def test_cross_stage_consistency(two_runs):
    s, w, a, _ = two_runs
    hh = pd.read_parquet(a / "marts/household.parquet")
    seg = pd.read_parquet(a / "customer/segments.parquet")
    assert set(seg["household_key"]) == set(hh["household_key"]) and seg["household_key"].is_unique        # every household in exactly one segment
    hc = pd.read_parquet(a / "promotions/household_campaign.parquet")
    ds = pd.read_parquet(a / "ml/campaign_response_dataset.parquet")
    merged = ds.merge(hc[["household_key", "CAMPAIGN", "redeemed"]], on=["household_key", "CAMPAIGN"])
    assert len(merged) == len(ds) and (merged["y"] == merged["redeemed"].astype(int)).all()             # ML labels = promotion tables
    ins = pd.read_parquet(a / "optimization/inputs_segments.parquet")
    assert ins["households"].sum() == len(seg) and set(ins["segment_label"]) == set(seg["segment_label"])
    camp = pd.read_parquet(a / "promotions/campaign_overview.parquet")
    assert camp["households_assigned"].sum() == len(hc) == len(w.campaign_table.drop_duplicates(["household_key", "CAMPAIGN"]))
    assert pd.read_parquet(a / "marts/weekly.parquet")["sales"].sum() == pytest.approx(w.fact["SALES_VALUE"].sum(), abs=0.05)


def test_household_identity_never_collapses_in_any_output(two_runs):
    _, w, a, _ = two_runs
    n = w.fact["household_key"].nunique()
    for name in ("marts/household", "customer/rfm", "customer/segments", "customer/clv", "ml/inactivity_scores"):
        t = pd.read_parquet(a / f"{name}.parquet")
        assert t["household_key"].nunique() == n, name
        assert "household_dim_key" not in t.columns and "__UNKNOWN__" not in set(t["household_key"]), name


# ---------------- UI <-> pipeline contract ----------------
def _tables_requested_by_ui() -> set[str]:
    names = set()
    for p in (ROOT / "app" / "views").glob("*.py"):
        src = p.read_text(encoding="utf-8")
        names |= set(re.findall(r'ui\.table\("([^"]+)"', src))
        names |= {n for n in re.findall(r'ui\.run_json\("([^"]+)"', src) if "{" not in n}
    for prefix in ("inactivity", "campaign_response"):
        names |= {f"ml/{prefix}_{k}" for k in ("metrics", "calibration", "importance", "household_disjoint")}
    names |= {"ml/inactivity_test_predictions", "ml/campaign_response_test_predictions"}
    names |= {f"models/{n}_card" for n in ("inactivity_model", "campaign_response_model")}
    return names


def test_every_table_the_ui_requests_exists_in_a_published_run(two_runs):
    _, _, a, _ = two_runs
    missing = [n for n in sorted(_tables_requested_by_ui()) if not ((a / f"{n}.parquet").is_file() or (a / f"{n}.json").is_file())]
    assert missing == []


def test_installed_libraries_match_the_pinned_requirements():
    for line in (ROOT / "requirements-app.txt").read_text(encoding="utf-8").splitlines():
        m = re.fullmatch(r"([A-Za-z0-9_.\-]+)==([\w.]+)", line.strip())
        if m:
            assert md.version(m.group(1)) == m.group(2), f"{m.group(1)} installed {md.version(m.group(1))} != pinned {m.group(2)}"


# ---------------- real published run (skipped when absent) ----------------
def _real_run() -> Path:
    s = load_settings()
    pointer = s.analytics_dir / "latest.json"
    if not pointer.is_file():
        pytest.skip("no published real-data run (python -m src.pipeline.run)")
    return s.project_root / json.loads(pointer.read_text(encoding="utf-8"))["path"]


def test_real_run_is_internally_consistent_and_pages_load():
    run = _real_run()
    meta = json.loads((run / "run_metadata.json").read_text(encoding="utf-8"))
    assert meta["status"] == "success" and meta["notes"]["quality_counts"]["FAIL"] == 0
    missing = [n for n in sorted(_tables_requested_by_ui()) if not ((run / f"{n}.parquet").is_file() or (run / f"{n}.json").is_file())]
    assert missing == []
    assert pd.read_parquet(run / "marts/weekly.parquet")["sales"].sum() == pytest.approx(8057463.08, abs=0.01)      # exact decimal total of the source
    seg = pd.read_parquet(run / "customer/segments.parquet")
    assert len(seg) == 2500 and seg["household_key"].is_unique
    import streamlit as st
    from streamlit.testing.v1 import AppTest
    st.cache_resource.clear(); st.cache_data.clear()
    for name in ("executive", "customers", "promotions", "predictive", "simulator", "monitoring"):
        at = AppTest.from_file(str(ROOT / "app" / "views" / f"{name}.py"), default_timeout=180).run()
        assert not at.exception, (name, [e.value for e in at.exception])


def test_real_simulator_solve_is_interactive_fast():
    import time
    from src.optimization import model as O
    run = _real_run()
    inp = O.Inputs(*(pd.read_parquet(run / f"optimization/{n}.parquet") for n in ("inputs_segments", "inputs_segment_commodity_spend", "inputs_elasticity")))
    a = O.Assumptions(margin=0.4, contact_cost=0.02, promo_weeks=4, budget=6000.0, discount_levels=(0.05, 0.1, 0.2, 0.3), max_commodities=10, elasticity_multiplier=3.0)
    t = time.perf_counter()
    res = O.optimise(inp, a)
    assert time.perf_counter() - t < 5.0 and res["status"] == "optimal" and res["objective_value"] > 0
