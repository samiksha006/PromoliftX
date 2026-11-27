# Module 04 scan redesign: duplicate and candidate-key aggregation

**Status date:** 2026-11-23  
**Scope:** Workspace-only investigation and design. No dataset scan, bounded sample,
raw-file write, Parquet write, or scanner implementation was performed for this
document.

## Current investigation status

The reported transaction-key fingerprint sorting failure is **unverified**. Its
traceback was not found in the accessible workspace artifacts or relevant
terminal history. The failed implementation itself cannot be recovered from
the current workspace, so no exact exception or root cause can be stated.

The workspace root has no `.git` entry, and `git status --short --branch`
returned “not a git repository.” Consequently, tracked modifications and
untracked files cannot be distinguished from ordinary workspace files here.
The inventory below describes what is present, not Git change status.

No separate Module 04 scanner script or temporary source script was found in
the project-owned `src`, `tests`, `notebooks`, `reports`, or `docs` locations.
The following artifacts are related but are not the missing failed run:

| Artifact | What is recoverable | Status and limits |
|---|---|---|
| `notebooks/01_data_understanding.ipynb`, optional full duplicate/identifier cell | A chunked scan design uses `pandas.util.hash_pandas_object`, then stores 64-bit fingerprint strings and identifier values in temporary SQLite tables. | The saved cell has `RUN_FULL_DUPLICATE_AND_IDENTIFIER_SCAN = False` and reports that the scan was skipped. It contains no result or traceback for the requested failure. |
| `notebooks/03_relationship_validation.ipynb`, cell 12 (`build_key_counts`) | Streams `PRODUCT_ID`, `STORE_ID`, and `WEEK_NO` as pandas `string` chunks, excludes incomplete keys from complete-key aggregation, groups each chunk, and upserts counts into temporary SQLite tables. It then compares key overlap and multiplicities. | This is a key-overlap routine, not a row-fingerprint sorter. Its saved execution output reports 483,320 overlapping distinct keys and maximum multiplicities of 21 transaction rows and 2 causal rows per complete key. No saved exception appears in the notebook. The results are historical and are not source-hash-verified for this investigation. |
| `reports/promoliftx-module04-w8u9jqf_/` | Contains 384 `.bin` files (about 134,297,705 bytes in total), timestamped 2026-11-23 01:35:47. | No report manifest or readable report document is present in the directory inventory. These opaque fragments are incomplete/unverified and cannot substantiate completed Module 04 findings. |
| `reports/validation/source_validation_report.json` | Passed source discovery for 8 expected files; records SHA-256 values. | Dated 2026-11-22. `row_counting_performed` is false. Recorded hashes were not compared with current raw files, so present-day source identity is unverified. |
| `reports/validation/schema_validation_report.json` | Passed schema validation for 8 files, with no confirmed failures or warnings in the report. | Dated 2026-11-22. It is complete for its recorded validation scope, but current source hashes were not checked. |
| `reports/staging/staging_report.json` | Passed staging for `transaction_data.csv` and `product.csv`; raw integrity is recorded as passed. | Dated 2026-11-22. Covers 2 of 8 sources, not a Module 04 duplicate report. Current raw hashes were not rechecked. |
| `reports/staging/data_fidelity_audit.json` | Passed exact fidelity checks for transaction and product staging. | Dated 2026-11-22. Its approval explicitly covers only those 2 files; the other 6 are outside its scope. |

Focused history checks did not recover an exception traceback. No current
process history was available. No assumption is made that shell history or the
opaque `.bin` artifacts contain a recoverable failure.

## Diagnosis of recoverable aggregation code

The notebook 03 routine is adjacent evidence, not the failed implementation:

1. It reads only the three configured candidate key columns in chunks.
2. It explicitly requests pandas `string` dtype.
3. It counts rows with any missing key component separately and excludes those
   rows from complete-key aggregation.
4. It groups complete keys within each chunk, then adds chunk counts to a
   temporary SQLite table with a composite primary key.
5. It queries overlap and multiplicity summaries from SQLite.

That code does not sort fingerprint values. The pandas group operation uses
`sort=False`; the final SQL ordering is by a relationship label, not a key
component. It therefore does not demonstrate the reported sorting failure.
`dtype='string'` also makes ordinary values strings for that code path, while
its missing-value behavior depends on pandas CSV parsing defaults. The code
does not define a separate policy for literal tokens that pandas may interpret
as missing, nor does the saved output establish how all mixed source
representations should be treated.

The notebook 01 fingerprint path uses a 64-bit pandas row hash as the stored
distinctness key. The saved cell was disabled, so its runtime behavior is
unknown. A hash-only uniqueness key is also a probabilistic duplicate screen:
distinct source rows can theoretically collide. Neither code path nor any
saved output identifies the exact sorting exception.

## Proposed aggregation architecture

Keep the scanner separate from staging. Read source CSVs sequentially and
read-only; do not rewrite raw files or existing Parquet outputs. Pin the
encoding, header, missing-token policy, candidate key definitions, and
canonical serialization in the run configuration and report.

### Input representation and missing values

- Parse source fields as text rather than allowing chunk-dependent numeric
  inference. This preserves lexical distinctions such as `001`, `1`, and
  `1.0`, and avoids Python comparisons between unrelated inferred types.
- Define missingness explicitly. For example, treat an empty CSV field as
  missing while preserving literal strings such as `NA` unless the approved
  data policy says otherwise. Do not inherit parser defaults silently.
- Encode values with an unambiguous canonical format: a distinct null marker
  and length-prefixed UTF-8 bytes for each non-null field. Include field
  boundaries so concatenated values cannot form ambiguous tuples.
- Record incomplete-key row counts and missing-component patterns. Do not
  silently include incomplete keys as ordinary values or drop their counts.
  Exact full-row duplicate detection should retain null positions in its
  canonical row representation.

### Exact full-row duplicate detection

Use an external sort and merge for exactness and bounded memory:

1. Stream a bounded chunk of source rows, including rows with missing values,
   and encode each row using
   the canonical representation above.
2. Sort only that chunk by canonical bytes and write a temporary sorted run.
   The chunk limit bounds in-memory rows; a multi-pass merge with a bounded
   fan-in limits open files and merge memory.
3. Merge runs in canonical byte order. Equal adjacent canonical records are
   exact duplicate rows; count each run and retain its multiplicity.
4. Emit one summary per distinct repeated row, including its count and a
   stable digest for compact reference. The canonical bytes, not the digest,
   determine equality. Do not retain all fingerprints in Python memory.
5. Keep all run files in a dedicated temporary directory outside `data/raw`
   and `data/staged`; clean them only after a validated result is atomically
   finalized.

This design uses bounded RAM and sequential I/O, but temporary storage can
approach the size of the canonicalized input plus sorting/merge overhead.
External sorting is preferred over a single SQLite B-tree for exact full rows
at larger scale because SQLite would index potentially very large row blobs
and perform many index updates. A disk-backed SQLite table keyed by canonical
row bytes is a simpler alternative for the 2.6-million-row transaction file,
but it should be benchmarked and its disk-space use capped before considering
the 36.8-million-row causal file.

### Candidate transaction-key frequency counts

Candidate key definitions must be explicit, reviewed, and separate from
business claims that a key is unique. The notebook 03 comparison uses
`(PRODUCT_ID, STORE_ID, WEEK_NO)` to compare transaction and causal rows; it
does not establish the Module 04 transaction duplicate key. Do not silently
reuse it as one.

For each approved key set:

- Canonicalize components independently, preserving their source text and
  null status. Do not sort raw mixed Python values.
- Count complete keys in each bounded chunk (local aggregation); flush those
  counts in batches to a temporary SQLite table with a composite canonical-key
  primary key and integer count. Use explicit binary collation or a canonical
  BLOB key so collation and type coercion do not vary by machine.
- Keep incomplete-key totals and missing-component patterns in separate
  counters. If a null-inclusive frequency view is needed, produce it as a
  separately labeled result with null markers in the key encoding.
- Read results in an explicit stable order: canonical key bytes for key
  listings, or count descending followed by canonical key bytes for ranked
  listings. Do not rely on incidental group or insertion order.
- If a compact fingerprint is needed for display or joining outputs, compute
  it with a named stable digest (for example SHA-256) from canonical bytes.
  Never treat a digest alone as proof of equality; verify canonical bytes
  within a digest bucket.

Chunk-local aggregation reduces repeated SQLite writes when keys repeat
within a chunk. Its memory is proportional to the bounded chunk's distinct
keys, not the entire file. SQLite stores only distinct keys and accumulated
counts on disk, rather than all input rows. If key cardinality or write time
is too high, sorted canonical-key runs followed by a streaming merge provide
a sequential-I/O alternative at the cost of temporary storage and sort time.

## Memory and runtime considerations

- The recorded transaction CSV size is about 141.7 MB with 2,595,732 rows;
  the causal CSV is about 695.9 MB with roughly 36.8 million rows. These are
  workspace metadata/documented values, not measurements from this
  investigation.
- A 100,000-row chunk is a reasonable initial **test configuration**, not a
  certified memory limit. Actual memory depends on row width, key cardinality,
  canonicalization buffers, and pandas/SQLite overhead.
- Candidate-key aggregation is approximately linear in input rows plus
  on-disk distinct-key updates. Repeated keys improve local aggregation;
  nearly unique keys increase database size and write cost.
- External sorting is bounded in RAM but typically requires temporary disk
  space comparable to canonicalized input and incurs sort/merge I/O. The
  causal file may require substantially more than its CSV size once canonical
  records and temporary runs are included.
- Before any full run, estimate free disk, cap chunk size and merge fan-in,
  record elapsed time and peak process memory, and define a stop condition.
  If the causal-file estimate exceeds available resources, do not start or
  repeat it; use approved key-only aggregation or a properly provisioned
  disk-backed analytical engine instead.

No runtime estimate is asserted from this workspace inspection. The older
notebook 03 output shows a prior key comparison traversed transaction and
causal chunks, but it does not benchmark the proposed exact-row external sort.

## Expected outputs

Each result should be written to a new run-specific report location and
promoted only after validation. A report should include:

- Run ID, UTC start/end, elapsed time, implementation/version/configuration,
  source paths, row counts, input hashes, and completion status.
- For each file: exact full-row duplicate count (extra copies beyond first),
  distinct repeated-row count, and any collision-independent verification
  method used.
- For each approved candidate key: total rows, complete-key rows,
  incomplete-key rows, missing-component pattern counts, distinct complete
  keys, repeated-key count, and deterministic frequency distribution.
- Explicit key component order, null policy, raw-text/type policy, digest
  algorithm (if emitted), and duplicate policy recommendation separate from
  the observed counts.
- Validation results, temporary-storage/memory measurements, and warnings or
  errors. A failed/interrupted run must be marked incomplete and must not
  replace a prior complete report.

## Validation strategy before a full scan

1. Implement only after approval, with pure aggregation helpers testable
   without accessing project datasets.
2. Use deterministic synthetic fixtures, including an empty input; exact
   duplicate and nonduplicate rows; repeated candidate keys; missing
   components; mixed textual forms (`1`, `1.0`, `001`); and different field
   boundaries that could otherwise serialize ambiguously.
3. Compare 10,000-row and 100,000-row fixture results with a simple in-memory
   oracle. These are synthetic tests, not bounded samples from the raw files.
4. Repeat runs and compare canonical output bytes to prove stable sorting and
   deterministic counts. Exercise multiple chunk sizes and merge fan-ins to
   ensure results do not depend on chunk boundaries.
5. Test digest collisions with an injectable test digest or forced collision
   fixture; exact equality must still depend on canonical bytes.
6. Test interruption, disk-full handling, cleanup, and atomic promotion so a
   partial result cannot appear complete.
7. Before a single approved transaction scan, verify the current transaction
   source hash against the recorded baseline while reading that source once,
   and verify any other report intended for reuse against its baseline hash.
   Do not repeat a full scan to recover a missing result.
8. Run the full transaction scan once only after synthetic tests, resource
   estimates, hash checks, and output review pass. Do not run the causal scan
   unless separately approved and adequately provisioned.

## Risks and limitations

- The original traceback and failed Module 04 implementation are unavailable;
  the failure mechanism cannot be diagnosed from present evidence.
- The candidate transaction key for duplicate policy remains a semantic
  decision, not an established fact.
- Treating all CSV values as text preserves lexical values but will not merge
  semantically equivalent numeric spellings. Any normalization must be
  explicit and tested against source semantics.
- Exact duplicate detection serializes complete rows and may require
  substantial temporary disk, especially for causal data. Hash-only counting
  is smaller but cannot provide exact equality without collision verification.
- Existing validation, staging, and notebook reports are historical. The
  report documents indicate successful results within their stated scopes,
  but current source-hash matches have not been verified. Reuse must wait for
  those checks.
- The Module 04 `.bin` fragments lack a report manifest and cannot be treated
  as complete, auditable findings.
- The absence of a Git repository prevents reliable identification of
  workspace changes or untracked artifacts.

**Approval gate:** No scanner implementation or full data scan should proceed
until the user approves the design, missing-value policy, candidate key
definitions, resource limits, and output policy.
