# Module 05 — Household Identity Policy

Status: binding for Modules 06–14. Introduced by the Module 05 addendum.

## 1. Rule

1. **`household_key` is the authoritative household identifier.** It is present and non-null on every fact row and identifies all 2,500 transacting households.
2. **`household_dim_key` must not be used** for household-level customer counts, segmentation, RFM analysis, cohorting, ranking, or any household-level behavioral analytics.
3. `household_dim_key` is permitted for one purpose only: joining `fact_transactions` to `dim_household` to obtain demographic attributes. Such joins must be explicit, marked `policy-allow` in SQL, and followed by grouping on `household_key`.
4. Household-level analyses must state their denominator: all 2,500 households, or the 801 with a demographic record.

## 2. Why

Only 801 households have a record in `hh_demographic.csv`. The pipeline maps every other household to one shared `__UNKNOWN__` member so the fact table has no dangling foreign keys. That is a valid referential design, but it makes `household_dim_key` take only **802 distinct values for 2,500 households**.

Grouping by it merges 1,699 households into one entity (`tests/test_module05_addendum.py::test_hazard_demonstration_dim_key_grouping_merges_households` demonstrates this on synthetic data). Counting distinct `household_dim_key` yields 802, not 2,500.

## 3. Three different kinds of "unknown"

| Concept | What it is | Where | Scale (verified independently) |
|---|---|---|---|
| **Missing demographic record** | The household appears in transactions but not in `hh_demographic.csv`. A fact about the source data. | Absent from the source file | 1,699 households; 1,168,429 fact rows (45.0%) |
| **`__UNKNOWN__` dimension member** | A technical placeholder row in `dim_household` (`is_unknown_member = true`, all demographic attributes null) that absorbs the missing records. Not a household. | `dim_household` (1 row), `household_dim_key` | 1 member, referenced by the 1,168,429 rows above |
| **Literal demographic category** | A real source value for a household that *does* have a record, e.g. `HOMEOWNER_DESC = 'Unknown'`, `KID_CATEGORY_DESC = 'None/Unknown'`. | `dim_household` attribute values | Belongs to the 801 households with records |

These must never be merged, recoded into one another, or imputed. A household with `HOMEOWNER_DESC = 'Unknown'` has a demographic record whose homeowner status is unknown; a household without a record has no demographic attributes at all.

## 4. Coverage facts

| Group | Households | Fact rows | Exact SALES_VALUE (from raw) |
|---|---:|---:|---:|
| With demographic record | 801 | 1,427,303 | 4,497,716.26 |
| No demographic record | 1,699 | 1,168,429 | 3,559,746.82 |

Source: `reports/validation/module05_value_fidelity_report.md`. Sums are exact to the cent; the sub-cent residue in the raw JSON comes from 63 source values stored with scientific notation (see `docs/module05_numeric_representation.md`).

**Selection caution (descriptive, not a test):** in `reports/roadmap/data_risk_profile.json` the two groups differ on observed behavior: median total sales 4,676.43 vs 1,396.93, median active weeks 73 vs 36, and 94.9% vs 48.5% appearing in `campaign_table`. Any analysis restricted to households with demographics is a different population from all households. This is why the denominator must be stated (rule 4).

## 5. Enforcement

- `tests/test_household_identity_policy.py` fails if `household_dim_key` appears in `src/` outside `src/data/module05/`, or in `sql/analytical/`, without a `policy-allow` marker.
- `sql/analytical/module05_examples.sql` examples 3, 4, 6, 7 were corrected and example 8 added; each is executed against synthetic data in `tests/test_module05_addendum.py`.
- Missing records must never be treated as `0`, a default category, or an inferred demographic.
