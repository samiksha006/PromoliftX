# Promotion Optimisation & Simulation

**What this is:** a scenario tool that shows what a promotion would need to achieve to pay off. **What it is not:** a profit forecast. The dataset contains no product costs,
margins or promotion costs, so every profit figure depends on assumptions you set.

## Decision
`z[s,c,d]` = share of segment *s* offered discount depth *d* on commodity *c* during a promotion of *T* weeks.

## Inputs by evidence type
| Input | Evidence | Source |
|---|---|---|
| Segment sizes; weekly non-fuel spend per household by segment × commodity (last 26 weeks) | **Observed** | transaction data, segmentation |
| Commodity price elasticity | **Estimated** association | Phase 5 per-product estimates, shrunk toward the pooled −0.94 with weight n/(n+5), capped at 0 |
| Margin *m* (default 25%), contact cost per offer (default $0.02), promotion length (4 weeks), budget (2% of baseline spend), discount depths, commodity limit | **Assumption** | `config/promolift.toml` / sidebar — illustrative defaults, **no margin default exists in the model code** |

## Response and economics (per household, per commodity)
Baseline revenue over the promotion `R0 = T × w`; volume multiplier `u(d) = (1−d)^ε`; cost per unit held at `(1−m)` of regular price.
- incremental revenue = `R0 (u(d)(1−d) − 1)`
- incremental profit = `R0 (u(d)(m−d) − m) − κ`
- promotion cost = `R0 u(d) d + κ` (discount given on all promoted units + contact cost)

**Not modelled:** halo or cannibalisation, stockpiling, extra store traffic, competitor reaction, lasting effects, and discounts already present in baselines. The elasticities are observational associations.

## Optimisation
Mixed-integer linear program (`scipy.optimize.milp`, HiGHS): maximise the chosen objective (incremental profit or incremental revenue) subject to
(1) total promotion cost ≤ budget, (2) at most *K* commodities promoted (binary indicators), (3) Σ_d z[s,c,d] ≤ reach cap × indicator, (4) optional segment / commodity restrictions.
Validated in tests: equals brute-force enumeration when the budget is slack; equals the analytic fractional-knapsack value for a single discount level; satisfies all constraints when the budget binds; monotone in margin, budget, response strength and contact cost.

## Break-even
A discount *d* breaks even on profit (ignoring contact cost) when `(1−d)^ε (m−d) = m`, i.e. at `ε* = ln(m/(m−d)) / ln(1−d)`. At *m* = 25% and *d* = 10%, `ε* = −4.85`; a discount deeper than the margin can never break even.

## Findings on this dataset
- With the estimated associations (commodity elasticities −0.3 to −1.9, median −0.94) **no discount improves incremental profit at plausible margins**, so the default optimal plan is **empty** — reported as a finding.
- **Frontier (scenario grid, shipped run):** at the estimated response (1×) no margin up to 40% makes any promotion profitable. Profit first appears at 40% margin with 1.5× response ($34), 30% with 2× ($14) and 25% with 3× ($335); at margins ≤ 20% none of the grid cells is profitable. The Simulator's margin × response grid and break-even tab show this. With margin 40% and 3× response, the optimiser spends the full budget ($5,939) for a simulated profit of $3,711 — **an assumption-driven scenario, not a result about the real business**.
- Promotions can also pay through traffic, loyalty or halo effects that this model does not represent.

## Using the app
Sidebar: margin, contact cost, length, budget %, discount depths, commodity limit, reach cap, response strength, objective, target segments and commodities. Tabs: optimised plan; manual scenario; scenario comparison (saved in the browser session); sensitivity (tornado + margin × response heat map); break-even; inputs & assumptions. Every output carries the label "Simulated (assumption-based)".
