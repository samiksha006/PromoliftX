# Module 05 — Completion Report

## Status

# MODULE 05 — COMPLETE

## 1. Module objective

Deliver a reproducible transaction fact and product/household dimension model while preserving the source transaction line grain and avoiding join multiplication.

## 2. Architecture delivered

- `fact_transactions`: one source record per row.
- `dim_product`: natural `PRODUCT_ID` dimension.
- `dim_household`: natural household dimension plus an explicit unknown member.
- No store or date dimension: source descriptions do not support them safely.
- Campaign, coupon, redemption, and causal sources remain separate future extensions.

## 3. Fact result

- Source rows: 2,595,732.
- Fact rows: 2,595,732.
- Technical primary key: `source_row_id`.
- Source row ordinal convention: 1-based data record, header excluded.
- Leading-zero `TRANS_TIME` values remain text.

## 4. Dimension results

- Product: 92,353 source rows and 92,353 distinct `PRODUCT_ID` values.
- Household: 801 source households plus 1 unknown member = 802 dimension rows.
- 1,168,429 fact rows resolve to the unknown household member; 1,427,303 fact rows match demographic households.

## 5. Key decisions

- Natural product and household keys were used; surrogate keys are not justified.
- `household_dim_key` uses the explicit unknown member for unmatched households.
- `source_row_id` is deterministic lineage, not a business transaction ID.
- No basket or full-row aggregation is present in the fact.

## 6. Data types and null policy

- Identifier/time fields are strings.
- `DAY` and `WEEK_NO` are int64 source attributes, not calendar dates.
- Quantity is int64.
- Sales and discount fields are decimal128(38,24).
- Empty CSV fields are null; literal categorical values are preserved.
- Invalid numeric text fails; no silent coercion or imputation occurs.

## 7. Referential integrity

- Unmatched fact-to-product rows: 0.
- Unmatched fact-to-household rows: 0.
- Duplicate fact source IDs: 0.
- Duplicate product IDs: 0.
- Duplicate source household IDs: 0.
- Unknown household members: exactly 1.

## 8. Source fidelity

- Transaction source SHA-256: `3a685c0729cef664d634486189f774518b84f53cde7cbf701a5963238692b476`.
- Product source SHA-256: `7ecbcec41e0f1e5a51b43a359965cc50dc5586a2b900a378b64032750fedc949`.
- Household source SHA-256: `3764c70d5e38b5da1206ab6d60788236d2b2e31ae3168f6382ed5880a0101123`.
- Raw CSV and previously approved staged Parquet files were not modified.

## 9. Synthetic tests

- Module 05 synthetic suite: 7 passed.
- Complete existing plus synthetic pytest suite: 56 passed, 4 subtests passed.
- No test used a full production dataset as fixture.

## 10. Production outputs

Location: `data/processed/module05/20261125T055810Z-5e3b5922/`

| Output | Rows | Size | SHA-256 |
|---|---:|---:|---|
| `fact_transactions.parquet` | 2,595,732 | 23,163,892 | `6f47b4785750d4c4e89dd776f113890df6a2c8e43e65cfb1b4a80309579b099c` |
| `dim_product.parquet` | 92,353 | 1,055,646 | `f1adb43231d0814e799640e8e2f9f9d7d3b9153482a9c48205a62172bde8986d` |
| `dim_household.parquet` | 802 | 7,811 | `e3fcbd1de27e52f0fcfbf3b59a041dd9c3e58a25ed9709d0e7e56bb90f7aec91` |

## 11. SQL examples

Safe examples are in `sql/analytical/module05_examples.sql` for sales, quantity, household activity, basket summaries, product category sales, demographic coverage, and unmatched households.

## 12. Runtime and storage

- Corrected final production build runtime: 70.24 seconds.
- Total output size: 24,225,349 bytes.
- Software: Python 3.13.0, PyArrow 26.0.1, Windows 11.
- Chunk size: 100,000 rows.
- Compression: ZSTD.

## 13. Known limitations

- `source_row_id` is stable only while source file ordering and contents remain unchanged.
- The unknown household member is policy support, not a real household.
- UPC is absent from the observed production product source.
- Store descriptions and a verified calendar mapping are unavailable.
- Sales value is not profit and discount fields are not total promotion cost.
- No causal or campaign effectiveness conclusions are made.

## 14. Downstream readiness

The model supports transaction, basket, product, and household descriptive analytics. Promotion/campaign, coupon redemption, and causal integrations require separate bridge tables and grain investigations.

## 15. Formal status

**MODULE 05 — COMPLETE**

## Addendum

Post-completion corrections and an independent value-fidelity validation are recorded in `docs/module05_addendum_completion_report.md`. The production output `20261125T055810Z-5e3b5922` was not modified.