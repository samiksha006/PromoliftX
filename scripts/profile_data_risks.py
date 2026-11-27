"""Read-only descriptive profile of data risks relevant to Modules 06-11.

Uses pyarrow + stdlib only. Output is DESCRIPTIVE (observed counts), not
inferential. Run:
    python scripts/profile_data_risks.py --fact <fact.parquet> --raw-dir <csv dir> --out <new.json>
"""
import argparse, csv, json, statistics, sys
from pathlib import Path
import pyarrow as pa, pyarrow.compute as pc, pyarrow.parquet as pq


def read_csv(path):
    with open(path, encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def n(x):
    return int(x.as_py() if hasattr(x, "as_py") else x)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--fact", required=True); ap.add_argument("--raw-dir", required=True); ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    out = Path(a.out)
    if out.exists():
        sys.exit(f"refusing to overwrite {out}")
    raw = Path(a.raw_dir)
    t = pq.read_table(a.fact, columns=["household_key", "household_dim_key", "BASKET_ID", "DAY", "WEEK_NO", "QUANTITY",
                                        "SALES_VALUE", "RETAIL_DISC", "COUPON_DISC", "COUPON_MATCH_DISC"])
    sv = pc.cast(t["SALES_VALUE"], pa.float64()); rd = pc.cast(t["RETAIL_DISC"], pa.float64())
    cd = pc.cast(t["COUPON_DISC"], pa.float64()); cm = pc.cast(t["COUPON_MATCH_DISC"], pa.float64())
    q = t["QUANTITY"]; rows = t.num_rows
    R = {"fact_rows": rows}

    qs = pc.quantile(pc.cast(q, pa.float64()), q=[0.5, 0.9, 0.99, 0.999, 0.9999]).to_pylist()
    R["quantity"] = {"min": n(pc.min(q)), "max": n(pc.max(q)), "quantiles_50_90_99_99.9_99.99": qs,
                     **{f"rows_gt_{k}": n(pc.sum(pc.greater(q, k))) for k in (10, 100, 1000, 10000)},
                     "rows_eq_0": n(pc.sum(pc.equal(q, 0))), "rows_lt_0": n(pc.sum(pc.less(q, 0)))}
    zs = pc.equal(sv, 0)
    R["zero_sales"] = {"rows_sales_eq_0": n(pc.sum(zs)),
                       "of_which_qty_gt_0": n(pc.sum(pc.and_(zs, pc.greater(q, 0)))),
                       "of_which_qty_eq_0": n(pc.sum(pc.and_(zs, pc.equal(q, 0)))),
                       "rows_sales_lt_0": n(pc.sum(pc.less(sv, 0))),
                       "rows_qty_eq_0_and_sales_ne_0": n(pc.sum(pc.and_(pc.equal(q, 0), pc.not_equal(sv, 0)))),
                       "zero_sales_rows_with_nonzero_coupon_disc": n(pc.sum(pc.and_(zs, pc.not_equal(cd, 0)))),
                       "zero_sales_rows_with_nonzero_retail_disc": n(pc.sum(pc.and_(zs, pc.not_equal(rd, 0))))}
    def sign(c):
        return {"lt_0": n(pc.sum(pc.less(c, 0))), "eq_0": n(pc.sum(pc.equal(c, 0))), "gt_0": n(pc.sum(pc.greater(c, 0))),
                "min": pc.min(c).as_py(), "max": pc.max(c).as_py()}
    R["discount_sign"] = {"RETAIL_DISC": sign(rd), "COUPON_DISC": sign(cd), "COUPON_MATCH_DISC": sign(cm),
                          "rows_abs_retail_disc_gt_sales_value": n(pc.sum(pc.greater(pc.abs(rd), sv)))}
    day, wk = t["DAY"], t["WEEK_NO"]
    expect = pc.add(pc.cast(pc.divide(pc.subtract(day, 1), 7), pa.int64()), 1)
    R["time"] = {"day_min": n(pc.min(day)), "day_max": n(pc.max(day)), "week_min": n(pc.min(wk)), "week_max": n(pc.max(wk)),
                 "rows_where_week_ne_ceil_day_over_7": n(pc.sum(pc.not_equal(expect, wk))),
                 "distinct_days": len(pc.unique(day)), "distinct_weeks": len(pc.unique(wk))}

    desc = read_csv(raw / "campaign_desc.csv"); ct = read_csv(raw / "campaign_table.csv"); cr = read_csv(raw / "coupon_redempt.csv")
    hh_demo = {r["household_key"] for r in read_csv(raw / "hh_demographic.csv")}
    win = {d["CAMPAIGN"]: (int(d["START_DAY"]), int(d["END_DAY"]), d["DESCRIPTION"]) for d in desc}
    dmax = R["time"]["day_max"]
    per_camp = {}
    for r in ct:
        per_camp.setdefault(r["CAMPAIGN"], set()).add(r["household_key"])
    R["campaigns"] = {
        "windows": {c: {"start_day": s, "end_day": e, "type": d, "households_assigned": len(per_camp.get(c, ())),
                        "ends_after_last_transaction_day": e > dmax,
                        "fraction_of_window_observed": round(max(0, min(e, dmax) - s + 1) / (e - s + 1), 3)}
                    for c, (s, e, d) in sorted(win.items(), key=lambda kv: int(kv[0]))},
        "campaign_table_rows": len(ct), "households_in_any_campaign": len({r["household_key"] for r in ct}),
        "earliest_campaign_start_day": min(s for s, _, _ in win.values()),
        "redemption_rows": len(cr), "redemption_households": len({r["household_key"] for r in cr}),
        "redemptions_outside_campaign_window": sum(1 for r in cr if not (win[r["CAMPAIGN"]][0] <= int(r["DAY"]) <= win[r["CAMPAIGN"]][1])),
        "redemptions_by_household_not_assigned_to_that_campaign": sum(1 for r in cr if r["household_key"] not in per_camp.get(r["CAMPAIGN"], set())),
    }

    agg = t.group_by("household_key").aggregate([("SALES_VALUE", "sum"), ("BASKET_ID", "count_distinct"),
                                                  ("WEEK_NO", "count_distinct"), ("DAY", "min"), ("DAY", "max")])
    sv_h = pc.cast(agg["SALES_VALUE_sum"], pa.float64()).to_pylist()
    hh = agg["household_key"].to_pylist(); bk = agg["BASKET_ID_count_distinct"].to_pylist(); wks = agg["WEEK_NO_count_distinct"].to_pylist()
    ca = {r["household_key"] for r in ct}; red = {r["household_key"] for r in cr}
    groups = {"with_demographic_record": [], "no_demographic_record": []}
    for i, h in enumerate(hh):
        groups["with_demographic_record" if h in hh_demo else "no_demographic_record"].append(i)
    def summ(idx):
        f = lambda v: [v[i] for i in idx]
        return {"households": len(idx), "total_sales_median": round(statistics.median(f(sv_h)), 2), "total_sales_mean": round(statistics.mean(f(sv_h)), 2),
                "baskets_median": statistics.median(f(bk)), "active_weeks_median": statistics.median(f(wks)),
                "share_in_campaign_table": round(sum(hh[i] in ca for i in idx) / len(idx), 3),
                "share_with_any_redemption": round(sum(hh[i] in red for i in idx) / len(idx), 3)}
    R["demographic_selection_descriptive"] = {g: summ(i) for g, i in groups.items()}
    R["household_activity"] = {"households": len(hh), "active_weeks_min": min(wks), "active_weeks_median": statistics.median(wks),
                               "active_weeks_max": max(wks), "households_active_in_all_distinct_weeks": sum(w == R["time"]["distinct_weeks"] for w in wks)}
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(R, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(R, indent=1))

if __name__ == "__main__":
    main()
