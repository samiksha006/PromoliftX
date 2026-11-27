# Module 04 Basket Consistency Investigation

## Status and scope

This design specifies a separate read-only pass over the authorized
`transaction_data.csv`. It does not treat repeated basket or product values as
errors and does not change source data. The pass is gated on a completed
transaction scan manifest and is not authorized to inspect staged Parquet or
any other raw dataset.

## Questions and evidence

The pass will report observed cardinalities and counts for:

- Basket identity `(household_key, BASKET_ID)`: source-line counts, distinct
  nonmissing products, repeated product groups, and extra occurrences of
  products within a basket.
- `BASKET_ID` mappings to household, store, day, and the exact lexical
  `TRANS_TIME` token. Each mapping count is a count of source rows; mapping
  cardinality is the number of distinct observed values.
- `DAY` to `WEEK_NO` and reverse associations, including incomplete pairs.
- Missing values for every source column and exact textual value counts for
  household, basket, product, store, day, week, and time fields.
- `TRANS_TIME` formatting categories based on its original text: missing,
  ASCII digits grouped by string length, or non-digit text.

These are descriptive facts. A basket containing several products is expected
at receipt-line grain. Repeated products, multi-valued mappings, and
day/week associations are investigation signals only; this design does not
define business validity rules or infer calendar semantics.

## Input and provenance gate

The utility accepts the source CSV, the completed transaction scan manifest,
an output directory, a temporary directory, a chunk size, and a hard
`max_temp_bytes`. Before parsing, it validates that:

1. The manifest is valid JSON with `completion_status: "succeeded"`.
2. Its absolute source path matches the requested source and its pre/post
   SHA-256 values match.
3. The current source SHA-256 matches the manifest.
4. The source header exactly matches the documented 12-column order.
5. The output directory does not exist and its parent and temporary directory
   exist.

During CSV parsing the utility hashes raw bytes delivered to the decoder.
After parsing it hashes the source again. All three SHA-256 values must match
the manifest. This detects ordinary persistent changes and binds the parsed
stream to the recorded byte sequence. No OS-enforced read lock is assumed;
non-cooperating concurrent modification followed by restoration remains a
filesystem-level limitation.

## Aggregation architecture

The source is read once with `csv.reader`, strict parsing, `newline=""`, and
all values retained as strings. Empty fields alone become missing (`None`);
tokens such as `NA`, `001`, `1.0`, `0946`, and `946` remain distinct text.
Every row width is checked.

Chunk-local dictionaries aggregate bounded batches. Batched SQLite upserts
retain only counts and distinct relationship tuples, not transaction rows.
Keys use collision-safe length-framed UTF-8 bytes with explicit null/text
markers. No digest is used as equality evidence.

The temporary SQLite database uses rollback journaling, a fixed page size,
bounded cache, and a maximum page count. A conservative budget is partitioned
among the database, worst-case rollback journal, and staged output. Actual
files are measured after each input batch and during output. If the partition
or combined limit is exceeded, the run fails, cleans only its own scratch and
staging paths, and publishes nothing.

## Output files

On success, the utility atomically renames a newly created staging directory
to the requested output path. It writes:

- `basket_summary.csv`: one row for each complete household/basket pair,
  with source-line count, distinct product count, repeated product groups,
  and extra product occurrences.
- `repeated_products.csv`: exact household, basket, and product text with
  occurrence and extra-occurrence counts for repeated products.
- `basket_id_relationships.csv`: one row per nonmissing basket ID, row count,
  distinct household/store/day/time counts, missing association counts, and
  explicit multi-value flags.
- `basket_id_mappings.csv`: every distinct observed basket-ID/dimension/value
  tuple and its row count.
- `day_week_mappings.csv`: every nonmissing lexical day/week pair and count.
- `day_week_consistency.csv`: per-day and per-week distinct association
  counts, incomplete-pair counts, and multi-value flags.
- `field_value_frequencies.csv`: exact lexical counts for the selected
  identifier/context fields.
- `missingness_summary.csv`: missing row count by each source column.
- `trans_time_format_summary.csv`: row and distinct-spelling counts by exact
  time-token format category.
- `basket_scan_metadata.json`: source/run provenance, configuration,
  completed row counts, aggregate totals, output file sizes, runtime, and
  successful status.

Outputs are deterministic: rows are streamed in canonical encoded-key order,
and text values are never numerically coerced. Runtime metadata is expected to
differ between runs; data files should not.

## Complexity, limits, and risks

For `N` source rows, parsing and aggregation are `O(N)` expected time.
Working Python memory is bounded by the current CSV record, one configured
batch (capped internally at 10,000 rows), SQLite's configured cache, and a
small set of output counters. Disk use is `O(U)` for distinct basket,
product, association, day/week, and field-value tuples, plus staged CSV
outputs, where `U` is the number of distinct aggregated tuples.

The number of distinct basket IDs and association tuples is unknown before
execution. Therefore, a `max_temp_bytes` exhaustion is an explicit failed
run, not a reason to truncate counts, relax the budget, or publish partial
findings. The utility reports no primary key and makes no cleaning or
deduplication recommendation by itself.

## Synthetic validation plan

Only generated fixtures may be used. Tests cover multi-product baskets,
repeated products, conflicting basket mappings, day/week many-to-many
associations, null and empty fields, literal `NA`, lexical leading zeros,
different chunk sizes, deterministic outputs, source-hash mismatch/change,
malformed CSV widths, SQLite/write/publication failures, output-directory
no-overwrite, budget exhaustion, cleanup, and source immutability.

No real-data execution is permitted until the utility passes the complete
synthetic suite and the transaction scan manifest is validated.
