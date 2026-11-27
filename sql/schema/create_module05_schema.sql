-- PromoLift X Module 05 star schema (illustrative SQL DDL)
-- PRODUCT_ID and household_key are natural business keys.
-- Transaction fact keys and decimal scales should match the PyArrow Parquet schema.

CREATE TABLE dim_product (
    PRODUCT_ID VARCHAR PRIMARY KEY,
    MANUFACTURER VARCHAR,
    DEPARTMENT VARCHAR,
    BRAND VARCHAR,
    COMMODITY_DESC VARCHAR,
    SUB_COMMODITY_DESC VARCHAR,
    CURR_SIZE_OF_PRODUCT VARCHAR
);

CREATE TABLE dim_household (
    household_key VARCHAR PRIMARY KEY,
    classification_1 VARCHAR,
    classification_2 VARCHAR,
    classification_3 VARCHAR,
    HOMEOWNER_DESC VARCHAR,
    classification_5 VARCHAR,
    classification_4 VARCHAR,
    KID_CATEGORY_DESC VARCHAR,
    is_unknown_member BOOLEAN NOT NULL
);

CREATE TABLE fact_transactions (
    source_row_id VARCHAR PRIMARY KEY,
    household_key VARCHAR,
    household_dim_key VARCHAR NOT NULL,
    BASKET_ID VARCHAR,
    DAY BIGINT,
    PRODUCT_ID VARCHAR,
    QUANTITY BIGINT,
    SALES_VALUE DECIMAL(38,24),
    STORE_ID VARCHAR,
    RETAIL_DISC DECIMAL(38,24),
    TRANS_TIME VARCHAR,
    WEEK_NO BIGINT,
    COUPON_DISC DECIMAL(38,24),
    COUPON_MATCH_DISC DECIMAL(38,24),
    FOREIGN KEY (household_dim_key) REFERENCES dim_household(household_key),
    FOREIGN KEY (PRODUCT_ID) REFERENCES dim_product(PRODUCT_ID)
);
