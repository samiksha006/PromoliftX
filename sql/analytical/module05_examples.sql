-- Module 05 analytical SQL examples (revised by the Module 05 addendum).
-- Household identity rule: household_key is the authoritative household identifier.
-- household_dim_key exists ONLY to join dim_household for demographic attributes. It collapses
-- every household without a demographic record into one __UNKNOWN__ member, so it must never be
-- used to count, group, segment or rank households. See docs/module05_household_identity_policy.md.
-- Lines that legitimately use household_dim_key carry the marker: policy-allow

-- 1. Total transaction sales value (unchanged)
SELECT SUM(SALES_VALUE) AS total_sales_value
FROM fact_transactions;

-- 2. Total quantity by product (unchanged)
SELECT p.PRODUCT_ID,
       p.COMMODITY_DESC,
       SUM(f.QUANTITY) AS total_quantity
FROM fact_transactions f
JOIN dim_product p ON p.PRODUCT_ID = f.PRODUCT_ID
GROUP BY p.PRODUCT_ID, p.COMMODITY_DESC;

-- 3. Transaction activity by household (CORRECTED)
-- Grouped by household_key so ALL households appear, including those without demographic records.
-- The earlier version joined dim_household and excluded the unknown member, which silently
-- dropped every household without a demographic record.
SELECT f.household_key,
       COUNT(*) AS transaction_rows
FROM fact_transactions f
GROUP BY f.household_key;

-- 4. Basket-level summary (CORRECTED)
-- A basket is a grouping key, not a fact-row key. Households are identified by household_key.
-- The earlier version grouped by household_dim_key, which would merge baskets of different
-- households that share a BASKET_ID whenever those households map to __UNKNOWN__.
SELECT household_key,
       BASKET_ID,
       COUNT(*) AS transaction_line_count,
       SUM(QUANTITY) AS total_quantity,
       SUM(SALES_VALUE) AS basket_sales_value
FROM fact_transactions
GROUP BY household_key, BASKET_ID;

-- 5. Product category sales analysis (unchanged)
SELECT p.COMMODITY_DESC,
       SUM(f.SALES_VALUE) AS sales_value,
       SUM(f.QUANTITY) AS quantity
FROM fact_transactions f
JOIN dim_product p ON p.PRODUCT_ID = f.PRODUCT_ID
GROUP BY p.COMMODITY_DESC;

-- 6. Demographic record coverage (CORRECTED)
-- Explicitly labels the two groups. The distinct household count uses household_key.
-- The join below is the one legitimate use of household_dim_key (dimension foreign key).
SELECT CASE WHEN h.is_unknown_member THEN 'no_demographic_record'
            ELSE 'has_demographic_record' END AS demographic_record_status,
       COUNT(*) AS transaction_rows,
       COUNT(DISTINCT f.household_key) AS distinct_households
FROM fact_transactions f
JOIN dim_household h ON h.household_key = f.household_dim_key -- policy-allow
GROUP BY h.is_unknown_member;

-- 7. Households without a demographic record (CORRECTED label)
-- These are real households whose transactions are mapped to the __UNKNOWN__ member.
SELECT COUNT(*) AS transaction_rows,
       COUNT(DISTINCT household_key) AS households_without_demographic_record
FROM fact_transactions
WHERE household_dim_key = '__UNKNOWN__'; -- policy-allow

-- 8. Literal demographic categories among households that HAVE a demographic record (NEW)
-- 'Unknown' (HOMEOWNER_DESC) and 'None/Unknown' (KID_CATEGORY_DESC) are source category values
-- of households that do have a record. They are not the __UNKNOWN__ member and not missing records.
SELECT h.HOMEOWNER_DESC,
       COUNT(DISTINCT f.household_key) AS distinct_households
FROM fact_transactions f
JOIN dim_household h ON h.household_key = f.household_dim_key -- policy-allow
WHERE h.is_unknown_member = FALSE
GROUP BY h.HOMEOWNER_DESC;
