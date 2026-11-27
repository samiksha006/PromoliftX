# Module 04 Representative-Row Evidence Extraction Design

## Status and scope

This document designs a separate, read-only evidence extractor for selected
repeated transaction candidate keys. It does not implement the utility and
does not authorize a real-data scan. The design is based on the scanner
interface and the transaction scan design; no transaction CSV, other dataset,
or staged Parquet was read for this work.

The source is expected to have the documented 2,595,732 data rows and these
12 fields, in their original order:

`household_key`, `BASKET_ID`, `DAY`, `PRODUCT_ID`, `QUANTITY`, `SALES_VALUE`,
`STORE_ID`, `RETAIL_DISC`, `TRANS_TIME`, `WEEK_NO`, `COUPON_DISC`,
`COUPON_MATCH_DISC`.

Candidate keys B, C, D, and E remain exploratory. Repetition is evidence to
inspect, not proof of an invalid row or permission to delete one.

## Proposed workflow

1. The caller specifies exactly one candidate-key configuration, with column
   names and order matching the candidate-only scan:
   - B: `household_key`, `BASKET_ID`, `PRODUCT_ID`
   - C: `BASKET_ID`, `PRODUCT_ID`, `STORE_ID`
   - D: `household_key`, `BASKET_ID`
   - E: `household_key`, `BASKET_ID`, `DAY`, `STORE_ID`, `TRANS_TIME`,
     `PRODUCT_ID`
2. Read the corresponding
   `candidate_key_frequencies.csv` and its sibling `scan_metadata.json`.
   Validate the declared key columns and candidate-only execution mode.
   Consider only frequency rows with `row_count > 1`.
3. Select a bounded, deterministic subset of repeated keys. Prefer a
   persisted selection manifest so a reviewer can approve the exact keys
   before extraction. Alternatively, select the top `max_selected_keys` by
   descending frequency, breaking ties by the canonical textual key bytes.
   A bounded heap can select the top keys while streaming the frequency file;
   it does not require holding all distinct keys in memory.
4. Require a validated `scan_provenance.json` linking the source hash to the
   candidate-frequency output and scanner metadata. Do not infer this link
   from the scanner metadata: it does not contain a source hash.
5. Parse the specified CSV in one `csv.reader` pass, in addition to the
   separate before/after hash-only reads described below. Validate the header
   and record widths, and retain every field as text. Convert only empty
   strings to null, matching the duplicate scanner. In particular, retain
   `TRANS_TIME` values such as `"0946"` exactly as read.
6. For rows whose complete candidate key is selected, update disk-backed
   SQLite counts for the key and for each distinct complete 12-field row.
   Save the first source record ordinal and a complete JSON representation
   with each distinct row. The key and full-row equality use collision-free,
   length-framed UTF-8 encodings that distinguish null from text; a hash may
   be emitted as an identifier but is never used as proof of equality.
7. Require the before-extraction, parsing-pass, and post-extraction source
   hashes to match the provenance hash. Compare observed selected-key counts
   with the frequency report and compute exact-row multiplicities within
   each selected key. Only then stream deterministic evidence and summary
   files into a new staging directory. Publish the directory atomically only
   if all checks succeed and the target does not exist.

The source CSV is read but never rewritten. No staged Parquet is an input.

## Function/API design

Recommended separate module: `src/data/representative_evidence.py`. Keep it
independent of `duplicate_scanner.py`; do not change scanner behavior as part
of implementing this design.

```python
extract_representative_rows(
    source_path,
    *,
    frequency_output_dir,
    key_columns,
    output_dir,
    provenance_manifest_path,
    selected_keys_path=None,
    max_selected_keys,
    max_representative_rows_per_key,
    max_total_representative_rows,
    chunk_size,
    temp_dir,
    sqlite_cache_kib,
    max_temp_bytes,
    encoding="utf-8-sig",
) -> EvidenceExtractionStats
```

The exact types and parameter names are implementation decisions. All caps,
including `max_temp_bytes`, must be explicit positive integers; unlimited
extraction must not be the implicit default. `provenance_manifest_path` is
required and must identify the validated manifest in the scan output
directory. `selected_keys_path` is a reviewable manifest of keys chosen from
the frequency output. If omitted, the utility chooses the most frequent
repeated keys under `max_selected_keys` with deterministic tie-breaking.

The API returns scalar statistics and the published output path only after
successful completion. It does not return a success-shaped partial result.
Errors identify the source, candidate configuration, or failed output stage
and propagate to the caller.

## Input and output schemas

### Candidate-frequency input

Read only the scanner outputs and provenance file for the selected
candidate-key run:

- `candidate_key_frequencies.csv`: `key_json`, `row_count`
- `scan_metadata.json`: at minimum `execution_mode`, `key_columns`,
  `row_count`, and the scan configuration
- `scan_provenance.json`: the three file hashes, ordered key columns,
  execution mode, source row count, and successful completion status defined
  in the design-review resolution below

`key_json` is a JSON array of textual key components, e.g.
`["001","0946"]`; empty fields are not present in this file because incomplete
keys are excluded from complete-key frequencies. Accept only valid arrays of
the expected length and textual component types. Reject duplicate selected
keys, non-positive frequencies, malformed JSON, or metadata whose ordered
`key_columns` do not exactly match the requested configuration.

The scanner frequency CSV is ordered by its canonical encoded key, not by
frequency. Top-frequency selection therefore must use a bounded heap with a
stable key-byte tie-breaker, or an explicit persisted manifest; it must not
silently assume the first rows are the most frequent.

### Optional selected-key manifest

Use JSON Lines to avoid delimiter ambiguity:

```json
{"key":["household-17","basket-902","product-001"],"reported_row_count":4}
```

The selection manifest is tied to the ordered `key_columns`, candidate scan
output directory, and `scan_provenance.json` SHA-256 in a small JSON manifest
header or adjacent metadata file. Every manifest key must occur in the
candidate-frequency file with a reported count greater than one. The
extractor must reject a mismatch rather than quietly ignoring or
reinterpreting keys.

### Published output directory

Write at least:

- `selected_keys.jsonl`: selected key values and reported frequencies.
- `evidence_records.jsonl`: one deterministic representative for each
  selected key/full-row value pair that falls within export caps.
- `key_evidence_summary.csv`: counts and classification for every selected
  key, including keys whose representatives were capped.
- `extraction_metadata.json`: source path, source SHA-256, source row count,
  frequency-output path, ordered candidate key, selected keys and reported
  frequencies, provenance-manifest path and hash, the before/during/after
  source hashes, selection rule, all limits and scanner/extractor settings,
  observed counts, output truncation indicators, runtime, and final status.

`evidence_records.jsonl` has one object per emitted distinct full-row value:

```json
{
  "candidate_key": ["household-17", "basket-902", "product-001"],
  "full_row_occurrences": 2,
  "first_source_record_ordinal": 417,
  "fields": {
    "household_key": "household-17",
    "BASKET_ID": "basket-902",
    "DAY": "41",
    "PRODUCT_ID": "product-001",
    "QUANTITY": "1",
    "SALES_VALUE": "3.25",
    "STORE_ID": "store-5",
    "RETAIL_DISC": "0.00",
    "TRANS_TIME": "0946",
    "WEEK_NO": "7",
    "COUPON_DISC": null,
    "COUPON_MATCH_DISC": "0.00"
  }
}
```

The values above are schema examples only, not source findings. `fields`
contains all original header fields in source order; every non-empty field
remains its original string and every empty field is JSON `null`.
`first_source_record_ordinal` is the logical CSV record ordinal (header is
record 1, first data record is 2), not a business key or physical line number.

`key_evidence_summary.csv` should include, per selected key:

- `key_json`
- `reported_row_count`
- `observed_row_count`
- `distinct_full_row_count`
- `exact_duplicate_extra_rows` (sum of `occurrences - 1` for identical
  full-row values)
- `classification`: `all_rows_identical` when there is one distinct full row;
  `multiple_full_row_values` when there are two or more
- `representatives_emitted`
- `representatives_omitted`
- `evidence_truncated`

For a selected repeated key, `all_rows_identical` means all observed rows
within that key have identical values in all 12 fields. A
`multiple_full_row_values` result means the key maps to more than one distinct
full record; it does not by itself establish which differences are meaningful.
If observed counts differ from the candidate-frequency report, fail without
publishing, because the inputs may not refer to the same source version or
configuration.

## Bounded selection and evidence limits

Use explicit limits to prevent an unexpectedly large evidence export:

- `max_selected_keys`: caps the number of repeated groups considered.
- `max_representative_rows_per_key`: caps distinct full-row examples emitted
  for any one key.
- `max_total_representative_rows`: caps total complete examples emitted.
- `max_temp_bytes`: required hard limit for SQLite, its journal files, other
  utility temporary files, and unpublished staged output.

Selection should be deterministic: rank by reported frequency descending,
then by canonical key bytes ascending. Once selected, records are exported in
canonical key-byte order, then by full-row canonical bytes. This makes output
independent of the extractor's `chunk_size`. The first source ordinal is kept
as lineage; it is not used to select a “winner.”

Counts and classification are computed for all rows of every selected key,
even when representative output is capped. The cap therefore reduces example
coverage, not group-count accuracy. The summary and metadata must state exactly
how many examples were omitted. The implementation should fail before
publication if the SQLite/temp-space budget is exceeded; it must not silently
drop variants and claim complete classification.

If even disk-backed complete classification is too costly, lower
`max_selected_keys` or omit an oversized key from the selection manifest and
record that it was not examined. Do not truncate processing for a selected
key and present its partial counts as complete.

## Memory and disk complexity

Let `N` be source rows, `K` the selected repeated keys, `V` the distinct
full-row values among rows matching those keys, and `R` the number of
representatives emitted.

- Source processing time is `O(N)` for one CSV pass, plus candidate-key
  encoding and SQLite operations for matching rows.
- Working Python memory is bounded by the CSV parser's current record,
  `chunk_size`, SQLite page cache, and the bounded top-key heap or selected-key
  lookup. The selected-key lookup itself must be disk-backed if it cannot be
  proven bounded by `max_selected_keys`.
- SQLite space is `O(K + V)` in stored key and distinct-row encodings, row
  counts, and representative payloads. This can be substantial if selected
  keys contain many different full rows; configure and enforce a temporary
  storage budget.
- Published evidence is `O(R)` plus summaries. Output caps bound representative
  volume but do not reduce the work required to count all rows for selected
  keys.

SQLite transactions should batch updates. Use an explicit cache setting and
temporary database outside `data/raw/` and `data/staged/`. Do not create a
persistent database in the project data directory.

## Determinism and exact-row comparison

Encode each field with a type marker for null versus text and a byte length
before its UTF-8 bytes; encode the number and order of fields as well. This
preserves distinctions such as `"001"` versus `"1"`, `"1.0"` versus `"1"`,
and `"0946"` versus `"946"` and avoids ambiguous concatenations.

For selected rows, use the canonical full-row bytes as the SQLite identity,
not only a digest. If a SHA-256 is included in output for convenience, equality
must still be checked using canonical bytes. That makes collision handling
explicit and collision-safe.

The database stores each distinct full row for a selected key, its occurrence
count, and first source ordinal. Deterministic export orders by canonical key
and full-row bytes. No order-dependent “first row wins” cleaning behavior is
introduced.

## Failure handling and publication safety

- Check source readability, output-parent existence, candidate metadata,
  candidate columns, input schemas, expected SHA-256 availability, and target
  nonexistence before processing.
- Create a uniquely named temporary database and an unpublished staging
  directory. Use restrictive, application-owned temporary paths outside raw
  and staged data.
- Validate every CSV row width and fail explicitly on malformed CSV, invalid
  selected keys, SQLite errors, output errors, hash mismatch, or configured
  resource-limit exhaustion.
- After processing, verify the source hash and row counts against the
  candidate-frequency run before generating final status and atomically
  renaming staging to the previously nonexistent target.
- On any error, close SQLite and file handles, remove only the utility's
  uniquely created temporary database/directory and staging directory, and
  propagate the original error. Never remove pre-existing output or unrelated
  temporary paths.
- Do not publish partial findings. An existing output directory is a hard
  error; never overwrite it.

The exact pre-extraction, parsing-pass, and post-extraction hashing procedure
and its guarantees are specified in “Design-review resolution,” section 2
below; that section supersedes this earlier summary.

## Synthetic test plan

Use only generated temporary CSV fixtures; tests must not reference project
datasets, notebooks, staged files, or previous real-data outputs.

1. Verify complete 12-field records are retrieved for explicitly selected
   repeated keys and preserve source text exactly, including `001`, `1`,
   `1.0`, `0946`, and `946`.
2. Verify empty fields become JSON null, while literal strings such as `NA`
   remain text.
3. Include a selected key with identical repeated rows and another selected
   key whose rows differ only in a non-key field; check counts and
   classifications.
4. Verify frequency input selection ignores `row_count == 1`, rejects
   malformed JSON and metadata/key-column mismatches, and selects top keys
   deterministically under ties without loading all keys into memory.
5. Compare outputs from different `chunk_size` values byte-for-byte, including
   selected-key, summary, and evidence ordering.
6. Exercise per-key and total representative caps; verify complete counts,
   explicit truncation flags, and omitted-representative counts remain correct.
7. Inject malformed row widths, source hash mismatch/change, SQLite failure,
   write failure, and atomic-publish failure; verify no output is published
   and only newly created temporary paths are cleaned.
8. Verify an existing output directory is never overwritten.
9. Force equal digests for distinct synthetic full rows if any digest is
   used; verify canonical bytes still distinguish them.
10. Verify the source fixture remains byte-identical after extraction.

## Limitations and unresolved decisions

- The candidate-only scanner's current `scan_metadata.json` does not contain a
  source SHA-256. A trusted hash from the approved scan summary or a separately
  captured run-provenance record is required to prove that the frequency output
  and evidence extraction refer to the same source version.
- The candidate-frequency output contains all complete keys, not only
  repeated keys, and is sorted by encoded key rather than frequency. Selection
  must explicitly filter and rank it as described above.
- The scanner treats empty CSV fields as missing but retains other text. This
  design inherits that behavior; it does not infer numeric types, trim
  whitespace, canonicalize identifiers, or reconcile different textual
  spellings.
- Candidate keys with missing components are excluded from the scanner's
  complete-key frequency CSV. This extractor consequently cannot select them
  as complete keys; a separate, explicitly designed null-key investigation
  would be needed.
- A representative row is evidence for one distinct full-row value, not a
  replacement for all source occurrences. The multiplicity and first source
  ordinal are reported, and no row is selected for deletion.
- Defaults for key-count limits, representative caps, SQLite cache, and
  temporary disk budget require review before implementation and real-data
  use. They should be chosen based on available disk and the desired evidence
  coverage.
- Candidate-key repetition, even when full rows are identical, does not prove
  whether the source duplication was accidental or meaningful.

## Approval boundary

This is a design document only. No extraction utility was implemented, no
real-data scan was run, and no raw or staged data was read or modified.

## Design-review resolution

The following four decisions resolve the review requirements and supersede
any earlier wording in this document that is less specific or inconsistent.

### 1. Source and scan provenance

Use a versioned JSON manifest named `scan_provenance.json` in the completed
candidate-only scan output directory. Its minimum schema is:

```json
{
  "schema_version": 1,
  "completion_status": "succeeded",
  "source_path": "data/raw/transaction_data.csv",
  "source_csv_sha256": "<64 lowercase hexadecimal characters>",
  "candidate_frequency_file": "candidate_key_frequencies.csv",
  "candidate_frequency_sha256": "<64 lowercase hexadecimal characters>",
  "scanner_metadata_file": "scan_metadata.json",
  "scanner_metadata_sha256": "<64 lowercase hexadecimal characters>",
  "key_columns": [
    "household_key",
    "BASKET_ID",
    "PRODUCT_ID"
  ],
  "execution_mode": "candidate_only",
  "source_row_count": 2595732
}
```

The example path, values, and candidate key are illustrative, not claims about
a scan. Store the complete normalized absolute source path in production; the
relative example above keeps the schema readable. Record scanner version and
the full effective scan configuration as additional fields.

Create the manifest in a controlled scan runner, not by guessing values later:

1. Require a new, non-existing final output directory. Compute the source
   SHA-256 before scanning.
2. To bind results to an immutable byte sequence, copy the source to a
   uniquely named temporary snapshot while computing its SHA-256. Require the
   copy hash to match the pre-scan hash. Mark the snapshot read-only and run
   the candidate-only scanner against that snapshot.
3. Require the scanner call to return successfully. Validate that
   `scan_metadata.json` parses, declares `execution_mode` as
   `candidate_only`, has the exact ordered key columns, and reports the
   returned row count. Validate the candidate-frequency CSV header and
   completion/readability. Compute SHA-256 values for the exact bytes of both
   output files.
4. Rehash the original source after the scan. Require it to equal the
snapshot/pre-scan hash. Reconcile metadata `row_count` with the returned
count, candidate-frequency sum with `complete_key_rows`, and
`complete_key_rows + incomplete_key_rows` with `source_row_count`. This
prevents publishing a manifest for mismatched or incomplete outputs and
detects persistent source changes while the scan ran.
5. Write the manifest into the scanner's unpublished output directory using
   a temporary manifest file and atomic file replacement. Mark
   `completion_status` as `succeeded` only after all checks pass. Atomically
   rename that whole directory to its final, previously nonexistent path.
   If any step fails, remove only the runner's snapshot and unpublished
   directory; leave no completed manifest or final output directory.

The extractor must validate the manifest schema and successful completion,
then recompute and compare hashes for the source, candidate-frequency CSV,
and scanner metadata before using the keys. It must also compare the
manifest's ordered key columns and execution mode with the scanner metadata
and requested configuration, and reconcile source row count with metadata.
During extraction, the observed source row count and each selected key's
count must reconcile with the scan outputs before publication. Verify that
the sum of all candidate-frequency counts equals `complete_key_rows` and
that complete plus incomplete key rows equals the source row count.

The three file hashes protect against accidental file substitution or stale
output association. They do not authenticate who created the manifest:
the manifest and outputs must be kept in a trusted, access-controlled
location, and its own hash should be recorded in the approved run summary or
review record. A party able to replace both files and manifest can recompute
all unkeyed hashes.

### 2. Source-integrity hashing during extraction

Use three distinct full-file digest checks, all SHA-256 over raw bytes:

1. **Before extraction:** hash the source file from byte zero to EOF. Require
   this digest to equal `source_csv_sha256` in the validated provenance
   manifest before creating a publishable result.
2. **During CSV parsing:** wrap the binary source stream with a hashing reader
   that updates a digest on every raw byte returned to the text decoder.
   Decode with the declared encoding and `newline=""` for `csv.reader`; do not
   hash re-encoded text, normalized line endings, or parsed field values.
   Consume through EOF, then require this digest to equal the manifest hash.
3. **After extraction:** hash the source file again from byte zero to EOF and
   require this digest to equal both the manifest and parsing-pass digests.

This adds two sequential hash-only reads around the single CSV parsing pass.
Hashing the parsing stream binds the digest to the actual raw bytes delivered
to the CSV decoder, including original line endings and encoding. Requiring all
three digests to match detects ordinary persistent changes before, during, or
after extraction. It does not provide an atomic filesystem snapshot against a
non-cooperating writer that changes bytes while they are being read and then
restores them. The parsing-pass digest detects a mixed byte stream unless it
has the same SHA-256; as with any digest, collision resistance is a practical
assumption, not a mathematical proof. Require source quiescence for the
duration, use a cooperative read lock where the environment supports one, and
abort if the before/during/after digests differ. Record that no OS-enforced
lock was available if that is the case.

### 3. Deterministic representative selection and caps

All ordering uses collision-safe canonical encodings: key bytes use the
ordered textual key components; full-row bytes use all 12 ordered fields
with explicit null/text markers and length framing. Never use a digest alone
as an ordering or equality value.

Apply the limits in this exact order:

1. **Select keys.** Stream the complete frequency CSV, reject malformed or
   duplicate key records, and retain only rows with frequency greater than
   one. Rank eligible keys by reported `row_count` descending, then canonical
   key bytes ascending. Select the first `max_selected_keys`. Persist that
   exact selection and rank in the output metadata. `max_selected_keys` must
   be a positive integer; if fewer eligible keys exist, select all of them.
2. **Count all evidence for selected keys.** Read every source row and update
   SQLite counts for every selected complete key and every distinct full row
   within that key. Do not apply representative caps during source counting.
   Thus observed row counts, distinct-full-row counts, and
   exact-duplicate-extra-row counts remain complete for each selected key.
3. **Order export candidates.** Order selected keys by canonical key bytes
   ascending. Within each key, order distinct full-row variants by canonical
   full-row bytes ascending. This ordering is independent of source chunk
   boundaries and insertion order.
4. **Apply the per-key and total caps.** Iterate in that export order. Emit a
   variant only while both the key has emitted fewer than
   `max_representative_rows_per_key` and the global output has emitted fewer
   than `max_total_representative_rows`. Once either limit prevents an
   otherwise eligible variant, omit it. Both representative caps must be
   positive integers; they are caps on distinct full-row variants, not source
   occurrence counts.
5. For each selected key, compute
   `representatives_omitted = distinct_full_row_count - representatives_emitted`.
   This counts every distinct variant not exported, whether omitted by its
   per-key cap, the global cap, or both; never double-count the overlap.
   Also report source occurrences represented by emitted variants and by
   omitted variants (sum their full-row multiplicities), so the evidence
   coverage loss is explicit. An omitted variant's content is not exported,
   but its count and omission are included in the key summary.

The per-key cap and total cap therefore affect only the number of example
records exported, never the counting/classification pass. For any key with
`V_k` distinct full-row variants, classification remains based on all `V_k`:
one means `all_rows_identical`; greater than one means
`multiple_full_row_values`, even if the representative cap exports only one.
If counting is incomplete, fail the run; do not emit a partial classification.
The same input and configuration yield the same selected keys, emitted
variants, output ordering, and omission counts across chunk sizes and runs.
Lineage ordinals are reported but do not influence cap selection.

### 4. Temporary-storage budget enforcement

`max_temp_bytes` is required and positive. It is the maximum sum of logical
file lengths (`st_size`) for all utility-owned temporary files during the
run, including:

- SQLite main database and any rollback-journal, WAL, SHM, or other SQLite
  sidecar files;
- any temporary selection/extraction files;
- every file in the unpublished output staging directory, including evidence,
  summary, metadata, and the staged provenance copy if present.

The read-only source, candidate-frequency input, scanner metadata input,
pre-existing files, final published directory after atomic rename, and
filesystem allocation/metadata overhead are excluded. Check available
filesystem space separately; `max_temp_bytes` is a logical-byte ceiling, not
a guarantee that the volume has that much free physical space.

Enforce the ceiling with both hard partitions and runtime accounting:

1. Put the SQLite database and its sidecars in a unique scratch directory and
   put unpublished outputs in a unique staging directory on the same
   filesystem as the final output path. Never use WAL mode; use rollback
   journaling and ensure it is removed/checkpointed before publication.
2. Reserve up to one quarter of `max_temp_bytes` for the SQLite main database,
   up to one half for its rollback journal, and the remainder for all staging
   and other temporary files. Configure SQLite `max_page_count` from the main
   database reservation and use bounded transaction batches. The journal
   reservation is deliberately larger than the database reservation to allow
   rollback records and headers. Do not use unbounded SQLite sort/temp
   operations; use indexed ordering or fail if the required query cannot be
   kept within the budget.
3. Before each transaction, ensure its maximum bounded batch and journal
   reservation fit the remaining allocated partitions. After every commit
   and cleanup/checkpoint, enumerate the utility-owned directories and sum
   actual file lengths. Check again before and after each staging-file write
   batch. Use a byte-limited writer for staged outputs that refuses a write
   before it would exceed the staging reservation. Include metadata and
   headers in that byte accounting.
4. SQLite's page limit bounds the main database; transaction batching bounds
   the rollback journal peak; the staging writer bounds output growth. File
   enumeration detects unexpected sidecars or temporary files. Reserve
   journal headroom conservatively and reduce batch size if its worst-case
   journal estimate does not fit. If the configured budget is too small even
   for schema creation or one transaction, fail before processing source rows.
5. If any reservation, per-file limit, or total-file-length check is exceeded,
   stop immediately, roll back the active transaction if possible, close all
   handles, delete only this run's scratch and staging paths, raise an explicit
   storage-budget error, and publish nothing. Never relax the limit, silently
   drop variants, or return partial counts as successful.

The partition allocations are ceilings, not mandatory targets. Unused
capacity in one partition may be reassigned to another only before processing
and only if the resulting database, journal, staging, and total ceilings are
updated consistently. If reliable SQLite/journal byte ceilings cannot be
guaranteed on the target platform, the implementation must refuse to claim a
hard `max_temp_bytes` guarantee and must not proceed under that configuration.
