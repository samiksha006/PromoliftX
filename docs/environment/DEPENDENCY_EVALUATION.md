# Dependency Evaluation and Installation Plan

Status: **plan for approval. Nothing has been installed, and the existing environment is untouched.** The canonical project has no `.venv`; your existing `D:\promoliftX\.venv` (Python 3.13.0, only `pyarrow`, `pytest`) is not used by this build.

## 1. Currently required (unchanged `requirements.txt`)

`pyarrow==26.0.1`, `pytest==9.2.0`. All 80 tests pass with only these (plus the standard library).

## 2. Candidate packages (approved for evaluation)

| Package | Needed for | Needed from | Necessity | Notes |
|---|---|---|---|---|
| pandas | Tabular analytics, features | Module 06 | **Required** | Large Parquet reads: restrict columns, read in batches |
| numpy | Numerics | Module 06 | **Required** (pandas dependency) | |
| scipy | Hypothesis tests, distributions | Module 06 | **Required** | |
| statsmodels | Regression, confidence intervals, panel models | Modules 06, 09 | **Required** | |
| scikit-learn | Clustering, models, metrics, calibration | Modules 07, 08 | **Required** | |
| streamlit | Application UI | UI phase | **Required** | Primary UI (approved) |
| plotly | Interactive charts | UI phase | **Required** | Interactive charts requested |
| duckdb | SQL over Parquet | Optional | **Defer** | Existing SQL examples run on `sqlite3` in tests; revisit after Module 06 design shows a measured need |

Deferred, individually justified later: causal-inference packages (Module 10), SHAP (Module 12), OR-Tools (Module 11).

## 3. Resolver evidence (sandbox, not your environment)

`pip install --dry-run` (nothing installed) on **Linux, Python 3.12.3**, keeping `pyarrow==26.0.1` and `pytest==9.2.0`, resolved without conflict to: pandas 3.1.1, numpy 2.5.5, scipy 1.18.1, statsmodels 0.15.0, scikit-learn 1.9.1, streamlit 1.67.0, plotly 7.2.0, duckdb 2.0.1.

This shows the set is mutually resolvable. It does **not** prove compatibility with Windows or Python 3.13. Note pandas 3.x is a new major version with behavior changes relative to 2.x; code and tests must be written against the pinned version.

## 4. Installation plan (requires your approval)

1. On your machine, run a dry run in a **new** environment: `python -m venv <new .venv in canonical>`, then `pip install --dry-run <packages with pyarrow==26.0.1 pinned>`.
2. Send me the resolved versions. I pin exact versions in a new `requirements-analytics.txt` (leaving `requirements.txt` as is) and a `requirements-ui.txt`.
3. Install only the packages needed by the phase being implemented (analytics first, UI later).
4. After each install: re-run `pytest -q` (must stay 80 passed, 4 subtests) and record versions in `PROJECT_STATUS.md`.
5. Rollback: delete the new `.venv`; no original is affected.
