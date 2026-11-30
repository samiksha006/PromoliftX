# PromoLift X — Project Status (final)

Verified in the build environment (Linux, Python 3.12.3, clean venv from `requirements-app.txt`). **Not executed on Windows / Python 3.13.**

## Summary
| Item | State |
|---|---|
| Phases 1–10 | Complete (`docs/PHASE_LEDGER.md`) |
| Tests | **189 passed, 4 subtests, 0 failed** (`docs/TEST_REPORT.md`) |
| Real-data pipeline | Runs end to end in ~78 s; 62/62 output tables identical across independent runs |
| Data quality | 27 PASS, 14 INFO, 0 FAIL; all marts reconcile to the exact $8,057,463.08 |
| Application | 9 pages; real Streamlit server boot verified; 25 UI tests |
| Windows verification | **Pending — owner to run `docs/INSTALL_WINDOWS.md` §6** |

## Fully implemented and tested
Data foundation (Modules 01–05 preserved, pipeline, marts, quality report); customer intelligence (RFM, segmentation, CLV estimate, inactivity states, cohorts); promotion intelligence (campaign tables, observational DiD with diagnostics, FE associations); machine learning (inactivity risk, campaign response, recommendations, market basket, forecast); assumption-based optimisation and simulation; Streamlit application; reproducibility, provenance and integrity tooling; external-evidence handling.

## Implemented but not fully validated
- Behaviour on Windows / Python 3.13 (static audit only).
- Behaviour in real browsers (AppTest + server probe only).
- Concurrent use of the app.

## Partially implemented / known limits
- Legacy Modules 01–03 have no unit tests (validated by recorded runs); legacy code retains duplicated helpers and broad `except` blocks (preserved by design).
- Scenario comparison is session-only.
- Bibliography entries are unverified.
- No UI screenshots.

## Blocked by unavailable data (by design, documented)
Actual profit, margin, promotion cost, budget; calendar/seasonality; mailer exposure; demographics for 1,699 households; causal campaign lift (no randomisation).

## Not implemented
Power BI export (optional per owner decision; the Parquet outputs are Power BI-ready but no `.pbix` or export specification was produced); authentication; cloud deployment; DuckDB (no measured need).

## Owner decisions applied
Profitability is scenario-based only; Parquet is the primary store (no database); DuckDB/PostgreSQL not added; Streamlit is the primary UI.
