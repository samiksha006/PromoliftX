# Portfolio Description, Resume Bullets and Interview Guide

## One-paragraph description
PromoLift X is an end-to-end retail promotion analytics system built on Dunnhumby's *The Complete Journey*. A reproducible Parquet pipeline validates and models 2.6 million transaction lines,
then produces customer segmentation, observational promotion-effect estimates with causal-inference diagnostics, leakage-safe predictive models benchmarked against baselines, an assumption-based
mixed-integer promotion optimiser, and a nine-page Streamlit application. Its distinguishing feature is analytical honesty: it separates observed facts, estimates, predictions and simulations,
and reports where the data cannot support a claim (no margins, non-random campaign assignment, no calendar).

## Resume bullets (choose 3–5)
- Built an end-to-end retail analytics platform (Python, pandas, scikit-learn, statsmodels, SciPy, Streamlit, Plotly) over 2.6 M transactions with a deterministic, hash-verified pipeline (62/62 output tables identical across independent runs) and 189 automated tests.
- Designed observational difference-in-differences for 25 marketing campaigns with bootstrap intervals, placebo pre-trend tests, overlap and balance diagnostics; correctly concluded that non-random assignment (median standardised imbalance 0.88) precludes a causal lift claim.
- Developed purged-temporal-split models (inactivity risk ROC-AUC 0.897 / PR-AUC 0.456 vs 0.394 for the best baseline; campaign response ROC-AUC 0.79) with calibration, household-disjoint checks and leakage tests; reported negligible personalisation gain for recommendations rather than overstating it.
- Implemented a MILP promotion optimiser (SciPy/HiGHS) validated against brute-force and analytic knapsack solutions, with sensitivity and break-even analysis; surfaced that no discount is profitable under estimated price elasticities at plausible margins.
- Shipped a 9-page Streamlit app with evidence-labelled outputs, working filters, graceful failure handling and 25 UI tests (Streamlit AppTest).
- Found and fixed methodology errors during validation (promo-calendar semantics verified on 36.8 M rows; shares denominators; rank-deficient designs), documenting each in a phase ledger.

## Interview guide — questions to prepare for
1. **Why did you refuse to report promotion lift?** *Assigned households already spent far more before campaigns (SMD 0.88), assignment mechanism unknown, campaigns overlap (~90% of controls exposed), 8 of 25 campaigns fail the placebo pre-trend test, DiD and ANCOVA disagree. The honest result is "no reliable causal lift".*
2. **What is difference-in-differences and what must hold?** Compare change over time between treated and controls; needs parallel trends (tested with a placebo window), no anticipation, stable composition; discuss why overlapping staggered campaigns make two-way FE DiD biased.
3. **How did you prevent data leakage?** Features only from weeks ≤ cutoff; purged splits (label windows never overlap earlier splits); hyperparameters on validation only; tests that destroy the future and shuffle labels; household-disjoint check.
4. **Why is the optimiser's default plan empty?** Break-even elasticity at 25% margin and 10% discount is −4.85 while estimated elasticities are about −1; I show what would have to be true: at the estimated response no margin up to 40% works; profit appears only with ≥ 1.5× response at 40% margin, 2× at 30% or 3× at 25%.
5. **Why not report profit?** No cost/margin data; profit is a clearly labelled scenario with adjustable assumptions and sensitivity.
6. **How reliable are your segments?** Silhouette 0.17, bootstrap stability 0.75, ARI 0.40 under robust scaling — a partition of a continuum; I declared the selection rule beforehand and report k = 2 scores higher.
7. **What does permutation importance tell you?** Predictive reliance, not causal effect.
8. **What is the PR-AUC baseline and why does it matter?** The positive rate (0.091); I compare against recency-rule and state-table baselines to show the model's real added value (+0.06 PR-AUC).
9. **What mistakes did you catch?** The promo-calendar interpretation (absent = not featured) changed the pooled price association from −1.68 to −0.94; wrong share denominators; weak tests (single-seed null test replaced by coverage test).
10. **How do you know results are reproducible?** Fixed seeds, parameter/code/input hashes, immutable runs, a script comparing runs table-by-table (62/62 identical).
11. **Why Parquet and no database?** Single-machine, read-heavy, 2.6 M rows load in seconds; DuckDB deliberately not added without a measured need.
12. **What would you do next?** Obtain cost/margin data; a randomised holdout to measure incrementality; calendar anchor for seasonality; verify bibliography; run the Windows verification.

## Honest scope statement (use in interviews)
All analyses are observational; the app is local; the Windows/Python 3.13 run and UI screenshots were not produced in the build environment.
