# Methodology

Every analysis states its **grain, definition, validation and limits**. Evidence labels: **Observed** (computed from data), **Estimated** (statistical estimate or association),
**Predicted** (validated model output), **Simulated** (assumption-based scenario), **Assumption** (user/config input). Numbers below come from the shipped run
(`20261129T142559Z-1f2adb98`).

## 1. Data foundation
- **Input:** Module 05 production tables (fact 2,595,732 lines; product dimension 92,353; household dimension 802 incl. `__UNKNOWN__`), verified by SHA-256, row counts and an independent value-by-value fidelity check (exact `Decimal` equality).
- **Marts** (pure functions in `src/analytics/marts.py`): basket (household × basket), household, household-week, weekly, product, commodity, commodity-week, department, manufacturer. Baskets were verified to belong to one household, day and store.
- **Fuel / extreme quantities:** 24,962 fuel lines (rule: department `KIOSK-GAS`, commodity `FUEL`, sub-commodity containing `GASOLINE`) include all 13,045 lines with quantity > 10,000 (undocumented units; 7.9% of sales). They are **flagged, reported separately and never dropped**; customer metrics use non-fuel sales.
- **Quality report:** 41 checks (27 PASS, 14 INFO, 0 FAIL): input hashes, null keys, week formula, grain, demographic coverage, reconciliation of every mart to the exact decimal total ($8,057,463.08) and anomaly counts (zero-sales 18,850, zero-quantity 14,466, positive `RETAIL_DISC` 36, discount > sales 69,204). A FAIL aborts the run.

## 2. Customer intelligence
- **RFM:** recency = days from the last basket to day 711 (end of window, not "today"); frequency = distinct baskets; monetary = non-fuel net sales; 1–5 quintile scores; documented rule-based RFM segments.
- **Segmentation:** features (log frequency, monetary, recency, average basket, category entropy, discount share, active-weeks ratio) pruned for |corr| > 0.9 and standardised. k-means (primary), Gaussian mixtures and Ward clustering compared across k = 2–8; DBSCAN run as a diagnostic only (large noise share). **Selection rule declared before looking at results:** k in 3–6, smallest cluster ≥ 3%, bootstrap stability (mean ARI over 20 refits) ≥ 0.6, then highest silhouette. Selected k = 3 (silhouette 0.174, Davies–Bouldin 1.70, Calinski–Harabasz 659, stability ARI 0.75; k = 2 scores higher at 0.276 / 0.945 but is too coarse). **Sensitivity:** robust scaling gives ARI 0.40; dropping one feature gives 0.24–0.79. Conclusion: the segments partition a continuum and are useful operational groupings, not discovered types. Labels are derived from measured medians against population quantiles (value tier × recency tier), never preassigned.
- **Operational inactivity:** no purchase in the next 8 weeks. Not observed churn (no closure signal exists; households can return).
- **CLV (Estimated, assumption-based):** `run-rate × Σ (1−h)^t (1+r)^(−t/52)` over 52 weeks, run-rate = trailing 26-week non-fuel spend, weekly hazard `h` from the observed inactivity rate of the household's history-only state (recency × recent-activity buckets), annual discount rate 10% (assumption), **revenue not profit** (no margin exists). Total 52-week revenue estimate $3,821,316 vs $7,423,506 observed non-fuel sales to date.
- **Cohorts:** by first observed purchase week. All households are observed from week 1 (left-censored): 1,739 of 2,500 appear in the first 13 weeks, so cohort analysis is only partially supported.

## 3. Promotion intelligence
- **Campaign tables:** 30 campaigns, 7,208 household-campaign assignments, 2,318 redemption events; 889 assignments (12.3%) include at least one redemption; no redemption occurs outside its campaign window or by an unassigned household.
- **Observational difference-in-differences (per campaign, per segment):** treated = assigned households; control = not assigned; outcome = non-fuel net sales; equal-length pre-window and campaign window (clipped at day 711); eligibility = ≥ 1 basket in the pre-window. Estimators: DiD and ANCOVA; uncertainty: household bootstrap (400 resamples within groups); diagnostics: **placebo pre-trend test**, baseline standardised mean difference, overlap exposure, overlap-restricted sensitivity. Results: 25 of 30 campaigns estimable (5 skipped: < 30 households in a group); median relative DiD "lift" 0.13% with intervals mostly spanning zero; 5 intervals exclude zero; **8 pre-trend concerns**; median baseline imbalance SMD 0.88; ~90% of controls were exposed to overlapping campaigns. DiD and ANCOVA disagree in magnitude. **Conclusion: no reliable causal campaign lift can be claimed.**
- **Product-week associations (Estimated):** full product × week grid for the 300 top products with promo-calendar data (27,900 rows, weeks 9–101; units restricted to the 115 calendar stores; missing calendar record = not featured). Poisson fixed-effects (product + week) rate ratios: display 3.45 (95% CI 2.60–4.57), mailer 2.23 (1.91–2.61). Pooled log-log price association −0.94 (−1.13 to −0.76); per-product median −1.1 (266 products estimated, 157 FDR-significant at 5%, Benjamini–Hochberg). Prices are median line-level net unit prices to limit division bias. **These are associations:** retailers choose what to feature and discount, and features and discounts move together.

## 4. Machine learning (details in `docs/MODEL_DOCUMENTATION.md`)
Temporal, purged splits (a split's label windows never overlap an earlier split's labels), hyperparameters chosen on validation PR-AUC only, thresholds from validation F1, test touched once, three baselines per task, calibration, permutation importance, household-disjoint sensitivity. Leakage tests: features unchanged when the future is destroyed; shuffled-label models show no skill on average.

## 5. Optimisation
See `docs/PROMOTION_OPTIMISATION.md`.

## 6. Reproducibility
Fixed seeds; parameter hash and code hash recorded; immutable run folders; atomic publication; failed runs quarantined. Two real runs produced **62 of 62 identical tables**.

## 7. References
`docs/research_bibliography.md` lists planned references. **All entries are marked UNVERIFIED** (bibliographic details were written from memory and not checked against publishers); library documentation entries are marked as such. No finding in this project is attributed to a source that was not read.
