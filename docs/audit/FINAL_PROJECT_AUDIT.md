# Final Project Audit

Scope: the delivered project (Phases 1–10). Evidence = commands executed in the build environment (Linux, Python 3.12.3).

## Acceptance criteria
| Area | Requirement | Status | Evidence |
|---|---|---|---|
| Existing project | Completed work preserved and validated | **Met** | Modules 01–05 files byte-identical to originals (provenance); 56 original tests unmodified and passing; production hashes verified |
| Data pipeline | Reproducible and tested | **Met** | 62/62 tables identical across real runs; 15 foundation tests |
| Data modelling | Correct relationships and grain | **Met** | Grain assertions; basket/household uniqueness; reconciliation to exact decimal total |
| Analytics | Business calculations validated | **Met** | Hand-computed unit tests; mart reconciliation |
| Customer intelligence | Correct household-level analysis | **Met** | Identity guard test over `src`, `app`, SQL; identity never collapses in outputs |
| Promotion intelligence | Defensible measurements | **Met, with a negative result** | DiD with diagnostics; coverage tests; no causal claim |
| Machine learning | Appropriate models with evaluation | **Met** | Purged temporal splits, baselines, calibration, leakage tests |
| Optimisation | Transparent assumptions/constraints | **Met** | Brute-force and knapsack equivalence; labels; no default margin in code |
| UI | Complete, professional, functional | **Met** | 9 pages; 25 behaviour tests; server boot |
| Integration | All pages connected to real outputs | **Met** | UI↔pipeline table contract test; real-run page load test |
| Testing | Automated and e2e executed | **Met (Linux)** | 189 passed |
| Documentation | Setup, methodology, user guides | **Met** | `docs/INDEX.md` |
| Reproducibility | Works in a clean Windows environment | **Not yet verified** | Windows not available to the builder; checklist in `docs/INSTALL_WINDOWS.md` §6 |
| Packaging | Final ZIP | **Met** | Delivered separately with checksum and clean-environment verification |

## Verified vs unverified
**Verified (executed):** all tests; pipeline on real data (twice, identical); quality report; fidelity validation; optimiser equivalences; UI behaviour via AppTest; real Streamlit server boot; static Windows-compatibility audit; clean-venv install of pinned libraries on Linux; fresh-extraction check of the final ZIP (see `FINAL_VERIFICATION.md` delivered with the ZIP).
**Unverified:** Windows/Python 3.13 execution and wheel availability; screenshots; browsers beyond a server probe; concurrency; bibliography.

## Findings that shape how to read the results
1. No reliable campaign lift can be claimed (non-random assignment, pre-trend failures, overlap).
2. Under estimated price associations no discount pays off at plausible margins; profit scenarios need much stronger response.
3. Segments are partitions of a continuum; personalised recommendations add little over popularity; forecasts are level noise.

## Residual risks
Legacy Modules 01–03 untested at unit level; duplicated helpers/broad excepts in legacy code (preserved); peak memory 2.5 GB; bibliography unverified; pandas 3.x is a new major version (pinned).
