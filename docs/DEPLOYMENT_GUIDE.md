# Deployment Guide

PromoLift X is a **local, single-machine** application: Parquet files plus a Streamlit app. No database, queue or cloud service is needed.

## Local (recommended for demos)
See `docs/INSTALL_WINDOWS.md`. Launch: `.\.venv\Scripts\streamlit.exe run app\main.py`. The app reads the newest published run under `data\processed\analytics`.

## Sharing on a LAN
`streamlit run app\main.py --server.address 0.0.0.0 --server.port 8501` and allow the port in Windows Firewall. The app has **no authentication**; do not expose it to untrusted networks. Household keys are pseudonymous dataset identifiers; no names or addresses exist in the data.

## Updating data or parameters
1. Edit `config/promolift.toml` (or set environment variables).
2. `python -m src.pipeline.run` publishes a **new immutable run**; the app picks up the latest automatically (or choose any run in the sidebar).
3. Compare runs with `python scripts\verify_reproducibility.py <run_a> <run_b>`.
Old runs are never modified; delete a run folder only after you no longer need it (remember `latest.json`).

## Streamlit Community Cloud / containers (not tested)
Possible because the app only needs the project folder, `requirements-app.txt` and a published run. **Not verified here.** If you try: ship `data/processed/analytics/<run>` and `config/`, set the main file to `app/main.py`, and mind the 1 GB memory limit of free tiers (the app itself needs far less than the pipeline).

## Operations checklist
- Keep `data/processed/module05/<run>` immutable (hash-verified by `scripts/reconcile/verify_canonical.py`).
- Monitor the "Data Quality & Pipeline Monitoring" page after each run (failed checks abort publication; failures are quarantined in `_failed/`).
- Back up the project folder; runs are self-contained and hash-recorded.
