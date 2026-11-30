# PromoLift X — System Architecture (Phase 2)

Practical, local-first (Windows laptop) design. No servers, no database service, no orchestration framework.

## 1. Guiding decisions

| Decision | Choice | Reason |
|---|---|---|
| Storage | **Parquet** files (pyarrow), versioned run folders | Owner decision; already the project standard |
| DuckDB | **Not used** | Measured need absent: the largest working table (2.6 M lines, 8 columns) loads in seconds and < 400 MB with pandas; adding an engine adds a dependency and a second code path |
| Compute | pandas + numpy + scipy + statsmodels + scikit-learn | Approved; every model needed (logistic, gradient boosting, k-means, ETS) exists in these |
| Optimisation | `scipy.optimize` (`linprog`/`milp`) | No extra solver dependency; problem is small and linear |
| UI | Streamlit multipage + Plotly | Approved |
| Config | TOML (`config/promolift.toml`, stdlib `tomllib`) + environment overrides | No YAML dependency; no absolute paths |
| Orchestration | One CLI: `python -m src.pipeline.run` | Single local machine |
| Logging | stdlib `logging`, console + `logs/` file, run id in every record | Simple, greppable |

## 2. Layered architecture

```
 raw CSVs (external, read-only)         Module 05 production run (immutable)
        │                                        │
        ▼                                        ▼
 [stage_sources]  ──►  data/staged/promotions/   fact_transactions · dim_product · dim_household
   (campaign, coupon, redemption,                         │
    demographics, causal→product-week)                    │
        └───────────────────────┬─────────────────────────┘
                                ▼
                    [src/analytics]  marts (household, basket, weekly, product, commodity…)
                                ▼
        ┌───────────────┬───────────────┬────────────────┐
        ▼               ▼               ▼                ▼
 [src/customer]   [src/promotions]  [src/ml]       (quality report)
 RFM·segments     campaigns·DiD     inactivity·
 CLV·cohorts      price/promo       campaign response·
                  association       recommend·basket·
        │               │           forecast
        └───────┬───────┴───────────────┘
                ▼
        [src/optimization]  scenario simulator + LP optimiser (assumption-based)
                ▼
  data/processed/analytics/<run_id>/…  +  latest.json  (atomic publish, never overwritten)
                ▼
        [src/app_services]  cached read-only loaders  ──►  app/  (Streamlit pages)
```

Dependency rule: lower layers never import upper layers. `app/` imports only `src.app_services` and pure `src.optimization` functions (for live simulation). Nothing in `src/` imports Streamlit.

## 3. Module boundaries

| Package | Responsibility | Inputs → outputs |
|---|---|---|
| `src/settings.py`, `src/logging_setup.py`, `src/common/` | Config, logging, hashing, atomic publish, run metadata | — |
| `src/pipeline/` | `stage_sources`, `run` (stage orchestration), `quality` (data-quality report) | raw CSV + Module 05 → staged + run folder |
| `src/analytics/` | Pure functions building marts from the fact | fact + dims → DataFrames |
| `src/customer/` | RFM scoring, segmentation (k-means) + validation, CLV, cohorts | household mart → tables |
| `src/promotions/` | Campaign descriptives, observational DiD, discount-depth and promo associations | fact + staged campaign tables → tables |
| `src/ml/` | Temporal snapshot datasets, model training/evaluation, recommenders, market basket, forecasting | marts + fact → predictions + metrics + model files |
| `src/optimization/` | Response model, scenario simulation, LP optimiser, sensitivity | segment inputs + assumptions → scenarios |
| `src/app_services/` | Locate latest run, load tables, provenance labels | run folder → DataFrames |
| `app/` | Streamlit pages and shared UI helpers | services → UI |
| `src/data/` (existing) | Modules 01–05 — **unchanged** | — |

## 4. Data grains and key rules

| Table | Grain | Key |
|---|---|---|
| `fact_transactions` | transaction line | `source_row_id` |
| basket | (`household_key`, `BASKET_ID`) | verified unique per household/day/store |
| household mart | `household_key` | 2,500 rows (all transacting households) |
| weekly mart | `WEEK_NO` | 102 rows; weeks 1 and 102 flagged partial |
| campaign-household | (`household_key`, `CAMPAIGN`) | from `campaign_table` |
| product-week promo | (`PRODUCT_ID`, `WEEK_NO`) | aggregated from `causal_data`; repeated source keys are counted, never de-duplicated |

Rules: `household_key` is the only household id (policy test enforced); missing demographics stay missing; fuel/extreme-quantity lines are **flagged** (`is_fuel`) and reported with and without, never dropped; weeks only (no calendar dates).

## 5. Metric semantics (from the dataset user guide)

- `SALES_VALUE` = dollars the retailer receives, **already net of** loyalty (`RETAIL_DISC`) and coupon-match (`COUPON_MATCH_DISC`) discounts. Sales metrics use it directly; discounts are never subtracted again.
- Loyalty-card unit price = (`SALES_VALUE` − (`RETAIL_DISC` + `COUPON_MATCH_DISC`)) / `QUANTITY` (guide formula). Used as the price measure; undefined for `QUANTITY` = 0.
- Discount depth = −(`RETAIL_DISC` + `COUPON_MATCH_DISC`) / (`SALES_VALUE` − (`RETAIL_DISC` + `COUPON_MATCH_DISC`)).
- `COUPON_DISC` is manufacturer-reimbursed; reported separately, not part of retailer sales.
- Money is aggregated as float64 from the exact decimals; totals reconcile to the exact decimal sums within 0.01 (tested).

## 6. Analytics, ML and optimisation design

**Customer (Phase 4):** RFM on `household_key` (recency vs day 711; frequency = distinct baskets; monetary = net sales). Quintile RFM scores plus a k-means segmentation on log-scaled behavioural features; k chosen by silhouette, Davies–Bouldin, Calinski–Harabasz and bootstrap stability (ARI); segment labels derived from measured profiles, never preassigned. CLV = disclosed revenue-based estimate (recent weekly run-rate × horizon × survival from the inactivity model, optional discount rate); **no margin** unless the user supplies a scenario assumption. Inactivity = *operational* (no purchase in the next 8 weeks), never "churn". Cohorts by first observed week (left-censored: all households are observed from week 1, so this is not acquisition).

**Promotions (Phase 5):** descriptive campaign tables; per-campaign observational difference-in-differences (assigned vs not-assigned households, pre vs campaign window of equal length) with household-bootstrap intervals, pre-trend placebo and overlap diagnostics → labelled *observational association*; product-week display/mailer associations with product fixed effects; log–log price association for products with price variation, FDR-corrected, labelled *association, not causal elasticity*.

**ML (Phase 6):** tasks and validation:
1. *Inactivity risk* — snapshot panels at weekly cutoffs; features strictly ≤ cutoff, label in the next 8 weeks; train < validation < test by cutoff with ≥ 8-week gaps; baselines: recency rule, majority; models: logistic regression, histogram gradient boosting; sensitivity check: household-disjoint folds.
2. *Campaign response* — household × campaign among assigned households; features from before `START_DAY` only (including prior campaign redemptions); train on earlier campaigns, test on later ones; baselines: base rate, prior-redemption rule.
3. *Recommendation* — temporal holdout (train weeks ≤ cutoff, test after); popularity baseline vs item-item co-occurrence vs household-affinity; Recall@K / hit-rate / NDCG@K.
4. *Market basket* — pair support/confidence/lift with preset thresholds, commodity level.
5. *Demand forecast* — total weekly sales; naive, seasonal-naive-free baselines vs ETS on a rolling holdout; MAE/RMSE/MAPE.
Metrics: PR-AUC, ROC-AUC, F1 at a threshold chosen on validation, calibration (Brier, reliability bins), confusion matrix. Permutation importance on the test split. Models saved with metadata (seed, features, data hash, metrics).

**Optimisation (Phase 7):** decision variables x_{s,d} = share of segment *s* receiving discount level *d*; objective = scenario incremental profit; constraints = promotion budget, reach caps, minimum coverage, one discount level per household. Inputs: observed segment baselines and response (**data-derived**) and **assumptions** (margin, fixed contact cost, elasticity override). Outputs carry an evidence label: Observed / Estimated / Predicted / Simulated / Assumption-based. Sensitivity: one-at-a-time and grid.

## 7. UI architecture

`app/main.py` (st.navigation) + 9 pages in `app/pages/`; `app/ui.py` holds theme, KPI cards, evidence-label badges, empty/error states. Every page: reads via `src.app_services.store` (cached), shows run id and provenance, has working filters, and shows a clear message when a required table is absent. No page contains literal metric values. Smoke-tested with `streamlit.testing.v1.AppTest`.

## 8. Error handling, logging, configuration, reproducibility

- Pipeline stages raise typed errors (`PipelineError`) with context; the runner logs and aborts, leaving **no published run**; partial work is kept in `_failed/<run_id>` for diagnosis.
- Missing optional inputs (Module 04 evidence, raw CSVs after staging) never break the app; they surface as status messages.
- Logging: console + `logs/pipeline_<run_id>.log`; levels INFO/WARNING/ERROR; no secrets are ever logged.
- Config precedence: environment variable > `config/promolift.toml` > built-in default. All paths project-relative.
- Reproducibility: fixed seeds, parameters hashed into run metadata, input hashes (fact, staged), output hashes, library versions; run folders immutable; `latest.json` replaced atomically.

## 9. Testing strategy

Synthetic-data unit tests for every calculation (hand-computed expectations); leakage tests (a deliberately leaky feature must be caught); integration test running the whole pipeline on a small synthetic dataset; real-data validation tests that **skip with an explicit message** if the published run is absent; reconciliation tests (marts vs fact); UI smoke tests for all pages; policy tests (household identity, no absolute paths, no fabricated literals in UI code).

## 10. Risks

| Risk | Mitigation |
|---|---|
| 1 CPU / 3 GB sandbox and user laptop limits | Column-pruned reads, float32 where safe, streaming for `causal_data`, small published marts |
| Observational promotion data | Language and labels restrict to association; diagnostics shown |
| Sparse positives (redemptions) | Report base rate, PR-AUC against baseline, wide CIs |
| pandas 3 semantics | Pinned version; tests run on it |
| Windows not testable in sandbox | Path handling via `pathlib`, UTF-8 explicit, documented Windows run steps; marked unverified until you run them |

---

# As-built addendum (final)

The plan above was implemented as designed, with these differences and details:

| Topic | As built |
|---|---|
| Storage | Parquet only; **DuckDB not used** (no measured need: pipeline 78 s, pages < 0.6 s) |
| Optimiser | `scipy.optimize.milp` (HiGHS); no OR-Tools |
| Extra mart | `marts/commodity_week` added so UI department/commodity/week filters recompute real data |
| Promo calendar | Aggregated by a streaming pass over 36.8 M rows; panel is a full product × week grid; calendar semantics verified (featured-only records) |
| Models | stored per run in `models/*.joblib` with JSON cards |
| Run layout | `data/processed/analytics/<run_id>/{marts,quality,customer,promotions,ml,optimization,models}` + `run_metadata.json`; `latest.json` points at the newest published run |
| UI | `app/main.py` (st.navigation) + nine views; reads runs only through `src/app_services/store.py` |

```
raw CSVs (external) ─► stage_sources ─► data/staged/promotions ─┐
Module 05 run (immutable) ───────────────────────────────────────┤
                                                                 ▼
 run_pipeline:  marts → quality → customer → promotions → ml → optimization
                      (immutable run folder, atomic publish, latest.json)
                                                                 ▼
                         app_services.store ─► Streamlit pages ─► (optimiser called live in Simulator)
```
