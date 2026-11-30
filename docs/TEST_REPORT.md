# Test Report

**Environment of record:** Linux, Python 3.12.3, clean virtual environment created from `requirements-app.txt` (pandas 3.1.1, numpy 2.5.5, scipy 1.18.1, statsmodels 0.15.0, scikit-learn 1.9.1, streamlit 1.67.0, plotly 7.2.0, pyarrow 26.0.1, pytest 9.2.0), 1 CPU, 3 GB RAM.
**Windows / Python 3.13: NOT executed** (see `docs/INSTALL_WINDOWS.md` §6 for the checklist).

## Result
`pytest -q` → **189 passed, 4 subtests passed, 0 failed** (≈ 2 min 11 s). Command: `python -m pytest -q` (plain `pytest -q` also works via `pytest.ini`).

| Test file | Tests | Covers |
|---|---:|---|
| `test_basket_consistency.py`, `test_duplicate_scanner.py`, `test_representative_evidence.py`, `test_transaction_scan_runner.py` | 49 | Modules 04 investigations (original, unmodified) |
| `test_module05_dimension_builder.py`, `_fact_builder.py`, `_model_pipeline.py` | 7 | Module 05 fact/dimension model (original) |
| `test_module05_addendum.py`, `_fidelity_validator.py`, `test_household_identity_policy.py` | 17 | Metadata normalisation, corrected SQL on synthetic data, independent value fidelity, household-identity guard |
| `test_evidence_registry.py` | 5 | External-evidence status (absent / partial / mismatch / configured) |
| `test_no_machine_specific_paths.py`, `test_code_hygiene.py` | 7 | No hardcoded paths, unused imports, duplicate names, UTF-8, no Unix-only calls |
| `test_phase3_foundation.py` | 15 | Line semantics, marts (hand-computed), grain violations, settings, staging, causal aggregation, end-to-end pipeline, immutability, failure quarantine |
| `test_phase4_customer.py` | 13 | RFM, segmentation recovery (ARI > 0.9), selection-rule branches, leakage guard, CLV closed forms, cohorts, ground-truth stage test |
| `test_phase5_promotions.py` | 16 | DiD recovers known effects, interval **coverage** under null and effect, placebo, overlap, panel semantics, FE models, FDR, labels |
| `test_phase6_ml.py` | 15 | Metrics, leakage guards (future destroyed, shuffled labels), purged splits, campaign features pre-start only, recommenders (hand-computed), forecast, stage with saved models |
| `test_phase7_optimization.py` | 11 | Break-even identity, evaluation, **brute-force equality**, **fractional-knapsack equality**, constraints, monotonicity, inputs, stage |
| `test_phase8_app.py` | 25 | All 9 pages load; filters/sliders change results; simulator behaviour; graceful missing run/table/evidence; no literal KPIs or placeholders |
| `test_phase9_integration.py` | 9 | Table-by-table reproducibility, identical model predictions, output-hash integrity, cross-stage consistency, identity never collapses, UI↔pipeline table contract, pinned libraries, real-run page loads |
| **Total** | **189** | |

Two groups of tests use the shipped real-data run (`test_real_run_*`, `test_real_simulator_*`, `test_phase3 … real_run`) and **skip with a message** if it is absent.

## Data validation (real data)
- Module 05 integrity: `scripts/reconcile/verify_canonical.py` → 23 checks pass (26 with raw data): production hashes, sizes and row counts equal the run's own metadata.
- Independent fidelity validator (exact `Decimal` comparison of all 2,595,732 fact rows and both dimensions against the raw CSVs): **PASS, 0 mismatches** (run twice in the build; reports in `reports/validation/`).
- Pipeline quality report: **27 PASS, 14 INFO, 0 FAIL, 0 WARN**; all marts reconcile to the exact $8,057,463.08.

## Reproducibility
`scripts/verify_reproducibility.py` on two independent real runs: **62 of 62 tables identical**, same parameters hash and inputs (`reports/validation/phase9_real_reproducibility.json`; the code hash differed because unused imports were removed between the two runs, which changed no result).

## Performance (Linux sandbox, 1 CPU, `reports/validation/phase9_performance.json`)
| Measure | Result |
|---|---|
| Full pipeline | 77.6 s (marts 12.1, quality 0.5, customer 6.7, promotions 26.8, ml 27.6, optimization 3.9); peak RSS ≈ 2.5 GB |
| Page first load (cold, AppTest) | executive 0.41 s, sales 0.48, customers 0.46, promotions 0.46, products 0.53, predictive 0.44, simulator 4.43, monitoring 0.24, about 0.11 |
| Optimiser | one solve 0.14 s; 20-scenario grid 2.1 s |
| Published run size | 14.2 MB |
| Streamlit server boot | health endpoint HTTP 200 in ≈ 2 s |

## Defects found by testing and fixed (selection)
Rank-deficient per-product regressions; promo-calendar semantics and share denominators (pooled price association moved from −1.68 to −0.94); Brier score on non-probability scores; ETS interval API; recommender returning ineligible items with tiny catalogues; `height=None` and column collisions in the UI; a weak single-seed statistical test and a single-shuffle leakage test replaced by distributional tests; a wrong hand-computed expectation. Details in `docs/PHASE_LEDGER.md`.

## Not verified
Windows/Python 3.13 execution; UI screenshots; behaviour in browsers other than the headless server probe; load testing with concurrent users; verification of bibliographic references.
