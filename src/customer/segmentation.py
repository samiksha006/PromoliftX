"""Behavioural customer segmentation with explicit selection, validation and sensitivity analysis.

Primary algorithm: k-means on standardised, log-scaled behavioural features. Gaussian mixtures and Ward
hierarchical clustering are evaluated for comparison; DBSCAN is run as a diagnostic only (its noise share is
reported). The number of clusters is selected by a rule declared *before* looking at results (see ``select_k``).
Segment labels are derived from measured profiles with documented thresholds, never preassigned.
"""

from __future__ import annotations

from typing import Any, Mapping

import numpy as np
import pandas as pd
from sklearn.cluster import DBSCAN, AgglomerativeClustering, KMeans
from sklearn.metrics import adjusted_rand_score, calinski_harabasz_score, davies_bouldin_score, silhouette_score
from sklearn.mixture import GaussianMixture
from sklearn.neighbors import NearestNeighbors
from sklearn.preprocessing import RobustScaler, StandardScaler

FEATURES = ["log_frequency", "log_monetary", "log_recency_weeks", "log_avg_basket", "category_entropy_norm", "discount_share", "active_weeks_ratio"]


def build_features(hh: pd.DataFrame, n_weeks: int) -> pd.DataFrame:
    f = pd.DataFrame({"household_key": hh["household_key"]})
    f["log_frequency"] = np.log1p(hh["frequency"])
    f["log_monetary"] = np.log1p(hh["monetary_nonfuel"].clip(lower=0))
    f["log_recency_weeks"] = np.log1p(hh["recency_weeks"])
    f["log_avg_basket"] = np.log1p((hh["monetary_nonfuel"] / hh["frequency"]).clip(lower=0))
    f["category_entropy_norm"] = hh["category_entropy_norm"].fillna(0.0)
    f["discount_share"] = hh["discount_share"].fillna(hh["discount_share"].median()).clip(lower=0)
    f["active_weeks_ratio"] = hh["active_weeks"] / n_weeks
    return f


def prune_correlated(f: pd.DataFrame, threshold: float) -> tuple[list[str], pd.DataFrame]:
    """Keep the first of any pair of features correlated above ``threshold`` (order = FEATURES). Returns kept + log."""
    corr = f[FEATURES].corr().abs()
    kept: list[str] = []
    log = []
    for name in FEATURES:
        clash = [k for k in kept if corr.loc[name, k] > threshold]
        if clash:
            log.append({"feature": name, "action": "dropped", "reason": f"|corr| {corr.loc[name, clash[0]]:.2f} with {clash[0]}"})
        else:
            kept.append(name)
            log.append({"feature": name, "action": "kept", "reason": ""})
    return kept, pd.DataFrame(log)


def _metrics(X: np.ndarray, labels: np.ndarray) -> dict[str, float]:
    if len(set(labels)) < 2:
        return {"silhouette": np.nan, "davies_bouldin": np.nan, "calinski_harabasz": np.nan}
    return {"silhouette": float(silhouette_score(X, labels)), "davies_bouldin": float(davies_bouldin_score(X, labels)),
            "calinski_harabasz": float(calinski_harabasz_score(X, labels))}


def _min_share(labels: np.ndarray) -> float:
    return float(np.bincount(labels).min() / len(labels))


def bootstrap_stability(X: np.ndarray, k: int, labels_ref: np.ndarray, n_boot: int, seed: int) -> tuple[float, float]:
    """Mean and std of ARI between the reference partition and partitions from bootstrap-fitted k-means."""
    rng = np.random.default_rng(seed)
    scores = []
    for _ in range(n_boot):
        idx = rng.integers(0, len(X), len(X))
        km = KMeans(n_clusters=k, n_init=5, random_state=int(rng.integers(0, 2**31 - 1))).fit(X[idx])
        scores.append(adjusted_rand_score(labels_ref, km.predict(X)))
    return float(np.mean(scores)), float(np.std(scores))


def evaluate_algorithms(X: np.ndarray, cfg: Mapping[str, Any]) -> tuple[pd.DataFrame, dict[int, np.ndarray]]:
    seed, rows = int(cfg["seed"]), []
    km_labels: dict[int, np.ndarray] = {}
    for k in cfg["k_candidates"]:
        km = KMeans(n_clusters=k, n_init=10, random_state=seed).fit(X)
        km_labels[k] = km.labels_
        stab, stab_sd = bootstrap_stability(X, k, km.labels_, int(cfg["stability_bootstrap"]), seed)
        rows.append({"algorithm": "kmeans", "k": k, **_metrics(X, km.labels_), "min_cluster_share": _min_share(km.labels_),
                     "stability_ari_mean": stab, "stability_ari_sd": stab_sd, "bic": np.nan, "noise_share": 0.0})
        gm = GaussianMixture(n_components=k, covariance_type="full", n_init=3, random_state=seed).fit(X)
        gl = gm.predict(X)
        rows.append({"algorithm": "gmm", "k": k, **_metrics(X, gl), "min_cluster_share": _min_share(gl), "stability_ari_mean": np.nan,
                     "stability_ari_sd": np.nan, "bic": float(gm.bic(X)), "noise_share": 0.0})
        hl = AgglomerativeClustering(n_clusters=k, linkage="ward").fit_predict(X)
        rows.append({"algorithm": "ward", "k": k, **_metrics(X, hl), "min_cluster_share": _min_share(hl), "stability_ari_mean": np.nan,
                     "stability_ari_sd": np.nan, "bic": np.nan, "noise_share": 0.0})
    # DBSCAN: diagnostic only. eps from quantiles of the 10-NN distance; silhouette on non-noise points.
    d = NearestNeighbors(n_neighbors=10).fit(X).kneighbors(X)[0][:, -1]
    for q in (0.5, 0.8, 0.95):
        eps = float(np.quantile(d, q))
        lab = DBSCAN(eps=eps, min_samples=10).fit_predict(X)
        core = lab >= 0
        n_cl = len(set(lab[core]))
        m = _metrics(X[core], lab[core]) if n_cl >= 2 else {"silhouette": np.nan, "davies_bouldin": np.nan, "calinski_harabasz": np.nan}
        rows.append({"algorithm": f"dbscan(eps_q={q})", "k": n_cl, **m, "min_cluster_share": float(np.bincount(lab[core]).min() / len(lab)) if n_cl else np.nan,
                     "stability_ari_mean": np.nan, "stability_ari_sd": np.nan, "bic": np.nan, "noise_share": float((~core).mean())})
    return pd.DataFrame(rows), km_labels


def select_k(evals: pd.DataFrame, cfg: Mapping[str, Any]) -> tuple[int, str]:
    """Declared rule: among k-means solutions with k in ``select_k_range``, min cluster share >= threshold and bootstrap
    stability (mean ARI) >= threshold, choose the highest silhouette (ties -> smaller k). If none qualify, choose the
    most stable solution among those meeting the size rule; if none, the smallest k in range."""
    lo, hi = cfg["select_k_range"]
    km = evals[(evals["algorithm"] == "kmeans") & evals["k"].between(lo, hi)]
    ok = km[(km["min_cluster_share"] >= cfg["min_segment_share"])]
    good = ok[ok["stability_ari_mean"] >= cfg["stability_min_ari"]]
    if len(good):
        best = good.sort_values(["silhouette", "k"], ascending=[False, True]).iloc[0]
        return int(best["k"]), f"highest silhouette among k-means solutions meeting size (>= {cfg['min_segment_share']:.0%}) and stability (ARI >= {cfg['stability_min_ari']}) rules"
    if len(ok):
        best = ok.sort_values(["stability_ari_mean", "k"], ascending=[False, True]).iloc[0]
        return int(best["k"]), "no solution met the stability rule; chose the most stable among those meeting the size rule"
    return int(lo), "no solution met the size rule; fell back to the smallest k in range"


def sensitivity(X_by_variant: Mapping[str, np.ndarray], k: int, ref_labels: np.ndarray, seed: int) -> pd.DataFrame:
    rows = []
    for name, Xv in X_by_variant.items():
        lab = KMeans(n_clusters=k, n_init=10, random_state=seed).fit_predict(Xv)
        rows.append({"variant": name, "ari_vs_primary": float(adjusted_rand_score(ref_labels, lab)),
                     "silhouette": float(silhouette_score(Xv, lab))})
    return pd.DataFrame(rows)


def derive_labels(profile: pd.DataFrame, pop: pd.DataFrame, cfg: Mapping[str, Any]) -> pd.Series:
    """Rule-derived labels from measured segment medians vs population quantiles (thresholds in config / documented)."""
    p33, p67 = pop["monetary_nonfuel"].quantile([1 / 3, 2 / 3])
    names = []
    for _, r in profile.iterrows():
        value = "High value" if r["median_monetary_nonfuel"] > p67 else "Low value" if r["median_monetary_nonfuel"] < p33 else "Mid value"
        rec = r["median_recency_weeks"]
        activity = "active" if rec <= cfg["active_recency_weeks"] else "lapsing" if rec > cfg["lapsing_recency_weeks"] else "slowing"
        names.append(f"{value} · {activity}")
    s = pd.Series(names, index=profile.index)
    dup = s.duplicated(keep=False)
    return s.where(~dup, s + " " + profile["segment_id"].map(lambda i: chr(ord("A") + int(i))).astype(str))


def action_for(label: str) -> tuple[str, str]:
    """Rule-based suggestion keyed on the *measured* value and activity tiers in the label (descriptive, untested)."""
    value, activity = label.split(" · ")[0], label.split(" · ")[1].split(" ")[0]
    table = {
        ("High value", "active"): ("Retain and reward", "High spend, recent purchases: protect with loyalty recognition; avoid unnecessary deep discounts."),
        ("High value", "slowing"): ("Prevent lapse", "High spend but purchases slowing: timely reminders and offers on previously bought categories."),
        ("High value", "lapsing"): ("Win-back priority", "High historical spend with long inactivity: highest-value reactivation target."),
        ("Mid value", "active"): ("Grow basket", "Regular shoppers: cross-sell from over-indexed categories; modest incentives."),
        ("Mid value", "slowing"): ("Nudge to return", "Moderate spend, slowing: low-cost reminders."),
        ("Mid value", "lapsing"): ("Selective reactivation", "Moderate spend, lapsing: test low-cost reactivation before investing."),
        ("Low value", "active"): ("Develop", "Frequent or recent but low spend: encourage larger baskets via bundles."),
        ("Low value", "slowing"): ("Maintain cheaply", "Low spend, slowing: automated low-cost contact only."),
        ("Low value", "lapsing"): ("Deprioritise", "Low spend and long inactivity: lowest expected return; avoid costly offers."),
    }
    return table[(value, activity)]


def profile_segments(hh: pd.DataFrame, seg: pd.Series, f: pd.DataFrame, kept: list[str], hc: pd.DataFrame, cfg: Mapping[str, Any]) -> tuple[pd.DataFrame, pd.DataFrame]:
    d = hh.assign(segment_id=seg.to_numpy())
    g = d.groupby("segment_id")
    p = g.agg(households=("household_key", "size"), total_monetary=("monetary_nonfuel", "sum"),
              median_frequency=("frequency", "median"), median_monetary_nonfuel=("monetary_nonfuel", "median"),
              mean_monetary_nonfuel=("monetary_nonfuel", "mean"), median_avg_basket_value=("avg_basket_value", "median"),
              median_recency_weeks=("recency_weeks", "median"), median_active_weeks=("active_weeks", "median"),
              mean_category_entropy_norm=("category_entropy_norm", "mean"), mean_discount_share=("discount_share", "mean"),
              mean_coupon_line_share=("coupon_line_share", "mean"), share_with_demographic_record=("has_demographic_record", "mean")).reset_index()
    p["household_share"] = p["households"] / p["households"].sum()
    p["sales_share"] = p["total_monetary"] / p["total_monetary"].sum()
    z = (f.assign(segment_id=seg.to_numpy()).groupby("segment_id")[kept].mean() - f[kept].mean()) / f[kept].std()
    p["distinguishing_features"] = [", ".join(f"{c} ({z.loc[i, c]:+.1f}σ)" for c in z.loc[i].abs().sort_values(ascending=False).index[:2]) for i in p["segment_id"]]
    p["segment_label"] = derive_labels(p, hh, cfg)
    acts = p["segment_label"].map(action_for)
    p["suggested_action"] = [a[0] for a in acts]
    p["action_rationale"] = [a[1] for a in acts]
    p["action_evidence"] = "rule-based suggestion from measured tiers (descriptive; not tested for effect)"
    # category over-index: segment share of category sales / population share
    m = hc.merge(d[["household_key", "segment_id"]], on="household_key").assign(sales_pos=lambda x: x["sales"].clip(lower=0))
    seg_cat = m.groupby(["segment_id", "COMMODITY_DESC"])["sales_pos"].sum().reset_index()
    seg_tot = seg_cat.groupby("segment_id")["sales_pos"].transform("sum")
    pop_share = seg_cat.groupby("COMMODITY_DESC")["sales_pos"].sum() / seg_cat["sales_pos"].sum()
    seg_cat["segment_share"] = seg_cat["sales_pos"] / seg_tot
    seg_cat["population_share"] = seg_cat["COMMODITY_DESC"].map(pop_share)
    seg_cat["index"] = seg_cat["segment_share"] / seg_cat["population_share"]
    seg_cat = seg_cat[seg_cat["population_share"] >= 0.002]                       # avoid tiny-category noise
    idx = seg_cat.sort_values(["segment_id", "index"], ascending=[True, False]).groupby("segment_id").head(8).reset_index(drop=True)
    return p, idx


def run_segmentation(hh: pd.DataFrame, hc: pd.DataFrame, cfg: Mapping[str, Any], n_weeks: int) -> dict[str, Any]:
    f = build_features(hh, n_weeks)
    kept, feat_log = prune_correlated(f, float(cfg["corr_prune_threshold"]))
    X = StandardScaler().fit_transform(f[kept])
    evals, km_labels = evaluate_algorithms(X, cfg)
    k, reason = select_k(evals, cfg)
    ref = km_labels[k]
    seed = int(cfg["seed"])
    variants = {"robust_scaler": RobustScaler().fit_transform(f[kept])}
    for drop in kept:
        rest = [c for c in kept if c != drop]
        variants[f"drop_{drop}"] = StandardScaler().fit_transform(f[rest])
    sens = sensitivity(variants, k, ref, seed)
    seg = pd.Series(ref, index=hh.index, name="segment_id")
    profile, cat_index = profile_segments(hh, seg, f, kept, hc, cfg)
    label_map = profile.set_index("segment_id")["segment_label"]
    assign = pd.DataFrame({"household_key": hh["household_key"], "segment_id": ref}).assign(segment_label=lambda d: d["segment_id"].map(label_map))
    return {"assignments": assign, "profiles": profile, "evaluation": evals, "sensitivity": sens, "feature_log": feat_log,
            "category_index": cat_index, "selected_k": k, "selection_reason": reason, "features": kept}
