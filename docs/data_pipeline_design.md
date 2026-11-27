# PromoLift X Data Pipeline Design

## 1. Purpose and design principles

This document proposes a local, reproducible pipeline for the verified Dunnhumby *The Complete Journey* files. It is a design only: no pipeline code, data transformations, or dependencies are added here.

The design follows five principles:

1. Keep the acquired source files immutable and outside version control.
2. Preserve provenance so every staged or analytical row can be traced to its source.
3. Validate observed schemas and keys before relying on them.
4. Do not silently drop, impute, deduplicate, or join data in ways that change its grain.
5. Process the two largest files in bounded-memory chunks and keep uncertain relationships explicit.

## 2. Evidence from the acquired dataset

The verification report confirms eight non-empty CSVs and a non-empty PDF guide under a nested directory in `data/raw/`. File sizes below are the verified byte counts; row counts are the exact parsed-record counts from the executed profiling work.

| File | Verified size | Exact rows | Observed header |
|---|---:|---:|---|
| `campaign_desc.csv` | 540 B | 30 | `DESCRIPTION`, `CAMPAIGN`, `START_DAY`, `END_DAY` |
| `campaign_table.csv` | 95,874 B | 7,208 | `DESCRIPTION`, `household_key`, `CAMPAIGN` |
| `causal_data.csv` | 695,858,427 B | 36,786,524 | `PRODUCT_ID`, `STORE_ID`, `WEEK_NO`, `display`, `mailer` |
| `coupon.csv` | 2,822,804 B | 124,548 | `COUPON_UPC`, `PRODUCT_ID`, `CAMPAIGN` |
| `coupon_redempt.csv` | 54,108 B | 2,318 | `household_key`, `DAY`, `COUPON_UPC`, `CAMPAIGN` |
| `hh_demographic.csv` | 43,233 B | 801 | `classification_1`, `classification_2`, `classification_3`, `HOMEOWNER_DESC`, `classification_5`, `classification_4`, `KID_CATEGORY_DESC`, `household_key` |
| `product.csv` | 6,429,896 B | 92,353 | `PRODUCT_ID`, `MANUFACTURER`, `DEPARTMENT`, `BRAND`, `COMMODITY_DESC`, `SUB_COMMODITY_DESC`, `CURR_SIZE_OF_PRODUCT` |
| `transaction_data.csv` | 141,742,346 B | 2,595,732 | `household_key`, `BASKET_ID`, `DAY`, `PRODUCT_ID`, `QUANTITY`, `SALES_VALUE`, `STORE_ID`, `RETAIL_DISC`, `TRANS_TIME`, `WEEK_NO`, `COUPON_DISC`, `COUPON_MATCH_DISC` |

SHA-256 hashes were equal before and after the earlier read-only verification, confirming no changes during that check. The report does not include publisher-provided checksums, and the hash set is not documented as a persistent baseline; a production pipeline should create its own run manifest.

**Documentation note:** `README.md` still says no datasets have been added, which conflicts with the verified `data/raw/` inventory documented here. It was not changed as part of this design-only task.

### Confirmed findings that affect the design

- The user guide describes `transaction_data.csv` as purchase lines, `product.csv` as product details, `hh_demographic.csv` as demographic information for only a portion of households, and `campaign_table.csv` as household campaign assignments.
- The guide describes a coupon UPC as unique within a campaign and shows one coupon associated with multiple products. The coupon mapping is not inherently one-to-one.
- The guide documents display and mailer placement codes in `causal_data.csv`. Exposure records alone do not establish causal effects.
- `coupon.csv` has 5,164 exact full-row duplicates (counted beyond the first copy) in the executed coupon investigation. These rows have not been removed. Repeated coupon and product values are not automatically errors.
- In the relationship notebook, all 2,595,732 transaction rows found a product ID in the product table; 14 product-table IDs did not appear in transactions.
- The demographic table covers 801 distinct households. These matched 801 of 2,500 distinct transaction households and 1,427,303 transaction rows (about 54.99%); partial coverage is expected to be treated as partial, not as a failed transaction join.
- The observed campaign values in `campaign_desc.csv` and `campaign_table.csv` matched in both directions. The household-campaign combination did not repeat in the observed campaign table; this is an observed property, not a publisher-enforced constraint.
- The coupon redemption rows matched observed coupon UPC/campaign combinations in the comparison. That value overlap does not prove a database constraint or a valid purchase-to-redemption join.
- The candidate `PRODUCT_ID` + `STORE_ID` + `WEEK_NO` comparison between `causal_data.csv` and transactions found 483,320 distinct overlapping keys. They covered 563,774 transaction rows (about 21.72%) and 483,935 causal-data rows (about 1.32%). Key multiplicities occurred on both sides, so joining the raw files at that grain can multiply rows.
- The 01 notebook uses chunked scans for exact row counts and optional full-file checks disabled by default. The 03 notebook uses chunked scans and a temporary SQLite key-count store for the large relationship comparison. Neither notebook creates a persistent joined analytical dataset.

## 3. Layered architecture

### Raw layer: immutable source of truth

**Location:** `data/raw/` (existing nested archive layout is retained).

**Rules and controls:**

- Treat all eight original CSVs and the supplied user guide as read-only. The pipeline must never write transformed output into this directory.
- Discover the files recursively rather than hard-coding the archive's nested folder depth. Resolve expected inputs by exact filename and require exactly one match per required CSV; report missing or ambiguous matches as errors.
- At the start of each run, record relative path, byte size, SHA-256, observed header, and file modification time in a run manifest. Hash the bytes in a streaming manner.
- Recompute or verify hashes before processing and after processing. A mismatch within a run stops the pipeline and is reported; it must not be repaired by rewriting raw files.
- Keep the raw-data `.gitignore` protection. Check repository status before any future commit; `.gitignore` does not protect data that is already tracked or explicitly force-added.
- Preserve acquisition provenance and applicable data-use restrictions. Do not publish raw records or derived household-level data without checking the dataset terms.

The acquisition verification's matching hashes document one earlier inspection session, not a permanent source checksum. A future manifest becomes the reproducibility record for each pipeline run.

### Staging layer: validated, traceable source-shaped data

**Purpose:** Parse source rows safely and attach validation/provenance without yet making analytical assumptions.

**Proposed conventions:**

- Preserve original source column spelling and casing. Do not rename columns during initial ingestion; any canonical naming belongs in a documented later transformation.
- Preserve source row order and add technical provenance such as a `source_file_id` linked to the run manifest and a one-based `source_record_number` (CSV record ordinal, not physical text line). These are lineage fields, not business keys; keep the SHA-256 once in the manifest rather than repeating it on every large-file row.
- Validate the exact observed header for each file against a version-controlled schema definition. Unexpected column order, missing/extra columns, malformed records, decoding failures, or parse errors should be reported explicitly. A changed header requires review rather than automatic acceptance.
- Use explicit parse types after inspecting representative values. Proposed defaults: identifiers as strings (especially `COUPON_UPC`, to preserve identifier formatting), categorical descriptions as strings, counts/indices as nullable integers, and monetary values as numeric decimals where supported. These are implementation choices to validate against the actual files; do not infer a column's business meaning from its type alone.
- Do not turn `DAY` or `WEEK_NO` into calendar dates without a verified date anchor and documented conversion rule. Keep campaign day fields distinct from calendar dates.
- Convert blank or whitespace-only fields to null in the staged representation, while preserving the original raw bytes. Do not impute values or translate documented codes into nulls. For example, guide-defined “not on” display/mailer values must remain explicit codes.
- Retain rows with parseable and unparseable values in separate, traceable outcomes only if the chosen parser supports safe quarantine. Record rejected row counts, reasons, and source row numbers; never silently skip bad lines.
- Record full-row duplicate indicators and key-frequency summaries. Do not deduplicate automatically.

**Duplicate policy:** Exact duplicate source rows are quality findings, not permission to delete rows. The confirmed `coupon.csv` duplicates must be retained in the raw and initial staging record. A later curated mapping may collapse exact copies only after an explicit, documented decision and with a report of source copies and affected mappings. Repeated identifiers with differing attributes must be investigated, not resolved by “keep first.”

### Analytical layer: purpose-specific tables

The tables below are proposed outputs, not files that currently exist. Keep source-shaped staging separate from analytical products. Store each table at its declared grain and retain lineage to source rows or source row groups.

| Proposed table | Proposed grain | Candidate key / relationship | Guardrail |
|---|---|---|---|
| `fact_transaction_line` | One source receipt/purchase line from `transaction_data.csv`. | No natural row key is documented. Use a technical source-row identifier such as `(source_file_id, source_record_number)` for lineage; do not claim it is a business key. `BASKET_ID` identifies a purchase occasion, not necessarily a unique line. | Preserve source rows and line-level discounts. Do not aggregate to basket or household without a separate, named transformation and reconciliation. |
| `dim_product` | One product record per `PRODUCT_ID`, if uniqueness and attribute consistency are validated. | `PRODUCT_ID` is documented as identifying a product. | Fail or quarantine conflicting duplicate product records; do not arbitrarily select one. Unused product IDs are allowed and were observed. |
| `dim_household_demographic` | One demographic record per household represented in `hh_demographic.csv`, if its household key is unique. | `household_key` identifies households. | This is a partial-coverage dimension. A missing dimension match is not grounds to drop a transaction or invent attributes. |
| `bridge_household_campaign` | One observed household-to-campaign assignment per source row. | Candidate `(household_key, CAMPAIGN)` assignment; the guide describes campaigns received per household and the observed table has no repeated pair. | Keep campaign assignments separate from transaction lines. Validate duplicate pairs before enforcing uniqueness. |
| `dim_campaign` | One campaign description per `CAMPAIGN`, if unique. | `CAMPAIGN` candidate identifier, connected to assignment records. | Check duplicate campaign descriptions and assignment coverage. The observed campaign values matched, but no formal constraint is documented. |
| `bridge_coupon_product_campaign` | One source mapping row linking a coupon UPC and campaign to a redeemable product. | Candidate mapping identity `(CAMPAIGN, COUPON_UPC, PRODUCT_ID)`; the guide supports multiple products per coupon. | Retain duplicate source rows and flag them by default. Any curated distinct mapping must have an explicit deduplication rule and lineage. |
| `fact_coupon_redemption` | One coupon-redemption record from `coupon_redempt.csv`. | No unique business key is documented. Use source-row lineage; `(household_key, DAY, COUPON_UPC, CAMPAIGN)` is a candidate for investigation, not an asserted key. | Keep separate from product purchase lines unless a supported transaction-level relationship is established. |
| `fact_promotion_exposure_source` | One source row from `causal_data.csv`, preserving `PRODUCT_ID`, `STORE_ID`, `WEEK_NO`, `display`, and `mailer`. | No unique source business key is documented. The triple `(PRODUCT_ID, STORE_ID, WEEK_NO)` is a candidate comparison key, not a demonstrated unique key. | Preserve repeated triples and their placement codes. Do not join the raw exposure rows directly to transaction lines. |
| `agg_promotion_exposure_product_store_week` (optional derived table) | One validated product/store/week group after exposure-code consistency and aggregation rules are agreed. | Candidate `(PRODUCT_ID, STORE_ID, WEEK_NO)` key. | Only produce after duplicate/multiplicity and conflicting-code analysis. Define what multiple exposure rows mean; do not use an undocumented “max,” “first,” or arbitrary reduction. |

**Join safety and row multiplication:**

- Transaction lines to `dim_product` can be a many-to-one left join only after `dim_product.PRODUCT_ID` is unique. Use a cardinality assertion (for example, Pandas merge validation) and reconcile transaction row counts before and after.
- Transaction lines to `dim_household_demographic` can be a many-to-one left join only after one demographic row per household is verified. Preserve unmatched transactions and report partial coverage.
- `bridge_household_campaign` to `dim_campaign` can be a many-to-one join only after campaign description uniqueness is verified. Do not join campaign assignments directly into the transaction fact by household without an explicit analysis grain; a household with multiple campaigns would multiply transactions.
- Coupon mappings are naturally one coupon/campaign to potentially many products. A redemption record may match multiple product mappings; joining redemptions to the coupon-product bridge on coupon and campaign alone can repeat the redemption for each eligible product. Keep them separate unless the intended question and resulting grain are explicit.
- Do not perform a direct raw `causal_data`–transaction join on product/store/week. The executed comparison found multiplicities on both sides. A one-row-per-key exposure summary with conflict handling is a prerequisite for any line-level enrichment, and descriptive association still does not establish a causal effect.

## 4. Processing strategy

### Memory-efficient execution

- Use a small-file path for `campaign_desc.csv`, `campaign_table.csv`, `coupon.csv`, `coupon_redempt.csv`, `hh_demographic.csv`, and `product.csv`, subject to measured memory use.
- Stream `transaction_data.csv` and especially `causal_data.csv` in configurable chunks. Avoid full-file `read_csv` calls and avoid materializing large key sets in Python memory.
- Start with a header/schema pass and exact row-count scan, then process required columns only for each validation or transformation.
- For large relationship or duplicate checks, use chunked hashes and/or a local disk-backed engine (DuckDB or SQLite) with explicit indexes/temporary storage. Clean only pipeline-owned temporary files after closing handles; never place temporary files under `data/raw/`.
- Write staged and analytical outputs incrementally to a temporary output location, validate them, then atomically promote the completed run. A failed run must not appear as a successful output.
- Prefer compressed columnar Parquet for repeatable local analytical outputs once dependencies and types are selected; preserve original CSVs unchanged. PostgreSQL loading is a later storage decision, not a prerequisite for the first local pipeline.

### Reproducibility and observability

Each run should capture:

- run ID, start/end time, status, code revision if available, Python and library versions, configuration/schema version, and input file manifests;
- per-file observed headers, exact parsed row counts, parse/reject counts, and byte/hash checks;
- output paths, formats, row counts, schemas, partition information, and validation results;
- structured progress and error logs, with file and chunk context; avoid logging full household-level records or sensitive row contents.

Given the project's Windows-first workspace and no existing Git repository, do not make Git commit hashes or Linux-specific paths mandatory. They can be added when those environments exist. Output data should be deterministic for the same source hashes, schema/configuration, and code version; run timestamps belong in the manifest, not in every data row.

## 5. Data quality and pipeline gates

| Check | Scope and expected behavior |
|---|---|
| Input inventory | Require the eight expected CSVs and one guide to be locatable. Missing or duplicate filename matches fail the run with actionable messages. |
| Integrity | Record streaming SHA-256 and byte size. If bytes change during processing, stop and do not publish outputs. |
| Header/schema | Compare exact original header names and expected column counts from the verification report. Validate parseability and unexpected columns; require review for schema drift. |
| Row-count reconciliation | Record source and staged parsed rows per file. With no filtering in the initial pipeline, staged accepted plus explicitly rejected rows must equal parsed source rows. Explain CSV parser/header conventions when comparing to prior exact counts. |
| Null and parse checks | Report null counts/percentages by column and file, plus invalid parse counts. Do not impute or drop. Set required/non-null expectations only after domain rules are approved. |
| Duplicate checks | Separate full-row duplicates, repeated candidate keys, and conflicting duplicate keys. Exact coupon duplicates are expected to be reported; they do not automatically fail or get removed. |
| Dimension key integrity | Check candidate uniqueness for product ID, demographic household key, campaign ID, campaign-household pairs, and coupon mapping keys. Treat each as a validation result, not a fact assumed by its name. |
| Referential integrity | Report both-side unmatched keys for candidate joins. Product coverage is complete for observed transaction IDs, with 14 product IDs unused by transactions. Demographic household matching is partial by design. |
| Join cardinality | Before each join, assert uniqueness on the intended one-side and expected many-to-one/one-to-one relationship. Reconcile pre/post row counts and key counts. Reject unintended row multiplication. |
| Exposure-key checks | For `causal_data.csv`, count total rows, distinct product/store/week keys, repeated keys, and distinct display/mailer code combinations per key. Do not create a collapsed table until code conflicts are understood. |
| Promotion/coupon semantics | Retain documented zero/exposure codes and coupon-to-many-product mappings. Check unknown codes against the guide and report rather than silently remapping. |
| Output checks | Verify output schema, row count, null/key checks, and lineage before atomic promotion. A pipeline stage with failed required checks must not mark the run successful. |

No expected row-removal count, imputation rule, or universal key uniqueness is set by this design. Those would require explicit domain decisions.

## 6. Proposed `src/` layout

This is a suggested module layout only; none of these implementation files are created yet.

```text
src/
└── promoliftx/
    ├── __init__.py
    ├── config.py                 # Project paths, run options, chunk sizes
    ├── logging_config.py         # Consistent structured logging
    ├── schemas/
    │   └── dataset_schemas.py    # Expected headers and logical type rules
    ├── ingestion/
    │   ├── discovery.py          # Recursive source discovery and ambiguity checks
    │   ├── integrity.py          # File sizes and streaming SHA-256 manifests
    │   └── readers.py            # CSV parsing and chunk iteration
    ├── staging/
    │   ├── validation.py         # Schema, parse, null, and row-count checks
    │   └── provenance.py         # Source hash and source-row lineage
    ├── quality/
    │   ├── duplicates.py         # Exact and candidate-key duplicate reports
    │   ├── relationships.py      # Coverage and cardinality checks
    │   └── reports.py            # Machine-readable and human-readable run results
    ├── transforms/
    │   ├── transactions.py       # Transaction-line output
    │   ├── dimensions.py         # Product, household, and campaign dimensions
    │   ├── coupons.py            # Coupon mappings and redemptions
    │   └── exposures.py          # Exposure source table and validated summaries
    └── pipeline/
        └── run.py                # Ordered stages, run manifest, atomic publication
```

Tests should mirror the module boundaries under the existing `tests/` directory, using small synthetic fixtures for parsing and cardinality behavior rather than copying the raw dataset into tests.

## 7. Pandas and DuckDB: choices for later implementation

| Option | Benefits for PromoLift X | Tradeoffs |
|---|---|---|
| Pandas only | Already used in the notebooks; beginner-friendly; strong for small reference tables and straightforward chunk-by-chunk transformations; no new query engine to learn. | Chunked joins and global uniqueness checks need careful state management. Large distinct-key sets can exceed memory. Repeated passes over large CSVs are expensive, and external-memory operations require custom code or temporary SQLite workflows. |
| Pandas plus DuckDB | DuckDB can query CSV/Parquet directly, push down selected columns and filters, perform disk-backed aggregation/joins, and write Parquet. It can simplify exact key counts and candidate relationship analysis for the 36.8-million-row exposure file and 2.6-million-row transaction file. | Adds a dependency and SQL concepts; query plans and temporary disk use still need monitoring. A query that returns a huge result can still exhaust memory. Type inference and CSV parsing must be explicit, and it does not resolve uncertain business semantics or safe join grain automatically. |

**Recommendation:** begin with Pandas for source discovery, hashing, schema checks, and small tables, but adopt DuckDB for large-file aggregation and disk-backed relationship checks before building the full analytical layer. Keep the same checks and output contracts independent of the engine where practical. Do not install DuckDB or any package as part of this design task; decide in implementation after a small benchmark using the existing files and available storage.

Parquet is a proposed processed-data format, not a replacement for raw CSVs. Its writer dependency and compatibility should be selected with the engine; it is not assumed to be installed.

## 8. Open decisions before analytical outputs

1. Approve an exact-duplicate policy for `coupon.csv`: retain all source mappings, or produce a separate distinct mapping table with duplicate counts and lineage. Default for the first pipeline is retain and flag.
2. Determine whether candidate dimension and bridge keys are unique and whether repeated values conflict before enforcing uniqueness.
3. Define how multiple exposure rows or display/mailer codes for one product/store/week are represented. Do not aggregate until there is an agreed rule.
4. Decide processed output format and storage budget. Parquet is recommended; PostgreSQL is a later phase.
5. Choose the CSV parsing engine/type contract based on a benchmark and validate exact row counts against the prior executed notebook.
6. Confirm retention, sharing, and publication permissions for raw and derived household-level data.

## 9. Beginner-friendly overview and first implementation module

Think of the pipeline as a careful assembly line. The **raw layer** is the sealed package as received. The **staging layer** opens each file in a controlled way, checks its shape and records where every row came from, but does not “fix” values silently. The **analytical layer** creates clearly defined tables only after their row-level meaning and joins have been checked. Quality gates stop the line when an input changes or a join unexpectedly creates extra rows.

The first module to implement should be **source discovery and integrity** (`src/promoliftx/ingestion/discovery.py` and `integrity.py`, or a single small ingestion module initially). It should recursively locate the eight expected CSVs, reject missing/ambiguous matches, compute streaming hashes and file sizes, capture the observed headers, and write a run manifest without modifying raw files. This is the safest foundation: every later stage needs to know exactly which source files it processed.
