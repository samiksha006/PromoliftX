# Module 04 External Evidence — Location, Purpose, Availability, Reconnect

## 1. What it is and where it lives

The Module 04 investigations (duplicate, key, basket and coupon scans) produced large evidence files. They were **deliberately not copied** into this canonical project.

| Item | Location in the ORIGINAL project (`promoliftX`) | Files | Size |
|---|---|---:|---:|
| Module 04 evidence | `reports/data_cleaning/` (everything under `module04/`) | 105 | 1,682.5 MB |
| Quarantined fragments | `reports/promoliftx-module04-w8u9jqf_/` (384 `.bin` files) | 384 | 134.3 MB |
| Raw Dunnhumby CSVs (also external) | `data/raw/` | 9 (incl. user guide) | see §5 |

The original `promoliftX` folder is the only copy of this evidence. **Do not delete or modify it.** Every file's SHA-256 and size is recorded in `docs/external_evidence/module04_evidence_manifest.tsv` (489 files).

## 2. Purpose

- It is the **evidence** behind the Module 04 conclusions (repeated coupon/redemption/causal keys are legitimate; transaction baskets are consistent; no exact duplicates in the scanned keys). The conclusions and key numbers are restated in `docs/` (e.g. `dataset_semantics_and_join_decisions.md`) and in the Module 04 documents.
- The 384 quarantined fragments come from an incomplete earlier scan (documented in `docs/module04_scan_redesign.md`) and **cannot substantiate any finding**. They are kept only for provenance.

## 3. What does NOT depend on it

Verified for this build (see `docs/provenance/RECONCILIATION_LOG.md`):

- No file under `src/`, `scripts/` or `tests/` reads `reports/data_cleaning` (code search: no match).
- The full test suite gives the same result with the evidence absent and with it configured (**80 passed, 4 subtests, both ways**).
- Module 05 production data, staged data and all later modules use `data/` and `reports/validation|staging`, not the external evidence.
- **Rule for future work (including the UI):** any feature that wants to cite this evidence must call `src.evidence_registry.check_module04_evidence()` and display the returned status. It must never fail, substitute, or fabricate when the evidence is absent.

## 4. Availability states and how they are reported

| Status | Meaning | Behavior |
|---|---|---|
| `NOT_CONFIGURED` | No evidence location set | Informational message; nothing else is affected |
| `ROOT_NOT_FOUND` | Configured folder missing | Reported; no exception |
| `AVAILABLE` | All 489 files present (sizes match; hashes if requested) | Evidence may be cited |
| `PARTIAL` | Some files missing | Reported with counts and examples; dependent findings cannot be re-checked |
| `MISMATCH` | Files differ from the manifest | Reported; must not be cited as the original evidence |

## 5. Reconnect instructions (Windows PowerShell)

1. Locate the original project folder (the folder that contains `reports\data_cleaning`).
2. Check it (path below is an example; use your own):
   ```powershell
   $env:PROMOLIFTX_EVIDENCE_PROJECT_ROOT = "<path to original promoliftX folder>"
   .\.venv\Scripts\python.exe -m src.evidence_registry
   ```
   Add `--verify-hashes` for a full SHA-256 check (reads about 1.8 GB).
3. Exit code `0` means `AVAILABLE`; `2` means anything else (details are printed as JSON).

If the evidence is lost, it **cannot be recovered from this project**. It could only be re-created by deliberately re-running the Module 04 scanners against the raw data, which produces a *new* run with a new run id and new hashes. Such output must be labeled as a re-run and never presented as the original evidence.

## 6. Raw data (also external)

`data/raw/` is not part of this project. To rebuild anything from raw, place the original Dunnhumby CSVs under `data/raw/` (never modify them). Their SHA-256 values are recorded in `data/processed/module05/<run>/module05_metadata.json` and are checked by `python scripts/reconcile/verify_canonical.py --raw-dir <folder>`.
