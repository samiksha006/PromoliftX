# Phase Ledger

| Phase | Status | Objectives | Evidence |
|---|---|---|---|
| 1 Audit & reconciliation | Complete (owner-acknowledged) | Canonical project, audit | `docs/audit/`, `docs/provenance/` |
| 2 Architecture | Complete | Design documents | `docs/architecture/ARCHITECTURE.md` |
| 3 Data foundation | Complete | Staging, marts, quality, pipeline runner | 15 tests; real run: 26 PASS / 14 INFO / 0 FAIL |
| 4 Customer intelligence | Complete | RFM, segmentation (3 algorithms + DBSCAN diagnostic), stability/sensitivity, inactivity states, CLV, cohorts | 13 tests incl. ground truth |
| 5 Promotion intelligence | Complete | Campaign tables, observational DiD with diagnostics, price/promo associations | 16 tests; two methodology corrections found and fixed |
| 6 ML & recommendations | Complete | Inactivity risk, campaign response, recommenders, market basket, forecasting | 15 tests; leakage guards; honest baselines |
| 7 Optimisation & simulation | Complete | MILP scenario optimiser, simulator, sensitivity, break-even | 11 tests incl. brute-force/knapsack equivalence |
| 8 Streamlit application | Complete | 9 pages, shared UI layer, run store service | 25 AppTest tests; real server boot verified |
| 9 Integration & testing | Complete | Reproducibility, contracts, hygiene, Windows static audit, performance | see Phase 9 entry |
| 10 Documentation & delivery | Complete | README, guides, methodology, models, limitations, tests, portfolio, final audit | see FINAL_VERIFICATION.md (delivered with the ZIP) |

Each phase entry below records objectives, files, decisions, tests, results, limitations.

## Phase 2 — Architecture (complete)
- **Files:** `docs/architecture/ARCHITECTURE.md`, `docs/PHASE_LEDGER.md`.
- **Decisions:** Parquet only; DuckDB not used (no measured need); scipy for LP; TOML config; single-CLI pipeline; one immutable run folder per pipeline execution.
- **Tests:** n/a (design). **Limitations:** performance assumptions are verified in Phase 3 and Phase 9.

## Phase 3 — Data engineering & analytics foundation (complete)
- **Objectives:** reproducible pipeline from Module 05 + raw promotion sources to versioned analytical marts, with quality reporting.
- **Files created:** `config/promolift.toml`; `src/settings.py`, `src/logging_setup.py`, `src/common/{errors,io}.py`; `src/analytics/{loaders,marts}.py`; `src/pipeline/{stage_sources,quality,run}.py`, `src/pipeline/stages/{marts,quality}.py`; `data/staged/promotions/*` (6 tables + metadata); `requirements-app.txt`; `tests/synth.py`, `tests/test_phase3_foundation.py`.
- **Decisions:** money aggregated as float64 and reconciled to exact decimal totals (tolerance 0.01); fuel/extreme-quantity lines flagged by rule (`is_fuel`), never dropped; `causal_data` streamed (36,786,524 rows scanned) and aggregated to product-week for the top 3,000 non-fuel products by sales (2,789 appear in the source); atomic, immutable run folders; failed runs quarantined in `_failed/`; `causal_data` lists only FEATURED product-store-weeks (verified on all 36,786,524 rows: none has display=0 and mailer=0; the guide describes it that way), so a missing product-week means *not featured*; its coverage is weeks 9-101 and 115 stores that carry 98.5% of transaction sales. (An earlier draft wrongly treated absence as unknown; corrected in Phase 5.)
- **Tests:** 15 new (hand-computed semantics, grain violation detection, settings, staging, end-to-end synthetic pipeline, immutability, quarantine of failed runs, reproducibility, real-run reconciliation).
- **Results (real data):** marts built in ~10 s (peak ~1.8 GB RSS); 26 PASS, 0 FAIL, 0 WARN, 14 INFO; every mart reconciles to the exact 8,057,463.08 sales total; anomaly counts match the independent Module 05 audit.
- **Limitations:** float64 analytics (sub-cent residue ignored, disclosed); `causal_data` only for top-3,000 products.

## Phase 4 — Customer intelligence (complete)
- **Files:** `src/customer/{rfm,segmentation,activity,clv,cohorts}.py`, `src/pipeline/stages/customer.py`, `tests/test_phase4_customer.py`, `[customer]` config.
- **Decisions:** declared selection rule before looking at results (k-means, k in 3-6, min cluster 3%, bootstrap ARI >= 0.6, max silhouette); GMM and Ward compared; DBSCAN only as a diagnostic (noise share reported); labels derived from measured tiers; inactivity is *operational* (no purchase in next 8 weeks); CLV is revenue-based with disclosed assumptions (margin never defaulted); hazards come from a history-only state table (no leakage).
- **Real-data results:** selected k=3 (silhouette 0.17, bootstrap ARI 0.75 +/- 0.24); k=2 has stronger statistics (silhouette 0.28, ARI 0.95) but is too coarse; solution is sensitive to preprocessing (robust scaling ARI 0.40) -> segments are partitions of a continuum, not natural clusters. Cohorts: 1,739 of 2,500 households appear in the first 13 weeks, so cohort analysis is only partially supported. 251 households (10%) are operationally inactive at window end.
- **Tests:** 13 (RFM monotonicity, recovery of known clusters ARI>0.9, selection-rule branches, determinism, leakage test on activity state, CLV closed forms, cohorts, end-to-end ground truth).
- **Limitations:** CLV ignores reactivation and rate changes; segments depend on window-end recency.

## Phase 5 — Promotion intelligence (complete)
- **Files:** `src/promotions/{did,campaigns,associations}.py`, `src/pipeline/stages/promotions.py`, `tests/test_phase5_promotions.py`, `[promotions]` config; staging now records the promo-calendar store universe.
- **Methods:** (1) per-campaign observational difference-in-differences (assigned vs not-assigned households, equal-length pre/campaign windows, household bootstrap CIs, ANCOVA alternative, placebo pre-trend test, baseline-balance SMD, overlap-restricted sensitivity), also per segment; (2) product-week Poisson fixed-effects models of units on display/mailer store shares, a pooled log-log price association and per-product price associations (HC1, Benjamini-Hochberg FDR), a price-index response curve and raw featured-vs-not comparisons - all labelled *association*.
- **Corrections found during validation:** (a) panel built only from calendar rows had no unpromoted weeks - replaced with the full product x week grid after verifying the calendar semantics (pooled price association moved from -1.68 to -0.94); (b) shares used featured records as denominator - now featured stores / 115 covered stores; (c) rank-deficient per-product designs - controls are dropped until full rank (warnings are errors in tests); (d) a weak single-seed test replaced by a coverage test.
- **Real-data results:** 25 of 30 campaigns estimable (5 skipped: <30 households in a group). Treated households spent far more before campaigns (SMD 0.4-1.2) => assignment is strongly non-random. Median relative DiD "lift" ~0.1%; most intervals include zero; 8 of 25 campaigns show pre-trend concerns; ~90% of controls were exposed to overlapping campaigns, so restricted sensitivity analyses are mostly unavailable. **No reliable evidence of a campaign effect can be claimed from this design.** Associations: display rate ratio ~3.4, mailer ~2.2, pooled price association -0.94 (per-product median -1.1; 157 of 266 FDR-significant) - strong but endogenous (retailer chooses what to feature/discount).
- **Limitations:** observational; assignment mechanism unknown; exposure (mailer received) unobserved; household sample; top-300 product panel.

## Phase 6 — Machine learning & recommendations (complete)
- **Files:** `src/ml/{metrics,inactivity,campaign_response,recommend,forecast}.py`, `src/pipeline/stages/ml.py`, `tests/test_phase6_ml.py`, `[ml]` config. Models + model cards are saved inside each run folder (`models/*.joblib`, `*_card.json`).
- **Validation design:** temporal, purged splits (inactivity: train cutoffs <= 59, validation 67-71, test 79-93, horizon 8); campaign response: training campaigns must end before the validation start, only fully observed campaigns; recommender chosen on a validation window (history <= 70, truth 71-80) and reported on a test window (history <= 80, truth 81-101); household-disjoint sensitivity checks; hyperparameters on validation PR-AUC only; thresholds from validation F1; calibration; permutation importance (predictive, not causal).
- **Real-data test results:**
  - *Inactivity risk (operational, 8-week gap):* hist-GB ROC-AUC 0.897, PR-AUC 0.456 (base rate 0.091) vs recency rule 0.829/0.365 and state table 0.882/0.394; ECE 0.004. Improvement over the empirical state table is modest.
  - *Campaign response (assigned households):* logistic ROC-AUC 0.793, PR-AUC 0.423 (base 0.138) vs prior-redemption rule 0.767/0.369, campaign-type rate 0.596/0.173. Only 99 training positives; household-disjoint check ~0.75 ROC-AUC. Dominant feature: prior redemptions.
  - *Recommendations (novel commodities, test window):* item-item co-occurrence recall@5 0.126 / NDCG@5 0.306 vs popularity 0.125 / 0.297 -> personalisation adds little at commodity level; popularity-normalised variant 0.006 (negative result, retained). Repeat-purchase recall is best with own purchase frequency.
  - *Forecast (rolling-origin, 15 origins):* the 8-week mean wins (MAE 4,887, MAPE 5.95%, MASE 0.96); ETS and naive are worse -> demand is level noise, no exploitable trend; no seasonality is claimed (no calendar).
  - *Market basket:* 8,936 commodity pairs (>= 300 baskets, lift >= 1.2).
- **Bugs found and fixed during validation:** Brier computed on non-probability ranking scores (now NaN with a flag); ETS prediction intervals need an indexed series; recommender returned masked/owned items when fewer than K eligible candidates existed (valid mask added); K larger than catalogue; weak shuffle test (replaced by a mean over 10 shuffles); a wrong hand-computed test expectation.
- **Limitations:** no business-impact claim; recommendations are predictions of co-purchase, not outcomes; forecasts conditional on the observed window.

## Phase 7 — Promotion optimisation & simulation (complete)
- **Files:** `src/optimization/model.py`, `src/pipeline/stages/optimization.py`, `tests/test_phase7_optimization.py`, `[optimization]` config.
- **Model:** decision z[segment, commodity, discount] = share of a segment offered a discount on a commodity; MILP (`scipy.optimize.milp`/HiGHS) with budget, <= K promoted commodities (binary), per-segment reach cap, one discount per (segment, commodity). Objectives: incremental profit (assumption-based) or incremental revenue (estimated). Response = (1-d)^elasticity with commodity elasticities from Phase 5 (shrunk toward the pooled estimate, clipped <= 0); margin, contact cost, budget and promotion length are **assumptions** (no cost/margin data exist) and the margin has no default inside the model code.
- **Validation:** equals brute force when the budget is slack; equals the analytic fractional-knapsack value for a single discount level; satisfies every constraint under a binding budget; monotone sensitivities; break-even formula verified numerically; plan re-evaluates to the objective.
- **Real-data finding:** with the estimated price associations (~ -0.9 to -1.9) no discount pays for itself at any plausible margin (a 10% discount needs an elasticity below -4.85 at a 25% margin). The default plan is therefore EMPTY - reported as a finding, not hidden. Frontier from the scenario grid: at the estimated response (1x) no margin up to 40% makes any promotion profitable; profit first appears at 40% margin with 1.5x response, 30% with 2x and 25% with 3x. The app exposes these levers and the break-even table.
- **Not modelled:** halo/cannibalisation, stockpiling, traffic effects, competitor response, existing discounts in baselines; elasticities are associations. Runtime: 20-scenario grid in ~1.3 s.

## Phase 8 — Streamlit application (complete)
- **Files:** `app/main.py` (st.navigation), `app/ui.py`, `app/views/{executive,sales,customers,promotions,products,predictive,simulator,monitoring,about}.py`, `src/app_services/store.py`, `.streamlit/config.toml`, new mart `marts/commodity_week`, `tests/test_phase8_app.py`.
- **Design:** the app only reads immutable published runs (never recomputes analytics), except the Simulator which calls the pure optimiser live. Every page shows evidence badges (Observed / Estimated / Predicted / Simulated / Assumption), run provenance, downloadable tables, and clear empty/error states. No literal KPI values; guarded by a static test.
- **Functional controls (all verified to change results):** week-range/department/commodity/fuel filters (Sales, Products), campaign-type and segment filters (Promotions), household lookup, high-risk threshold, decision-threshold slider recomputing precision/recall/confusion from held-out predictions, simulator margin/cost/budget/discount/response/objective/targeting controls, scenario saving and comparison, break-even calculator.
- **Defects found by smoke tests and fixed:** `height=None` unsupported in Streamlit 1.67; column collisions (`sales_x/y`); wrong column name on the scores table; `melt` value_name collision in the sensitivity tab.
- **Verification:** all 9 pages + navigation entry point load on real and synthetic runs without exception; real Streamlit server boots headless (health endpoint 200 in ~2 s). Missing run / missing table / missing external evidence are handled with messages, not crashes.
- **Not produced:** UI screenshots (no browser in the build sandbox) - see docs for how to capture them on Windows.

## Phase 9 — Integration, testing & reliability (complete)
- **Files:** `tests/test_phase9_integration.py`, `tests/test_code_hygiene.py`, `scripts/verify_reproducibility.py`, `scripts/measure_performance.py`, `reports/validation/phase9_real_reproducibility.json`, `reports/validation/phase9_performance.json`.
- **Integration checks:** two full pipeline runs are identical table by table (synthetic: all tables; **real data: 62 of 62 tables identical**, same parameters and inputs); models give identical predictions; every recorded output exists and matches its SHA-256 and nothing unrecorded exists; cross-stage consistency (segments cover every household once; ML labels equal promotion tables; optimisation inputs equal segment sizes; weekly sales reconcile to the source); household identity never collapses in any output; every table requested by any UI page exists in a published run; installed library versions equal the pinned requirements.
- **Code-quality audit:** found and fixed unused imports in 12 files, a duplicated hash helper and a name clash in new code; added enforcement tests (unused imports, duplicate names, explicit UTF-8, no bare except, module docstrings, no Unix-only modules). Legacy Modules 01-05 were deliberately not modified; their known technical debt (duplicate helpers such as `_sha256`, broad `except Exception` blocks) is documented in `docs/DATA_LIMITATIONS.md` and the project status.
- **Windows compatibility (static; not executed on Windows):** pathlib throughout, explicit UTF-8, no Unix-only modules, no external executables, longest path 126 of 260 characters.
- **Performance (Linux sandbox, 1 CPU / 3 GB):** pipeline 78 s end to end, peak RSS ~2.5 GB; page loads 0.1-0.5 s (simulator first load 4.4 s); optimiser solve 0.14 s, 20-scenario grid 2.1 s; published run 14.2 MB.

## Phase 10 — Documentation & delivery (complete)
- **Documents:** README, INSTALL_WINDOWS (installation, data preparation, troubleshooting), USER_GUIDE (incl. demo workflow), METHODOLOGY, MODEL_DOCUMENTATION, PROMOTION_OPTIMISATION, DATA_LIMITATIONS, DATA_DICTIONARY (generated from the run), DEPLOYMENT_GUIDE, TEST_REPORT, MODULES, PORTFOLIO (project description, resume bullets, interview guide), FINAL_PROJECT_AUDIT, architecture as-built addendum, INDEX, PROJECT_STATUS, CHANGELOG.
- **Accuracy corrections made while writing:** eligible-commodity count (about 290, not 250); household-disjoint numbers stated explicitly; profitability frontier restated from the actual scenario grid.
- **Packaging:** final ZIP excludes virtual environments, caches, raw data, bulk Module 04 evidence and logs; includes the Module 05 production tables, staged sources, one published run and the local git history.
