# Model Documentation

All metrics are on **held-out later periods** (test split), run `20261129T142559Z-1f2adb98`. Models are saved with cards in `models/` inside the run.

## 1. Inactivity risk (operational)
| | |
|---|---|
| Task | Will an active household make **no purchase in the next 8 weeks**? (not observed churn) |
| Unit | household × weekly snapshot; population = households with a purchase in the trailing 26 weeks |
| Features (12) | weeks since last purchase; active weeks in last 4/13/26; baskets and spend in last 13/26 weeks; average basket; spend ratio last 13 vs prior 13 weeks; tenure; activity ratio to date — all from weeks ≤ cutoff |
| Splits | train cutoffs 27–59 (21,845 rows), validation 67–71 (4,794), test 79–93 (12,078); gaps ≥ 8 weeks so label windows never overlap |
| Selection | hyperparameters on validation PR-AUC; final fit on train + validation; threshold = best validation F1 |

| Model (test) | ROC-AUC | PR-AUC | Brier | Top-decile lift |
|---|---:|---:|---:|---:|
| Base rate (0.091) | 0.500 | 0.091 | 0.083 | 0.96 |
| Recency rule | 0.829 | 0.365 | n/a | 4.64 |
| State table (recency × activity) | 0.882 | 0.394 | 0.064 | 4.75 |
| Logistic regression (C = 0.01) | 0.892 | 0.426 | 0.063 | 4.76 |
| **Histogram gradient boosting (selected)** | **0.897** | **0.456** | 0.062 | 4.99 |

Calibration error (ECE) 0.004. Household-disjoint check (train on one random half of households, test on the other half, same test cutoffs): ROC-AUC 0.897, PR-AUC 0.444 for gradient boosting (0.893 / 0.420 logistic) — essentially the same skill, so the result does not depend on seeing the same households in training. Main drivers (permutation importance, predictive not causal): recency and recent activity. **Reading:** the model ranks lapse risk well and is well calibrated, but the improvement over a simple state-table baseline is modest (PR-AUC +0.06).

## 2. Campaign response
| | |
|---|---|
| Task | Will a household **assigned** to a campaign redeem ≥ 1 coupon during it? |
| Unit | household × campaign; only fully observed campaigns |
| Features (14) | history-window spend/baskets, days since last basket, history baskets, prior campaigns assigned, **prior redemptions before the start**, campaign type, duration, coupons, coupon products, demographic-record flag |
| Splits | campaign-level, purged by end day: train 1,148 rows / 9 campaigns / **99 positives**; validation 2,836 / 6 / 401; test 2,420 / 8 / 335 |

| Model (test) | ROC-AUC | PR-AUC | Top-decile lift |
|---|---:|---:|---:|
| Base rate (0.138) | 0.500 | 0.138 | 0.75 |
| Campaign-type rate | 0.596 | 0.173 | 1.13 |
| Prior-redemption rule | 0.767 | 0.369 | 3.28 |
| **Logistic regression (selected, C = 0.01)** | **0.793** | **0.423** | 3.61 |
| Histogram gradient boosting | 0.785 | 0.418 | 3.40 |

Household-disjoint check: ROC-AUC 0.756 / PR-AUC 0.386 (gradient boosting), 0.753 / 0.375 (logistic) — somewhat lower than the main test (0.79 / 0.42), so part of the skill comes from knowing a household's earlier behaviour. **Reading:** prior redemption behaviour is the dominant signal; the model adds a modest gain over the rule. Training positives are few (99) and the base rate shifts between periods (8.6% → 13.8%); calibration is weaker (ECE 0.079). It predicts redemption among assigned households, **not incremental sales**.

## 3. Recommendations and market basket
- Commodity-level (306 non-fuel commodities, 292 with ≥ 20 buying households over the full window; commodities below the support threshold are never recommended). Methods: popularity, own purchase frequency (repeat baseline), item-item cosine co-occurrence, popularity-normalised item-item. **Selection** on a validation window (history ≤ 70, truth 71–80) by novel-scope NDCG@5; **test** window history ≤ 80, truth 81–101.
- Test, *novel* commodities: popularity recall@5 0.125 / NDCG@5 0.297; **item-item (selected) 0.126 / 0.306**; popularity-normalised 0.006 / 0.012 (negative result, retained). **Personalisation adds very little over popularity at commodity level** — purchasing is dominated by a common set of staples. For repeat purchases own frequency is the strongest baseline.
- Market basket: 252,543 baskets with non-fuel items; 8,936 commodity pairs with ≥ 300 co-occurring baskets and lift ≥ 1.2. Descriptive co-occurrence only.

## 4. Demand forecast
Weekly non-fuel net sales (full weeks 2–101), rolling-origin evaluation (15 origins, 4-week horizon). Models: naive, 8-week mean, ETS(A,N,N), ETS(A,Ad,N). Total: the **8-week mean wins** (MAE $4,887, MAPE 5.95%, MASE 0.96); ETS and naive are worse. No seasonality is modelled or claimed (no calendar). The series behaves like level noise — forecasts are conditional extrapolations with intervals.

## 5. Intended use and limits (all models)
Rank households/items to prioritise work; not to claim business impact. Observational history of one retailer's loyalty panel; windows are short; no calendar; assignments non-random. Re-evaluate on new data before reuse.
