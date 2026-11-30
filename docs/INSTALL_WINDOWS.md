# Installation, Data Preparation and Troubleshooting (Windows)

All commands are PowerShell, run from the project root. **Status:** executed on Linux/Python 3.12.3; the Windows/Python 3.13 run is for you to confirm (section 6).

## 1. Prerequisites
- Windows 10/11, Python 3.13 (3.11+ should work; the pinned wheels were resolved for 3.12 — Windows resolution is verified by running section 3).
- ~2 GB free disk, 8 GB RAM recommended (a full pipeline run peaks at about 2.5 GB).
- Internet access to PyPI for `pip install`.

## 2. Get the project
Extract `PromoLiftX_final.zip` (it contains one top-level folder). Do not extract into a folder inside `D:\promolift` or `D:\promoliftX`, which are the read-only originals.

## 3. Create the environment and install
```powershell
cd <extracted folder>\PromoLiftX_canonical
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r requirements-app.txt
.\.venv\Scripts\python.exe -m pip list        # pandas 3.1.1, numpy 2.5.5, scipy 1.18.1, statsmodels 0.15.0, scikit-learn 1.9.1, streamlit 1.67.0, plotly 7.2.0, pyarrow 26.0.1
```
`requirements.txt` (pyarrow + pytest only) is the original data-engineering environment; `requirements-app.txt` adds everything the analytics, models and app need. If an exact pin has no wheel for your Python, tell me the pip error and I will re-resolve the pins.

## 4. Run the app
```powershell
.\.venv\Scripts\streamlit.exe run app\main.py
```
The sidebar shows the selected pipeline run (the shipped one by default). Stop with Ctrl+C.

## 5. Run the tests
```powershell
.\.venv\Scripts\python.exe -m pytest -q
```
Expected: **189 passed, 4 subtests passed** (about 2–4 minutes). Two groups of tests read the shipped real-data run and *skip with a message* if it is absent.

## 6. First-time Windows verification checklist
1. `pip install -r requirements-app.txt` completes without errors.
2. `pytest -q` → 189 passed.
3. `streamlit run app\main.py` opens all nine pages without red error boxes.
4. `python scripts\reconcile\verify_canonical.py` → ALL 23 CHECKS PASSED (production data integrity).
5. `python -m src.pipeline.run` → publishes a new run (≈1–3 min) and `python scripts\verify_reproducibility.py <shipped run id> <new run id> --out reports\validation\windows_repro.json` → `REPRODUCIBLE`.

## 7. Data preparation (only needed to rebuild from raw files)
Raw Dunnhumby CSVs are **not** shipped. They must be the original eight files (see `docs/DATA_DICTIONARY.md`).
```powershell
$env:PROMOLIFTX_RAW_DIR = "<folder containing transaction_data.csv, product.csv, ... causal_data.csv>"
.\.venv\Scripts\python.exe -m src.pipeline.stage_sources --force     # re-stage campaign/coupon/redemption/demographic tables and aggregate causal_data (streams 36.8 M rows)
.\.venv\Scripts\python.exe -m src.pipeline.run                        # build marts, customer, promotions, ml, optimization; publishes data\processed\analytics\<run_id>
```
- Rebuilding the **Module 05 fact/dimension tables** from raw data uses the original Module 05 pipeline (`src/data/module05/model_pipeline.py`) and is not needed for the app.
- Runs are immutable and never overwritten; the newest is selected via `data\processed\analytics\latest.json`.
- Optional external evidence: set `PROMOLIFTX_EVIDENCE_PROJECT_ROOT` (see `docs/external_evidence/MODULE04_EXTERNAL_EVIDENCE.md`). Nothing requires it.

## 8. Configuration
All parameters live in `config/promolift.toml`. Environment variables override paths (`PROMOLIFTX_RAW_DIR`, `PROMOLIFTX_ANALYTICS_DIR`, `PROMOLIFTX_MODULE05_DIR`, `PROMOLIFTX_STAGED_PROMOTIONS_DIR`, `PROMOLIFTX_MODELS_DIR`, `PROMOLIFTX_LOGS_DIR`). The `[optimization]` margin, costs and budget are **illustrative assumptions** — change them to your own scenarios.

## 9. Troubleshooting
| Symptom | Likely cause and fix |
|---|---|
| `pip` cannot find a pinned version | Your Python has no wheel for that pin. Send me the error; do not loosen pins blindly. |
| `ModuleNotFoundError: No module named 'src'` | Run commands from the project root, and use `python -m ...` / `pytest` (a `pytest.ini` sets the import path). |
| App shows "No published analytics run found" | Run `python -m src.pipeline.run`, or check `PROMOLIFTX_ANALYTICS_DIR`. |
| App shows "table '…' is not part of run …" | The selected run is older or incomplete; select the latest run in the sidebar or re-run the pipeline. |
| `Raw data folder is not configured` | Set `PROMOLIFTX_RAW_DIR` (section 7). Only needed for staging. |
| `Expected exactly one Module 05 run` | `data\processed\module05` must contain one run folder, or set `[paths].module05_run`. |
| `MemoryError` during the pipeline | Close other applications; the pipeline peaks at ~2.5 GB. |
| Antivirus blocks a folder rename ("Access denied") during publish | Exclude the project folder from real-time scanning; failed runs are kept in `data\processed\analytics\_failed\<run_id>` with `error.json`. |
| Streamlit port in use | `streamlit run app\main.py --server.port 8600` |
| Charts look unstyled/blank | Hard-refresh the browser (Ctrl+F5); check the terminal for Python tracebacks. |
