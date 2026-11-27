# Module 05 Addendum — Completion Report

Date: 2026-11-25. Scope: make the analytical foundation safe before Modules 06+.

## Outcome

**ADDENDUM COMPLETE.** No structural defect was found; the data model and production tables were not changed.

## Conditions checklist

| # | Condition | Evidence |
|---|---|---|
| 1 | Production output preserved, not rebuilt | SHA-256 of `dim_household`, `dim_product`, `fact_transactions`, `module05_metadata.json` identical before and after (diff clean) |
| 2 | `household_key` authoritative | `docs/module05_household_identity_policy.md` §1; README; schema dictionary |
| 3 | Strict ban on `household_dim_key` for household analytics | Policy §1–2; automated guard `tests/test_household_identity_policy.py` (also proven to detect a violation) |
| 4 | SQL examples 4 and 6 corrected | `sql/analytical/module05_examples.sql`; also corrected 3 and 7 (same flaw: example 3 silently dropped all 1,699 households without records) and added 8; all executed on synthetic data in tests |
| 5 | Three kinds of "unknown" distinguished | Policy §3; schema dictionary; SQL example 8 + test |
| 6 | 1,699 households / 1,168,429 rows documented | Policy §4; validated by the independent report (recomputed from raw) |
| 7 | ER cardinality, schema wording, missing docs, metadata paths | Changelog; new methodology and validation reports; normalized metadata sidecar (0 absolute Windows paths) |
| 8 | `double` vs `decimal(38,24)`, Power BI | `docs/module05_numeric_representation.md` (Power BI behavior explicitly marked untested) |
| 9 | Independent value-fidelity report, existing evidence preserved | `reports/validation/module05_value_fidelity_report.{md,json}`: **PASS**, 0 mismatches across all rows and dimensions; exact `Decimal` equality |
| 10 | Additive, traceable, tested | Changelog with before/after hashes; originals archived; 17 new tests |

## Test results

`pytest`: **73 passed, 4 subtests passed, 0 failed** (previous 56 + 4 subtests). Run on Linux, Python 3.12.3, pyarrow 26.0.1, pytest 9.2.0. Your Windows/Python 3.13 environment has not been re-run by me; please run `.\.venv\Scripts\python.exe -m pytest -q` after applying the files.

## Findings worth your attention

1. Original SQL example 3 was more damaging than examples 4/6: it reported household activity for only 801 of 2,500 households.
2. The original pipeline's household integrity check cannot fail by construction; the independent validator now covers it.
3. `WEEK_NO` semantics were clarified during roadmap profiling (see roadmap §risk register): weeks are 7-day blocks with partial first and last weeks.

## Limitations

- Independent validation ran on my copy of the raw CSVs, whose hashes match the production metadata. Please rerun on your machine; command in `src/data/module05/fidelity_validator.py` docstring (reports refuse to overwrite, so use new filenames).
- Power BI handling of `decimal(38,24)` is unverified.
- `causal_data.csv` was not touched.

## Approval-gated item

Fixing the metadata field name/paths at source in `model_pipeline.py` for future runs (see changelog "Deferred").
