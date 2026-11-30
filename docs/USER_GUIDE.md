# User Guide

Launch: `.\.venv\Scripts\streamlit.exe run app\main.py` → http://localhost:8501. The sidebar shows the **pipeline run** (immutable, latest by default) and the evidence legend.

## Reading the labels
**Observed** (green) computed from the data · **Estimated** (blue) statistical estimate/association, not proven causal · **Predicted** (purple) validated model output · **Simulated** (amber) scenario on assumptions · **Assumption** (red) an input the dataset does not contain. Yellow "Read with care" boxes state the limits of the view in front of you.

## Pages
| Page | Use it to | Controls that change results |
|---|---|---|
| **Executive Dashboard** | See net sales, baskets, households, products, discount rate, campaign KPIs, weekly trend, computed insights and data-quality warnings | Include-fuel toggle |
| **Sales Analytics** | Trends, department/commodity performance, basket value distribution | Week range, include fuel, departments, commodities, top-N, log scale |
| **Customer Intelligence** | Segments and their validation, RFM, CLV estimate, inactivity, cohorts, single-household lookup | Segment picker, scenario margin (0 = revenue only), risk threshold, household selector |
| **Promotion Analytics** | Campaign windows and redemption, observational DiD (forest plot + diagnostics), response patterns, product promotion/price associations, discounts and coupons | Campaign type, estimator, segment, "FDR-significant only", commodity search, department, min sales |
| **Product Intelligence** | Rankings, Pareto curve, product weekly trend with feature history, cross-selling pairs, recommendations | Department, rank metric, top-N, min households, product, commodity, lift/support filters, household |
| **Predictive Insights** | Model performance vs baselines, calibration, importance, decision threshold, forecasts, model cards | Threshold slider (recomputes precision/recall/confusion), series, top-N risky households |
| **Promotion Optimization & Simulator** | Run the optimiser, build manual scenarios, compare, test sensitivity and break-even | Margin, contact cost, length, budget, discounts, commodity limit, reach, response strength, objective, segments, commodities |
| **Data Quality & Pipeline Monitoring** | Check validation results, stage timings, lineage hashes, models, runs and failures, external-evidence status | Category/status filters; "Verify production data hashes" button |
| **Methodology & About** | Read the methodology, data dictionary, limitations and architecture | — |

Every table has a **Download CSV** button.

## Suggested 10-minute demo
1. **Executive Dashboard** — note the KPIs and the computed insights, especially "no reliable causal lift can be claimed".
2. **Sales Analytics** — filter to GROCERY, narrow the weeks; show that totals change.
3. **Customer Intelligence → Segments** — read the caveat; open *Validation* to show low silhouette and sensitivity; look up a household.
4. **Promotion Analytics → Campaign effect** — show intervals mostly spanning zero, red pre-trend markers and the baseline imbalance metric; contrast with *Product promotions & price* associations.
5. **Predictive Insights → Inactivity** — move the threshold slider and watch precision/recall trade off; open calibration.
6. **Simulator** — see the empty default plan and why; set margin 40% and response ×3 to activate the optimiser; save two scenarios and compare; open *Sensitivity* and *Break-even*.
7. **Monitoring** — show 27 passed checks, hashes and the external-evidence status.

## Capturing screenshots
No screenshots are shipped (they could not be produced in the build environment). On Windows: run the app, open each page and use Win+Shift+S; save into `docs\screenshots\`.

## Privacy
Households appear only as pseudonymous dataset keys; no names, addresses or contact details exist in the data. Demographic fields are coded and incomplete and are never interpreted.
