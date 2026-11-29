"""UI smoke and behaviour tests (Streamlit AppTest) on a full synthetic pipeline run."""

import re
import shutil
from pathlib import Path

import pandas as pd
import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

from src.pipeline.run import run_pipeline
from tests.synth import make_world, synthetic_settings

ROOT = Path(__file__).resolve().parents[1]
VIEWS = ["executive", "sales", "customers", "promotions", "products", "predictive", "simulator", "monitoring", "about"]
IGNORED_LOG = "missing ScriptRunContext"


@pytest.fixture(scope="module")
def app_env(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("app")
    s, w = synthetic_settings(tmp, make_world(n_hh=250, seed=21))
    s.cfg["ml"].update(campaign_val_start_day=300, campaign_test_start_day=500, permutation_repeats=2, hgb_max_iter=40)
    run = run_pipeline(s, run_id="app-run")
    mp = pytest.MonkeyPatch()
    for k, v in {"PROMOLIFTX_ANALYTICS_DIR": s.analytics_dir, "PROMOLIFTX_MODULE05_DIR": s.module05_dir, "PROMOLIFTX_STAGED_PROMOTIONS_DIR": s.staged_promotions_dir,
                 "PROMOLIFTX_LOGS_DIR": s.logs_dir}.items():
        mp.setenv(k, str(v))
    st.cache_resource.clear(); st.cache_data.clear()
    yield {"settings": s, "run": run, "world": w, "tmp": tmp}
    mp.undo()
    st.cache_resource.clear(); st.cache_data.clear()


def _page(name: str, timeout: int = 120) -> AppTest:
    return AppTest.from_file(str(ROOT / "app" / "views" / f"{name}.py"), default_timeout=timeout).run()


def _metric(at: AppTest, label: str) -> str:
    return next(m.value for m in at.metric if m.label == label)


def _num(text: str) -> float:
    return float(re.sub(r"[^0-9.\-]", "", text) or "nan")


def _by_label(widgets, label: str):
    return next(w for w in widgets if w.label.startswith(label))


@pytest.mark.parametrize("name", VIEWS)
def test_every_page_loads_without_exception_or_error(app_env, name):
    at = _page(name)
    assert not at.exception, [e.value for e in at.exception]
    assert not at.error, [e.value for e in at.error]
    assert len(at.title) == 1


def test_navigation_entrypoint_loads_and_lists_runs(app_env):
    at = AppTest.from_file(str(ROOT / "app" / "main.py"), default_timeout=120).run()
    assert not at.exception, [e.value for e in at.exception]
    assert [s.value for s in at.sidebar.selectbox] == ["app-run"]


# ---------------- controls really change results ----------------
def test_sales_filters_change_the_numbers(app_env):
    at = _page("sales")
    all_sales = _num(_metric(at, "Net sales in selection"))
    _by_label(at.multiselect, "Departments").set_value(["D0"]).run()
    dept_sales = _num(_metric(at, "Net sales in selection"))
    assert 0 < dept_sales < all_sales
    _by_label(at.slider, "Week range").set_value((20, 30)).run()
    assert _num(_metric(at, "Net sales in selection")) < dept_sales and _metric(at, "Weeks in range") == "11"
    assert not at.exception


def test_sales_total_matches_the_synthetic_ground_truth(app_env):
    f = app_env["world"].fact
    fuel = f["PRODUCT_ID"].isin(["9001", "9002"])
    expect = f.loc[~fuel & f["WEEK_NO"].between(2, 101), "SALES_VALUE"].sum()
    at = _page("sales")
    assert _num(_metric(at, "Net sales in selection")) == pytest.approx(round(expect), abs=1.0)


def test_executive_kpis_equal_the_data(app_env):
    f = app_env["world"].fact
    at = _page("executive")
    assert _num(_metric(at, "Net sales")) == pytest.approx(round(f["SALES_VALUE"].sum()), abs=1.0)
    assert _metric(at, "Households") == f"{f['household_key'].nunique():,}"
    at.toggle[0].set_value(False).run()
    assert _num(_metric(at, "Net sales")) < f["SALES_VALUE"].sum()


def test_promotion_type_filter_changes_counts(app_env):
    at = _page("promotions")
    assert _metric(at, "Campaigns") == "6"
    _by_label(at.multiselect, "Campaign type").set_value(["TypeA"]).run()
    assert _metric(at, "Campaigns") == "3" and not at.exception


def test_prediction_threshold_changes_precision_and_recall(app_env):
    at = _page("predictive")
    before = (_metric(at, "Precision"), _metric(at, "Recall"), _metric(at, "Flagged"))
    _by_label(at.slider, "Classify").set_value(0.9).run()
    after = (_metric(at, "Precision"), _metric(at, "Recall"), _metric(at, "Flagged"))
    assert before != after and _num(after[2].split(" of ")[0]) <= _num(before[2].split(" of ")[0])
    assert not at.exception


def test_customer_lookup_changes_with_household(app_env):
    at = _page("customers")
    sel = _by_label(at.selectbox, "household_key")
    first = [m.value for m in at.metric if m.label in ("Segment", "Weeks since last purchase")]
    keys = sel.options
    sel.set_value(keys[len(keys) // 2]).run()
    assert first != [m.value for m in at.metric if m.label in ("Segment", "Weeks since last purchase")] and not at.exception


def test_product_filters_change_the_ranking(app_env):
    at = _page("products")
    n_all = _num(_metric(at, "Products in selection"))
    _by_label(at.multiselect, "Departments").set_value(["D1"]).run()
    assert 0 < _num(_metric(at, "Products in selection")) < n_all
    _by_label(at.slider, "Minimum households").set_value(100).run()
    assert not at.exception


def test_simulator_inputs_drive_the_optimiser_and_scenarios_can_be_saved(app_env):
    at = _page("simulator")
    base = _num(_metric(at, "Incremental profit (simulated)"))
    _by_label(at.slider, "Gross margin").set_value(0.55).run()
    _by_label(at.slider, "Response strength").set_value(3.0).run()
    boosted = _num(_metric(at, "Incremental profit (simulated)"))
    assert boosted > base and boosted > 0 and _num(_metric(at, "Promotion cost")) > 0
    low = _num(_metric(at, "Incremental profit (simulated)"))
    _by_label(at.slider, "Gross margin").set_value(0.30).run()
    assert _num(_metric(at, "Incremental profit (simulated)")) <= low
    next(b for b in at.button if b.label.startswith("Save this plan")).click().run()
    assert len(at.session_state["scenarios"]) == 1 and not at.exception


def test_simulator_labels_assumptions_and_simulated_outputs(app_env):
    at = _page("simulator")
    text = " ".join(m.value for m in at.markdown)
    assert "Simulated" in text and "Assumption" in text and "no product costs, margins or promotion costs" in text.lower().replace("**", "")


def test_simulator_empty_plan_is_explained_not_hidden(app_env):
    at = _page("simulator")
    _by_label(at.slider, "Response strength").set_value(0.5).run()
    _by_label(at.slider, "Gross margin").set_value(0.10).run()
    assert _num(_metric(at, "Promotion cost")) == 0
    assert any("No promotion improves the objective" in s.value for s in at.success)


# ---------------- graceful failure ----------------
def test_missing_run_shows_instructions_not_a_crash(tmp_path, monkeypatch, app_env):
    monkeypatch.setenv("PROMOLIFTX_ANALYTICS_DIR", str(tmp_path / "empty"))
    st.cache_resource.clear(); st.cache_data.clear()
    try:
        at = _page("executive")
        assert not at.exception and any("No published analytics run" in e.value for e in at.error)
    finally:
        monkeypatch.setenv("PROMOLIFTX_ANALYTICS_DIR", str(app_env["settings"].analytics_dir))
        st.cache_resource.clear(); st.cache_data.clear()


def test_missing_table_shows_a_warning_not_a_crash(app_env, monkeypatch):
    src = app_env["run"]
    clone = app_env["tmp"] / "analytics_clone"
    shutil.copytree(app_env["settings"].analytics_dir, clone)
    (clone / "app-run" / "customer" / "clv.parquet").unlink()
    monkeypatch.setenv("PROMOLIFTX_ANALYTICS_DIR", str(clone))
    st.cache_resource.clear(); st.cache_data.clear()
    try:
        at = _page("customers")
        assert not at.exception and any("clv" in w.value for w in at.warning)
    finally:
        monkeypatch.setenv("PROMOLIFTX_ANALYTICS_DIR", str(app_env["settings"].analytics_dir))
        st.cache_resource.clear(); st.cache_data.clear()


def test_monitoring_reports_external_evidence_without_requiring_it(app_env, monkeypatch):
    monkeypatch.delenv("PROMOLIFTX_EVIDENCE_PROJECT_ROOT", raising=False)
    at = _page("monitoring")
    assert not at.exception and any("NOT_CONFIGURED" in i.value for i in at.info)


# ---------------- static guards on the UI code ----------------
def _view_sources():
    return {p.name: p.read_text(encoding="utf-8") for p in sorted((ROOT / "app").rglob("*.py"))}


def test_no_hardcoded_metric_values_or_placeholders_in_the_ui_code():
    for name, src in _view_sources().items():
        for m in re.finditer(r"st\.metric\(([^\n]*)\)", src):
            second = [a.strip() for a in m.group(1).split(",", 2)]
            if len(second) > 1:
                assert not re.fullmatch(r"[\"'][$€£]?[\d,.]+%?[\"']", second[1]), f"{name}: literal KPI value {second[1]}"
        assert not re.search(r"TODO|FIXME|lorem ipsum|coming soon|dummy", src, re.I), name
        assert not re.search(r"\bimport random\b|np\.random|numpy\.random|\brandom\.(rand|choice|uniform|normal|sample|seed)", src), f"{name}: random data generation in the UI"


def test_app_code_does_not_recompute_or_fabricate_data():
    for name, src in _view_sources().items():
        assert "np.random" not in src and "faker" not in src.lower(), name
    assert "import streamlit" not in "".join(p.read_text(encoding="utf-8") for p in (ROOT / "src").rglob("*.py")), "src must not import Streamlit"
