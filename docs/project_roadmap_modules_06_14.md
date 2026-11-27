# PromoLift X — Technical Roadmap, Modules 06–14

Status: **proposed, awaiting approval**. Written after the Module 05 addendum. No Module 06 code exists. Numbers cited here come from `reports/validation/module05_value_fidelity_report.md`, `reports/roadmap/data_risk_profile.json` and `reports/roadmap/data_risk_followup.json` (descriptive, observed).

---

## 1. Global conventions (apply to every module)

| # | Convention | Source |
|---|---|---|
| G1 | **Household identity = `household_key`.** `household_dim_key` is never used for household analytics. State the denominator (2,500 all / 801 with demographics). | `module05_household_identity_policy.md` |
| G2 | **Read the processed layer** (`fact_transactions`, `dim_*`), not staged `double` data, unless documented. Round reported money to 2 d.p.; reconcile across layers with a tolerance. | `module05_numeric_representation.md` |
| G3 | **Time = `DAY` (1–711) and `WEEK_NO` (1–102) only.** No calendar dates, months, weekdays or seasons are derivable. `WEEK_NO = floor((DAY+1)/7)+1` holds on all 2,595,732 rows, so **week 1 covers days 1–5 and week 102 covers days 706–711 (partial weeks)**; both are flagged and excluded from week-over-week trend statistics. `TRANS_TIME` supports time-of-day analysis only. | follow-up profile |
| G4 | Never join campaign, coupon, redemption or causal tables into the fact. Build separate bridge/analysis tables and prove cardinality before every join (row count and key-uniqueness assertions in code). | project rules |
| G5 | Outliers and anomalous rows are **flagged, not dropped**. Every metric states which rows it includes. | project rules |
| G6 | Missing ≠ 0. Households without demographic records are analysed as a *separate, labeled population*, never imputed. | G1 |
| G7 | Revenue is not profit. No cost, margin, promotion-cost or budget data exist. | dataset |
| G8 | Every module delivers the five documents (`design`, `methodology`, `implementation_report`, `validation_report`, `completion_report`), synthetic tests that run without the real dataset, and run metadata (config, input/output hashes, seed, timestamps). New outputs are versioned and never overwrite earlier runs. | prompt §7 |

---

## 2. Data risk register

| ID | Risk | Evidence (observed) | Affects | Mitigation / policy |
|---|---|---|---|---|
| R1 | **Extreme quantities** | Max `QUANTITY` 89,638; 99.9th percentile ≈16,944; 13,045 rows exceed 10,000, **all** `GASOLINE-REG UNLEADED` sub-commodity (departments KIOSK-GAS 11,084 and MISC SALES TRAN 1,961), carrying 446,506.49 of 8,057,463.08 total sales (5.5%). Units for these lines are not documented. | 06, 08, 09 | Report quantity metrics with and without fuel/`COUPON/MISC ITEMS`; never assume units; exclude from unit-price and elasticity work unless units are established; flag, do not drop. |
| R2 | **Zero-sales and zero-quantity rows** | 18,850 rows with sales = 0 (4,451 with quantity > 0; 14,399 with quantity = 0); 14,466 with quantity = 0 (67 with nonzero sales); no negative sales or quantity. 4,998 zero-sales rows carry a nonzero coupon discount. | 06, 08, 09 | Keep rows. Define `paid_line` (sales > 0) vs `all_line` and report both. Quantity-based unit metrics exclude quantity = 0. Zero-sales-with-coupon rows are investigated, not assumed errors. |
| R3 | **Discount sign convention** | `RETAIL_DISC`: 1,303,026 negative, 1,292,670 zero, **36 positive** (max +3.99; min −180). `COUPON_DISC` and `COUPON_MATCH_DISC` are never positive. 69,204 rows have \|`RETAIL_DISC`\| > `SALES_VALUE`. | 06, 09, 10, 11 | Discounts are stored as negatives. Keep signed values in facts; derived `discount_amount = −disc` only in documented derived tables, with the 36 positive rows reported separately (not sign-flipped). `SALES_VALUE` is treated as net spend; discount fields are **not** added to it. The user-guide section defining each field is cited in `module06_design.md` before use. |
| R4 | **Campaign timing** | 30 campaigns. Windows overlap heavily (e.g., campaigns 21 and 22 share days 624–656). IDs are not chronological: campaigns 26–30 run days 224–369, 1–25 run days 346–719. Earliest campaign starts day 224 (days 1–223 have no campaign). Campaign 24 ends day 719; the data ends day 711, so only 86.9% of its window is observable. | 09, 10, 11 | Treat concurrent campaigns as overlapping treatments. Pre-periods for campaigns 1–25 are contaminated by campaigns 26–30; staggered-adoption DiD designs required (refs I3, I4). Campaign 24 is analysed as right-censored or excluded from outcome windows. |
| R5 | **Demographic selection bias** | 801 of 2,500 households (32%) have demographics. Descriptively, with-record vs without-record households differ: median total sales 4,676.43 vs 1,396.93; median active weeks 73 vs 36; 94.9% vs 48.5% appear in `campaign_table`; 38.8% vs 7.2% have any redemption. | 06, 07, 08, 10 | Demographic features are available for a non-random subset. Models/segments using demographics are scoped to that subset and labeled; behavior-only models cover all 2,500. No demographic inference for the 1,699. |
| R6 | **Non-random campaign assignment** | 1,584 households appear in `campaign_table` (7,208 rows); Type A campaigns reach 332–1,133 households each (three of five exceed 1,000), Type B/C campaigns 12–276. Assignment mechanism is undocumented. | 09, 10 | No causal claim without a counterfactual design; assignment is treated as confounded by prior behavior. |
| R7 | **Redemption data contain only events** | 2,318 redemption rows, 434 households; all fall inside their campaign window and belong to households assigned to that campaign (0 violations). Non-redemption is the absence of a row. | 08, 09 | Outcome "redeemed" is defined at household × campaign grain. Coupon-level exposure (which coupons a household received) is **not observed**, only campaign assignment. |
| R8 | **Repeated keys** (established in Modules 02–04) | Causal data: 15,245 repeated product/store/week keys with differing rows, 0 exact duplicates; coupon and redemption UPC/campaign keys non-unique. | 09 | No deduplication. Aggregate with explicit, documented rules or retain a row-ordinal technical key; report sensitivity. |
| R9 | **Observation window is short and arbitrary** | 102 weeks, no calendar anchor. | 06, 08 | No seasonality claims beyond WEEK_NO position within the window; forecasts are conditional on the window. |
| R10 | **Float residue in 63 source values** | 29 `SALES_VALUE`, 34 `RETAIL_DISC` values with >2 d.p. | 06, 13 | Round at reporting; Power BI export type validated in Module 13. |
| R11 | **Environment drift** | Tests run in my Linux/Python 3.12 sandbox, project `.venv` is Windows/3.13; `requirements.txt` lists only pyarrow and pytest. | all | Module 14 pins and tests dependencies; see §6 for packages proposed (not installed). |

---

## 3. What the existing data can and cannot support

**Supported with the existing data**
- Customer, product, basket and week-level descriptive analytics (06), for all 2,500 households.
- Behavioral segmentation from transactions (07); demographic enrichment only for the 801.
- Temporal-split household purchase propensity at household × category × period grain (08), using `WEEK_NO` boundaries.
- Aggregate weekly demand forecasting at total/department/commodity level (08); product-level only where weekly history is dense enough (to be tested, not assumed).
- Household × campaign redemption modeling among assigned households (08/09), with the caveats in R6–R7.

**Supported only with explicit assumptions**
- Derived unit price (candidate: net paid amount per unit built from `SALES_VALUE` and discount fields; **formula to be validated against the user guide and R1–R3 before use**).
- Price sensitivity as *conditional association* from product/store/week or household panels with fixed effects (09). Presented as association unless identification is argued; promotions, displays and mailers are endogenous to price.
- Promotion-associated sales changes using `causal_data` display/mailer indicators and campaign windows (09), as observational comparisons with documented confounders.
- Quasi-experimental estimates (10): staggered DiD, matching/propensity weighting on pre-period behavior, doubly robust estimators. Valid only if overlap, balance, and pre-trend diagnostics pass; otherwise the module reports "not identifiable".
- Scenario optimization (11) using **hypothetical** margin/cost/uplift parameters, labeled as assumptions and varied in sensitivity analysis.

**Not supported (do not attempt)**
- Profit, margin, product cost, promotion cost, campaign budget, inventory/capacity: **no data**. No profit claims anywhere.
- Calendar-date, month, weekday or seasonal analysis.
- Causal lift from a randomized design (no evidence of randomization).
- Demographic attributes for the 1,699 households without records.
- Coupon-level exposure per household; discount face values per coupon.
- A tested `.pbix` unless Power BI Desktop is available and the file is actually validated.

---

## 4. Dependency map and order

```
M05 addendum ✔ → 06 ─┬→ 07 ─────────────┐
                     ├→ 08 ─────────────┼→ 12 (also needs 11 outputs for optimization explanations)
                     └→ 09 → 10 → 11 ───┘
                          06–12 → 13 → 14   (14 starts as a skeleton at 06 and is finalized last)
```

Recommended order: **06 → 07 → 08 → 09 (09a data preparation first) → 10 → 11 → 12 → 13 → 14**. Modules 07 and 08 are independent after 06 and may be swapped. Module 11 consumes only Module 10 estimates that pass diagnostics; if none do, Module 11 delivers scenario analysis with assumed parameters only.

---

## 5. Module specifications

### Module 06 — Business and statistical analytics (**next; highest priority**)
- **Objective:** a validated analytics layer and metric registry that all later modules reuse.
- **Inputs:** `fact_transactions`, `dim_product`, `dim_household` (production run `20261125T055810Z-5e3b5922`).
- **Outputs:** metric registry; derived tables (household, product/commodity/manufacturer, basket, week) written as new versioned Parquet outputs with hashes; SQL; notebooks; figures; statistical results; five documents.
- **Grains:** household (`household_key`); basket (`household_key`, `BASKET_ID`; verified one household/day/store per basket); product; commodity/department; `WEEK_NO`; transaction line.
- **Methodology:** per-household frequency (distinct baskets), monetary (sum of `SALES_VALUE`), average basket value/size, recency measured from day 711 (end of observation window, not "today"), repeat purchase, category preference shares; product/category/manufacturer contribution (Pareto/share); basket distributions and co-occurrence (only with support thresholds, reported with lift and counts); weekly series excluding partial weeks 1 and 102 from trend statistics. Statistics: heavy-tailed distributions → log transforms and robust summaries; bootstrap confidence intervals; nonparametric tests and effect sizes (e.g., Cliff's δ) for group comparisons such as with-record vs without-record households; Benjamini–Hochberg correction across test families (S1); outlier investigation per R1–R3; missing-data analysis (demographic coverage, null counts).
- **Validation:** metric unit tests on synthetic data with hand-computed expected values; reconciliation of every derived table's totals to the fact (sales, quantity, row counts, household count 2,500); independent recomputation of key metrics by a second code path (e.g., SQL vs Python); grain/uniqueness assertions on each output.
- **Risks:** R1, R2, R3, R5, R9, R10.
- **Completion criteria:** all derived tables reconcile exactly to the fact; every metric has a definition, grain, inclusion rule and unit; every test passes; no interpretation beyond what the metric supports; completion report with evidence.
- **Sub-stages:** 06.0 design decisions (§7) → 06.1 metric registry → 06.2 customer → 06.3 product → 06.4 basket → 06.5 time → 06.6 statistics → 06.7 notebooks/viz/docs → 06.8 production run and review.
- **Monthly/daily analysis:** monthly and weekday patterns are **out of scope** (G3); daily analysis is limited to `DAY` index and `TRANS_TIME` time-of-day.

### Module 07 — Customer segmentation and behavioral intelligence
- **Objective:** interpretable, stable segments.
- **Inputs:** Module 06 household table (all 2,500); demographics only for sensitivity runs on the 801; promotion-engagement features only if built from defensible Module 09a tables.
- **Outputs:** segment assignments, profiles, evaluation report, reproducible pipeline.
- **Grain:** household.
- **Methodology:** RFM and behavioral features; log/robust scaling; feature selection by correlation/variance with documentation; K-Means as baseline, Gaussian mixtures and hierarchical clustering compared; density-based methods only if the feature space justifies them. Evaluation: silhouette (C1), Davies–Bouldin (C2), Calinski–Harabasz (C3), bootstrap/seed stability, sensitivity to scaling and feature sets. Labels assigned only after profile review.
- **Validation:** synthetic data with known clusters; deterministic seeds; stability thresholds defined in design before running.
- **Risks:** R5 (segments on demographics are subset-only), heavy tails, internal-validity indices favor spherical clusters.
- **Completion:** reported stability and sensitivity; no segment label without evidence.

### Module 08 — Predictive machine learning
- **Objective:** leakage-safe predictions with honest baselines.
- **Tasks (each requires its own validated outcome definition):** (a) household × category purchase in next period; (b) household purchase propensity; (c) household × campaign redemption among assigned households; (d) aggregate weekly demand forecast.
- **Grain / design:** feature window ends at a `WEEK_NO` cutoff; label window follows; train/validation/test are chronologically ordered with gaps; households appearing across splits is permitted only if features are strictly pre-cutoff.
- **Models:** baselines first (last-period, frequency, seasonal-naive-style for forecasting); then logistic regression, tree ensembles; gradient boosting libraries only if justified. Metrics: PR-AUC, ROC-AUC, F1, calibration, confusion matrix at a stated threshold; MAE/RMSE for forecasting. Hyperparameters tuned on validation folds only; test touched once.
- **Validation:** leakage tests on synthetic data (a feature using future information must fail), reproducibility test, artifact + metadata saved.
- **Risks:** R5, R7 (rare positives), R9, class imbalance (handled only if justified).
- **Completion:** model card with intended use and limitations; no claim of business impact.

### Module 09 — Price sensitivity and promotion effectiveness
- **09a data preparation (gate):** investigate and build separate, grain-proved tables: campaign dimension (30 rows), household × campaign assignment (7,208 rows), coupon bridge, redemption events (2,318 rows), and weekly product/store display-mailer observations from `causal_data` (36.8M rows; streaming; duplicates retained with technical ordinal).
- **Price:** feasibility study first — define derived price, check variation within product/store over weeks, check correlation with promotion flags; estimate log-log panel models with product (and store) and week fixed effects only where variation supports it; report as conditional associations with confidence intervals unless identification is argued.
- **Promotion effectiveness:** descriptive pre/post and promoted vs non-promoted comparisons with confounders documented.
- **Outputs:** treatment/outcome/unit/comparison/confounder/assumption/limitation tables per analysis.
- **Risks:** R1–R4, R6–R8. **Completion:** each analysis is labeled descriptive, associational or quasi-experimental; infeasible questions are documented as such.

### Module 10 — Causal inference and promotion impact evaluation
- **Questions to attempt (if 09a supports them):** effect of campaign assignment (or redemption opportunity) on household spend in the campaign window; effect of display/mailer on product-store-week sales.
- **Methods:** staggered-adoption DiD (I3, I4), matching/propensity weighting (I2), doubly robust or DML (I5), event-study pre-trend checks, placebo tests, sensitivity analysis (I7). Causal forests/synthetic control only if justified.
- **Required diagnostics:** overlap, covariate balance, pre-trends, placebo outcomes, effect of overlapping campaigns, uncertainty intervals.
- **Completion:** every estimate carries its assumptions and diagnostics; if diagnostics fail, the report states the question is not identifiable with this data.

### Module 11 — Promotion optimization and decision intelligence
- **Objective:** a scenario framework, not a profit claim.
- **Inputs:** Module 10 estimates that passed diagnostics (with intervals); Module 08 propensities if appropriate; **hypothetical** parameters (margin, discount cost, budget) explicitly separated from observed inputs and varied in sensitivity analysis.
- **Methods:** LP/MIP via OR-Tools or SciPy only if justified and approved; decision variables, objective, budget, eligibility, min/max allocation documented before coding.
- **Validation:** solver results checked against brute force on small synthetic cases; sensitivity of the solution to every assumed parameter.
- **Completion:** outputs labeled "scenario under assumptions"; never "profit improvement".

### Module 12 — Explainable AI
- **Methods:** permutation importance, partial dependence, SHAP where compatible, calibration and subgroup performance (including with-record vs without-record households), explanation stability across seeds/folds. Explanations are predictive attributions, never causal effects (X1). Retail-decision-maker summaries are included.

### Module 13 — Power BI dashboard and reporting
- **Deliverables:** star-schema semantic model with documented relationships (fact→dimensions many-to-one; no many-to-many); derived export tables with money cast to a validated type; DAX documentation; page specifications; uncertainty and assumption panels; step-by-step build guide. A `.pbix` is claimed only if Power BI Desktop is available and the file is opened and validated; otherwise the module is "specified, not built".
- **Constraints:** no profit metric; every measure shows definition, unit and population (all vs with-demographics).

### Module 14 — Integration, reproducibility and final documentation
- **Deliverables:** pinned dependencies, configuration, orchestrated pipeline with logging, end-to-end guide, architecture diagram, data dictionary, module completion matrix, final validation report, methodology, limitations/ethics, final report and README (the current README is stale and will be rewritten here; interim fixes happen as modules land).
- **Completion:** clean-environment rebuild from raw data reproducing documented hashes where determinism is claimed.

---

## 6. Dependencies proposed (not installed, approval requested before Module 06 coding)

Currently declared: `pyarrow`, `pytest`. Module 06 will likely need **pandas, numpy, scipy, statsmodels, matplotlib**; Module 07/08 add **scikit-learn**; DuckDB is optional (SQL over Parquet). Causal, SHAP and OR-Tools packages are deferred until their modules and require separate justification. I will pin versions after confirming they install in your Windows/Python 3.13 environment.

## 7. Module 06 pre-implementation decisions (to be recorded in `module06_design.md`)

1. Money handling: round to 2 d.p. for reporting, and use `Decimal`/integer-cents or float64 for aggregation (compare both on the real data and document any difference).
2. Metric inclusion rules for R1–R3 (all-lines vs paid-lines, with/without fuel, quantity = 0).
3. Recency reference day = 711, defined as end of observation window.
4. Support/lift thresholds for co-occurrence, set before looking at results.
5. Statistical test families and the FDR level for multiple-testing correction, fixed in advance.
6. Output layout: new versioned directory `data/processed/module06/<UTC-run-id>/`; no overwrite.

## 8. Cross-module completion matrix (current)

| Module | Status | Evidence |
|---|---|---|
| 01–04 | Complete (not re-audited in depth) | Prior reports |
| 05 | Complete + addendum complete | Pipeline report; `reports/validation/module05_value_fidelity_report.md` |
| 06–14 | Not started | — |
