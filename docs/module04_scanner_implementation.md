# Module 04 reusable scanner implementation

`src/data/duplicate_scanner.py` provides `scan_csv`, a read-only CSV utility
that returns scalar scan statistics and can optionally publish detailed,
deterministically ordered CSV outputs into a new output directory.

## Algorithms

- **Exact row duplicates:** CSV records are parsed as text; empty fields map
  to null and all other text is preserved. An unambiguous length-prefixed
  canonical encoding includes field count and null positions. Each bounded
  chunk is sorted and written as a temporary run. A bounded-fan-in merge
  compares canonical bytes directly and counts adjacent equal rows. SHA-256
  is only an output label; it is not used to decide equality.
- **Candidate-key frequencies:** Complete key tuples use the same canonical
  encoding and are locally counted per chunk. Batched UPSERTs accumulate
  counts in a temporary SQLite `WITHOUT ROWID` table keyed by canonical BLOB.
  Keys with missing components are excluded from complete-key counts and are
  counted separately by missing-component pattern in another temporary
  SQLite table.
- **Deterministic output:** Duplicate groups are emitted in canonical row
  order; key counts and incomplete-key patterns use canonical BLOB order.
  Files are built in a sibling temporary directory and published by renaming
  the directory only after processing and output generation succeed. The
  destination must not already exist.
- **Cleanup and failures:** SQLite state and sort runs live in a
  `TemporaryDirectory`. Failure propagates as an exception; unfinished run
  files and staged output are removed, and no successful stats object is
  returned.

Optional output files are `duplicate_groups.csv`,
`candidate_key_frequencies.csv`, `incomplete_key_patterns.csv`, and
`scan_metadata.json`. When `output_dir` is omitted, the scanner retains only
scalar results (including the number of observed missing-key patterns) in
memory and does not emit per-key or per-row details.

## Complexity and resource use

For `N` records and bounded chunk size `C`, CSV parsing and key counting are
approximately O(N) expected work, plus SQLite B-tree updates. Chunk-local
maps use O(min(C, distinct keys in the chunk)) entries. The external sort
holds O(C) row encodings for a chunk and uses O(F) merge-head memory and open
streams for merge fan-in `F`; multiple passes bound the number of open runs.
Temporary sort storage is O(total canonical row bytes), and SQLite disk
usage is O(number of distinct complete keys plus missing patterns).
When detailed output is requested, each sort record also carries a JSON row
payload for the duplicate detail file; without detailed output, that payload
is omitted.

`chunk_size`, `merge_fan_in`, `temp_dir`, and encoding are explicit options.
The default scratch area is the platform temporary directory; a supplied
scratch directory must already exist. Callers should ensure it has adequate
free disk space and is outside protected raw/staging locations. Memory also
depends on the longest record and average encoded row size; chunk size is a
row bound, not a byte ceiling.

## Semantics and limitations

- Only empty CSV fields are null by default. Literal strings such as `NA`,
  numeric-looking strings such as `001`, `1`, and `1.0`, and their exact text
  remain distinct. No type inference or numeric normalization occurs.
- Candidate keys containing null components are counted by missing pattern,
  not included in complete-key frequencies. Candidate key names must match
  the CSV header (except a zero-byte CSV, which has no header to validate).
- Exact row equality is exact under this CSV text/null representation; CSV
  quoting syntax itself is not distinguished after parsing.
- The scanner does not choose or validate the business meaning of candidate
  keys, does not scan datasets automatically, and does not create Module 04
  findings. Full-file runtime and required temporary disk must be measured
  and approved before use on real data.
