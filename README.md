# PromoLift X — Retail Promotion Intelligence & Profit Scenario System

An end-to-end analytics application built on Dunnhumby's *The Complete Journey* (2,500 loyalty households, 102 weeks, 2.6 M transaction lines). It combines a
reproducible data pipeline, customer and promotion analytics, evaluated predictive models, an assumption-based promotion optimiser and a nine-page Streamlit app —
and is explicit about what the data **can** and **cannot** support.

> **Honesty by design.** The dataset has no product costs, margins or promotion costs, and campaign assignment is not random. PromoLift X therefore never reports
> "actual profit" or "causal lift". Every figure carries an evidence label: **Observed · Estimated · Predicted · Simulated · Assumption**.

## What you get

| Area | What it does | Verified result (this build) |
|---|---|---|
| Data foundation | Validated Parquet fact/dimension model, analytical marts, 41-check quality report | 27 checks pass, 0 fail; every mart reconciles to the exact $8,057,463.08 source total |
| Customer intelligence | RFM, 3 behavioural segments (k-means vs GMM/Ward, stability + sensitivity), CLV estimate, operational inactivity, cohorts | Segments partition a continuum (silhouette 0.17) — reported as such |
| Promotion intelligence | Campaign tables, observational difference-in-differences with placebo/overlap diagnostics, display/mailer and price associations | 5 of 25 estimable campaigns have a DiD interval excluding zero; 8 show pre-trend concerns → **no reliable causal lift claimed** |
| Machine learning | Inactivity risk, campaign response, recommendations, market basket, demand forecast — each against baselines on later periods | Inactivity ROC-AUC 0.897 / PR-AUC 0.456 (baseline state table 0.882 / 0.394); recommender gain over popularity is marginal and reported as such |
| Optimisation | MILP scenario optimiser (budget, reach, commodity limit), sensitivity, break-even | Under estimated elasticities no discount pays off at plausible margins — the default plan is empty, and the app explains why |
| Application | 9 pages, working filters, evidence labels, downloads | 25 UI tests; real server boot verified |

## Quick start (Windows, PowerShell)

```powershell
cd <project folder>
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-app.txt
.\.venv\Scripts\python.exe -m pytest -q                    # 189 tests
.\.venv\Scripts\streamlit.exe run app\main.py              # opens http://localhost:8501
```

The project ships with the Module 05 production tables, the staged promotion sources and one published analytics run, so the app works immediately. To rebuild
everything from the raw Dunnhumby files see `docs/INSTALL_WINDOWS.md`.

## Repository map

| Folder | Content |
|---|---|
| `app/` | Streamlit app (`main.py`, `ui.py`, `views/` — nine pages) |
| `src/pipeline/` | Staging, quality report, stage orchestration (`python -m src.pipeline.run`) |
| `src/analytics/`, `src/customer/`, `src/promotions/`, `src/ml/`, `src/optimization/` | Analytical layers (pure functions, no Streamlit) |
| `src/data/` | Modules 01–05 data engineering (validated, preserved unchanged) |
| `config/promolift.toml` | All parameters and the *clearly labelled* optimisation assumptions |
| `data/` | Staged data, the immutable Module 05 production run, and the published analytics run |
| `docs/` | Documentation (`docs/INDEX.md`) · `reports/` validation evidence · `tests/` 189 tests |

## Household identity rule

`household_key` is the only household identifier. `household_dim_key` collapses 1,699 households without demographic records into one `__UNKNOWN__` member and must never
be used for counts, segmentation, RFM or behavioural analytics; a test enforces this across `src/`, `app/` and analytical SQL. Missing demographics stay missing.

## Documentation

`docs/INDEX.md` lists everything. Start with `docs/USER_GUIDE.md` (using the app), `docs/METHODOLOGY.md` (how each number is produced),
`docs/DATA_LIMITATIONS.md` (what the data cannot tell you) and `docs/TEST_REPORT.md` (verification evidence).

## Status

See `PROJECT_STATUS.md` for the verified / unverified checklist. Notably **not yet verified on Windows**: all commands above were executed on Linux (Python 3.12.3);
the Windows steps are documented and statically checked but must be run once on your machine (`docs/INSTALL_WINDOWS.md`, section 6).
