"""Deterministic synthetic retail world with KNOWN effects, used by tests of every phase.

Built-in ground truth: assigned households shop ~40% more often during campaign windows (uplift),
products sell more units in weeks with deeper discounts (price response), ~20% of households stop
shopping at a random week (inactivity), ~70% of households have a demographic record.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

from src.settings import DEFAULT_CONFIG, Settings, load_settings

CAMPAIGN_WINDOWS = {1: (150, 200), 2: (210, 260), 3: (300, 350), 4: (400, 450), 5: (500, 550), 6: (600, 650)}
DISCOUNTS = np.array([0.0, 0.1, 0.2, 0.3])
COVERED_STORES = 12
COVERED_STORE_IDS = [f"s{i}" for i in range(1, COVERED_STORES + 1)]


@dataclass
class World:
    fact: pd.DataFrame
    dim_product: pd.DataFrame
    dim_household: pd.DataFrame
    campaign_desc: pd.DataFrame
    campaign_table: pd.DataFrame
    coupon: pd.DataFrame
    coupon_redempt: pd.DataFrame
    hh_demographic: pd.DataFrame
    causal_product_week: pd.DataFrame
    churn_week: dict[str, int]


def _day(week: int, dow: int) -> int:
    return int(min(711, max(1, 7 * (week - 1) - 1 + dow)))


def make_world(n_hh: int = 120, seed: int = 7, uplift: float = 1.4, n_weeks: int = 102) -> World:
    rng = np.random.default_rng(seed)
    hh = [f"h{i:03d}" for i in range(n_hh)]
    n_demo = int(0.7 * n_hh)
    prod_ids = [str(i) for i in range(1, 61)]
    fuel_ids = ["9001", "9002"]
    comm = {p: f"C{(int(p) - 1) % 6}" for p in prod_ids}
    dept = {c: f"D{int(c[1]) // 2}" for c in set(comm.values())}
    dp = pd.DataFrame({"PRODUCT_ID": prod_ids + fuel_ids,
                       "MANUFACTURER": [str(1 + int(p) % 7) for p in prod_ids] + ["99", "99"],
                       "DEPARTMENT": [dept[comm[p]] for p in prod_ids] + ["KIOSK-GAS", "KIOSK-GAS"],
                       "BRAND": ["National"] * 60 + ["Private"] * 2,
                       "COMMODITY_DESC": [comm[p] for p in prod_ids] + ["FUEL", "COUPON/MISC ITEMS"],
                       "SUB_COMMODITY_DESC": [f"S{p}" for p in prod_ids] + ["GASOLINE-REG UNLEADED"] * 2,
                       "CURR_SIZE_OF_PRODUCT": [""] * 62})
    price = {p: float(rng.uniform(1.0, 8.0)) for p in prod_ids}
    weeks = np.arange(1, n_weeks + 1)
    disc_pw = {p: rng.choice(DISCOUNTS, size=n_weeks, p=[0.6, 0.15, 0.15, 0.10]) for p in prod_ids}
    dh = pd.DataFrame({"household_key": hh[:n_demo], "classification_1": "A", "classification_2": "B", "classification_3": "C",
                       "HOMEOWNER_DESC": rng.choice(["Homeowner", "Renter", "Unknown"], n_demo), "classification_5": "E",
                       "classification_4": "D", "KID_CATEGORY_DESC": rng.choice(["None/Unknown", "1", "2"], n_demo), "is_unknown_member": False})
    dim_household = pd.concat([dh, pd.DataFrame([{"household_key": "__UNKNOWN__", "is_unknown_member": True}])], ignore_index=True)
    hh_demo = dh.drop(columns=["is_unknown_member"])

    p_shop = rng.uniform(0.25, 0.85, n_hh)
    churn_week = {h: int(rng.integers(40, 95)) for h, c in zip(hh, rng.random(n_hh) < 0.2) if c}
    assigned = {c: set() for c in CAMPAIGN_WINDOWS}
    ct_rows = []
    for c in CAMPAIGN_WINDOWS:
        share = 0.6 if c % 2 else 0.3
        for h in hh:
            if rng.random() < share:
                assigned[c].add(h)
                ct_rows.append({"DESCRIPTION": "TypeA" if c % 2 else "TypeB", "household_key": h, "CAMPAIGN": c})
    cd = pd.DataFrame([{"DESCRIPTION": "TypeA" if c % 2 else "TypeB", "CAMPAIGN": c, "START_DAY": s, "END_DAY": e} for c, (s, e) in CAMPAIGN_WINDOWS.items()])
    prefs = rng.dirichlet(np.ones(len(prod_ids)) * 0.5, n_hh)
    rows, redemptions = [], []
    basket_no = 0
    for i, h in enumerate(hh):
        for w in weeks:
            if w > churn_week.get(h, 10_000):
                break
            day0 = _day(w, 3)
            in_camp = [c for c, (s, e) in CAMPAIGN_WINDOWS.items() if s <= day0 <= e and h in assigned[c]]
            p = min(0.97, p_shop[i] * (uplift if in_camp else 1.0))
            if rng.random() >= p:
                continue
            basket_no += 1
            bid = f"b{basket_no:07d}"
            day = _day(w, int(rng.integers(0, 7)))
            n_lines = 2 + int(rng.poisson(3))
            w_prod = prefs[i] * (1.0 + 3.0 * np.array([disc_pw[q][w - 1] for q in prod_ids]))
            chosen = rng.choice(len(prod_ids), size=n_lines, p=w_prod / w_prod.sum())
            for k in chosen:
                q = prod_ids[k]
                d = float(disc_pw[q][w - 1])
                qty = int(rng.integers(1, 4))
                gross = round(price[q] * qty, 2)
                retail = -round(gross * d * 0.7, 2)
                match = -round(gross * d * 0.3, 2)
                rows.append((h, bid, day, q, qty, round(gross + retail + match, 2), "s1", retail, "1200", (day + 1) // 7 + 1, 0.0, match))
            if rng.random() < 0.08:
                rows.append((h, bid, day, "9001", 12000, 40.0, "s1", 0.0, "1200", (day + 1) // 7 + 1, 0.0, 0.0))
            if in_camp and rng.random() < 0.15:
                redemptions.append({"household_key": h, "DAY": day, "COUPON_UPC": f"U{in_camp[0]}", "CAMPAIGN": in_camp[0]})
    fact = pd.DataFrame(rows, columns=["household_key", "BASKET_ID", "DAY", "PRODUCT_ID", "QUANTITY", "SALES_VALUE", "STORE_ID",
                                       "RETAIL_DISC", "TRANS_TIME", "WEEK_NO", "COUPON_DISC", "COUPON_MATCH_DISC"])
    fact.insert(2, "household_dim_key", np.where(fact["household_key"].isin(hh[:n_demo]), fact["household_key"], "__UNKNOWN__"))
    fact.insert(0, "source_row_id", [f"txn_srcrow_{i:010d}" for i in range(1, len(fact) + 1)])
    coupon = pd.DataFrame([{"COUPON_UPC": f"U{c}", "PRODUCT_ID": prod_ids[c], "CAMPAIGN": c} for c in CAMPAIGN_WINDOWS])
    cpw = []          # like the real source: only FEATURED product-weeks have records
    for p in prod_ids:
        for w in weeks:
            d = disc_pw[p][w - 1]
            if d > 0 or rng.random() < 0.1:
                n = int(rng.integers(3, COVERED_STORES + 1))
                cpw.append((p, int(w), n, int(rng.binomial(n, 0.7 if d > 0 else 0.3)), int(rng.binomial(n, 0.5 if d > 0 else 0.3))))
    causal = pd.DataFrame(cpw, columns=["PRODUCT_ID", "WEEK_NO", "store_rows", "display_rows", "mailer_rows"])
    return World(fact, dp, dim_household, cd, pd.DataFrame(ct_rows), coupon, pd.DataFrame(redemptions), hh_demo, causal, churn_week)


def _decimal_array(values) -> pa.Array:
    return pa.array([Decimal(f"{v:.2f}") for v in values], type=pa.decimal128(38, 24))


def write_module05(world: World, base: Path, run_name: str = "20000101T000000Z-synth0000") -> Path:
    run = base / run_name
    run.mkdir(parents=True)
    f = world.fact
    table = pa.table({
        "source_row_id": f["source_row_id"], "household_key": f["household_key"], "household_dim_key": f["household_dim_key"],
        "BASKET_ID": f["BASKET_ID"], "DAY": pa.array(f["DAY"], pa.int64()), "PRODUCT_ID": f["PRODUCT_ID"],
        "QUANTITY": pa.array(f["QUANTITY"], pa.int64()), "SALES_VALUE": _decimal_array(f["SALES_VALUE"]), "STORE_ID": f["STORE_ID"],
        "RETAIL_DISC": _decimal_array(f["RETAIL_DISC"]), "TRANS_TIME": f["TRANS_TIME"], "WEEK_NO": pa.array(f["WEEK_NO"], pa.int64()),
        "COUPON_DISC": _decimal_array(f["COUPON_DISC"]), "COUPON_MATCH_DISC": _decimal_array(f["COUPON_MATCH_DISC"])})
    pq.write_table(table, run / "fact_transactions.parquet")
    world.dim_product.to_parquet(run / "dim_product.parquet", index=False)
    world.dim_household.to_parquet(run / "dim_household.parquet", index=False)
    outs = {}
    for name in ("fact_transactions", "dim_product", "dim_household"):
        p = run / f"{name}.parquet"
        outs[name] = {"path": p.name, "row_count": pq.ParquetFile(p).metadata.num_rows, "sha256": hashlib.sha256(p.read_bytes()).hexdigest(), "size_bytes": p.stat().st_size}
    (run / "module05_metadata.json").write_text(json.dumps({"outputs": outs, "inputs": {}}), encoding="utf-8")
    return run


def write_staged(world: World, staged: Path) -> None:
    staged.mkdir(parents=True, exist_ok=True)
    tables = {"campaign_desc": world.campaign_desc, "campaign_table": world.campaign_table, "coupon": world.coupon,
              "coupon_redempt": world.coupon_redempt, "hh_demographic": world.hh_demographic,
              "causal_product_week": world.causal_product_week}
    meta = {"tables": {}}
    for name, df in tables.items():
        df.to_parquet(staged / f"{name}.parquet", index=False)
        meta["tables"][name] = {"rows": int(len(df))}
        if name == "causal_product_week":
            meta["tables"][name].update(distinct_stores=COVERED_STORES, store_ids=COVERED_STORE_IDS)
    (staged / "staging_promotions_metadata.json").write_text(json.dumps(meta), encoding="utf-8")


def synthetic_settings(tmp: Path, world: World | None = None, **env: str) -> tuple[Settings, World]:
    world = world or make_world()
    write_module05(world, tmp / "module05")
    write_staged(world, tmp / "staged")
    e = {"PROMOLIFTX_MODULE05_DIR": str(tmp / "module05"), "PROMOLIFTX_STAGED_PROMOTIONS_DIR": str(tmp / "staged"),
         "PROMOLIFTX_ANALYTICS_DIR": str(tmp / "analytics"), "PROMOLIFTX_MODELS_DIR": str(tmp / "models"),
         "PROMOLIFTX_LOGS_DIR": str(tmp / "logs"), **env}
    return load_settings(DEFAULT_CONFIG, env=e, project_root=tmp), world
