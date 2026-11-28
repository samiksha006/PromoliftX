"""Campaign-response model: will an ASSIGNED household redeem at least one coupon during the campaign?

Unit = (household, campaign) assignment. Features use only information available BEFORE the campaign start (history window,
prior campaigns assigned, redemptions that happened before the start, campaign properties known in advance). Only fully observed
campaigns are modelled (redemption labels of campaigns ending after the last observed day would be censored). Splits are temporal
and purged: training campaigns must END before the validation start; validation campaigns must end before the test start.
Overlapping campaigns mean concurrent campaigns can share information; the purge removes that between splits.
"""

from __future__ import annotations

from typing import Any, Mapping

import numpy as np
import pandas as pd
from sklearn.inspection import permutation_importance
from sklearn.metrics import average_precision_score

from src.ml import metrics as M
from src.ml.inactivity import _hgb, _household_group, _lr
from src.promotions.did import BasketIndex

FEATURES = ["pre_spend", "pre_baskets", "days_since_last_basket", "history_baskets", "n_prior_campaigns_assigned", "n_prior_redemptions",
            "n_prior_redeemed_campaigns", "type_A", "type_B", "type_C", "duration_days", "campaign_coupons", "campaign_coupon_products", "has_demographic_record"]


def build_dataset(hc: pd.DataFrame, desc: pd.DataFrame, overview: pd.DataFrame, cr: pd.DataFrame, bi: BasketIndex, demo: set[str], history_days: int,
                  last_day: int) -> pd.DataFrame:
    idx = {h: i for i, h in enumerate(bi.households)}
    ov = overview.set_index("CAMPAIGN")
    start = desc.set_index("CAMPAIGN")["START_DAY"].to_dict()
    cr = cr.copy()
    rows = []
    for c, g in hc.groupby("CAMPAIGN"):
        s = int(start[c])
        pre_sum = bi.window_sum(s - history_days, s - 1)
        pre_cnt = bi.window_count(s - history_days, s - 1)
        m = bi.day < s
        last = np.full(len(bi.households), -1.0)
        np.maximum.at(last, bi.code[m], bi.day[m].astype(float))
        hist_cnt = np.bincount(bi.code[m], minlength=len(bi.households))
        prior_red = cr[cr["DAY"] < s]
        n_red = prior_red.groupby("household_key").size()
        n_red_c = prior_red.groupby("household_key")["CAMPAIGN"].nunique()
        prior_assign = hc[hc["CAMPAIGN"].map(start) < s].groupby("household_key").size()
        hi = g["household_key"].map(idx).to_numpy()
        d = pd.DataFrame({
            "household_key": g["household_key"].to_numpy(), "CAMPAIGN": c, "y": g["redeemed"].to_numpy().astype(int),
            "pre_spend": pre_sum[hi], "pre_baskets": pre_cnt[hi],
            "days_since_last_basket": np.where(last[hi] >= 0, s - last[hi], float(history_days * 2)),
            "history_baskets": hist_cnt[hi],
            "n_prior_campaigns_assigned": g["household_key"].map(prior_assign).fillna(0).to_numpy(),
            "n_prior_redemptions": g["household_key"].map(n_red).fillna(0).to_numpy(),
            "n_prior_redeemed_campaigns": g["household_key"].map(n_red_c).fillna(0).to_numpy(),
            "campaign_type": g["campaign_type"].to_numpy(), "start_day": s, "end_day": int(g["END_DAY"].iloc[0]),
            "duration_days": int(ov.loc[c, "duration_days"]), "campaign_coupons": int(ov.loc[c, "coupons"]),
            "campaign_coupon_products": int(ov.loc[c, "coupon_products"]), "observed_fraction": float(ov.loc[c, "observed_fraction"]),
            "has_demographic_record": g["household_key"].isin(demo).to_numpy().astype(int)})
        rows.append(d)
    out = pd.concat(rows, ignore_index=True)
    for t in ("A", "B", "C"):
        out[f"type_{t}"] = (out["campaign_type"] == f"Type{t}").astype(int)
    return out


def split_campaigns(d: pd.DataFrame, val_start: int, test_start: int) -> dict[str, pd.DataFrame]:
    full = d[d["observed_fraction"] >= 1.0]
    train = full[full["end_day"] < val_start]
    val = full[(full["start_day"] >= val_start) & (full["end_day"] < test_start)]
    test = full[full["start_day"] >= test_start]
    return {"train": train, "validation": val, "test": test}


class _TypeRate:
    def fit(self, X: pd.DataFrame, y: np.ndarray) -> "_TypeRate":
        d = pd.DataFrame({"t": X["campaign_type"].to_numpy(), "y": y})
        self.rate = d.groupby("t")["y"].mean().to_dict()
        self.prior = float(np.mean(y))
        return self

    def score(self, X: pd.DataFrame) -> np.ndarray:
        return X["campaign_type"].map(self.rate).fillna(self.prior).to_numpy(dtype=float)


def run_campaign_response(d: pd.DataFrame, cfg: Mapping[str, Any]) -> dict[str, Any]:
    seed = int(cfg["seed"])
    sp = split_campaigns(d, int(cfg["campaign_val_start_day"]), int(cfg["campaign_test_start_day"]))
    tr, va, te = sp["train"], sp["validation"], sp["test"]
    sizes = {k: {"rows": int(len(v)), "campaigns": int(v["CAMPAIGN"].nunique()), "positives": int(v["y"].sum()), "base_rate": float(v["y"].mean()) if len(v) else np.nan} for k, v in sp.items()}
    if min(len(tr), len(va), len(te)) < 100 or min(v["y"].sum() for v in sp.values()) < 20:
        raise ValueError(f"campaign split too small for modelling: {sizes}")
    # hyperparameters on validation only
    cands: dict[str, tuple[str, Any]] = {f"logistic(C={c})": ("logistic", lambda c=c: _lr(c, seed)) for c in cfg["lr_c_grid"]}
    for dep, lr in cfg["hgb_grid"]:
        cands[f"hist_gb(depth={dep},lr={lr})"] = ("hist_gb", lambda dep=dep, lr=lr: _hgb(int(dep), float(lr), int(cfg["hgb_max_iter"]), seed))
    best: dict[str, tuple[float, str, Any]] = {}
    grid = []
    for name, (fam, make) in cands.items():
        ap = average_precision_score(va["y"], make().fit(tr[FEATURES], tr["y"]).predict_proba(va[FEATURES])[:, 1])
        grid.append({"candidate": name, "family": fam, "val_pr_auc": float(ap)})
        if fam not in best or ap > best[fam][0]:
            best[fam] = (ap, name, make)
    trva = pd.concat([tr, va], ignore_index=True)
    s_val, s_test, models = {}, {}, {}
    prior = float(tr["y"].mean())
    s_val["baseline: base rate"], s_test["baseline: base rate"] = np.full(len(va), prior), np.full(len(te), prior)
    tr_rate = _TypeRate().fit(tr, tr["y"].to_numpy())
    s_val["baseline: campaign-type rate"] = tr_rate.score(va)
    s_test["baseline: campaign-type rate"] = _TypeRate().fit(trva, trva["y"].to_numpy()).score(te)
    rule = lambda X, r: X["n_prior_redeemed_campaigns"].to_numpy(dtype=float) + 1e-3 * r.score(X)
    s_val["baseline: prior-redemption rule"] = rule(va, tr_rate)
    s_test["baseline: prior-redemption rule"] = rule(te, _TypeRate().fit(trva, trva["y"].to_numpy()))
    for fam, (ap, name, make) in best.items():
        label = f"{fam} [{name}]"
        s_val[label] = make().fit(tr[FEATURES], tr["y"]).predict_proba(va[FEATURES])[:, 1]
        m = make().fit(trva[FEATURES], trva["y"])
        s_test[label] = m.predict_proba(te[FEATURES])[:, 1]
        models[label] = m
    thr = {n: M.best_f1_threshold(va["y"].to_numpy(), s_val[n]) for n in s_val}
    rows = []
    for n in s_val:
        rows.append({"model": n, "split": "validation", **M.binary_metrics(va["y"].to_numpy(), s_val[n], thr[n])})
        rows.append({"model": n, "split": "test", **M.binary_metrics(te["y"].to_numpy(), s_test[n], thr[n])})
    metrics = pd.DataFrame(rows)
    names = [n for n in s_test if not n.startswith("baseline")]
    best_name = max(names, key=lambda n: metrics[(metrics.model == n) & (metrics.split == "validation")]["pr_auc"].item())
    imp = permutation_importance(models[best_name], te[FEATURES], te["y"], scoring="average_precision", n_repeats=int(cfg["permutation_repeats"]), random_state=seed)
    importance = pd.DataFrame({"feature": FEATURES, "pr_auc_drop_mean": imp.importances_mean, "pr_auc_drop_sd": imp.importances_std, "model": best_name}).sort_values("pr_auc_drop_mean", ascending=False).reset_index(drop=True)
    importance["note"] = "predictive importance on the test split; not a causal effect"
    cal = M.calibration_table(te["y"].to_numpy(), s_test[best_name], min(int(cfg["calibration_bins"]), 10)).assign(model=best_name)
    gB = te["household_key"].map(_household_group) == 1
    disj = []
    for fam, (ap, name, make) in best.items():
        a = trva[trva["household_key"].map(_household_group) == 0]
        m = make().fit(a[FEATURES], a["y"])
        disj.append({"model": f"{fam} [{name}]", "protocol": "train on household group A, test on unseen group B (test campaigns)",
                     **M.binary_metrics(te.loc[gB, "y"].to_numpy(), m.predict_proba(te.loc[gB, FEATURES])[:, 1], thr[f"{fam} [{name}]"])})
    preds = te[["household_key", "CAMPAIGN", "campaign_type", "y"]].assign(p=s_test[best_name], model=best_name)
    return {"metrics": metrics, "grid": pd.DataFrame(grid), "importance": importance, "calibration": cal, "household_disjoint": pd.DataFrame(disj),
            "best_name": best_name, "best_model": models[best_name], "test_predictions": preds, "sizes": sizes, "threshold": thr[best_name]}
