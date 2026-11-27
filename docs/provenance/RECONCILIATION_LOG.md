# Reconciliation Log (R1–R7)

Build date: 2026-11-27. **Executed in a Linux sandbox** (Python 3.12.3, pyarrow 26.0.1, pytest 9.2.0) against the uploaded snapshots of `promoliftX` (`promoliftX_1.zip`) and `promolift` (`promolift.zip`). The canonical folder was **not** created at `D:\PromoLiftX_canonical` (I cannot write to your drive); it is delivered as a zip. Nothing was executed on Windows or Python 3.13.

## Step results

| Step | Action | Evidence | Result |
|---|---|---|---|
| **R1** | Hash manifests of both originals | `manifest_promoliftX_original.tsv` (555 files: 57 copyable, 489 Module 04 evidence, 9 raw), `manifest_promolift_original.tsv` (45 files). Caches and `.venv` excluded | Done |
| **R2** | Copy `promoliftX` (excluding raw, `.venv`, bulk evidence, caches) | 57 files copied; each destination re-hashed against its source | 0 mismatches |
| **R3** | Overlay `promolift` | 6 files replaced (each pre-overlay hash equals the original archived in `docs/archive/module05_pre_addendum/`), 26 added, 13 identical shared files skipped | 0 conflicts |
| **R4** | Verify data integrity | `scripts/reconcile/verify_canonical.py --raw-dir <raw>`: 26 checks. Production fact/dim files: SHA-256, size and Parquet row counts equal `module05_metadata.json` (fact 2,595,732; `dim_product` 92,353; `dim_household` 802). Staged and processed hashes equal the original manifest. Staged rows equal fact and product rows. Raw input hashes equal those recorded in the metadata. Raw data and bulk evidence absent from the project | **26/26 PASS** (`data_integrity_verification.json`) |
| **R5** | Environment | No `.venv` created; nothing installed. Tests run with the sandbox's pyarrow/pytest at the pinned versions | `pytest`: **80 passed, 4 subtests, 0 failed** (original 56 unmodified + 17 addendum + 7 canonical) |
| **R6** | Independent value-fidelity re-run | `reports/validation/module05_value_fidelity_canonical_build.{json,md}`: exact `Decimal` comparison of every row of the fact and both dimensions against the raw CSVs | **PASS, 0 mismatches** |
| **R7** | File provenance | `FILE_PROVENANCE.md` (every file's origin and hash; fails on undeclared modification) | 107 files classified (plus `FILE_PROVENANCE.md` itself), 0 undeclared modifications |

## Additional checks requested

| Check | Method | Result |
|---|---|---|
| Both originals untouched | Build compared file size and mtime before/after; at the end all 555 and 45 original files were re-hashed against the manifests | **Unchanged** (0 added, 0 removed, 0 changed) |
| Modules 01–05 intact | Every `src/`, `tests/`, `notebooks/`, `sql/schema` file and all Module 01–05 docs from `promoliftX` are hash-identical to the original (class `promoliftX` in `FILE_PROVENANCE.md`) except the 6 files the addendum replaced and `.gitignore` | Intact |
| Addendum and roadmap integrated | All 26 added files present; 6 replaced files equal the overlay versions (README then edited, declared); addendum tests (17) pass inside the combined suite | Integrated |
| No dependence on external evidence | Code search (no `src`/`scripts`/`tests` reference to `reports/data_cleaning`); full suite run with evidence absent **and** configured | 80 passed both ways |
| External evidence manifest correct | `python -m src.evidence_registry --root <original> --verify-hashes` against the original project's evidence | `AVAILABLE`, 489/489 present, 0 hash mismatches. Unconfigured → `NOT_CONFIGURED`, exit code 2, no exception |
| Hardcoded paths | Scan of all text files (single- and JSON-escaped backslashes) | See below |

### Hardcoded-path findings

| Location | Finding | Disposition |
|---|---|---|
| `src/`, `scripts/`, `sql/`, `pytest.ini`, `requirements.txt` | **None** | Guard test `tests/test_no_machine_specific_paths.py` enforces this |
| `tests/test_module05_addendum.py` | Synthetic Windows paths as inputs to the path normalizer | Intentional fixtures; allowlisted with documented reason |
| `data/processed/module05/*/module05_metadata.json`, `reports/staging/*.json`, `reports/validation/{source,schema}_validation_report.json`, 2 notebook outputs | Absolute `D:\promoliftX\...` paths recorded by past runs | **Immutable historical evidence; not modified.** Verified that no runtime code consumes these stored paths (staging reads only file names, column profiles and status). Normalized sidecar: `reports/data_model/module05/module05_metadata_normalized.json` |
| `docs/archive/module05_pre_addendum/README.md` | Original README (frozen) | Preserved as archived |
| `PROJECT_STATUS.md`, `docs/environment/DEPENDENCY_EVALUATION.md` | Prose mentioning your intended/existing folders | Documentation only |
| `README.md` | One absolute path in a command | **Fixed** (replaced with `'.'`; declared edit) |

## Issues found and handled during the build

1. Plain `pytest` failed collection (10 errors): fixed with an additive `pytest.ini`.
2. The first path-guard run flagged 7 test fixtures: allowlisted that one file with a reason; guard stays strict elsewhere.
3. My first path scan missed JSON-escaped paths; corrected and re-run.

## Not done / not verified

- `D:\PromoLiftX_canonical` not created by me; `.venv` not created; no Windows/Python 3.13 test run.
- Module 01–03 code not re-run (raw data are external; their recorded reports were read).
- Bibliography entries remain unverified.

## Applying this on your machine (PowerShell)

```powershell
# The zip already contains a top-level PromoLiftX_canonical folder, so extract to D:\
Expand-Archive "<path to PromoLiftX_canonical.zip>" -DestinationPath D:\
cd D:\PromoLiftX_canonical
python -m venv .venv                       # new environment; your existing D:\promoliftX\.venv is not used
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m pytest -q    # expect: 80 passed, 4 subtests passed
.\.venv\Scripts\python.exe scripts\reconcile\verify_canonical.py
.\.venv\Scripts\python.exe scripts\reconcile\generate_provenance.py --check
```
Optional: add `--raw-dir "<your raw CSV folder>"` to `verify_canonical.py`, and run `python -m src.evidence_registry --root <D:\promoliftX folder>` after setting nothing else.
