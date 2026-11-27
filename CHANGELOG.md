# Changelog

## [Canonical build] — 2026-11-27

Reconciliation of `promoliftX` (original) and `promolift` (Module 05 addendum + Stage B roadmap) into one canonical project. Both originals were treated as read-only and are unchanged. Full evidence: `docs/provenance/RECONCILIATION_LOG.md`.

### Added (canonical-only, not present in either original)
- `src/evidence_registry.py` and `tests/test_evidence_registry.py`: graceful status reporting for external Module 04 evidence (5 tests).
- `tests/test_no_machine_specific_paths.py`: guard against hardcoded absolute paths in `src`, `tests`, `scripts`, `sql` (2 tests; one documented fixture allowlist).
- `pytest.ini` (`pythonpath = .`): plain `pytest` previously failed collection (10 errors); now both `pytest` and `python -m pytest` work.
- `scripts/reconcile/`: `build_canonical.py` (reproducible R1–R3 build), `verify_canonical.py` (26 data-integrity checks), `generate_provenance.py`.
- `docs/provenance/` (manifests, reconciliation log, file provenance, integrity verification), `docs/external_evidence/`, `docs/environment/DEPENDENCY_EVALUATION.md`, `docs/INDEX.md`, `docs/audit/` (Phase 1 audit), root `CHANGELOG.md` and `PROJECT_STATUS.md`.
- `reports/validation/module05_value_fidelity_canonical_build.{json,md}`: independent fidelity validation re-run during the build (PASS).

### Changed (canonical-only edits to files inherited from the originals; declared in `FILE_PROVENANCE.md`)
- `README.md`: added a status banner; replaced one hardcoded absolute path in the Module 05 run command with `'.'`.
- `.gitignore`: added `/outputs/`, `/reports/data_cleaning/`, `/reports/promoliftx-module04-*/`, `.streamlit/secrets.toml`.

### Inherited from `promolift` overlay (6 files replaced, 26 added)
See `docs/module05_addendum_changelog.md`.

### Not copied (external by design)
`data/raw/`, `.venv/`, `reports/data_cleaning/` (1.68 GB), `reports/promoliftx-module04-w8u9jqf_/` (134 MB). See `docs/external_evidence/MODULE04_EXTERNAL_EVIDENCE.md`.

### Corrected after delivery review
- `docs/provenance/RECONCILIATION_LOG.md`: the Windows extraction command was wrong (it would have created a doubled `PromoLiftX_canonical\PromoLiftX_canonical` folder); corrected to extract to `D:\`. The package was rebuilt and re-verified; any checksum issued before this correction is superseded.
- Recorded owner decisions on profitability (scenario-based only) and storage (Parquet primary, DuckDB optional) in `PROJECT_STATUS.md`.

### Test status
80 passed, 4 subtests passed (Linux sandbox, Python 3.12.3). Previously: 56 (original) → 73 (with addendum). Not yet executed on Windows/Python 3.13.
