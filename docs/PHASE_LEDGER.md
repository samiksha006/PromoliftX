# Phase Ledger

| Phase | Status | Objectives | Evidence |
|---|---|---|---|
| 1 Audit & reconciliation | Complete (owner-acknowledged) | Canonical project, audit | `docs/audit/`, `docs/provenance/` |
| 2 Architecture | Complete | Design documents | `docs/architecture/ARCHITECTURE.md` |
| 3 Data foundation | In progress | | |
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
