# PromoLift X

> **Canonical build status.** This folder is the reconciled PromoLift X project (original `promoliftX` + Module 05 addendum and Modules 06-14 roadmap). Modules 01-05 are complete; Modules 06-14 and the Streamlit UI are **not started**. The technology list below is the *plan*; only `pyarrow` and `pytest` are currently required (`requirements.txt`). See `PROJECT_STATUS.md` for the verified state, `docs/INDEX.md` for documentation, and `docs/external_evidence/MODULE04_EXTERNAL_EVIDENCE.md` for the Module 04 evidence kept outside this project. Commands below are run from the project root.

PromoLift X is an AI-powered retail promotion intelligence and profit optimisation system. It is being developed as a step-by-step portfolio project to help retailers make better, evidence-based decisions about promotions and promotional budgets.

## Business problem

Retail promotions can increase sales, but a sales increase does not necessarily mean a promotion was profitable or caused the increase. Retailers need a way to understand promotion performance, customer response, and promotional costs together so they can decide where future budgets will have the greatest impact.

## Project objectives

- Analyse retail sales and promotion performance.
- Understand coupon and campaign results and customer purchasing behaviour.
- Study price sensitivity and estimate promotional impact.
- Develop purchase prediction and causal uplift models in later phases.
- Estimate promotional profitability and support budget optimisation.
- Present useful insights through interactive Power BI dashboards.

## Planned modules

The project is organised to accommodate the following future work:

1. Data preparation and retail sales analytics.
2. Promotion, coupon, and campaign analysis.
3. Customer behaviour and price sensitivity analysis.
4. Purchase prediction, causal inference, and uplift modelling.
5. Promotional profitability and budget optimisation.
6. SQL-based data work and Power BI reporting.

These are planned areas only; analytics, models, database functionality, and dashboards are not part of the initialization phase.

## Technology stack

- **Language and development:** Python 3.11+, VS Code, Git, and GitHub
- **Data analysis and visualisation:** Pandas, NumPy, Matplotlib, and Seaborn
- **Exploration:** Jupyter Notebook
- **Data storage and querying:** PostgreSQL and SQL
- **Machine learning:** Scikit-learn
- **Later-phase methods:** EconML / DoWhy for causal analysis and OR-Tools for optimisation
- **Reporting:** Power BI

## Project structure

- `data/raw/` — location reserved for original source data; files here are excluded from Git.
- `data/processed/` — location reserved for prepared data.
- `notebooks/` — location reserved for exploratory notebooks.
- `src/` — location reserved for project source code.
- `sql/` — location reserved for SQL scripts.
- `powerbi/` — location reserved for Power BI assets.
- `reports/` — location reserved for generated reports.
- `docs/` — location reserved for project documentation.
- `tests/` — location reserved for automated tests.
- `requirements.txt` — Python dependencies will be added when needed in a later phase.

## Getting started

This repository is currently at the project-initialization stage. No datasets have been added and no Python dependencies are required yet.

## Module 05 — Transaction fact and dimensions

Module 05 adds a read-only transaction fact table and natural-key product and household dimensions.

- `fact_transactions`: original transaction-line grain, 2,595,732 source rows, deterministic `source_row_id` lineage
- `dim_product`: 92,353 unique `PRODUCT_ID` rows
- `dim_household`: 801 source households plus one `__UNKNOWN__` member for unmatched fact households

The fact preserves `TRANS_TIME` as text, does not infer a calendar date from `DAY`, and uses exact decimal types for monetary and discount fields. Store and date dimensions are not implemented because the source lacks supported descriptive store attributes and a verified calendar mapping.

Build the model with:

```powershell
.\.venv\Scripts\python.exe -c "from src.data.module05.model_pipeline import run_module05; print(run_module05('.'))"
```

Run synthetic and existing tests with:

```powershell
.\.venv\Scripts\python.exe -m pytest -q
```

Production outputs are published under `data/processed/module05/<UTC-run-id>/`. Design, schema, validation, implementation, and completion documentation is under `docs/module05_*.md`; safe SQL examples are under `sql/analytical/module05_examples.sql`. Raw CSVs and existing staged Parquet files remain unchanged.

## Household identity rule (Module 05)

`household_key` is the authoritative household identifier. `household_dim_key` is a dimension foreign key only: 1,699 of the 2,500 transacting households have no demographic record and share the single `__UNKNOWN__` value. Never use `household_dim_key` for household counts, segmentation, RFM or behavioral analytics. See `docs/module05_household_identity_policy.md`. This rule is enforced by `tests/test_household_identity_policy.py`.