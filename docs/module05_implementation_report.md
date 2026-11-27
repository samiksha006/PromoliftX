# Module 05 — Implementation Report

## Implemented components

- `src/data/module05/fact_builder.py`: bounded-memory raw CSV fact builder, exact decimal conversion, deterministic source-row ID, atomic file publication.
- `src/data/module05/dimension_builder.py`: natural-key product and household dimensions with explicit unknown household member.
- `src/data/module05/model_validator.py`: row reconciliation, key uniqueness, referential checks, schema checks, and source/output hashes.
- `src/data/module05/model_pipeline.py`: dependency ordering, staging, no-overwrite publication, metadata, cleanup, and rebuild determinism.
- `tests/test_module05_fact_builder.py`: fact fidelity and rebuild tests.
- `tests/test_module05_dimension_builder.py`: product and household dimension tests.
- `tests/test_module05_model_pipeline.py`: synthetic end-to-end integration test.
- `sql/schema/create_module05_schema.sql`: reference relational DDL.
- `sql/analytical/module05_examples.sql`: seven safe analytical examples.

## Key implementation decisions

- Natural keys are retained; no surrogate product or household keys were introduced because they add no demonstrated benefit.
- The fact retains all 12 original transaction fields plus `source_row_id` and `household_dim_key`.
- Source identifiers and `TRANS_TIME` remain text.
- `DAY` and `WEEK_NO` remain source integer attributes.
- Monetary and discount fields use decimal128(38,24) rather than binary double types.
- The unknown household key is `__UNKNOWN__` and has null demographic attributes.
- Store and date dimensions are omitted due to unsupported business descriptions/calendar semantics.

## Synthetic test result

The synthetic Module 05 suite passed 7 tests. The full project suite passed 56 tests and 4 subtests.

## Production implementation result

The corrected final run is `20261125T055810Z-5e3b5922`. It contains:

- Fact: 2,595,732 rows, 23,163,892 bytes, SHA-256 `6f47b4785750d4c4e89dd776f113890df6a2c8e43e65cfb1b4a80309579b099c`.
- Product dimension: 92,353 rows, 1,055,646 bytes, SHA-256 `f1adb43231d0814e799640e8e2f9f9d7d3b9153482a9c48205a62172bde8986d`.
- Household dimension: 802 rows, 7,811 bytes, SHA-256 `e3fcbd1de27e52f0fcfbf3b59a041dd9c3e58a25ed9709d0e7e56bb90f7aec91`.

The final rerun reproduced the exact output hashes and sizes of the preceding production-shaped run. Superseded staging/run artifacts were removed; no staging temporary directories remain.
