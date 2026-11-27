# Implementation Gap Analysis — Phase 1

Legend: ✔ done and tested · ◐ partial · ✘ missing · ⛔ blocked by data.

| Master-prompt area | State | What exists | Gap | Depends on | Data support | Approval needed to proceed |
|---|---|---|---|---|---|---|
| **A. Data engineering foundation** | ◐ | Modules 01–05; fact/dims; reproducible validators | Tests for 01–03; staging for 6 other sources; logging/orchestration/config | — | Supported | Staging extensions |
| **B. Sales & customer analytics** (Module 06) | ✘ | Roadmap, risk register | Metric registry, derived tables, statistics, notebooks, SQL | Dependencies (pandas, numpy, scipy, statsmodels) | Supported (see audit §9) | Dependency install plan; Module 06 design |
| **B. RFM, CLV** | ✘ | — | RFM features; CLV with explicit assumptions | 06 | CLV estimate only | Assumption set |
| **C. Promotion analytics** (Module 09) | ✘ | Raw campaign/coupon/redemption/causal CSVs; Module 04 grain findings | Grain-proved bridge tables (09a); descriptive promotion metrics | 06 | Household × campaign grain; no coupon exposure | 09a design |
| **C. Lift / baseline / causal** (Module 10) | ✘ | Method shortlist in roadmap | Designs, diagnostics, estimates | 09a, 06 | Quasi-experimental at best | Method choices after diagnostics |
| **C. Profitability** | ⛔ | — | Scenario framework with labeled hypothetical parameters | 10 | No cost/margin data | Parameter ranges from you, if any |
| **D. Segmentation** (Module 07) | ✘ | — | Pipeline, evaluation, profiles | 06 | Supported | scikit-learn approval |
| **D. Propensity / response / inactivity** (Module 08) | ✘ | — | Temporal, household-aware splits; baselines; model cards | 06 | Supported with caveats | scikit-learn approval |
| **D. Recommendation / market basket** | ✘ | — | Co-occurrence analytics (06); recommender and holdout evaluation (08) | 06 | Supported | Scope confirmation |
| **E. Optimisation & decision support** (Module 11) | ✘ | — | Objective, constraints, solver, scenarios | 08, 10 | Scenario-only | Solver choice |
| **Explainability** (Module 12) | ✘ | — | Importance, PDP, calibration, subgroup checks | 08 | Supported | SHAP decision |
| **UI (Streamlit)** | ✘ | Approved direction; no code | All 9 pages, components, services, charts, empty/error states | Outputs from 06–12; streamlit, plotly | Pages for infeasible analyses show documented "not supported" | Phase 2 architecture approval |
| **Database / SQL** | ◐ | Illustrative DDL; tested analytical examples | Decide whether a physical DB is needed; Parquet + (optional) DuckDB may suffice | — | — | Database strategy decision (Phase 2) |
| **Testing** | ◐ | 80 tests, synthetic data | Tests for 01–03; analytics, model, optimisation, UI smoke, end-to-end | Each module | — | None (additive) |
| **Documentation** | ◐ | Module 01–05 docs, addendum, roadmap, audit | Architecture, data dictionary, methodology, model docs, optimisation, limitations, test report, deployment/user guides | Each module | — | None |
| **Reproducibility / Windows** | ◐ | Hash-verified build; `pytest.ini` | Run on Windows/3.13; pinned lock files; one-command pipeline | Dependency plan | — | Environment creation on your machine |
| **Packaging** | ✘ | Canonical zip of this phase | Final ZIP with screenshots | All | — | — |

## Minimum changes to complete the application (for Phase 2 to confirm)

1. Approve and install an analytics dependency set into a **new** environment.
2. Build Module 06 (metric registry → derived versioned outputs) — everything downstream reads those outputs.
3. Build Module 09a (grain-proved campaign/coupon/redemption/causal tables) before any promotion analysis.
4. Implement 07 and 08 on the Module 06 household table.
5. Build the Streamlit app incrementally, one page per completed analytical output (no page without real data behind it).
6. Add tests per module; add Module 01–03 tests.

## Blocking questions for you (focused)

1. Do you have any real cost/margin/promotion-cost data, or should profitability stay purely scenario-based with labeled hypothetical parameters?
2. Do you want a physical database (e.g. PostgreSQL, as the README suggests) or is Parquet (+ optional DuckDB) acceptable? The current evidence supports Parquet.
