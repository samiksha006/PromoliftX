# Transaction duplicate and relationship scan design

**Status:** Design only. No real-data scan was performed for this document.
Execution requires separate explicit approval after review.

## 1. Dataset overview

Workspace documentation identifies `transaction_data.csv` as a 2,595,732-row,
12-column source of household purchase lines, approximately 141,742,346 bytes.
The documented header is:

1. `household_key`
2. `BASKET_ID`
3. `DAY`
4. `PRODUCT_ID`
5. `QUANTITY`
6. `SALES_VALUE`
7. `STORE_ID`
8. `RETAIL_DISC`
9. `TRANS_TIME`
10. `WEEK_NO`
11. `COUPON_DISC`
12. `COUPON_MATCH_DISC`

The existing staged copy is `data/staged/transaction_data.parquet`. It is not
in scope for this design inspection or any proposed scanner input.

The dataset guide describes each transaction row as essentially a line from a
store receipt, says `BASKET_ID` identifies a purchase occasion, and describes
`household_key`, `PRODUCT_ID`, `STORE_ID`, `DAY`, and `WEEK_NO`. It does not
declare a transaction-line primary key or guarantee uniqueness for the
candidate combinations below.

Existing relationship-validation findings provide context, not proof of
transaction-line uniqueness:

- The earlier notebook reported 2,595,732 transaction rows and no missing
  `household_key` values in that historical run.
- It reported 2,500 distinct transaction households. Demographic coverage is
  partial: 801 household records matched 1,427,303 transaction rows.
- All transaction product IDs matched the product reference in the earlier
  comparison. That establishes observed value coverage for that run, not
  transaction-key uniqueness.
- A prior transaction-to-causal comparison on
  `(PRODUCT_ID, STORE_ID, WEEK_NO)` found repeated keys on both sides and
  warned that a raw join could multiply rows. This triple is an exposure
  comparison key, not an asserted transaction-line key.
- The prior type-profiling notebook inferred `TRANS_TIME` as integer in a
  sample. Independently, the staging decision deliberately stores it as text
  to preserve spellings such as `0946`. The integer sample inference is not
  permission to discard leading zeros.

These are historical documented observations. The approved real-data scan
must revalidate source identity and report its own results.

## 2. Investigation objectives

The investigation should establish, without changing source records:

- How many exact full-row groups and extra copies are present.
- How frequently each candidate key repeats, including maximum multiplicity.
- Whether a repeated candidate key represents identical full rows or rows
  with differing transaction attributes.
- Whether basket identifiers are consistently associated with one household
  and store, and whether a basket contains multiple or repeated products.
- Whether `DAY` and `WEEK_NO` agree with one another under observed data,
  without inventing a calendar-date conversion.
- Whether keys are incomplete and which key components are missing.
- Whether any numeric-looking identifier/time spellings differ lexically.

The output is evidence for later policy decisions. Repetition is not itself a
deduplication instruction or proof of error.

## 3. Candidate-key evaluation

No candidate below is declared valid without evidence. “Test” means measure
observed frequency and inspect representative groups; it does not mean
enforce uniqueness.

| Candidate | What it would identify | Why it may or may not be unique | Business assumptions and risks | Test? |
|---|---|---|---|---|
| **A. Full-row equality across all 12 columns** | Repeated source records whose every parsed field is identical. | Not a business key. Identical rows can be repeated in an extract; conversely, the same purchase item can differ in quantity, discount, amount, time spelling, or other fields. | Assumes exact source-field equality is the relevant definition of a duplicate. Treating every repeated row as disposable could erase meaningful source multiplicity or provenance. | **Yes; primary exact-duplicate check.** Preserve all source rows and report groups plus extra copies. |
| **B. `(household_key, BASKET_ID, PRODUCT_ID)`** | A product occurrence within a household purchase occasion. | May repeat if a product occurs on multiple receipt lines in one basket, if lines are split by price/discount, or if the same item is purchased separately. It could also be unique in the observed file, but that is not documented. | Assumes a basket is uniquely identified by household plus basket ID, and a product occurs at most once in that basket. Repetition is a candidate for inspection, not automatically an error. | **Yes.** Inspect repeated groups against all 12 columns and line-level measures. |
| **C. `(BASKET_ID, PRODUCT_ID, STORE_ID)`** | A product occurrence in a basket at a store, without household context. | Could repeat for the same reasons as B. If basket IDs are not globally unique across households/stores, the omitted household can conflate unrelated baskets; even if IDs are globally unique, the guide does not state a database constraint. | Assumes BASKET_ID scope is global and store/product context defines the line. Do not rely on this until basket-to-household/store consistency is checked. | **Yes, as a diagnostic comparator**, not as a preferred key. |
| **D. `(household_key, BASKET_ID)`** | A household purchase occasion / basket identity. | Expected to repeat across receipt lines because a basket contains multiple products. It should not be evaluated as a transaction-line key. Duplicate pair groups describe basket size/multiplicity, not duplicate purchases. | Assumes household plus basket identifies one purchase occasion. A repeated pair is expected at line grain; a conflict in store/day/time should be investigated. | **Yes, but only for basket grouping and consistency.** Do not label its repeated rows duplicate transaction lines. |
| **E. `(household_key, BASKET_ID, DAY, STORE_ID, TRANS_TIME, PRODUCT_ID)`** | A contextual product occurrence within a household basket and transaction context. | May repeat if the same product is represented on separate lines, or if the selected context is not sufficiently granular. It may suppress inconsistencies that B exposes if values differ in day/store/time, while still not distinguishing lines whose context and product all match. | Assumes each product appears at most once within a basket context and assumes DAY/STORE/TIME are stable basket attributes. This is a stronger context filter, not a documented line identifier. | **Yes, as an exploratory comparator.** Repeated groups require inspection of quantity, value, and discounts. |

Use the stable source record ordinal (file identity plus CSV record number) for
lineage in any later derived output; it is a technical row locator, not a
business key. Do not select a “winner” row by first/last order.

## 4. Relationship and consistency checks

### Exact duplicates and candidate repeats

- Count exact equality across all 12 source fields separately from every
  candidate-key frequency result.
- For candidate keys B, C, and E, report repeated-key group count, extra rows,
  full multiplicity distribution, and bounded representative examples with
  the differing/non-key fields.
- For a repeated candidate key, distinguish groups whose entire 12-field
  records are identical from groups containing different values. Preserve all
  raw rows in either case.
- For candidate D, report basket row counts and product counts as basket
  characteristics, not duplicate counts.

### Basket composition and identity

- Group by `(household_key, BASKET_ID)` to count source lines, distinct
  `PRODUCT_ID` values, and repeated product occurrences. A basket with several
  products is ordinary receipt structure under the documented grain.
- For repeated product-in-basket groups, compare `QUANTITY`, `SALES_VALUE`,
  all discounts, `DAY`, `STORE_ID`, `TRANS_TIME`, and `WEEK_NO`. Do not infer
  that multiple lines for one product are errors.
- Independently check whether one `BASKET_ID` is associated with multiple
  households, stores, days, or transaction-time spellings. Since the guide
  describes BASKET_ID as a purchase occasion but does not state its global
  scope or formal constraint, report conflicts as observed cardinality facts.

### DAY and WEEK_NO

- Count missing values and lexical values for each field.
- Test observed `DAY` → `WEEK_NO` and `WEEK_NO` → `DAY` associations; report
  days assigned to multiple weeks and weeks containing multiple days only as
  observed distributions, not as errors by themselves.
- Check values against documented ranges only when the guide or source
  specification makes the range applicable to this exact file.
- Do not derive calendar dates, week start dates, or an arithmetic
  day-to-week rule without an approved anchor and definition.

### Missing and textual representations

- Count incomplete rows per candidate and by missing-component pattern.
- Parse identifiers and context values as text for frequency keys; preserve
  `001`, `1`, and `1.0` as different source lexemes unless a separate
  approved semantic normalization is later specified.
- Report lexical format/length variants as distinct spellings; never merge
  them silently. If parsing measures as numeric for diagnostics, retain the
  original text alongside that interpretation and do not use numeric
  conversion to form exact keys.
- Treat empty CSV fields as missing according to the scanner's documented
  policy; do not silently broaden that to tokens such as `NA`.

### `TRANS_TIME`

- Preserve the source token as text end-to-end for keying, comparison, and
  output. In particular, `0946` must remain `0946`; do not parse to integer
  `946` or format it back by guessing a width.
- Report the number and examples of distinct lexical formats (for example,
  digit length, blank/missing, and non-digit values) without rewriting them.
- When comparing whether a basket has one time, compare the preserved lexical
  value first. Any later semantic time interpretation requires an approved
  format and time-zone/business rule.

## 5. TRANS_TIME preservation requirements

The existing staging policy intentionally stores `TRANS_TIME` as a string to
preserve leading zeros. The investigation must therefore:

1. Read raw CSV fields as text for all scanner key configurations.
2. Never cast `TRANS_TIME` to integer or float for candidate-key formation.
3. Preserve the exact token in representative rows and reports.
4. Distinguish an empty field from a literal token.
5. Avoid comparisons against staged Parquet contents in this design phase.
6. If a separate validation of the staged schema is approved later, inspect
   metadata only unless content comparison is explicitly authorized.

## 6. Proposed scan configurations

The scanner supports one candidate-key configuration per invocation. Its
approved `candidate_only` mode now allows the candidate runs to aggregate
frequencies and incomplete-key patterns without external-sorting full rows.
The minimum requested configuration set is:

| Run | Candidate key | Purpose | Output directory |
|---|---|---|---|
| A | No candidate key (exact full-row equality) | Establish the exact duplicate baseline once. | `reports/data_cleaning/module04/transaction_exact_duplicates/` |
| B | `household_key + BASKET_ID + PRODUCT_ID` | Candidate product line frequency in a household basket. | `.../transaction_key_household_basket_product/` |
| C | `BASKET_ID + PRODUCT_ID + STORE_ID` | Compare basket/product/store candidate grain. | `.../transaction_key_basket_product_store/` |
| D | `household_key + BASKET_ID` | Basket grouping frequency; interpret repetition as basket line count. | `.../transaction_key_household_basket/` |
| E | `household_key + BASKET_ID + DAY + STORE_ID + TRANS_TIME + PRODUCT_ID` | Context-rich line candidate and comparison. | `.../transaction_key_context_product/` |

Recommended initial scanner configuration for a controlled run is
`chunk_size=50_000`, `merge_fan_in=16`, explicit existing temporary directory
outside `data/raw/` and `data/staged/`, and a distinct new output directory
per invocation. These are starting settings, not measured memory guarantees.
Record exact settings, source hash, UTC start/end, runtime, row totals, and
output file checks for each run. Never overwrite an existing output
directory.

### Scanner mode and pass-count trade-off

The approved execution order is one `full` invocation for run A, followed by
four `candidate_only` invocations for B–E. Only A performs external full-row
sorting and emits exact duplicate groups. Each candidate-only invocation
reads the source once, aggregates its selected key in bounded chunks backed
by SQLite, and omits exact-duplicate statistics and outputs. The independent
candidate invocations still require four source passes and separate SQLite
aggregation work; they do not repeat the expensive exact-row sort.

The basket relationship checks are not proven by these one-key frequency
files. They require a separate bounded, disk-backed pass that records
`BASKET_ID` mappings and basket product counts. The pass is specified in
`module04_basket_consistency_design.md` and must have its own configuration,
provenance, output directory, resource budget, and synthetic tests.

The required basket relationship checks (for example BASKET_ID to household,
store, day, and time cardinality, and distinct/repeated products per basket)
are multi-column association questions. Independent per-key frequency files
do not prove those relationships. Either add an approved bounded-memory
multi-key aggregation mode, or run a separately designed SQLite-backed
relationship pass that stores only needed distinct tuples/counts. This pass
must be included in the eventual pass/time/disk budget and must not silently
be represented as one of the scanner's existing one-key outputs.

An advanced multi-key scanner could read each row once, chunk-aggregate all
selected key and relationship tuples, and perform one exact-row external
sort. It reduces source reads and repeated sorts but increases implementation
complexity, in-chunk state, SQLite write load, and validation surface. It
requires explicit approval and synthetic parity tests; this document does
not modify or authorize changes to scanner code.

## 7. Expected outputs

For each configured candidate key:

- Source row count, complete-key row count, incomplete-key row count, and
  missing-component patterns.
- Distinct key count, repeated-key group count, extra rows beyond first,
  maximum frequency, and a frequency distribution.
- Deterministically ordered key frequencies and bounded top repeated-key
  examples.
- For representative repeats, the exact source values of all 12 columns so
  identical full rows can be distinguished from differing line attributes.

For exact full-row equality:

- Total rows, distinct full rows, exact duplicate groups, extra duplicate
  rows, maximum row multiplicity, and representative complete rows.

For relationship/consistency checks:

- Basket line counts, distinct-product counts, and repeated-product
  frequencies per `(household_key, BASKET_ID)`.
- `BASKET_ID` association counts for household, store, day, and preserved
  `TRANS_TIME`, including examples of any multi-valued mappings.
- Day/week association summaries and values missing from each field.
- Lexical identifier/time variants without normalized merges.

Every artifact should carry source relative path, source SHA-256, run ID,
configuration, runtime, code version, completion status, and explicit limits.
A failed or interrupted run must be marked incomplete and must not be
presented as a completed report.

## 8. Memory, disk, and runtime considerations

- The source is about 141.7 MB and 2.6 million rows according to existing
  workspace documentation. Chunking at 50,000 rows bounds raw row batches,
  but actual memory also depends on row widths, key cardinality, Python
  object overhead, and output payload size.
- External sorting writes canonical full-row runs and merges them with
  bounded fan-in. Temporary storage is proportional to serialized source
  rows and can exceed source size. Detailed duplicate outputs add storage.
- Candidate counts use chunk-local aggregation plus disk-backed SQLite
  tables. Storage grows with distinct keys and relationship tuples; mostly
  unique candidate keys increase B-tree and write cost.
- Candidate-only runs avoid repeating the full-row external sort, but still
  read the source and build their own SQLite key counts. Budget for five CSV
  passes in total (one full and four candidate-only), plus the separate
  basket-consistency and representative-evidence passes.
- Do not estimate runtime from the coupon pilot: coupon is smaller and has
  different cardinality. Use only a separately approved pilot if needed;
  otherwise set a conservative timeout/stop policy before the single planned
  execution.
- Before running, check free space on the actual scratch volume and output
  volume; include expected external-sort runs, database files, and reports
  with a safety margin. Stop before scanning if space is inadequate.

## 9. Risks and limitations

- No candidate key is documented as a transaction-line primary key.
- `BASKET_ID` is documented as a purchase occasion, not necessarily a
  globally unique identifier in every extract.
- A repeated product in a basket may reflect multiple receipt lines or
  transaction details; without business definitions, do not classify it as
  erroneous.
- Exact equality depends on parsed CSV field values and the declared null
  policy; it is not raw-byte equality of quoting/escape syntax.
- Numeric-looking identifiers may have distinct textual forms. Any future
  normalization changes key semantics and needs explicit approval.
- DAY/WEEK_NO semantics and calendar anchors are not sufficiently specified
  to infer date conversions.
- Prior relationship and profiling results are historical; source identity
  must be revalidated before reuse.
- Current scanner calls redundantly sort full rows for each candidate-key
  invocation; the multi-key alternative requires separate approval and tests.
- No transaction scan result, key uniqueness conclusion, or business
  duplicate policy is established by this design.

## 10. Exact pre-scan safety gates

Before any later approved scan:

1. Resolve exactly one `transaction_data.csv` by the workspace's documented
   recursive discovery rule; record its absolute and workspace-relative path.
2. Verify it is a readable regular file and its header exactly matches the
   documented 12-column order. Do not read another raw file to resolve an
   ambiguity.
3. Find the `transaction_data.csv` entry and SHA-256 in the original Module
   01 `source_validation_report.json`; if missing, ambiguous, or mismatched,
   stop before scanning and request baseline clarification.
4. Hash the source with bounded byte reads before scanning. Record size and
   modification time; compare to the baseline. Do not modify the source.
5. Confirm all exact and candidate output directories (including any run ID
   subdirectory) do not already exist. Never overwrite prior output.
6. Confirm the selected temporary and report volumes have enough free space
   for one full external sort, four bounded candidate aggregations, the
   separately budgeted basket pass, and evidence outputs.
7. Do not access staged Parquet files; the CSV is the sole source.
8. Confirm the scanner code/configuration and that candidate invocations use
   the synthetically validated `candidate_only` mode. Do not silently fall
   back to `full` for B–E.
9. After the approved run, hash `transaction_data.csv` again and compare with
   baseline and pre-scan hash. Recheck staged file metadata, all outputs,
   completion status, and temporary cleanup. Do not rerun automatically after
   any failure.

## 11. Recommended execution order

1. Complete all pre-scan safety gates, choose new output and temporary paths,
   and capture source identity in the controlled runner.
2. Run A once as the authoritative exact full-row check.
3. Run B, C, D, and E once each in `candidate_only` mode, sequentially, with
   distinct output directories and provenance manifests.
4. Validate per-run counts and hashes. Stop without rerunning if a scan
   fails.
5. Extract representative records for selected repeated keys under explicit
   evidence and temporary-storage caps.
6. Run the separate synthetic-tested basket consistency utility against the
   same verified source version.
7. Validate outputs, source integrity, and cleanup. Publish findings only
   when every required operation completed and all checks passed.
8. Stop after the transaction investigation. Any subsequent dataset scan
   requires separate review and explicit approval.

## 12. Explicit scan status

**No real-data scan was performed in preparing this design.** No raw
transaction CSV, other raw CSV, or staged Parquet was opened or modified for
this task. No scanner invocation, cleaning, deduplication, or transformation
was performed. Wait for review and explicit approval before any scan.
