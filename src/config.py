"""Project paths and verified source-file schemas."""

from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]
RAW_DATA_DIR = PROJECT_ROOT / "data" / "raw"
VALIDATION_REPORT_DIR = PROJECT_ROOT / "reports" / "validation"
VALIDATION_REPORT_NAME = "source_validation_report.json"

EXPECTED_COLUMNS: dict[str, tuple[str, ...]] = {
    "campaign_desc.csv": ("DESCRIPTION", "CAMPAIGN", "START_DAY", "END_DAY"),
    "campaign_table.csv": ("DESCRIPTION", "household_key", "CAMPAIGN"),
    "causal_data.csv": ("PRODUCT_ID", "STORE_ID", "WEEK_NO", "display", "mailer"),
    "coupon.csv": ("COUPON_UPC", "PRODUCT_ID", "CAMPAIGN"),
    "coupon_redempt.csv": ("household_key", "DAY", "COUPON_UPC", "CAMPAIGN"),
    "hh_demographic.csv": (
        "classification_1",
        "classification_2",
        "classification_3",
        "HOMEOWNER_DESC",
        "classification_5",
        "classification_4",
        "KID_CATEGORY_DESC",
        "household_key",
    ),
    "product.csv": (
        "PRODUCT_ID",
        "MANUFACTURER",
        "DEPARTMENT",
        "BRAND",
        "COMMODITY_DESC",
        "SUB_COMMODITY_DESC",
        "CURR_SIZE_OF_PRODUCT",
    ),
    "transaction_data.csv": (
        "household_key",
        "BASKET_ID",
        "DAY",
        "PRODUCT_ID",
        "QUANTITY",
        "SALES_VALUE",
        "STORE_ID",
        "RETAIL_DISC",
        "TRANS_TIME",
        "WEEK_NO",
        "COUPON_DISC",
        "COUPON_MATCH_DISC",
    ),
}

DEFAULT_CHUNK_SIZE = 10_000
