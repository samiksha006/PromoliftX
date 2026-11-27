# Module 05 — Numeric Representation: staged `double` vs processed `decimal(38,24)`

## 1. Facts (verified)

| Layer | `SALES_VALUE`, `RETAIL_DISC`, `COUPON_DISC`, `COUPON_MATCH_DISC` | Integers |
|---|---|---|
| Staged (`data/staged/transaction_data.parquet`) | `double` (IEEE-754 binary64) | `int64` |
| Processed (`fact_transactions.parquet`) | `decimal128(38, 24)` | `int64` |

- Processed values equal the raw CSV text **exactly** (`Decimal` equality on all 2,595,732 rows × 4 money columns; see `reports/validation/module05_value_fidelity_report.md`).
- Most source values have ≤2 decimal places. 29 `SALES_VALUE` and 34 `RETAIL_DISC` values have more (up to 23 and 24 places), because the source stores some values in scientific notation, e.g. `5.551115E-17` (effectively float rounding residue). Scale 24 is the smallest that represents the longest of them exactly; this explains the chosen precision. `COUPON_DISC` and `COUPON_MATCH_DISC` never exceed 2 places.
- Staged `double` values were produced by float parsing of the same text, so they may differ from the decimal values by representation error (≈1e-16 relative) and are not exact for most cent values (e.g. 1.39).

## 2. Consequences

- **Sums** over the decimal columns are exact but carry the residue of those 63 values (e.g. a group sum shows `4497716.260000000000009214852` instead of `4497716.26`). For reporting, round totals to 2 places; the residue is below any monetary meaning.
- **Staged vs processed totals** can differ in the last floating-point digits. Cross-layer reconciliation must use a tolerance (≤0.005 on cent totals), not equality.
- **Do not mix layers** in one analysis. Module 06+ must read the processed layer unless a documented reason exists.
- **No value was altered.** The residue values are source data; they are not "corrected" here (preserving source values is a project rule). A derived analytical rounding rule, if wanted, belongs in Module 06's design and applies to derived tables only.

## 3. Power BI implications (to be validated in Module 13, not assumed)

- Power BI's *Fixed decimal number* type has 4 decimal places and *Decimal number* is a 64-bit float. A `decimal(38,24)` column cannot be held exactly in either. Depending on the connector, such a column may be converted to float, truncated, or rejected. **How the Parquet connector handles it has not been tested here.**
- Plan: Module 13 export tables are *derived* copies with money columns explicitly cast to a documented type (proposed: 2-decimal fixed decimal for amounts, after confirming this loses nothing material beyond the 63 residue values), with row-count and total reconciliation against the processed layer. The production fact table stays unchanged.
- No `.pbix` exists; nothing in this addendum claims Power BI has been tested.

## 4. Decision record

| Decision | Status |
|---|---|
| Keep `decimal(38,24)` in the production fact | Keep (faithful; no demonstrated defect) |
| Analytical rounding policy for Module 06 derived tables | **Open** — decide in `module06_design.md` |
| Power BI export type for money | **Open** — validate in Module 13 |
