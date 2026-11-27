# Module 05 — Methodology (retrospective, added by the addendum)

**Purpose:** record the modeling principles Module 05 follows, which were previously implicit in the design and implementation documents.

- **Grain:** one `fact_transactions` row per raw transaction line (2,595,732). Repeated business keys (e.g. basket) are legitimate and not deduplicated. The technical key is `txn_srcrow_<10-digit 1-based ordinal>`, stable only for this exact source file (hash recorded).
- **Fidelity:** values are carried unchanged from the raw CSV; empty fields become null, never zero; no imputation.
- **Dimensions:** `dim_product` (92,353) from `product.csv`; `dim_household` (801 source households + the `__UNKNOWN__` member with null attributes, 802 rows).
- **Household foreign key:** `household_dim_key` guarantees referential integrity; `household_key` preserves identity (see `docs/module05_household_identity_policy.md`).
- **Not modeled:** campaigns, coupons, redemptions and `causal_data.csv` require separate bridge tables after grain analysis (Module 09).
- **Verification layers:** (1) pipeline validator — counts, keys, referential integrity, hashes; (2) addendum value-fidelity validator — every value against raw (`src/data/module05/fidelity_validator.py`).
