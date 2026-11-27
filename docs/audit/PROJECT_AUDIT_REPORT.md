# Project Audit Report — Phase 1

Scope: the canonical project (reconciled from `promoliftX` + `promolift`). Evidence is from files and from commands I executed in a Linux sandbox (Python 3.12.3). Nothing was run in your Windows/Python 3.13 environment. No git history exists, so no history was audited.

## 1. Project root and authority

The authoritative root is the canonical folder. `promolift` was a delta of `promoliftX` (proved by hash; see `docs/provenance/RECONCILIATION_LOG.md`). No conflicting implementations exist.

## 2. What is completed (with evidence)

| Area | Evidence | Verified how |
|---|---|---|
| Project setup | README, `.gitignore`, `requirements.txt`, `src/config.py` with expected schemas of all 8 CSVs | Read |
| Dataset understanding | 4 dataset docs; 3 notebooks (all code cells have saved outputs) | Read; notebooks inspected structurally, not re-executed |
| Module 01 source validation | `source_validation_report.json`: `passed`, 8 files | Report read; code not re-run |
| Module 02 schema validation | `schema_validation_report.json`: `passed`, 0 failures, 0 warnings | Report read; code not re-run |
| Module 03 staging | `data_fidelity_audit.json`: passed, 0 mismatches; **2 of 8** files staged | Report read; staged files hash-verified |
| Module 04 investigations | 49 passing tests; findings documented; 1.68 GB evidence kept externally (489 files hash-manifested) | Tests run; manifest verified against the evidence (hashes match) |
| Module 05 fact/dimension model | Fact 2,595,732 rows; `dim_product` 92,353; `dim_household` 802 | Hashes, sizes and row counts equal the run's own metadata (26/26 checks); independent value-by-value fidelity validation PASS (run in the original-audit sandbox and again during this build) |
| Module 05 addendum | Identity policy, corrected SQL, fidelity validator, tests | 17 tests pass; SQL examples executed on synthetic data |
| Module 06–14 roadmap | `docs/project_roadmap_modules_06_14.md`, data-risk profile | Numbers produced by `scripts/profile_data_risks.py` |

## 3. Partially completed

- **Staging:** product and transactions only. Campaign, coupon, redemption, causal and demographic data exist only as raw CSVs.
- **Database/SQL:** DDL is labeled "illustrative"; no database is created or loaded. Analytical SQL is validated with `sqlite3` on synthetic data only.
- **Power BI:** empty folder.
- **Bibliography:** structure only; every entry `UNVERIFIED`.

## 4. Missing

Modules 06–14, the whole UI, analytics/feature/model/optimisation packages, application configuration, structured logging, pipeline orchestration, data dictionary beyond Module 05, test report, deployment/user guides. (Details: `IMPLEMENTATION_GAP_ANALYSIS.md`.)

## 5. Incorrect or technically weak (evidence-based)

| # | Finding | Evidence | Severity | Handling |
|---|---|---|---|---|
| W1 | Modules 01–03 (1,740 lines) have **no automated tests**; `model_validator` is exercised only through one pipeline test | Test imports searched; no test imports `source_validator`, `schema_validator`, `staging` | Medium | Add tests in an approved phase (additive) |
| W2 | Plain `pytest` failed collection (10 errors) — no import path configuration | Reproduced | Low | **Fixed** (additive `pytest.ini`); 80 pass both ways |
| W3 | Original SQL examples could misrepresent household identity (example 3 omitted 1,699 households) | Examined | High | **Fixed** by the addendum; guarded by tests |
| W4 | Pipeline validator's household check cannot fail by construction | Code reading | Medium | Covered by independent validator |
| W5 | Staged money is `double`; processed is `decimal(38,24)`; staging audit compares floats by parsed IEEE value, not lexical form | `data_fidelity_audit.json`, schemas | Low–Medium | Documented (`module05_numeric_representation.md`); use processed layer |
| W6 | Production metadata contains absolute Windows paths and an ambiguous field name | Metadata read | Low | Sidecar exists; source fix deferred (approval needed) |
| W7 | README was stale (described planned stack as if current; absolute path in a command) | Read | Low | Banner + path fixed; full rewrite pending |
| W8 | Logging used in only 3 of 14 source modules; no structured logging | Code search | Low | Address in architecture phase |
| W9 | No git history, so provenance rests on hashes | Directory listing | Info | Recommend initializing version control in the canonical project |
| W10 | Stray `.bin` fragments (134 MB) from an incomplete scan | `module04_scan_redesign.md` | Info | Kept externally; excluded from the project |
| W11 | Module 01–03 are validated only by recorded runs; I did not re-run them (raw data inputs are external) | — | Info | Re-run on your machine if you want fresh evidence |

No correctness defect was found in Module 05 data or code.

## 6. What can be reused

All of Modules 01–05 as-is; Module 05 production tables as the analytical foundation; the household-identity policy and its guard tests; the fidelity validator; the roadmap and risk register; `evidence_registry` pattern for graceful external-dependency handling.

## 7. What should not be changed

Raw data; staged Parquet; the Module 05 production run `20261125T055810Z-5e3b5922` (immutable); archived originals in `docs/archive/`; Module 04 evidence; existing tests (none weakened or removed — 56 original tests still pass unmodified).

## 8. Dependencies between remaining work

06 → 07, 08, 09 → 10 → 11 → 12 → 13/UI → 14 (per roadmap). The UI depends on versioned outputs from 06–12; its pages for analyses the data cannot support must show a documented "not supported" state.

## 9. Does the dataset support each proposed feature?

| Feature | Supported? | Constraint |
|---|---|---|
| Sales, customer, product, basket analytics | Yes | Use `household_key`; flag extreme quantities (13,045 gasoline rows with quantity > 10,000) and zero-sales rows |
| Revenue trends | Yes, by `WEEK_NO` only | No calendar dates; weeks 1 and 102 are partial (days 1–5, 706–711) |
| Store-level analysis | Yes | `STORE_ID` available in transactions; no store dimension |
| Category-level analysis | Yes | `dim_product` hierarchy |
| RFM, clustering | Yes | Demographics only for 801 of 2,500 households |
| Customer lifetime value | Assumption-labeled estimate only | 102-week window, no calendar |
| Inactivity risk | Defined as inactivity within the window; **not observed churn** | No cancellation/closure signal in data |
| Purchase propensity, promotion response | Yes, with temporal and household-aware splits | Redemption data contain only events; coupon exposure not observed |
| Recommendation, market basket | Yes, descriptive; recommender needs temporal holdout evaluation | |
| Promotion lift | Observational comparisons only unless a causal design passes diagnostics | Non-random assignment; overlapping campaigns; campaign 24 only 86.9% observable |
| Price elasticity | Conditional association with strong caveats | Derived price needs validation; promotions endogenous |
| Profitability | **Scenario-based only** | No cost, margin, promotion-cost or budget data |

## 10. Limits of this audit

- Tests and validators ran in a sandbox, not on your machine.
- Notebooks were inspected structurally, not re-executed.
- Module 01–03 code was not re-run; their recorded reports were read.
- `causal_data.csv` (695 MB) was not re-scanned; its Module 04 summary was read.
