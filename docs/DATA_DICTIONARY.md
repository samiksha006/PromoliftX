# Data Dictionary

## 1. Source tables (Dunnhumby *The Complete Journey*; raw files are external and never modified)

| File | Rows | Grain | Key fields |
|---|---:|---|---|
| `transaction_data.csv` | 2,595,732 | one receipt line | `household_key`, `BASKET_ID`, `DAY`, `PRODUCT_ID`, `QUANTITY`, `SALES_VALUE`, `STORE_ID`, `RETAIL_DISC`, `TRANS_TIME`, `WEEK_NO`, `COUPON_DISC`, `COUPON_MATCH_DISC` |
| `product.csv` | 92,353 | product | `PRODUCT_ID`, `MANUFACTURER`, `DEPARTMENT`, `BRAND`, `COMMODITY_DESC`, `SUB_COMMODITY_DESC`, `CURR_SIZE_OF_PRODUCT` |
| `hh_demographic.csv` | 801 | household with a demographic record | `household_key` + coded demographic fields (`classification_*`, `HOMEOWNER_DESC`, `KID_CATEGORY_DESC`) |
| `campaign_desc.csv` | 30 | campaign | `CAMPAIGN`, `DESCRIPTION` (type A/B/C), `START_DAY`, `END_DAY` |
| `campaign_table.csv` | 7,208 | household-campaign assignment | `household_key`, `CAMPAIGN` |
| `coupon.csv` | 124,548 | coupon-product-campaign | `COUPON_UPC`, `PRODUCT_ID`, `CAMPAIGN` |
| `coupon_redempt.csv` | 2,318 | redemption event | `household_key`, `DAY`, `COUPON_UPC`, `CAMPAIGN` |
| `causal_data.csv` | 36,786,524 | featured product-store-week | `PRODUCT_ID`, `STORE_ID`, `WEEK_NO`, `display`, `mailer` |

**Field semantics used by this project (from the dataset user guide).**
- `SALES_VALUE` = dollars the retailer receives, **already net of** `RETAIL_DISC` (loyalty) and `COUPON_MATCH_DISC`. Never subtract discounts again. `COUPON_DISC` is reimbursed by the manufacturer.
- Loyalty-card unit price = (`SALES_VALUE` − (`RETAIL_DISC` + `COUPON_MATCH_DISC`)) / `QUANTITY`; discount depth = −(`RETAIL_DISC` + `COUPON_MATCH_DISC`) / (`SALES_VALUE` − (`RETAIL_DISC` + `COUPON_MATCH_DISC`)).
- `DAY` 1–711, `WEEK_NO` 1–102 with `WEEK_NO = floor((DAY+1)/7)+1` (week 1 = days 1–5, week 102 = days 706–711: both partial). There is **no calendar anchor**: no dates, months, weekdays or seasons.
- `causal_data` lists only **featured** product-store-weeks (no record has display = 0 and mailer = 0); `display`/`mailer` ≠ `0` means an in-store display / ad feature. Its coverage is weeks 9–101 and 115 stores that carry 98.5% of transaction sales.
- Discounts are stored as negatives; 36 `RETAIL_DISC` values are positive and kept as recorded.
- Demographic fields named `classification_*` have undocumented meanings in this distribution; the project never interprets them.

## 2. Identity and "unknown" concepts
`household_key` is the authoritative household identifier (2,500 households). 801 have a demographic record; **1,699 do not** (1,168,429 lines) and map to the `__UNKNOWN__` dimension member through `household_dim_key`, which must never be used for household analytics. Literal source values such as `HOMEOWNER_DESC = 'Unknown'` are real categories of households *with* a record.

## 3. Money precision
Module 05 stores money as exact `decimal128(38,24)`; analytics aggregate as float64 and reconcile to the exact decimal total (tolerance $0.01). See `docs/module05_numeric_representation.md`.

## 4. Published run: table catalogue
Generated from run `20261129T142559Z-1f2adb98` (67 outputs). Every table is Parquet under `data/processed/analytics/<run_id>/`; evidence-bearing tables include an `evidence_label` column.

| Table | Grain | Rows | Columns |
|---|---|---:|---|
| `customer/clv` | household_key | 2,500 | household_key, observed_total_sales_nonfuel, observed_run_rate_per_week, p_inactive_state, weekly_hazard, expected_active_weeks_discounted, clv_52w_revenue_estimate, evidence_label, weeks_since_last_purchase, active_weeks_trailing, inactive_at_window_end_operational |
| `customer/cohorts` | (cohort block, calendar block) | 32 | cohort_block, calendar_block, active_households, cohort_households, active_rate, cohort_weeks, calendar_weeks, note |
| `customer/inactivity_state_table` | (recency bucket, activity bucket) | 18 | r, a, recency_bucket, activity_bucket, observations, inactive_observations, rate, basis, horizon_weeks |
| `customer/rfm` | household_key | 2,500 | household_key, recency_days, frequency, R, F, M, rfm_score, rfm_segment |
| `customer/segment_category_index` | (segment, commodity) | 24 | segment_id, COMMODITY_DESC, sales_pos, segment_share, population_share, index |
| `customer/segment_profiles` | segment | 3 | segment_id, households, total_monetary, median_frequency, median_monetary_nonfuel, mean_monetary_nonfuel, median_avg_basket_value, median_recency_weeks, median_active_weeks, mean_category_entropy_norm, mean_discount_share, mean_coupon_line_share, share_with_demographic_record, household_share … |
| `customer/segmentation_evaluation` | (algorithm, k) | 24 | algorithm, k, silhouette, davies_bouldin, calinski_harabasz, min_cluster_share, stability_ari_mean, stability_ari_sd, bic, noise_share |
| `customer/segmentation_feature_log` | feature | 7 | feature, action, reason |
| `customer/segmentation_sensitivity` | preprocessing variant | 7 | variant, ari_vs_primary, silhouette |
| `customer/segments` | household_key | 2,500 | household_key, segment_id, segment_label |
| `marts/basket` | (household_key, BASKET_ID) | 276,484 | household_key, BASKET_ID, day, week, store_id, n_lines, quantity, qty_nonfuel, sales, sales_nonfuel, n_commodities, loyalty_discount, gross_value, n_coupon_lines |
| `marts/commodity` | (DEPARTMENT, COMMODITY_DESC) | 360 | DEPARTMENT, COMMODITY_DESC, sales, quantity, lines, baskets, households, weeks_active, loyalty_discount, gross_value, coupon_lines, is_fuel, discount_share, avg_net_price_per_unit … |
| `marts/commodity_week` | (DEPARTMENT, COMMODITY_DESC, WEEK_NO) | 28,759 | DEPARTMENT, COMMODITY_DESC, WEEK_NO, sales, quantity, baskets, lines, is_fuel |
| `marts/department` | DEPARTMENT | 44 | DEPARTMENT, sales, quantity, lines, baskets, households, weeks_active, loyalty_discount, gross_value, coupon_lines, is_fuel, discount_share, avg_net_price_per_unit, sales_share … |
| `marts/household` | household_key | 2,500 | household_key, frequency, monetary, monetary_nonfuel, avg_basket_value, avg_lines_per_basket, avg_qty_nonfuel_per_basket, first_day, last_day, shop_days, active_weeks, recency_days, recency_weeks, tenure_days … |
| `marts/household_commodity` | (household_key, COMMODITY_DESC), non-fuel | 287,906 | household_key, COMMODITY_DESC, sales, baskets, quantity |
| `marts/household_week` | (household_key, week) with a purchase | 123,976 | household_key, week, sales, sales_nonfuel, baskets |
| `marts/manufacturer` | MANUFACTURER code | 6,476 | MANUFACTURER, sales, quantity, lines, baskets, households, weeks_active, loyalty_discount, gross_value, coupon_lines, is_fuel, discount_share, avg_net_price_per_unit, sales_share … |
| `marts/product` | PRODUCT_ID | 92,339 | PRODUCT_ID, sales, quantity, lines, baskets, households, weeks_active, loyalty_discount, gross_value, coupon_lines, is_fuel, discount_share, avg_net_price_per_unit, sales_share … |
| `marts/weekly` | WEEK_NO (102 rows) | 102 | WEEK_NO, sales, sales_nonfuel, baskets, households, lines, qty_nonfuel, loyalty_discount, gross_value, avg_basket_value, discount_share, is_partial_week |
| `ml/campaign_response_calibration` |  | 10 | bin, n, mean_predicted, observed_rate, abs_gap, model |
| `ml/campaign_response_dataset` | (household_key, CAMPAIGN) | 7,208 | household_key, CAMPAIGN, y, pre_spend, pre_baskets, days_since_last_basket, history_baskets, n_prior_campaigns_assigned, n_prior_redemptions, n_prior_redeemed_campaigns, campaign_type, start_day, end_day, duration_days … |
| `ml/campaign_response_household_disjoint` |  | 2 | model, protocol, n, base_rate, threshold, score_is_probability, roc_auc, pr_auc, brier, precision, recall, f1, tn, fp … |
| `ml/campaign_response_importance` |  | 14 | feature, pr_auc_drop_mean, pr_auc_drop_sd, model, note |
| `ml/campaign_response_metrics` |  | 10 | model, split, n, base_rate, threshold, score_is_probability, roc_auc, pr_auc, brier, precision, recall, f1, tn, fp … |
| `ml/campaign_response_test_predictions` |  | 2,420 | household_key, CAMPAIGN, campaign_type, y, p, model |
| `ml/campaign_response_tuning` |  | 8 | candidate, family, val_pr_auc |
| `ml/forecast` | (series, WEEK_NO) | 40 | series, WEEK_NO, forecast, lo80, hi80, lo95, hi95, model, evidence_label |
| `ml/forecast_evaluation` | (series, model) | 20 | series, model, mae, rmse, mape_pct, mase, origins, rank_by_mae, selected |
| `ml/inactivity_calibration` |  | 10 | bin, n, mean_predicted, observed_rate, abs_gap, model |
| `ml/inactivity_household_disjoint` |  | 2 | model, protocol, n, base_rate, threshold, score_is_probability, roc_auc, pr_auc, brier, precision, recall, f1, tn, fp … |
| `ml/inactivity_importance` |  | 12 | feature, pr_auc_drop_mean, pr_auc_drop_sd, model, note |
| `ml/inactivity_metrics` | (model, split) | 10 | model, split, n, base_rate, threshold, score_is_probability, roc_auc, pr_auc, brier, precision, recall, f1, tn, fp … |
| `ml/inactivity_scores` | household_key (window end) | 2,500 | household_key, weeks_since_last, active_weeks_26, spend_26, p_inactive_next_horizon, horizon_weeks, high_risk_flag, population_status, evidence_label |
| `ml/inactivity_subgroups` |  | 8 | subgroup, value, n, base_rate, threshold, score_is_probability, roc_auc, pr_auc, brier, precision, recall, f1, tn, fp … |
| `ml/inactivity_test_predictions` | (household_key, cutoff) | 12,078 | household_key, cutoff, y, p, model |
| `ml/inactivity_tuning` |  | 8 | candidate, family, val_pr_auc |
| `ml/market_basket_pairs` | commodity pair | 8,936 | commodity_a, commodity_b, baskets_a, baskets_b, baskets_both, support_both, confidence_a_to_b, confidence_b_to_a, lift, department_a, department_b, cross_department, evidence_label |
| `ml/recommendation_evaluation` | (split, recommender, scope) | 16 | split, recommender, scope, users, recall@5, recall@5_se, hit_rate@5, hit_rate@5_se, ndcg@5, ndcg@5_se, recall@10, recall@10_se, hit_rate@10, hit_rate@10_se … |
| `ml/recommendations` | (household_key, rank) | 12,500 | household_key, rank, commodity, score, because_you_buy, method, evidence_label |
| `optimization/breakeven` | (margin, discount) | 16 | margin, discount, breakeven_elasticity, evidence_label |
| `optimization/default_plan` | (segment, commodity, discount) | 1 | note |
| `optimization/inputs_elasticity` | commodity | 138 | COMMODITY_DESC, elasticity, source, n_products, median_product_elasticity, pooled_elasticity, evidence_label |
| `optimization/inputs_provenance` | input | 9 | input, kind |
| `optimization/inputs_segment_commodity_spend` | (segment, commodity) | 414 | segment_label, COMMODITY_DESC, weekly_spend_per_household |
| `optimization/inputs_segments` | segment | 3 | segment_label, households, weekly_spend_per_household |
| `optimization/scenario_grid` | (margin, response multiplier) | 30 | margin, elasticity_multiplier, objective_value, objective, commodities_promoted, promotion_cost, evidence_label |
| `optimization/sensitivity_tornado` | parameter | 4 | parameter, low_value, high_value, objective_at_low, objective_at_high, base_objective, swing, objective, evidence_label |
| `promotions/campaign_overview` | CAMPAIGN | 30 | campaign_type, CAMPAIGN, START_DAY, END_DAY, households_assigned, redeeming_households, redemptions, coupons, coupon_products, coupon_rows, duration_days, observed_fraction, redemption_rate, redemptions_per_assigned_household |
| `promotions/commodity_promo_summary` | (DEPARTMENT, COMMODITY_DESC) | 360 | DEPARTMENT, COMMODITY_DESC, sales, quantity, households, discount_share, is_fuel, panel_products, panel_sales, share_of_panel_sales_in_promoted_weeks, coupon_line_share, evidence_label |
| `promotions/did_campaign` | CAMPAIGN | 30 | campaign, campaign_type, start_day, end_day_observed, window_days, evidence_label, n_eligible, status, n_treated, n_control, treated_pre_mean, treated_post_mean, control_pre_mean, control_post_mean … |
| `promotions/did_campaign_segment` | (segment, CAMPAIGN) | 90 | segment_label, campaign, campaign_type, start_day, end_day_observed, window_days, evidence_label, n_eligible, status, n_treated, n_control, treated_pre_mean, treated_post_mean, control_pre_mean … |
| `promotions/elasticity_by_product` | PRODUCT_ID | 300 | PRODUCT_ID, COMMODITY_DESC, weeks_with_sales, price_cv, total_units, status, elasticity, ci_low, ci_high, p_value, controls_used, q_value_fdr, significant_fdr_5pct, evidence_label |
| `promotions/elasticity_pooled` | term | 3 | model, term, coef, std_err_cluster_product, ci_low, ci_high, p_value, n_obs, n_products, evidence_label, note |
| `promotions/household_campaign` | (household_key, CAMPAIGN) assignment | 7,208 | household_key, CAMPAIGN, campaign_type, START_DAY, END_DAY, n_redemptions, n_distinct_coupons, first_redemption_day, redeemed |
| `promotions/price_response_curve` | price-index bucket | 5 | price_index_bucket, product_weeks, products, mean_units_index, ci_low, ci_high, evidence_label |
| `promotions/product_promo_comparison` | PRODUCT_ID | 130 | PRODUCT_ID, avg_weekly_units_not_featured, avg_weekly_units_featured, not_featured_weeks, featured_weeks, raw_ratio_featured_vs_not, COMMODITY_DESC, evidence_label |
| `promotions/product_week_panel` | (PRODUCT_ID, WEEK_NO) full grid, top 300 products, weeks 9-101 | 27,900 | PRODUCT_ID, WEEK_NO, store_rows, display_rows, mailer_rows, units, sales, lines, med_net_price, med_shelf_price, display_share, mailer_share, feature_share, featured … |
| `promotions/promo_models` | (model, term) | 4 | model, term, coef, std_err_cluster_product, ci_low, ci_high, p_value, n_obs, n_products, evidence_label, rate_ratio, rr_ci_low, rr_ci_high |
| `promotions/response_by_demographic_record` | (record status, campaign type) | 6 | demographic_status, campaign_type, assignments, redeemed, households, redemption_rate, ci_low, ci_high, evidence_label |
| `promotions/response_by_segment` | (segment, campaign type) | 9 | segment_label, campaign_type, assignments, redeemed, households, redemption_rate, ci_low, ci_high, evidence_label |
| `quality/checks` | check | 41 | check_id, category, description, status, value, expected, detail |

Run files: `run_metadata.json` (parameters, input/output hashes, stage timings, library versions, notes), `models/*.joblib` and `models/*_card.json`, `optimization/default_scenario.json`.
