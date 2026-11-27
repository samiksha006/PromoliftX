# Module 05 — Independent Value-Fidelity Validation Report

**Status: PASS**  
Generated (UTC): 2026-11-27T02:29:20.041150+00:00

## Method

Exact value comparison of every row against raw CSV; Decimal equality for money fields; household_dim_key recomputed independently from hh_demographic.csv.

This report supplements, and does not replace, the pipeline validation recorded in `module05_metadata.json`. File paths are recorded by name only.

## Inputs and outputs (hash-verified unchanged during validation)

| Role | File | Size (bytes) | SHA-256 |
|---|---|---:|---|
| transactions_csv | `transaction_data.csv` | 141,742,346 | `3a685c0729cef664d634486189f774518b84f53cde7cbf701a5963238692b476` |
| product_csv | `product.csv` | 6,429,896 | `7ecbcec41e0f1e5a51b43a359965cc50dc5586a2b900a378b64032750fedc949` |
| household_csv | `hh_demographic.csv` | 43,233 | `3764c70d5e38b5da1206ab6d60788236d2b2e31ae3168f6382ed5880a0101123` |
| fact_parquet | `fact_transactions.parquet` | 23,163,892 | `6f47b4785750d4c4e89dd776f113890df6a2c8e43e65cfb1b4a80309579b099c` |
| dim_product_parquet | `dim_product.parquet` | 1,055,646 | `f1adb43231d0814e799640e8e2f9f9d7d3b9153482a9c48205a62172bde8986d` |
| dim_household_parquet | `dim_household.parquet` | 7,811 | `e3fcbd1de27e52f0fcfbf3b59a041dd9c3e58a25ed9709d0e7e56bb90f7aec91` |

## Results

- Fact rows compared: 2,595,732; mismatches: 0
- `dim_product` rows compared: 92,353; mismatches: 0
- `dim_household` source rows compared: 801 (+1 unknown member); mismatches: 0

## Demographic-record coverage (recomputed independently)

| Group | Fact rows | Distinct `household_key` |
|---|---:|---:|
| With demographic record | 1,427,303 | 801 |
| No demographic record (mapped to `__UNKNOWN__`) | 1,168,429 | 1,699 |

Exact `SALES_VALUE` sums computed from the raw CSV:

- with_demographic_record: 4497716.260000000000009214852
- no_demographic_record: 3559746.820000000000006994404

## Failures

None.
