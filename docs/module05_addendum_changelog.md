# Module 05 Addendum — Change Log

Originals of every edited file are preserved in `docs/archive/module05_pre_addendum/` with `SHA256SUMS.txt`.

## Edited existing files

| File | SHA-256 before | SHA-256 after | Change |
|---|---|---|---|
| `README.md` | `f79a25b1f3efd58c…` | `b8975293f12704e5…` | Appended household identity rule section (additive). |
| `docs/module05_completion_report.md` | `3f288fc403c08dee…` | `79c362214d419ddc…` | Appended addendum pointer (additive). |
| `docs/module05_data_model_design.md` | `8aaf9f968f138c02…` | `5e715d485ab3cd5c…` | ER cardinality fact→product corrected `||--||` → `}o--||`; addendum section appended. |
| `docs/module05_schema_dictionary.md` | `f5acdf6ff14e4ea7…` | `922ebad32a436bee…` | Garbled numeric-null sentence corrected; `household_dim_key` row warning; addendum notes appended. |
| `reports/data_model/module05/module05_report.md` | `831592363c167c36…` | `83c3f5b0da712b38…` | Appended pointers to addendum artifacts. |
| `sql/analytical/module05_examples.sql` | `109bf9a1d490fd4d…` | `9384db9f3570cbba…` | Examples 3, 4, 6, 7 corrected; example 8 added; 1, 2, 5 unchanged. |

## Added files

- Code: `src/data/module05/fidelity_validator.py`, `src/data/module05/addendum.py`
- Tests: `tests/test_module05_fidelity_validator.py`, `tests/test_module05_addendum.py`, `tests/test_household_identity_policy.py`
- Docs: `docs/module05_household_identity_policy.md`, `module05_numeric_representation.md`, `module05_methodology.md`, `module05_validation_report.md`, `module05_addendum_completion_report.md`, this file
- Evidence: `reports/validation/module05_value_fidelity_report.{md,json}`, `reports/data_model/module05/module05_metadata_normalized.json`
- Roadmap evidence: `scripts/profile_data_risks.py`, `reports/roadmap/data_risk_profile.json`, `reports/roadmap/data_risk_followup.json`

## Not changed

Production output `data/processed/module05/20261125T055810Z-5e3b5922/` (4 files, hashes verified identical), raw data, staged data, `model_pipeline.py`, `fact_builder.py`, `dimension_builder.py`, `model_validator.py`, DDL.

## Deferred (proposed, requires approval because it changes pipeline code)

Renaming `fact_lineage.unmatched_household_rows` and emitting project-relative paths in `module05_metadata.json` at source for *future* runs. The sidecar `module05_metadata_normalized.json` provides both today without touching the production run.
