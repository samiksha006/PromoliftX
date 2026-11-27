# Module 05 — Transaction Fact and Dimension Model

## Objective

Build a star-schema-oriented analytical model that preserves every transaction source row and provides safe joins to product and household dimensions.

## Architecture

```mermaid
erDiagram
    FACT_TRANSACTIONS }o--|| DIM_PRODUCT : PRODUCT_ID
    FACT_TRANSACTIONS }o--|| DIM_HOUSEHOLD : household_dim_key

    FACT_TRANSACTIONS {
        string source_row_id PK
        string household_key
        string household_dim_key FK
        string BASKET_ID
        int64 DAY
        string PRODUCT_ID FK
        int64 QUANTITY
        decimal38_24 SALES_VALUE
        string STORE_ID
        decimal38_24 RETAIL_DISC
        string TRANS_TIME
        int64 WEEK_NO
        decimal38_24 COUPON_DISC
        decimal38_24 COUPON_MATCH_DISC
    }

    DIM_PRODUCT {
        string PRODUCT_ID PK
        string MANUFACTURER
        string DEPARTMENT
        string BRAND
        string COMMODITY_DESC
        string SUB_COMMODITY_DESC
        string CURR_SIZE_OF_PRODUCT
    }

    DIM_HOUSEHOLD {
        string household_key PK
        string classification_1
        string classification_2
        string classification_3
        string HOMEOWNER_DESC
        string classification_5
        string classification_4
        string KID_CATEGORY_DESC
        bool is_unknown_member
    }
```

## Grains and keys

- `fact_transactions`: one row per source transaction record. It retains basket and product-line detail; it must not be aggregated by basket or household.
- `dim_product`: one row per source `PRODUCT_ID`.
- `dim_household`: one row per source `household_key`, plus one `__UNKNOWN__` member for unmatched fact households. The unknown member has no fabricated demographic attributes.

No natural transaction-line business key exists. `source_row_id` is technical lineage at `txn_srcrow_<10-digit ordinal>`, where the ordinal is 1-based and excludes the CSV header. It is unique within an unchanged source build and stable across rebuilds, but it changes in meaning if source ordering or source-row count changes. It does not identify a real-world business transaction.

## Dimension decisions

- Surrogate keys were not introduced for product or household dimensions. The observed natural keys are unique and stable in the approved sources, and natural-key joins are simpler and preserve source identifiers.
- A separate store dimension was not implemented because the source provides no store descriptions or locations.
- A date dimension was not implemented because `DAY` is a Dunnhumby relative day and is not established as a calendar date. `WEEK_NO` remains an integer source attribute. `TRANS_TIME` remains exact four-digit text.
- The household relationship uses an explicit unknown dimension member instead of dropping unmatched transactions or fabricating demographics.

## Source and output policy

- Sources are read only. Raw and approved staged files are not rewritten.
- Empty CSV cells become null. Literal `NA`, `NULL`, and whitespace-only text remain distinct policies: `NA` and `NULL` are retained in categorical text fields; whitespace-only text is not silently normalized. Numeric malformed values fail rather than being coerced.
- Identifier and time fields are strings.
- Integer fields use int64.
- Monetary and discount fields use `decimal128(38,24)` because source-scale inspection found floating-point artifacts down to `E-18` and `E-24`. This scale preserves observed scientific decimal values exactly and avoids binary floating-point rounding.
- Source row order is preserved.

## Join safety

- Fact-to-product is many-to-one: every fact product must match exactly one product row in production.
- Fact-to-household is many-to-one through `household_dim_key`: matched households join directly and unmatched households join the unknown member.
- Basket summaries must use `GROUP BY household_dim_key, BASKET_ID` and must not join campaign, coupon, redemption, or causal tables without a separately validated bridge/grain.

## Future integrations

Campaign assignments require an explicit household-campaign bridge because households can participate in multiple campaigns. Coupon UPC/product/campaign mappings require bridge-grain validation. Coupon redemption joins require UPC and campaign plus a separately approved transaction or household/day grain. Causal data remains separate because its repeated product/store/week keys contain differing exposure rows and do not establish a unique join grain or causal effect.

## Addendum (Module 05 addendum, 2026-11-25)

- **Cardinality correction:** the fact→product relationship was drawn `||--||` (one-to-one). It is many-to-one (`}o--||`): many fact rows reference one product. The diagram above has been corrected; the original is archived in `docs/archive/module05_pre_addendum/`.
- **Household identity:** `household_key` is the authoritative household identifier. `household_dim_key` is a dimension foreign key only, and 1,699 real households share the single `__UNKNOWN__` value. See `docs/module05_household_identity_policy.md`.
- **Numeric types:** see `docs/module05_numeric_representation.md`.