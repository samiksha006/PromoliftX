# Dunnhumby The Complete Journey — Acquisition Verification

**Project:** PromoLift X  
**Verification date:** 2026-11-22  
**Scope:** Read-only inventory and basic file verification of `data/raw/`

## Summary

The raw directory contains nine files: eight non-empty CSV files and one non-empty PDF user guide. All eight CSV filenames in the verification checklist were found. CSV headers were read from the beginning of each file without loading the complete files into memory.

SHA-256 hashes were captured during the initial inventory and compared again after inspection. All nine files matched those initial hashes. This confirms they did not change during this verification; it is not a comparison with an original-download checksum, which was not available.

## CSV inventory

Sizes are exact bytes as reported by the filesystem. Column names are the observed first CSV record, in its original order and spelling.

| Filename (relative to `data/raw/`) | File size (bytes) | Column count | Observed column names |
|---|---:|---:|---|
| `dunnhumby_The-Complete-Journey/dunnhumby_The-Complete-Journey/dunnhumby_The-Complete-Journey CSV/campaign_desc.csv` | 540 | 4 | `DESCRIPTION`, `CAMPAIGN`, `START_DAY`, `END_DAY` |
| `dunnhumby_The-Complete-Journey/dunnhumby_The-Complete-Journey/dunnhumby_The-Complete-Journey CSV/campaign_table.csv` | 95,874 | 3 | `DESCRIPTION`, `household_key`, `CAMPAIGN` |
| `dunnhumby_The-Complete-Journey/dunnhumby_The-Complete-Journey/dunnhumby_The-Complete-Journey CSV/causal_data.csv` | 695,858,427 | 5 | `PRODUCT_ID`, `STORE_ID`, `WEEK_NO`, `display`, `mailer` |
| `dunnhumby_The-Complete-Journey/dunnhumby_The-Complete-Journey/dunnhumby_The-Complete-Journey CSV/coupon.csv` | 2,822,804 | 3 | `COUPON_UPC`, `PRODUCT_ID`, `CAMPAIGN` |
| `dunnhumby_The-Complete-Journey/dunnhumby_The-Complete-Journey/dunnhumby_The-Complete-Journey CSV/coupon_redempt.csv` | 54,108 | 4 | `household_key`, `DAY`, `COUPON_UPC`, `CAMPAIGN` |
| `dunnhumby_The-Complete-Journey/dunnhumby_The-Complete-Journey/dunnhumby_The-Complete-Journey CSV/hh_demographic.csv` | 43,233 | 8 | `classification_1`, `classification_2`, `classification_3`, `HOMEOWNER_DESC`, `classification_5`, `classification_4`, `KID_CATEGORY_DESC`, `household_key` |
| `dunnhumby_The-Complete-Journey/dunnhumby_The-Complete-Journey/dunnhumby_The-Complete-Journey CSV/product.csv` | 6,429,896 | 7 | `PRODUCT_ID`, `MANUFACTURER`, `DEPARTMENT`, `BRAND`, `COMMODITY_DESC`, `SUB_COMMODITY_DESC`, `CURR_SIZE_OF_PRODUCT` |
| `dunnhumby_The-Complete-Journey/dunnhumby_The-Complete-Journey/dunnhumby_The-Complete-Journey CSV/transaction_data.csv` | 141,742,346 | 12 | `household_key`, `BASKET_ID`, `DAY`, `PRODUCT_ID`, `QUANTITY`, `SALES_VALUE`, `STORE_ID`, `RETAIL_DISC`, `TRANS_TIME`, `WEEK_NO`, `COUPON_DISC`, `COUPON_MATCH_DISC` |

## User guide

| Filename (relative to `data/raw/`) | File size (bytes) | Verification |
|---|---:|---|
| `dunnhumby_The-Complete-Journey/dunnhumby_The-Complete-Journey/dunnhumby - The Complete Journey User Guide.pdf` | 970,346 | Present and non-empty; identified by filename and PDF extension. The guide documents `causal_data.csv` display and mailer exposure codes. |

## Successful checks

- **Raw directory inspected recursively:** 9 files found.
- **Expected CSV files:** all 8 present: `campaign_desc.csv`, `campaign_table.csv`, `causal_data.csv`, `coupon.csv`, `coupon_redempt.csv`, `hh_demographic.csv`, `product.csv`, and `transaction_data.csv`.
- **CSV headers:** observed for all 8 files by reading only the first line/record. The full CSV contents were not loaded into memory.
- **`causal_data.csv` role:** the Dunnhumby user guide documents product-, store-, and week-level display and mailer exposure information, including codes for the `display` and `mailer` fields. This is exposure data and does not by itself establish causal effects.
- **Empty files:** none; all 9 files have non-zero size.
- **Unchanged during verification:** initial and follow-up SHA-256 hashes matched for all 9 files. No raw files were modified, renamed, moved, or deleted during this check.

## Items requiring further investigation

- The guide documents display and mailer exposure codes, but the observed file inventory/header check does not validate the code values or demonstrate how the exposure records align with transactions. Consult the guide's coding details and verify relationships before analysis.
- The matched hashes establish that files remained unchanged during this verification only. No checksum from the original download was available to validate the archive against the publisher's original files.
- This check confirms filenames, byte sizes, non-empty status, and header records; guide documentation was used to update the stated role of `causal_data.csv`. It does not validate row counts, data types, data quality, relationships, completeness, or all contents of the PDF.
