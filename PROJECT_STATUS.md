# PromoLift X — Project Status

Verified at the canonical build, 2026-11-27. Test evidence is from a Linux sandbox (Python 3.12.3, pyarrow 26.0.1, pytest 9.2.0); **nothing has yet been executed in a Windows/Python 3.13 environment.** Phase 1 (audit) is complete; Phase 2 is awaiting your approval.

## Summary

| Area | State |
|---|---|
| Canonical project | Built and verified (sandbox); delivered as a zip. Not yet created at `D:\PromoLiftX_canonical` (I cannot write to your drive) |
| Tests | **80 passed, 4 subtests, 0 failed** |
| Module 05 production data | Hashes, sizes and row counts verified against the run's own metadata (26/26 checks) |
| Dependencies | Only `pyarrow==26.0.1`, `pytest==9.2.0`; nothing new installed |
| UI | Not started |

## Classification (per the master-prompt acceptance scheme)

### Fully implemented and tested
| Item | Evidence |
|---|---|
| Module 04 scanners (duplicate, basket, representative evidence, transaction scan runner) | 49 automated tests |
| Module 05 builders and pipeline | 7 tests + independent value-fidelity validation (PASS, 0 mismatches over 2,595,732 fact rows, run twice) |
| Module 05 addendum (identity policy, corrected SQL, fidelity validator, metadata normalizer) | 17 tests |
| External-evidence status handling | 5 tests; verified AVAILABLE (489/489 hashes) and NOT_CONFIGURED paths |
| Hardcoded-path guard, household-identity guard | 4 tests |

### Implemented, validated by recorded execution but **no automated unit tests**
| Item | Evidence | Gap |
|---|---|---|
| Module 01 source validation | `reports/validation/source_validation_report.json`: passed (8 files) | No tests |
| Module 02 schema validation | `schema_validation_report.json`: passed, 0 failures, 0 warnings, 4 informational | No tests |
| Module 03 staging | Fidelity audit passed, 0 mismatches | No tests; only 2 of 8 source files staged |

### Partially implemented
| Item | Detail |
|---|---|
| Staging coverage | `product` and `transaction_data` only; the other 6 sources have no staged form |
| SQL / database | DDL is illustrative; no database exists; analytical SQL examples are tested on `sqlite3` with synthetic data |
| Module 05 metadata | Production metadata keeps absolute Windows paths and an ambiguous field name; a normalized sidecar exists; source fix deferred (needs approval) |
| Power BI | Empty `powerbi/` folder only |
| Documentation | Roadmap, bibliography (all entries unverified), audit and dependency plan exist; README rewrite, data dictionary, methodology, etc. pending |

### Blocked by unavailable data
| Item | Reason |
|---|---|
| Real profit, margin, promotion cost, budget | Not in the dataset; scenario analysis only |
| Calendar-date, month, weekday, seasonality analysis | `DAY`/`WEEK_NO` have no calendar anchor |
| Coupon-level exposure per household | Not observed |
| Demographics for 1,699 of 2,500 households | No records |

### Not implemented
Modules 06–14: business analytics, segmentation, predictive models, price sensitivity, promotion effectiveness, causal evaluation, optimisation, explainability, Streamlit UI, Power BI reporting, integration. Recommendation, market basket, CLV and inactivity-risk work (mapped into 06–08). Final documentation set, screenshots and final ZIP.

## Decisions recorded (owner, after Phase 1)

| # | Decision |
|---|---|
| 1 | **No verified cost, margin or promotion-expenditure data is available.** Revenue/sales analytics use actual data. Actual profit is never fabricated. Profitability stays **scenario-based**: all simulated costs, margins and promotion expenses are labeled assumptions, adjustable, with sensitivity analysis. The UI and documentation must distinguish **actual data**, **estimates** and **simulated outputs** throughout |
| 2 | **Parquet is the primary analytical storage format.** DuckDB is optional, only when justified by *measured* analytical or query-performance needs. PostgreSQL is not mandatory; no database infrastructure without a clear technical need |
| 3 | The owner will independently verify this canonical build on Windows before approving Phase 2 |

## Pending (checkpoint: Phase 1 / awaiting owner verification)
1. Owner's local verification of the canonical zip (tests, integrity, provenance).
2. Phase 2 architecture and design approval (not started).
3. Dependency installation plan (`docs/environment/DEPENDENCY_EVALUATION.md`); nothing installed.
4. Deferred source change to `model_pipeline.py` metadata (field name, relative paths) for future runs.
5. Creating `D:\PromoLiftX_canonical` on the owner's machine (commands in `docs/provenance/RECONCILIATION_LOG.md`).
