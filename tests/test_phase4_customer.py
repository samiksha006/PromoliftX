import numpy as np
import pandas as pd
import pytest
from sklearn.metrics import adjusted_rand_score

from src.customer import activity, clv, cohorts, rfm, segmentation
from src.pipeline.run import run_pipeline
from tests.synth import synthetic_settings

CFG = {"seed": 3, "k_candidates": [2, 3, 4, 5], "select_k_range": [3, 5], "min_segment_share": 0.03, "stability_bootstrap": 6,
       "stability_min_ari": 0.6, "corr_prune_threshold": 0.9, "active_recency_weeks": 4, "lapsing_recency_weeks": 12}


def _hh(n_per=150, seed=0):
    rng = np.random.default_rng(seed)
    groups = [(80, 5000, 0.5, 0.65), (30, 1500, 3.0, 0.55), (8, 300, 20.0, 0.50)]   # frequency, monetary, recency_weeks, entropy
    rows, truth = [], []
    for g, (f, m, r, e) in enumerate(groups):
        for i in range(n_per):
            fr = max(1, rng.normal(f, f * 0.08)); mo = max(10, rng.normal(m, m * 0.08))
            rows.append({"household_key": f"g{g}_{i}", "frequency": fr, "monetary_nonfuel": mo, "avg_basket_value": mo / fr, "recency_weeks": max(0, rng.normal(r, r * 0.1 + 0.1)),
                         "category_entropy_norm": float(np.clip(rng.normal(e, 0.03), 0, 1)), "discount_share": float(np.clip(rng.normal(0.1, 0.01), 0, 1)),
                         "active_weeks": float(np.clip(rng.normal(90 - 30 * g, 3), 1, 102)), "coupon_line_share": 0.01, "has_demographic_record": True})
            truth.append(g)
    return pd.DataFrame(rows), np.array(truth)


def _hc(hh):
    return pd.DataFrame({"household_key": hh["household_key"], "COMMODITY_DESC": "C0", "sales": hh["monetary_nonfuel"], "baskets": 1, "quantity": 1})


# ---------- RFM ----------
def test_rfm_scores_are_monotonic_and_use_all_levels():
    hh = pd.DataFrame({"household_key": list("abcdefghij"), "recency_days": [1, 2, 20, 30, 100, 110, 300, 310, 600, 700],
                       "frequency": [100, 90, 80, 70, 60, 50, 40, 30, 20, 10], "monetary_nonfuel": np.arange(1000, 0, -100)})
    s = rfm.rfm_scores(hh).set_index("household_key")
    assert s.loc["a", "R"] == 5 and s.loc["j", "R"] == 1                       # fewer days since purchase = better
    assert s.loc["a", "F"] == 5 and s.loc["j", "F"] == 1 and s.loc["a", "M"] == 5
    assert set(s["R"]) == {1, 2, 3, 4, 5} and s.loc["a", "rfm_score"] == "555"
    assert s.loc["a", "rfm_segment"] == "Champions" and s.loc["j", "rfm_segment"] == "Hibernating"


# ---------- segmentation ----------
def test_feature_pruning_drops_a_duplicate_feature():
    hh, _ = _hh()
    f = segmentation.build_features(hh, 102)
    f["active_weeks_ratio"] = f["log_frequency"] * 1.0001
    kept, log = segmentation.prune_correlated(f, 0.9)
    assert "active_weeks_ratio" not in kept and "log_frequency" in kept
    assert log.loc[log.feature == "active_weeks_ratio", "action"].item() == "dropped"


def test_segmentation_recovers_known_groups_and_selection_rule():
    hh, truth = _hh()
    out = segmentation.run_segmentation(hh, _hc(hh), CFG, 102)
    assert out["selected_k"] == 3
    assert adjusted_rand_score(truth, out["assignments"]["segment_id"]) > 0.9
    assert (out["assignments"]["household_key"] == hh["household_key"]).all()
    ev = out["evaluation"]
    assert {"kmeans", "gmm", "ward"} <= set(ev["algorithm"]) and any(a.startswith("dbscan") for a in ev["algorithm"])
    assert ev.loc[(ev.algorithm == "kmeans") & (ev.k == 3), "stability_ari_mean"].item() > 0.9
    assert abs(out["profiles"]["household_share"].sum() - 1) < 1e-9 and abs(out["profiles"]["sales_share"].sum() - 1) < 1e-9
    assert out["sensitivity"]["ari_vs_primary"].between(-1, 1).all()


def test_segmentation_is_deterministic_for_a_seed():
    hh, _ = _hh(80)
    a = segmentation.run_segmentation(hh, _hc(hh), CFG, 102)["assignments"]["segment_id"]
    b = segmentation.run_segmentation(hh, _hc(hh), CFG, 102)["assignments"]["segment_id"]
    assert (a == b).all()


def test_select_k_rule_branches():
    base = {"algorithm": "kmeans", "min_cluster_share": 0.2}
    ev = pd.DataFrame([{**base, "k": 3, "silhouette": 0.3, "stability_ari_mean": 0.9}, {**base, "k": 4, "silhouette": 0.5, "stability_ari_mean": 0.8},
                       {**base, "k": 5, "silhouette": 0.6, "stability_ari_mean": 0.3}, {**base, "k": 2, "silhouette": 0.9, "stability_ari_mean": 1.0}])
    k, why = segmentation.select_k(ev, CFG)
    assert k == 4 and "highest silhouette" in why                                # k=5 unstable, k=2 outside the business range
    ev["stability_ari_mean"] = 0.1
    k, why = segmentation.select_k(ev, CFG)
    assert "most stable" in why
    ev["min_cluster_share"] = 0.001
    assert segmentation.select_k(ev, CFG)[0] == 3


def test_labels_come_from_measured_tiers_and_every_tier_has_an_action():
    pop = pd.DataFrame({"monetary_nonfuel": np.arange(1, 1001)})
    prof = pd.DataFrame({"segment_id": [0, 1, 2], "median_monetary_nonfuel": [900, 500, 50], "median_recency_weeks": [1, 8, 30]})
    labels = segmentation.derive_labels(prof, pop, CFG).tolist()
    assert labels == ["High value · active", "Mid value · slowing", "Low value · lapsing"]
    for v in ("High value", "Mid value", "Low value"):
        for a in ("active", "slowing", "lapsing"):
            assert all(segmentation.action_for(f"{v} · {a}"))
    prof2 = prof.assign(median_monetary_nonfuel=[900, 900, 900], median_recency_weeks=[1, 1, 1])
    assert segmentation.derive_labels(prof2, pop, CFG).is_unique                  # duplicate labels are disambiguated


# ---------- activity / leakage ----------
def test_state_uses_only_history_up_to_the_cutoff():
    rng = np.random.default_rng(1)
    mat = rng.random((50, 40)) < 0.4
    base = activity.state_at(mat, 20, 10)
    mat2 = mat.copy(); mat2[:, 20:] = rng.random((50, 20)) < 0.9                  # change the FUTURE only
    again = activity.state_at(mat2, 20, 10)
    for x, y in zip(base, again):
        np.testing.assert_array_equal(x, y)


def test_state_values_hand_computed():
    mat = np.zeros((2, 10), dtype=bool)
    mat[0, [0, 4]] = True            # last purchase in week 5 (index 4)
    has, since, act = activity.state_at(mat, 8, 4)
    assert has.tolist() == [True, False] and since[0] == 3 and np.isinf(since[1])
    assert act.tolist() == [1, 0]    # trailing weeks 5..8 contain week 5 only


def test_inactivity_table_labels_use_future_window_only():
    mat = np.zeros((3, 30), dtype=bool)
    mat[0, :] = True                                  # always active -> never inactive
    mat[1, :10] = True                                # stops after week 10 -> inactive when cutoff >= 10
    mat[2, :] = True
    t = activity.inactivity_state_table(mat, horizon=4, trailing=5, first_cutoff=6, last_label_week=29, min_count=1)
    assert t["observations"].sum() > 0 and t["rate"].between(0, 1).all()
    low = t[(t["recency_bucket"] == "0-1 wk")]
    assert low["inactive_observations"].sum() >= 0
    stopped = t[t["recency_bucket"].isin(["4-7 wk", "8-15 wk", "16+ wk"])]
    assert (stopped["rate"] == 1.0).all()             # household 1 never returns, so long-recency states are always inactive


# ---------- CLV ----------
def test_clv_closed_forms():
    assert clv.expected_survival_weeks(0.0, 52, 0.0)[0] == pytest.approx(52.0)
    h = 0.05
    assert clv.expected_survival_weeks(h, 10, 0.0)[0] == pytest.approx((1 - h) * (1 - (1 - h) ** 10) / h)
    assert clv.expected_survival_weeks(0.0, 52, 0.10)[0] < 52.0                    # discounting reduces value
    p = 0.3
    assert 1 - (1 - clv.weekly_hazard(p, 8)) ** 8 == pytest.approx(p)


def test_clv_table_is_revenue_only_unless_margin_supplied():
    keys = pd.Series(["a", "b"])
    t = clv.clv_table(keys, np.array([10.0, 20.0]), np.array([0.0, 0.5]), 52, 8, 0.0, np.array([100.0, 200.0]))
    assert t.loc[0, "clv_52w_revenue_estimate"] == pytest.approx(520.0) and "clv_52w_profit_scenario" not in t.columns
    assert t.loc[1, "clv_52w_revenue_estimate"] < 20.0 * 52 and "Estimated" in t.loc[0, "evidence_label"]
    m = clv.clv_table(keys, np.array([10.0, 20.0]), np.array([0.0, 0.5]), 52, 8, 0.0, np.array([1.0, 1.0]), margin=0.25)
    assert m.loc[0, "clv_52w_profit_scenario"] == pytest.approx(130.0)


# ---------- cohorts ----------
def test_cohorts_hand_computed():
    hw = pd.DataFrame({"household_key": ["a", "a", "b", "b", "c"], "week": [1, 14, 2, 3, 15]})
    c = cohorts.cohort_activity(hw, 13, 26).set_index(["cohort_block", "calendar_block"])
    assert c.loc[(1, 1), "cohort_households"] == 2 and c.loc[(1, 1), "active_rate"] == 1.0
    assert c.loc[(1, 2), "active_households"] == 1 and c.loc[(1, 2), "active_rate"] == 0.5
    assert c.loc[(2, 2), "cohort_households"] == 1


# ---------- stage on the synthetic world with known ground truth ----------
def test_customer_stage_end_to_end_and_ground_truth(tmp_path):
    s, w = synthetic_settings(tmp_path)
    run = run_pipeline(s, ["marts", "customer"], run_id="c1")
    seg = pd.read_parquet(run / "customer/segments.parquet")
    hh = pd.read_parquet(run / "marts/household.parquet")
    assert len(seg) == len(hh) and seg["household_key"].is_unique and seg["segment_label"].notna().all()
    cl = pd.read_parquet(run / "customer/clv.parquet").set_index("household_key")
    col = "clv_52w_revenue_estimate"
    churned = [h for h, wk in w.churn_week.items() if wk <= 80]
    stayed = [h for h in cl.index if h not in w.churn_week]
    assert cl.loc[churned, col].mean() < 0.5 * cl.loc[stayed, col].mean()        # known churners are valued far lower
    assert cl.loc[churned, "inactive_at_window_end_operational"].mean() > 0.9
    assert cl.loc[stayed, "inactive_at_window_end_operational"].mean() < 0.1
    assert (cl[col] >= 0).all() and cl[col].notna().all()
    import json
    meta = json.loads((run / "run_metadata.json").read_text())
    assert meta["notes"]["clv_assumptions"]["margin"] is None and "segmentation" in meta["notes"]
