# Module 05 — Validation Strategy

## Synthetic validation

Synthetic tests use temporary data only and cover:

- Fact row count, original source fields, source-row identifiers, leading-zero text, null handling, decimal values, rebuild determinism, and no-overwrite behavior.
- Product uniqueness, repeated UPC where an optional synthetic UPC column is supplied, leading-zero UPC text, and missing attributes.
- Household uniqueness, missing attributes, and explicit unknown-member behavior.
- Product and household referential integrity and fact-row non-multiplication.

Synthetic tests must pass before production processing.

## Production validation

The pipeline validates:

1. Exact source headers and record widths.
2. Fact row count equals source data-row count.
3. Source SHA-256 before and after processing.
4. Technical source-row IDs are unique and sequential.
5. Product IDs are unique and all fact product IDs match one product row.
6. Household keys are unique and one unknown member exists.
7. Every fact household dimension key resolves to a household dimension row.
8. Output schemas and Parquet metadata row counts.
9. Output SHA-256 and sizes are recorded.
10. Temporary staging is removed and publication is atomic.

## Status classes

- `PASS`: all required checks succeed.
- `WARNING`: descriptive limitation or policy documented; no required correctness failure.
- `FAIL`: required validation failure; output is not published.
- `NOT APPLICABLE`: check cannot apply to observed source schema, such as UPC in production because the observed product source has no UPC column.

No failure may be hidden as a warning.

## Independent review

The implementation and tests are reviewed for source fidelity, key design, output cleanup, no-overwrite behavior, decimal handling, and join multiplication risk. Production metadata, SQL examples, and source/output hashes are included in the completion report.
