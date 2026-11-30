# Module Documentation

| Package / file | Responsibility | Key functions | Tests |
|---|---|---|---|
| `src/settings.py`, `config/promolift.toml` | Typed settings: TOML + environment overrides, parameter hash, Module 05 run resolution | `load_settings`, `Settings.params_hash` | phase 3 |
| `src/common/io.py`, `errors.py` | Hashing, deterministic Parquet/JSON, atomic run publication, run context, library versions | `RunContext.save_table`, `publish_run`, `code_hash` | phase 3, 9 |
| `src/logging_setup.py` | Console + per-run log with run id | `configure_logging` | — |
| `src/pipeline/stage_sources.py` | Stage campaign/coupon/redemption/demographic tables; stream-aggregate `causal_data` to product-week counts | `stage_promotions`, `aggregate_causal` | phase 3 |
| `src/pipeline/quality.py` | 41 contract/reconciliation/anomaly checks | `build_quality_report` | phase 3 |
| `src/pipeline/run.py`, `stages/*` | Stage orchestration (`marts, quality, customer, promotions, ml, optimization`), failure quarantine, `latest.json` | `run_pipeline` | phase 3, 9 |
| `src/analytics/` | Loaders (decimal → float64) and marts | `prepare_lines`, `build_all_marts` | phase 3 |
| `src/customer/` | RFM, segmentation + validation, activity/inactivity states, CLV, cohorts | `run_segmentation`, `inactivity_state_table`, `clv_table` | phase 4 |
| `src/promotions/` | Campaign tables, observational DiD, product-week panel, FE associations | `campaign_did`, `build_panel`, `promo_models`, `elasticity_by_product` | phase 5 |
| `src/ml/` | Metrics, inactivity model, campaign response, recommenders, market basket, forecasting | `run_inactivity`, `run_campaign_response`, `evaluate_recommenders`, `run_forecast` | phase 6 |
| `src/optimization/model.py` | Response model, evaluation, MILP optimiser, tornado, grid, break-even | `optimise`, `evaluate_allocations`, `tornado` | phase 7 |
| `src/app_services/store.py` | Read-only access to published runs (no Streamlit) | `latest_run`, `Run.table` | phase 8 |
| `src/evidence_registry.py` | Status of external Module 04 evidence (never raises) | `check_module04_evidence` | evidence tests |
| `app/` | Streamlit UI | `ui.table`, nine `views/*` | phase 8, 9 |
| `src/data/` | **Modules 01–05** (source/schema validation, staging, duplicate/basket investigations, fact/dimension model, fidelity validator) — preserved | — | 56 + 17 tests |
| `scripts/` | Reproducibility, performance, provenance and reconciliation tooling | — | hygiene |
