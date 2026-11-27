# Dunnhumby The Complete Journey: Dataset Semantics and Join Decisions

## Source and evidence approach

This document is based on the original **The Complete Journey User Guide** PDF in `data/raw/` (10 PDF pages). Page references below refer to the page numbers shown by the PDF viewer. “Guide fact” means the guide states or illustrates the point. “Project interpretation” is a cautious proposal for later investigation, not a guarantee made by the guide.

The guide describes a dataset of household-level transactions spanning two years and approximately 2,500 frequent shoppers. It says all purchases by the represented households are included, while demographic information and direct-marketing contact history are available only for certain households. (p. 2)

## The eight CSV files

| CSV file | Meaning documented in the guide | Evidence and caveats |
|---|---|---|
| `transaction_data.csv` | Product purchases by households. The guide describes each line as essentially a line from a store receipt. Fields described include household, basket, day, product, quantity, sales value, store, discounts, transaction time, and week. | p. 3. The guide’s `sales_value` explanation concerns the retailer’s amount after discounts and is not necessarily the price paid by the customer. |
| `hh_demographic.csv` | Demographic segmentation for a portion of households. The guide says the fields use generic, ordered labels (for example, numbered classifications with values such as `Group1` through `Group6`), chosen so meaningful trends can be investigated. | p. 4. Demographic coverage is explicitly partial; these labels should not be treated as literal demographic descriptions without further documentation. |
| `campaign_table.csv` | Campaigns received by each household. The guide says each household may have received a different number of campaigns. | p. 4. Its example follows one household across multiple campaigns on p. 7, supporting a household–campaign assignment interpretation. |
| `campaign_desc.csv` | Describes the length and type of campaigns, including campaign start and end days. | p. 4. The guide describes three campaign types (Type A, Type B, and Type C). |
| `product.csv` | Product information, including product type, national or private label, brand identifier, product grouping, and package size. | p. 5. The guide’s product example shows one coupon associated with multiple distinct products (p. 8). |
| `coupon.csv` | Coupon mappings: campaign, coupon UPC, and the product or products for which a coupon is redeemable. The guide explains different coupon distribution patterns for campaign Types A, B, and C. | p. 5. A coupon UPC is described as unique for each campaign, not globally unique across all campaigns. The guide explicitly shows a coupon valid for 38 products (p. 8), so repeated coupon-to-product mappings can be intentional. |
| `coupon_redempt.csv` | Coupons that were redeemed; the guide says each row represents a coupon-redemption record and describes household, day, coupon UPC, and campaign. | p. 5. The case study follows coupon redemptions for a household and discusses comparing them with coupon mappings (pp. 8–9). |
| `causal_data.csv` | Indicates whether a product was featured in the weekly mailer or in an in-store display beyond its regular product placement. It describes product, store, week, display, and mailer fields. | p. 6. The guide gives display and mailer code descriptions on p. 6 and illustrates comparing exposure timing with a purchase on p. 9. The name `causal_data` does not itself establish a causal effect. |

## Important identifiers and time fields

| Identifier / field | Meaning stated in the guide | Evidence |
|---|---|---|
| `household_key` | Uniquely identifies a household. The guide uses the household key to trace purchases, campaign assignments, and coupon redemptions in its case study. | pp. 3–5, 7–9 |
| `PRODUCT_ID` | Uniquely identifies a product in transaction and product descriptions; in `coupon.csv`, it identifies a product for which a coupon is redeemable. | pp. 3, 5 |
| `COUPON_UPC` | Identifies a coupon UPC; the guide says it is unique for each campaign. A coupon may map to multiple redeemable products. | pp. 5, 8 |
| `CAMPAIGN` | Identifies a campaign. The guide’s campaign descriptions list campaign values 1–30 and its case study tracks households across campaigns. | pp. 4–5, 7 |
| `BASKET_ID` | Uniquely identifies a purchase occasion. | p. 3 |
| `STORE_ID` | Identifies a store; in the `causal_data.csv` description it uniquely identifies stores. | pp. 3, 6 |
| `DAY` | The day on which a transaction occurred. In the coupon-redemption description, it is the day the coupon was used. | pp. 3, 5 |
| `WEEK_NO` | The week of the transaction. The transaction table describes weeks 1–102; `causal_data.csv` also describes it as the week of the transaction. | pp. 3, 6 |

The guide presents these identifiers with varying capitalization across its tables and prose. The names above use the CSV-style spelling requested for this project; verify actual headers before coding.

## Relationships described or illustrated by the guide

The dataset overview diagram on p. 2 depicts the files as related lookup and data tables, and labels matching fields such as household, campaign, product, coupon, store, and week. The individual table descriptions and worked case study provide additional context. The guide does **not** supply a formal database schema, declared foreign-key constraints, or a complete cardinality specification. Those details are **Not documented in the guide.**

| Candidate relationship | What the guide supports | What it does not establish |
|---|---|---|
| `transaction_data` ↔ `product` on `PRODUCT_ID` | The overview diagram connects the transaction and product tables, and both descriptions assign product identity to `PRODUCT_ID`. (pp. 2–3, 5) | A formal foreign key or uniqueness/coverage guarantee for every file version. Not documented in the guide. |
| `transaction_data` ↔ `hh_demographic` on `household_key` | The overview diagram connects the tables through household identity, and the field is described as identifying a household. (pp. 2–4) | Complete demographic coverage. The guide says demographic information is for only a portion of households. (pp. 2, 4) |
| `campaign_table` ↔ `campaign_desc` on `CAMPAIGN` | The overview diagram and table descriptions associate household campaign assignments with campaign descriptions. The case study uses campaign identifiers to look up campaign types and timing. (pp. 2, 4, 7) | A guarantee that every campaign assignment has a description row, or a formal key constraint. Not documented in the guide. |
| `coupon.csv` ↔ `product.csv` on `PRODUCT_ID` | The coupon table identifies redeemable products and the guide looks up those products in the product table. (pp. 5, 8) | A one-to-one relationship: the guide shows one coupon can be valid for many products. (p. 8) |
| `coupon_redempt.csv` ↔ `coupon.csv` on `COUPON_UPC` and `CAMPAIGN` | The redemption records contain coupon UPC and campaign; the coupon table describes coupon UPC as unique within each campaign. The case study compares a redemption with the applicable coupon mapping. (pp. 5, 8–9) | A database-enforced composite key or guaranteed full match. The guide does not state key constraints or matching completeness. |
| `causal_data.csv` ↔ `transaction_data.csv` | The guide illustrates using product/store/week exposure information to consider whether a purchase occurred when a product had been featured. (pp. 6, 9) | A formally declared join, row-level key constraint, or causal identification method. Not documented in the guide. |

## Campaign, coupon, and exposure details

### Campaign table grain

The guide describes `campaign_table.csv` as listing campaigns received by each household and says households may have received different numbers of campaigns. Its worked example lists a household alongside multiple campaign identifiers. (pp. 4, 7) This supports treating a row as a household–campaign assignment when investigating the data. A formal primary key or a guarantee that each household–campaign pair occurs only once is **Not documented in the guide.**

`campaign_desc.csv` provides campaign type and start/end-day information. The guide’s case study uses this table to understand when campaigns took place. (pp. 4, 7)

### Coupon mappings and repeated values

The guide describes `coupon.csv` as relating a campaign and coupon UPC to products for which the coupon can be redeemed. It states that a coupon UPC is unique for each campaign, and its example shows one coupon associated with 38 distinct products. (pp. 5, 8) Therefore, repeated coupon UPCs across product rows can represent a legitimate mapping, not necessarily duplicate or erroneous data.

The guide describes campaign Types A, B, and C differently: Type A provides a pool of possible coupons; Type B selects coupons for participating customers based on prior purchase behavior; Type C provides participating customers the coupons pertaining to that campaign. (p. 5) It does not specify every operational detail of how these assignments are represented in every file.

### Display and mailer exposure

In `causal_data.csv`, `display` describes a display location and `mailer` describes a mailer location; both use codes documented in the guide. For example, display codes distinguish locations such as store front, store rear, end caps, in-aisle, and in-shelf. Mailer codes describe placements such as front-page or interior-page features/coupons and wrap placements. A zero code is described as “not on” display or ad, respectively. (p. 6)

These fields can support analysis of whether a product had a recorded promotional placement during a given store/week and comparison with transaction activity. They describe recorded exposure/placement, not a randomized treatment or a measured causal effect. The guide’s example explicitly notes that an observed purchase may have happened because of other events in the store, and says the reason for the purchase is not known. (p. 9)

## Documented limitations and cautions

- The dataset represents approximately 2,500 frequent shoppers over two years, not the retailer’s complete customer population. (p. 2)
- Demographic information and direct-marketing contact history are available only for certain households. (p. 2)
- Demographic fields are generic ordered categories; the guide cautions implicitly that the values encode meaningful groupings rather than naming real-world categories. (p. 4)
- A coupon can be redeemable for multiple products, so coupon-to-product mappings need not be one-to-one. (pp. 5, 8)
- The guide notes that coupon redemptions and campaign timing can be combined with transaction data to investigate behavior, but the reason for a purchase is not known from the records alone. (p. 9)
- The guide does not document database-enforced constraints, complete referential coverage, or cardinality for all table relationships. **Not documented in the guide.**
- The guide does not present `causal_data.csv` as proof that display or mailer exposure caused a purchase, nor does it document an identification strategy for estimating causal effects. **Not documented in the guide.**

## Join decisions for PromoLift X

**Safe to consider as documented candidate joins (still validate the actual files):**

- `transaction_data` to `product` using `PRODUCT_ID`; the guide associates transactions with product details.
- `transaction_data` to `hh_demographic` using `household_key`, while explicitly accounting for partial demographic coverage.
- `campaign_table` to `campaign_desc` using `CAMPAIGN`; the guide uses campaign identifiers to obtain campaign type and timing.
- `coupon_redempt` to `coupon` using both `COUPON_UPC` and `CAMPAIGN`; this reflects the guide’s “unique for each campaign” coupon description and its worked redemption example. Check unmatched rows rather than assuming complete coverage.
- `coupon` to `product` using `PRODUCT_ID`; preserve the one-coupon-to-many-products mapping.

**Remain uncertain / exploratory:**

- `causal_data` to `transaction_data`: product/store/week is a reasonable candidate comparison based on the guide’s exposure example, but the guide does not declare a formal join key or establish causal effects. Validate observed coverage and multiplicity before joining; do not treat overlap as causal evidence.
- Any assumed uniqueness, foreign-key constraints, or complete coverage beyond the specific meanings described above. These are **Not documented in the guide.**

No raw data was changed or joined in preparing this document.
