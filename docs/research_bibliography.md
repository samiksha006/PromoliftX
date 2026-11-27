# PromoLift X — Research Bibliography

## Rules

1. An entry is added **only when the source is actually consulted for a methodological decision**, and the note says which decision it supports.
2. Every entry has: authors, year, title, venue/publisher, DOI or stable URL, a methodology note, the module(s) it supports, and a **verification status**.
3. Status values: `UNVERIFIED` (bibliographic details written from memory; must be checked against the publisher/DOI resolver before the final report), `VERIFIED` (checked; record date and checker), `LIBRARY-DOC` (official documentation; record the version consulted).
4. No DOI or finding may be added without checking. If unsure, leave the DOI blank and keep `UNVERIFIED`.
5. Literature justifies methodology; it is not decoration. Results are never attributed to a source unless read.

**Current state: all entries below are `UNVERIFIED`. None has yet been consulted for a project decision. This list is the planned reading list, not evidence.**

## Dataset

| Ref | Authors | Year | Title | Publisher | URL/DOI | Supports | Status |
|---|---|---|---|---|---|---|---|
| D1 | dunnhumby | n/a | *The Complete Journey* dataset user guide (PDF in `data/raw/`) | dunnhumby | local file; public source to be recorded | Table semantics, `DAY`/`WEEK_NO`, discount fields (all modules) | Local document; section citations to be added when used |

## Statistics (Module 06, 07, 10)

| Ref | Authors | Year | Title | Venue | DOI / URL | Supports | Status |
|---|---|---|---|---|---|---|---|
| S1 | Benjamini, Y.; Hochberg, Y. | 1995 | Controlling the false discovery rate: a practical and powerful approach to multiple testing | *J. Royal Statistical Society B* 57(1):289–300 | 10.1111/j.2517-6161.1995.tb02031.x | Multiple-testing correction (06) | UNVERIFIED |
| S2 | Cohen, J. | 1988 | *Statistical Power Analysis for the Behavioral Sciences* (2nd ed.) | Lawrence Erlbaum / Routledge | — | Effect-size conventions (06) | UNVERIFIED |

## Segmentation and customer analytics (Module 07)

| Ref | Authors | Year | Title | Venue | DOI / URL | Supports | Status |
|---|---|---|---|---|---|---|---|
| C1 | Rousseeuw, P. J. | 1987 | Silhouettes: a graphical aid to the interpretation and validation of cluster analysis | *J. Computational and Applied Mathematics* 20:53–65 | 10.1016/0377-0427(87)90125-7 | Silhouette score | UNVERIFIED |
| C2 | Davies, D. L.; Bouldin, D. W. | 1979 | A cluster separation measure | *IEEE TPAMI* PAMI-1(2):224–227 | 10.1109/TPAMI.1979.4766909 | Davies–Bouldin index | UNVERIFIED |
| C3 | Caliński, T.; Harabasz, J. | 1974 | A dendrite method for cluster analysis | *Communications in Statistics* 3(1):1–27 | 10.1080/03610927408827101 | Calinski–Harabasz score | UNVERIFIED |
| C4 | Fader, P. S.; Hardie, B. G. S.; Lee, K. L. | 2005 | "Counting your customers" the easy way: an alternative to the Pareto/NBD model | *Marketing Science* 24(2):275–284 | 10.1287/mksc.1040.0098 | Recency/frequency modeling context (07, 08) | UNVERIFIED |

## Prediction and forecasting (Module 08)

| Ref | Authors | Year | Title | Venue | DOI / URL | Supports | Status |
|---|---|---|---|---|---|---|---|
| P1 | Hyndman, R. J.; Athanasopoulos, G. | 2021 | *Forecasting: Principles and Practice* (3rd ed.) | OTexts | https://otexts.com/fpp3/ | Forecast baselines, time-series cross-validation | UNVERIFIED |
| P2 | scikit-learn developers | version TBD | User guide: model evaluation, calibration, cross-validation | scikit-learn | https://scikit-learn.org/stable/ | Metrics, calibration, pipelines | LIBRARY-DOC (record version when used) |

## Causal inference and promotion effects (Modules 09, 10)

| Ref | Authors | Year | Title | Venue | DOI / URL | Supports | Status |
|---|---|---|---|---|---|---|---|
| I1 | Imbens, G. W.; Rubin, D. B. | 2015 | *Causal Inference for Statistics, Social, and Biomedical Sciences* | Cambridge University Press | — | Potential outcomes, assumptions, overlap | UNVERIFIED |
| I2 | Rosenbaum, P. R.; Rubin, D. B. | 1983 | The central role of the propensity score in observational studies for causal effects | *Biometrika* 70(1):41–55 | 10.1093/biomet/70.1.41 | Propensity scores, balance | UNVERIFIED |
| I3 | Goodman-Bacon, A. | 2021 | Difference-in-differences with variation in treatment timing | *J. Econometrics* 225(2):254–277 | 10.1016/j.jeconom.2021.03.014 | Why staggered/overlapping campaigns bias two-way fixed-effects DiD | UNVERIFIED |
| I4 | Callaway, B.; Sant'Anna, P. H. C. | 2021 | Difference-in-differences with multiple time periods | *J. Econometrics* 225(2):200–230 | 10.1016/j.jeconom.2020.12.001 | Staggered-adoption DiD estimators | UNVERIFIED |
| I5 | Chernozhukov, V. et al. | 2018 | Double/debiased machine learning for treatment and structural parameters | *The Econometrics Journal* 21(1):C1–C68 | 10.1111/ectj.12097 | Doubly robust / DML (10) | UNVERIFIED |
| I6 | Wager, S.; Athey, S. | 2018 | Estimation and inference of heterogeneous treatment effects using random forests | *J. American Statistical Association* 113(523):1228–1242 | 10.1080/01621459.2017.1319839 | Causal forests, only if justified (10) | UNVERIFIED |
| I7 | Cinelli, C.; Hazlett, C. | 2020 | Making sense of sensitivity: extending omitted variable bias | *J. Royal Statistical Society B* 82(1):39–67 | 10.1111/rssb.12348 | Sensitivity to unmeasured confounding (10) | UNVERIFIED |
| I8 | DoWhy / EconML / statsmodels documentation | version TBD | Official docs | py-why; statsmodels | https://github.com/py-why/dowhy , https://github.com/py-why/EconML , https://www.statsmodels.org/stable/ | Implementation assumptions | LIBRARY-DOC |

## Price sensitivity (Module 09)

Sources on panel/fixed-effects demand estimation and identification of price elasticity **have not yet been selected**. They will be chosen during `module09_design.md` and recorded here only after being read.

## Explainability (Module 12)

| Ref | Authors | Year | Title | Venue | DOI / URL | Supports | Status |
|---|---|---|---|---|---|---|---|
| X1 | Lundberg, S. M.; Lee, S.-I. | 2017 | A unified approach to interpreting model predictions | NeurIPS 30 | arXiv:1705.07874 | SHAP (predictive attribution, not causal) | UNVERIFIED |

## Optimization (Module 11)

| Ref | Authors | Year | Title | Venue | DOI / URL | Supports | Status |
|---|---|---|---|---|---|---|---|
| O1 | Google OR-Tools documentation | version TBD | Optimization guides | Google | https://developers.google.com/optimization | LP/MIP modeling (only if installed and justified) | LIBRARY-DOC |

## Verification log

| Date | Ref(s) | Checked by | Outcome |
|---|---|---|---|
| — | — | — | No verification performed yet |
