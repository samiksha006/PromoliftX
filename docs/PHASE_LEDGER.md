# Phase Ledger

| Phase | Status | Objectives | Evidence |
|---|---|---|---|
| 1 Audit & reconciliation | Complete (owner-acknowledged) | Canonical project, audit | `docs/audit/`, `docs/provenance/` |
| 2 Architecture | Complete | Design documents | `docs/architecture/ARCHITECTURE.md` |
| 3 Data foundation | Complete | Staging, marts, quality, pipeline runner | 15 tests; real run: 26 PASS / 14 INFO / 0 FAIL |
| 4 Customer intelligence | Pending | | |
| 5 Promotion intelligence | Pending | | |
| 6 ML & recommendations | Pending | | |
| 7 Optimisation & simulation | Pending | | |
| 8 Streamlit application | Pending | | |
| 9 Integration & testing | Pending | | |
| 10 Documentation & delivery | Pending | | |

Each phase entry below records objectives, files, decisions, tests, results, limitations.

## Phase 2 — Architecture (complete)
- **Files:** `docs/architecture/ARCHITECTURE.md`, `docs/PHASE_LEDGER.md`.
- **Decisions:** Parquet only; DuckDB not used (no measured need); scipy for LP; TOML config; single-CLI pipeline; one immutable run folder per pipeline execution.
- **Tests:** n/a (design). **Limitations:** performance assumptions are verified in Phase 3 and Phase 9.

## Phase 3 — Data engineering & analytics foundation (complete)
- **Objectives:** reproducible pipeline from Module 05 + raw promotion sources to versioned analytical marts, with quality reporting.
- **Files created:** `config/promolift.toml`; `src/settings.py`, `src/logging_setup.py`, `src/common/{errors,io}.py`; `src/analytics/{loaders,marts}.py`; `src/pipeline/{stage_sources,quality,run}.py`, `src/pipeline/stages/{marts,quality}.py`; `data/staged/promotions/*` (6 tables + metadata); `requirements-app.txt`; `tests/synth.py`, `tests/test_phase3_foundation.py`.
- **Decisions:** money aggregated as float64 and reconciled to exact decimal totals (tolerance 0.01); fuel/extreme-quantity lines flagged by rule (`is_fuel`), never dropped; `causal_data` streamed (36,786,524 rows scanned) and aggregated to product-week for the top 3,000 non-fuel products by sales (2,789 appear in the source); atomic, immutable run folders; failed runs quarantined in `_failed/`; absent product-week in `causal_data` means *unknown*, not "no promotion" (coverage is weeks 9-101).
- **Tests:** 15 new (hand-computed semantics, grain violation detection, settings, staging, end-to-end synthetic pipeline, immutability, quarantine of failed runs, reproducibility, real-run reconciliation).
- **Results (real data):** marts built in ~10 s (peak ~1.8 GB RSS); 26 PASS, 0 FAIL, 0 WARN, 14 INFO; every mart reconciles to the exact 8,057,463.08 sales total; anomaly counts match the independent Module 05 audit.
- **Limitations:** float64 analytics (sub-cent residue ignored, disclosed); `causal_data` only for top-3,000 products.
