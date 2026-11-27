# Module 04 Representative Evidence Extractor

## Implementation overview

`src/data/representative_evidence.py` implements the read-only extractor
designed in `module04_representative_row_evidence_design.md`. It accepts a
source CSV, candidate-only scanner output directory, ordered candidate key,
required provenance manifest, and an output path that must not already exist.
It supports the documented transaction key configurations B, C, D, and E,
but does not treat any as a proven primary key.

The implementation is separate from `duplicate_scanner.py`; no existing
scanner code or tests were changed. It reads no Parquet files and never writes
the source CSV.

## Provenance and input validation

Before creating extraction scratch or staging directories, the utility checks:

- The provenance manifest is version 1 and reports `completion_status:
  succeeded`.
- Its source path, source SHA-256, candidate-frequency SHA-256, scanner
  metadata SHA-256, ordered key columns, `candidate_only` execution mode,
  source row count, scanner version, and scan configuration are present and
  consistent.
- The source, frequency CSV, and scanner metadata hashes match the manifest.
- Scanner metadata has valid row counts, `complete_key_rows +
  incomplete_key_rows == row_count`, and the ordered key columns/mode match.
- Candidate frequencies are valid JSON arrays of text values, strictly ordered
  by collision-safe canonical key bytes, have positive counts, and sum to
  `complete_key_rows`. Strict order detects duplicate key records without
  retaining the full frequency file in memory.

The extractor also hashes the candidate-frequency bytes as they are read and
rehashes frequency/metadata/provenance before publication. This detects
ordinary concurrent changes to those inputs.

Automatic key selection filters to frequencies above one and retains only a
bounded top-key heap. Ordering is frequency descending, then canonical key
bytes ascending. An optional JSONL selection manifest has a first-line
`manifest` object containing schema version, ordered `key_columns`,
`provenance_sha256`, and the normalized absolute `frequency_output_dir`;
subsequent lines contain `key` and `reported_row_count`. Each explicit key is
validated against the frequency output and the configured maximum.

## Source processing and evidence semantics

The parser requires the documented 12-column header and validates every CSV
record width. It reads all fields as text, maps empty fields to JSON null, and
does not coerce or trim other values. `TRANS_TIME` and identifiers therefore
retain their original spellings, including leading zeros and literal `NA`.

The source hash is checked three times: before extraction, over exact raw bytes
consumed by the CSV parser, and after parsing. All must match the provenance
hash. The extractor also reconciles the observed source row count and every
selected key's observed count with scanner results.

Candidate and full-row identities are length-framed UTF-8 bytes with distinct
null/text markers. SQLite compares these BLOB values directly; no digest is
used for equality. The SQLite database stores observed selected-key counts
and distinct full-row variants with multiplicity and first logical record
ordinal. It does not collect every source row or every variant in Python
memory.

Full counts and classifications are calculated before applying evidence
export caps. A selected key is `all_rows_identical` if it has exactly one
distinct full-row value and `multiple_full_row_values` otherwise.
Representative limits apply only to distinct variants in stable canonical
key/full-row order. Key selection is by frequency descending then canonical
key bytes ascending; export order is canonical key bytes then canonical
full-row bytes. Summaries report emitted and omitted variants and
occurrences; caps never make counts or classifications partial.

## Output files

Successful runs publish a new output directory containing:

- `selected_keys.jsonl`
- `evidence_records.jsonl`
- `key_evidence_summary.csv`
- `extraction_metadata.json`

The metadata records source and scan paths/hashes, key configuration,
selection rule and selected keys, all limits, source hash checks, reconciled
counts, emitted/omitted evidence totals, file sizes, runtime, and successful
status. It also records that no OS-enforced source read lock was acquired and
the caller must ensure the source remains quiescent. Runtime is intentionally
variable; evidence, selected-key, and summary ordering is deterministic for
the same inputs and configuration.

## Temporary storage and publication

`max_temp_bytes` is mandatory. The implementation uses fixed maximum
reservations of one quarter for the SQLite main database, one half for
rollback journal/sidecars, and one quarter for unpublished staging files.
SQLite uses rollback-journal `DELETE` mode, `synchronous=FULL`, bounded cache,
and `max_page_count`; WAL mode and SQLite disk-backed sort/temp operations
are not used. Runtime checks sum actual owned file lengths after commits and
around staged writes. The staging writer checks byte limits before each write.
SQLite “database or disk is full” errors become explicit
`StorageBudgetError`s.

The fixed reservations are database 25%, rollback journal/sidecars 50%, and
staging 25%. A conservative journal-size upper bound must fit its partition
before processing; otherwise the call fails immediately. SQLite page limits
bound main-database growth, transaction batches are bounded by `chunk_size`,
and actual database, sidecar, and staging lengths are checked after each
commit/write. This is a logical-byte budget, not filesystem block allocation.

An output directory is staged beside its final target so the final rename is
same-filesystem. Existing output paths are rejected. On Windows,
`os.rename` supplies atomic directory publication and fails if a destination
already exists. On Linux, publication uses
`renameat2(RENAME_NOREPLACE)` and fails closed when unavailable. Other
platforms fail closed rather than use a potentially overwriting rename. The
utility removes only its uniquely created scratch and staging directories on
failure; no partial report is published.

The temporary budget covers logical file lengths, not filesystem allocation
overhead or unrelated process usage. If SQLite page/journal limits cannot be
established or an I/O failure occurs, the run aborts and cleans its owned
paths. Source quiescence is still required: pre/during/post hashes detect
ordinary mutation but cannot provide an atomic snapshot against a writer that
changes and restores bytes during the operation.

## Complexity and limitations

For `N` source rows, extraction scans the CSV once for parsing and performs
two additional sequential source hash reads. Candidate-frequency and
metadata/provenance files are validated separately. Runtime is `O(N)` plus
SQLite work for rows matching selected keys. Python memory is bounded by the
CSV parser's current record, the top-key heap/selected-key map capped by
`max_selected_keys`, configured SQLite cache, and a summary row per selected
key. SQLite disk usage grows with selected keys and distinct full-row
variants, subject to the configured database and journal reservations.

The design limitations remain:

- No candidate key is declared valid by frequency evidence.
- Keys with missing components are not in the scanner's complete-key
  frequency output and cannot be selected by this utility.
- Representative caps reduce example coverage, not selected-key count
  accuracy; omitted variant content is not exported.
- Hashes establish byte identity under SHA-256 collision-resistance
  assumptions, not manifest authenticity. Protect provenance and outputs
  through trusted storage/access controls.
- The reader uses a supported no-overwrite atomic rename mechanism. It refuses
  to publish on platforms where that guarantee is unavailable.
- A single exceptionally large CSV field can increase parser memory; the
  utility does not currently have a configurable maximum record-byte limit.

## Synthetic validation

The module-specific synthetic test suite is
`tests/test_representative_evidence.py`. It creates temporary 12-column CSV
files and candidate-only scanner outputs, then constructs matching synthetic
provenance manifests. It does not refer to project datasets or staged files.
The final run passed all 20 tests in 3.645 seconds.
The suite covers exact repeats and variants, all four candidate configurations,
null/literal/lexical values, deterministic selection and ordering, per-key
and global caps with omitted occurrence accounting, explicit-key manifest
validation, hash mismatch/change detection, malformed records, SQLite and
output/publication failures, output collision protection, cleanup, source
immutability, and database/staging budget exhaustion. Since canonical BLOB
bytes are used directly for equality, no digest-based equality is present and
a forced digest-collision test is not applicable.

The current implementation does not have a maximum CSV record-byte setting;
memory use for a single unusually large field is therefore bounded by that
record's size rather than a fixed byte ceiling. Source quiescence is required:
the hash checks do not constitute an OS-level read lock or atomic snapshot.
