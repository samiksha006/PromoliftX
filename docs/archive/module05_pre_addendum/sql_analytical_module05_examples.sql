-- 1. Total transaction sales value
SELECT SUM(SALES_VALUE) AS total_sales_value
FROM fact_transactions;

-- 2. Total quantity by product
SELECT p.PRODUCT_ID,
       p.COMMODITY_DESC,
       SUM(f.QUANTITY) AS total_quantity
FROM fact_transactions f
JOIN dim_product p ON p.PRODUCT_ID = f.PRODUCT_ID
GROUP BY p.PRODUCT_ID, p.COMMODITY_DESC;

-- 3. Transaction activity by household
SELECT h.household_key,
       COUNT(*) AS transaction_rows
FROM fact_transactions f
JOIN dim_household h ON h.household_key = f.household_dim_key
WHERE h.is_unknown_member = FALSE
GROUP BY h.household_key;

-- 4. Basket-level summary; basket is a grouping key, not a fact-row key
SELECT household_dim_key,
       BASKET_ID,
       COUNT(*) AS transaction_line_count,
       SUM(QUANTITY) AS total_quantity,
       SUM(SALES_VALUE) AS basket_sales_value
FROM fact_transactions
GROUP BY household_dim_key, BASKET_ID;

-- 5. Product category sales analysis
SELECT p.COMMODITY_DESC,
       SUM(f.SALES_VALUE) AS sales_value,
       SUM(f.QUANTITY) AS quantity
FROM fact_transactions f
JOIN dim_product p ON p.PRODUCT_ID = f.PRODUCT_ID
GROUP BY p.COMMODITY_DESC;

-- 6. Household demographic coverage
SELECT h.is_unknown_member,
       COUNT(*) AS transaction_rows,
       COUNT(DISTINCT f.household_key) AS distinct_source_households
FROM fact_transactions f
JOIN dim_household h ON h.household_key = f.household_dim_key
GROUP BY h.is_unknown_member;

-- 7. Unmatched household transaction analysis
SELECT COUNT(*) AS transaction_rows,
       COUNT(DISTINCT household_key) AS distinct_unmatched_households
FROM fact_transactions
WHERE household_dim_key = '__UNKNOWN__';
