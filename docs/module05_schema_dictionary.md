# Module 05 — Schema Dictionary

## `fact_transactions`

| Column | PyArrow type | Nullability | Grain/source mapping | Rule |
|---|---|---|---|---|
| `source_row_id` | string | no | Technical position in source transaction CSV | `txn_srcrow_<10-digit-ordinal>` |
| `household_key` | string | yes | Original `household_key` | Identifier text; exact source spelling |
| `household_dim_key` | string | no | Matches dim_household or `__UNKNOWN__` | Dimension FK only. NOT a household identifier: 1,699 households share `__UNKNOWN__`. Use `household_key` for any household counting or grouping. No fabricated unknown attributes |
| `BASKET_ID` | string | yes | Original `BASKET_ID` | Basket grouping identifier |
| `DAY` | int64 | yes | Original `DAY` | Relative source day, not calendar date |
| `PRODUCT_ID` | string | yes | Original `PRODUCT_ID` | Product natural foreign key |
| `QUANTITY` | int64 | yes | Original `QUANTITY` | Integer quantity source value |
| `SALES_VALUE` | decimal128(38,24) | yes | Original `SALES_VALUE` | Exact decimal; no profit interpretation |
| `STORE_ID` | string | yes | Original `STORE_ID` | Identifier text |
| `RETAIL_DISC` | decimal128(38,24) | yes | Original `RETAIL_DISC` | Exact decimal; no promotion-cost claim |
| `TRANS_TIME` | string | yes | Original `TRANS_TIME` | Preserves leading zeros |
| `WEEK_NO` | int64 | yes | Original `WEEK_NO` | Relative source week |
| `COUPON_DISC` | decimal128(38,24) | yes | Original `COUPON_DISC` | Exact decimal |
| `COUPON_MATCH_DISC` | decimal128(38,24) | yes | Original `COUPON_MATCH_DISC` | Exact decimal |

Primary key: `source_row_id`.

Foreign keys: `PRODUCT_ID -> dim_product.PRODUCT_ID`; `household_dim_key -> dim_household.household_key`.

## `dim_product`

| Column | PyArrow type | Nullability | Source mapping |
|---|---|---|---|
| `PRODUCT_ID` | string | no | Business key |
| `MANUFACTURER` | string | yes | Categorical manufacturer identifier |
| `DEPARTMENT` | string | yes | Source category |
| `BRAND` | string | yes | Source category |
| `COMMODITY_DESC` | string | yes | Source category hierarchy field |
| `SUB_COMMODITY_DESC` | string | yes | Source category hierarchy field |
| `CURR_SIZE_OF_PRODUCT` | string | yes | Source text; no normalization |

Primary key: `PRODUCT_ID`.

The observed source has no UPC column. UPC multiplicity is therefore not implemented in this model and must not be inferred. The builder supports an optional synthetic/changed-source UPC field for testing, but production output contains only the actual source fields.

## `dim_household`

| Column | PyArrow type | Nullability | Source mapping |
|---|---|---|---|
| `household_key` | string | no | Source key or `__UNKNOWN__` |
| `classification_1` | string | yes | Source encoded category |
| `classification_2` | string | yes | Source encoded category |
| `classification_3` | string | yes | Source encoded category |
| `HOMEOWNER_DESC` | string | yes | Source category |
| `classification_5` | string | yes | Source encoded category |
| `classification_4` | string | yes | Source encoded category |
| `KID_CATEGORY_DESC` | string | yes | Source category |
| `is_unknown_member` | bool | no | Unknown-member flag |

Primary key: `household_key`. The unknown member has all demographic attributes null and `is_unknown_member=true`.

## Null policy

Empty CSV fields become null. Literal categorical text is preserved. Empty numeric fields become null; malformed non-empty numeric text fails the build. No imputation or default demographic values are created.

## Addendum notes (Module 05 addendum)

- The sentence on numeric nulls was corrected (previously read "Numeric fields reject empty? Empty is null"). Behavior is unchanged.
- `household_key` is authoritative for household identity; `household_dim_key` must not be used for household-level counts, segmentation, RFM or behavioral analytics (`docs/module05_household_identity_policy.md`).
- Three distinct "unknown" concepts exist and must not be conflated: (1) no demographic record, (2) the `__UNKNOWN__` dimension member, (3) literal source categories `Unknown` / `None/Unknown`.
- Money columns are `decimal128(38,24)` here and `double` in staging (`docs/module05_numeric_representation.md`).