# Module 04 Scanner: Candidate-Only Mode

## Original limitation

The scanner's default execution sorts canonicalized full rows into external
runs to calculate exact duplicate statistics. When only candidate-key
frequencies are needed, that full-row sort and its temporary run files add
avoidable disk I/O and runtime.

## New execution mode

`scan_csv` accepts the keyword-only option
`execution_mode="candidate_only"`. The default remains `"full"` and preserves
the existing exact-row and candidate-key behavior. Candidate-only mode requires
at least one `key_columns` value and rejects unsupported mode names.

Candidate-only mode still reads each CSV row once and calculates row count,
complete-key frequencies, and incomplete-key patterns. It uses the existing
chunk-local dictionaries and batched SQLite UPSERTs. It does not canonicalize
full rows, create or merge full-row sort runs, or calculate exact-duplicate
statistics. The corresponding exact-row fields in the returned stats and
metadata are `null`/`None`, not zero. When an output directory is requested,
the mode writes candidate frequencies, incomplete-key patterns, and metadata;
it deliberately omits `duplicate_groups.csv`.

The metadata records the execution mode, chunk size, merge fan-in, encoding,
candidate columns, whether full-row sorting was performed, row counts, and
key-aggregation statistics. Output staging, no-overwrite behavior, atomic
publication, and temporary-directory cleanup continue to apply.

## Output and compatibility

The public API remains backward-compatible because the new option is
keyword-only and defaults to `"full"`. Existing callers need no changes.
Full mode still creates exact duplicate outputs and computes their statistics,
including when candidate keys are also configured. Candidate-only output
frequencies were tested byte-for-byte against full-mode candidate outputs on
the same synthetic fixture.

Candidate values remain textual: empty CSV fields are null, while values such
as `001`, `1`, `1.0`, `0946`, and `946` remain distinct. No type coercion or
business-level normalization is applied.

## Complexity, disk, and memory

Both modes read `N` records. Candidate-only mode removes the full-row external
sort cost, whose run generation and merge require approximately
`O(N log N)` sorting work and temporary storage proportional to serialized
input rows. Candidate-only aggregation uses chunk-bounded in-memory maps and
SQLite-backed counts; its working memory is bounded by the configured chunk
size, while SQLite storage grows with the number and serialized size of
distinct complete keys and missing-key patterns. Database updates are batched.
SQLite still incurs disk I/O and aggregation cost, so candidate-only mode is
not constant-disk or guaranteed to be faster for every input.

No performance benchmark was run. The expected reduction in temporary sort
storage and sorting work follows from skipping those operations and was
verified functionally, not measured.

## Synthetic validation

The complete scanner test suite passed: 15 tests, 0 failures, in 2.234 seconds
on the local synthetic fixtures. New coverage verifies candidate output parity,
skipped sort helpers, unavailable exact-duplicate statistics, omitted
duplicate-group output, incomplete-key reporting, lexical preservation,
determinism across chunk sizes, repeated SQLite batch aggregation, cleanup
after a publication failure, and invalid mode configurations. Existing
full-mode, collision, sorting, and error-cleanup tests also passed.

No real dataset or staged Parquet file was read or modified, and no package was
installed.

## Limitations

- Candidate-only mode cannot answer exact full-row duplicate questions; use
  full mode for that purpose.
- SQLite disk use remains dependent on distinct-key cardinality and available
  temporary storage.
- CSV parser behavior, empty-field null semantics, and source encoding remain
  the scanner's existing rules; this feature does not infer schema types.
- Candidate-key repetition is descriptive frequency data, not proof of an
  invalid duplicate or business-rule violation.
