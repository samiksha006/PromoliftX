"""Recommendation (commodity level), market-basket rules, with a temporal-holdout evaluation.

Recommenders compared: global popularity, own purchase frequency (repeat baseline) and item-item cosine co-occurrence.
Evaluation: history = weeks <= cutoff, truth = commodities bought in (cutoff, end]. Two scopes: ALL next purchases (includes repeats)
and NOVEL only (commodities never bought in the history). Metrics: Recall@K, HitRate@K, NDCG@K with standard errors over households.
"""

from __future__ import annotations

from typing import Any, Mapping

import numpy as np
import pandas as pd
from scipy import sparse


def interactions(lines: pd.DataFrame) -> pd.DataFrame:
    nf = lines.loc[~lines["is_fuel"], ["household_key", "COMMODITY_DESC", "WEEK_NO"]]
    g = nf.groupby(["household_key", "COMMODITY_DESC", "WEEK_NO"], observed=True).size().rename("lines").reset_index()
    return g


def _matrices(inter: pd.DataFrame, households: list[str], items: list[str]) -> tuple[sparse.csr_matrix, sparse.csr_matrix]:
    hi = {h: i for i, h in enumerate(households)}
    ii = {c: i for i, c in enumerate(items)}
    r, c = inter["household_key"].map(hi).to_numpy(), inter["COMMODITY_DESC"].map(ii).to_numpy()
    m = ~(pd.isna(r) | pd.isna(c))
    r, c = r[m].astype(int), c[m].astype(int)
    weeks = sparse.csr_matrix((np.ones(len(r)), (r, c)), shape=(len(households), len(items)))     # number of distinct weeks bought
    weeks.sum_duplicates()
    binary = weeks.copy()
    binary.data = np.ones_like(binary.data)
    return binary, weeks


def cosine_item_similarity(binary: sparse.csr_matrix) -> np.ndarray:
    co = (binary.T @ binary).toarray().astype(float)
    norm = np.sqrt(np.diag(co))
    denom = np.outer(norm, norm)
    sim = np.divide(co, denom, out=np.zeros_like(co), where=denom > 0)
    np.fill_diagonal(sim, 0.0)
    return sim


NOVEL_CANDIDATES = ["popularity", "item-item co-occurrence", "item-item (popularity-normalised)"]
POP_ALPHA = 0.5


def score_matrices(binary: sparse.csr_matrix, weeks: sparse.csr_matrix, sim: np.ndarray, min_item_households: int = 1) -> dict[str, np.ndarray]:
    """Score every (household, commodity). Commodities bought by fewer than ``min_item_households`` households in the history are never
    recommended by any method (insufficient evidence; also stops rare items dominating popularity-normalised scores)."""
    pop = np.asarray(binary.sum(axis=0)).ravel().astype(float)
    n = binary.shape[0]
    raw = binary.toarray() @ sim
    out = {"popularity": np.tile(pop, (n, 1)), "own frequency": weeks.toarray().astype(float), "item-item co-occurrence": raw,
           "item-item (popularity-normalised)": raw / np.maximum(pop, 1.0) ** POP_ALPHA}
    low = pop < min_item_households
    for k in out:
        out[k][:, low] = -1e18
    return out


MASKED = -1e17


def _topk(scores: np.ndarray, exclude: np.ndarray | None, k: int) -> tuple[np.ndarray, np.ndarray]:
    """Top-k item indices per row and a validity mask. Excluded (owned) and low-support (masked) items are never valid, even when
    fewer than k valid candidates exist."""
    s = scores.copy()
    if exclude is not None:
        s[exclude] = -np.inf
    s = s + 1e-9 * np.arange(s.shape[1])[::-1]                      # deterministic tie-break
    k = min(k, s.shape[1])
    top = np.argsort(-s, axis=1, kind="stable")[:, :k]
    valid = np.take_along_axis(s, top, axis=1) > MASKED
    return top, valid


def evaluate_scope(scores: np.ndarray, hist: np.ndarray, truth: np.ndarray, novel: bool, ks: list[int]) -> dict[str, float]:
    mask = truth & (~hist if novel else True)
    users = np.flatnonzero((mask.sum(axis=1) > 0) & (hist.sum(axis=1) > 0))
    out: dict[str, float] = {"users": float(len(users))}
    if not len(users):
        return out
    for k in ks:
        top, valid = _topk(scores[users], hist[users] if novel else None, k)
        hit = np.take_along_axis(mask[users], top, axis=1) & valid
        kk = top.shape[1]
        n_true = mask[users].sum(axis=1)
        recall = hit.sum(axis=1) / n_true
        hitrate = (hit.sum(axis=1) > 0).astype(float)
        disc = 1.0 / np.log2(np.arange(2, kk + 2))
        dcg = (hit * disc).sum(axis=1)
        idcg = np.array([disc[:min(int(t), kk)].sum() for t in n_true])
        ndcg = dcg / idcg
        for name, v in (("recall", recall), ("hit_rate", hitrate), ("ndcg", ndcg)):
            out[f"{name}@{k}"] = float(v.mean())
            out[f"{name}@{k}_se"] = float(v.std(ddof=1) / np.sqrt(len(v))) if len(v) > 1 else np.nan
    return out


def evaluate_recommenders(inter: pd.DataFrame, households: list[str], cut: int, end: int, ks: list[int], split: str, min_item_households: int = 1) -> pd.DataFrame:
    items = sorted(inter["COMMODITY_DESC"].unique())
    h_inter = inter[inter["WEEK_NO"] <= cut]
    f_inter = inter[(inter["WEEK_NO"] > cut) & (inter["WEEK_NO"] <= end)]
    hb, hw = _matrices(h_inter, households, items)
    fb, _ = _matrices(f_inter, households, items)
    hist, truth = hb.toarray() > 0, fb.toarray() > 0
    scores = score_matrices(hb, hw, cosine_item_similarity(hb), min_item_households)
    rows = []
    for name, sc in scores.items():
        for scope, novel in (("all next purchases", False), ("novel commodities only", True)):
            rows.append({"split": split, "recommender": name, "scope": scope, **evaluate_scope(sc, hist, truth, novel, ks)})
    out = pd.DataFrame(rows)
    out["history_weeks"] = f"<= {cut}"
    out["evaluation_weeks"] = f"{cut + 1}-{end}"
    out["commodities"] = len(items)
    return out


def select_novel_recommender(val_eval: pd.DataFrame, k: int) -> str:
    """Declared rule: highest NDCG@k on the VALIDATION window, novel scope, among the novel candidates."""
    v = val_eval[(val_eval["scope"] == "novel commodities only") & val_eval["recommender"].isin(NOVEL_CANDIDATES)]
    return str(v.sort_values([f"ndcg@{k}", "recommender"], ascending=[False, True]).iloc[0]["recommender"])


def final_recommendations(inter: pd.DataFrame, households: list[str], k: int, method: str, min_item_households: int = 1) -> pd.DataFrame:
    """Top-k NOVEL commodity recommendations per household using ``method`` fitted on ALL observed history."""
    items = sorted(inter["COMMODITY_DESC"].unique())
    binary, weeks = _matrices(inter, households, items)
    sim = cosine_item_similarity(binary)
    hist = binary.toarray() > 0
    sc = score_matrices(binary, weeks, sim, min_item_households)[method]
    top, valid = _topk(sc, hist, k)
    rows = []
    for u, hh in enumerate(households):
        owned = np.flatnonzero(hist[u])
        for rank, (j, ok) in enumerate(zip(top[u], valid[u]), start=1):
            if not ok:
                continue                                                  # fewer than k eligible novel commodities for this household
            because = items[owned[np.argmax(sim[owned, j])]] if (len(owned) and method != "popularity") else ("popular across households" if method == "popularity" else "")
            rows.append({"household_key": hh, "rank": rank, "commodity": items[j], "score": float(sc[u, j]), "because_you_buy": because, "method": method})
    out = pd.DataFrame(rows, columns=["household_key", "rank", "commodity", "score", "because_you_buy", "method"])
    out["evidence_label"] = "Predicted: derived from co-purchase patterns; not an observed outcome"
    return out


def market_basket_pairs(basket_items: pd.DataFrame, n_baskets: int, min_pair_baskets: int, min_lift: float, dept: dict[str, str]) -> pd.DataFrame:
    """Commodity pair rules from basket co-occurrence. ``basket_items``: columns basket_code, item (unique pairs)."""
    items = sorted(basket_items["item"].unique())
    ii = {c: i for i, c in enumerate(items)}
    m = sparse.csr_matrix((np.ones(len(basket_items)), (basket_items["basket_code"].to_numpy(), basket_items["item"].map(ii).to_numpy())), shape=(n_baskets, len(items)))
    co = (m.T @ m).toarray()
    cnt = np.diag(co).copy()
    iu = np.triu_indices(len(items), k=1)
    ab = co[iu]
    keep = ab >= min_pair_baskets
    a, b, ab = iu[0][keep], iu[1][keep], ab[keep]
    sup_a, sup_b, sup_ab = cnt[a] / n_baskets, cnt[b] / n_baskets, ab / n_baskets
    lift = sup_ab / (sup_a * sup_b)
    out = pd.DataFrame({"commodity_a": np.array(items)[a], "commodity_b": np.array(items)[b], "baskets_a": cnt[a], "baskets_b": cnt[b], "baskets_both": ab,
                        "support_both": sup_ab, "confidence_a_to_b": ab / cnt[a], "confidence_b_to_a": ab / cnt[b], "lift": lift})
    out["department_a"], out["department_b"] = out["commodity_a"].map(dept), out["commodity_b"].map(dept)
    out["cross_department"] = out["department_a"] != out["department_b"]
    out["evidence_label"] = "Observed (descriptive co-occurrence; not causal, not a recommendation outcome)"
    return out[out["lift"] >= min_lift].sort_values(["lift", "baskets_both"], ascending=False).reset_index(drop=True)
