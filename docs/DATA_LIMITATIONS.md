# Data Limitations, Risks and Known Technical Debt

## 1. What the dataset cannot support (and what the project does about it)
| Limitation | Consequence | Handling |
|---|---|---|
| **No costs, margins or promotion costs** | Actual profit, ROI and margin cannot be computed | Revenue analytics use real data; profit exists only as labelled, adjustable **scenarios** (`Simulated` / `Assumption`) |
| **Non-random campaign assignment** (assigned households spent far more beforehand; median standardised imbalance 0.88) | Campaign "lift" is confounded | Observational DiD with placebo, overlap and balance diagnostics; **no causal claim**; 8 of 25 campaigns show pre-trend concerns |
| **Overlapping campaigns** (~90% of controls exposed to other campaigns) | Clean control groups are rare; restricted sensitivity estimates mostly unavailable | Reported as a diagnostic; overlap-restricted estimate shown when possible |
| **Mailer exposure unobserved** (only assignment) | Treatment is "assigned", not "received" | Stated in every promotion view |
| **No calendar anchor** | No months, weekdays, holidays or seasonality; weeks 1 and 102 partial | Week numbers only; partial weeks excluded from trends and models; no seasonality claimed |
| **Retailer-chosen promotions / prices** | Price and promotion associations are endogenous | All labelled *associations*; price measured as median line-level net unit price to limit division bias |
| **Promo calendar covers weeks 9–101, 115 stores** (98.5% of sales); lists only featured items | Weeks 1–8 and other stores have no promo information | Panel restricted to covered weeks/stores; missing record = not featured (verified on all 36.8 M rows) |
| **Household sample** (2,500 loyalty households) | Not the whole customer base; units/prices are sample-based | No population-level claims |
| **Demographics for 801 of 2,500 households**; coded fields with undocumented meanings; that subset is far more active | Selection bias; no demographic modelling | Missing stays missing; demographic-record flag used only descriptively; opaque fields never interpreted |
| **Short window (102 weeks)** | Few campaigns/positives in early periods (99 training positives for campaign response) | Temporal purged splits; wide uncertainty disclosed |
| **Extreme quantities** (13,045 gasoline lines > 10,000 units; undocumented units) | Distort quantity metrics | Flagged `is_fuel`; reported with/without; never dropped |
| **Zero-sales (18,850), zero-quantity (14,466) lines; 36 positive `RETAIL_DISC`; 69,204 lines with discount > sales** | Unit price undefined for quantity 0 | Kept as recorded and counted in the quality report; unit price undefined, not zero |
| **Inactivity is not churn** | "Lost customers" cannot be observed | Operational definition (no purchase in 8 weeks) everywhere |
| **Cohorts are left-censored** | First observed ≠ acquired | Labelled; 1,739 of 2,500 households appear in the first 13 weeks |
| **CLV needs assumptions** | Value depends on horizon, discount rate, hazard model | Revenue-only; assumptions displayed; margin only as a user scenario |

## 2. Model and method limits
- Segmentation: low silhouette (0.17) and sensitivity to preprocessing — segments are operational groupings.
- Recommendations: personalisation adds almost nothing over popularity at commodity level (NDCG@5 0.306 vs 0.297).
- Forecast: no model beats a simple 8-week mean; intervals are conditional on the window.
- Optimisation: ignores halo, cannibalisation, stockpiling, traffic and competitor effects; elasticities are associations; default plan is empty.
- Float64 analytics: sub-cent residue (63 source values with scientific notation) is ignored and disclosed.

## 3. Engineering limits and technical debt
- **Windows/Python 3.13 not yet executed** — all verification ran on Linux (Python 3.12.3). Pins were resolved there; Windows wheel availability must be confirmed by running `docs/INSTALL_WINDOWS.md`.
- **No UI screenshots** were produced (no browser in the build environment).
- **Legacy Modules 01–03** have no unit tests (validated by recorded runs only); Modules 01–05 contain duplicated helpers (`_sha256` variants) and a few broad `except Exception` blocks. They were deliberately not modified to preserve validated work.
- **Module 04 bulk evidence (1.7 GB) is external** and not shipped; nothing depends on it.
- Raw Dunnhumby CSVs are not shipped (licensing/size); rebuild requires obtaining them.
- Streamlit scenario comparison is stored per browser session only.
- Peak memory of a full pipeline run is ~2.5 GB.
- The bibliography is **unverified** (see `docs/research_bibliography.md`).
- Production metadata from Module 05 still records absolute paths from the original machine (immutable historical evidence; a normalised sidecar exists).
