# Module 05 — Validation Report (consolidated, added by the addendum)

| Layer | Evidence | Result |
|---|---|---|
| Unit/synthetic tests | `tests/test_module05_*.py` | 56 passed, 4 subtests (original) |
| Pipeline validation | `module05_metadata.json` (production) | Counts, uniqueness, FK integrity, hash verification, deterministic rebuild — as reported at completion |
| **Independent value fidelity (addendum)** | `reports/validation/module05_value_fidelity_report.{md,json}` | **PASS**: 2,595,732 fact rows, 92,353 product rows, 801+1 household rows, 0 mismatches |
| Production immutability (addendum) | SHA-256 of all four files before/after the addendum | Identical |
| Addendum tests | `tests/test_module05_fidelity_validator.py`, `test_module05_addendum.py`, `test_household_identity_policy.py` | 17 new tests passed (73 total, 4 subtests) |

Known limitation: the pipeline validator's household check ("0 unmatched household rows") is true by construction because `__UNKNOWN__` absorbs every mismatch. The independent validator recomputes the mapping from `hh_demographic.csv`, which closes that gap.
