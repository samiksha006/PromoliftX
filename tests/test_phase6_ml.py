import copy
import json

import joblib
import numpy as np
import pandas as pd
import pytest
from scipy import sparse

from src.ml import campaign_response as CR
from src.ml import forecast as FC
from src.ml import inactivity as IN
from src.ml import metrics as M
from src.ml import recommend as RC
from src.pipeline.run import run_pipeline
from src.promotions.did import BasketIndex
from src.settings import DEFAULT_CONFIG, load_settings
from tests.synth import make_world, synthetic_settings

CFG = load_settings(DEFAULT_CONFIG, env={}).cfg["ml"]


# ---------------- metrics ----------------
def test_binary_metrics_hand_computed_and_brier_only_for_probabilities():
    y = np.array([1, 1, 0, 0, 0, 0, 0, 0, 0, 0])
    p = np.array([0.9, 0.4, 0.8, 0.1, 0.1, 0.1, 0.1, 0.1, 0.1, 0.1])
    m = M.binary_metrics(y, p, 0.5)
    assert (m["tp"], m["fp"], m["fn"], m["tn"]) == (1, 1, 1, 7)
    assert m["precision"] == 0.5 and m["recall"] == 0.5 and m["f1"] == 0.5 and m["score_is_probability"]
    assert m["lift_top_decile"] == pytest.approx(1.0 / 0.2)                                   # top 1 of 10 is a positive; base rate 0.2
    assert M.binary_metrics(y, p * 10, 5.0)["brier"] != M.binary_metrics(y, p * 10, 5.0)["brier"]  # NaN for a non-probability score


def test_best_threshold_and_calibration_table():
    rng = np.random.default_rng(0)
    p = rng.random(4000)
    y = (rng.random(4000) < p).astype(int)                                                   # perfectly calibrated by construction
    cal = M.calibration_table(y, p, 10)
    assert len(cal) == 10 and cal["n"].sum() == 4000 and M.expected_calibration_error(cal) < 0.05
    t = M.best_f1_threshold(y, p)
    assert 0.0 < t < 1.0


# ---------------- inactivity: leakage guards ----------------
def _mats(seed=0, n=80, w=102):
    rng = np.random.default_rng(seed)
    p = rng.uniform(0.2, 0.9, n)[:, None]
    B = (rng.random((n, w)) < p).astype(float)
    B[: n // 4, 60:] = 0                                                                        # a quarter stop at week 60
    return B, B * rng.uniform(5, 50, (n, w))


def test_snapshot_features_never_read_the_future():
    B, S = _mats()
    base = IN.snapshot_features(B, S, 50, 26)
    B2, S2 = B.copy(), S.copy()
    B2[:, 50:] = 1.0 - B2[:, 50:]; S2[:, 50:] = S2[:, 50:] * 7 + 3                              # destroy everything after the cutoff
    pd.testing.assert_frame_equal(base, IN.snapshot_features(B2, S2, 50, 26))


def test_labels_are_the_next_horizon_only_and_split_is_purged():
    B, S = _mats()
    hh = [f"h{i}" for i in range(len(B))]
    snap = IN.build_snapshots(B, S, hh, [40], 8, 26)
    manual = (B[:, 40:48].sum(axis=1) == 0).astype(int)
    pop = IN.snapshot_features(B, S, 40, 26)["in_population"].to_numpy()
    assert snap["y"].tolist() == manual[pop].tolist()
    bad = copy.deepcopy(dict(CFG)); bad["val_cutoffs"] = [62]                                    # 59 + 8 > 62 -> label windows would overlap
    with pytest.raises(AssertionError, match="purged"):
        IN.run_inactivity(B, S, hh, set(), bad)


def test_model_learns_planted_signal_and_a_label_shuffle_destroys_it():
    B, S = _mats(seed=3, n=400)
    hh = [f"h{i}" for i in range(len(B))]
    cfg = dict(CFG); cfg["permutation_repeats"] = 3; cfg["train_cutoffs"] = [27, 31, 35, 39, 43, 47, 51]; cfg["val_cutoffs"] = [59, 63]; cfg["test_cutoffs"] = [71, 75, 79, 83]
    res = IN.run_inactivity(B, S, hh, set(), cfg)
    t = res["metrics"].query("split == 'test'").set_index("model")
    best = t.loc[res["best_name"]]
    assert best["roc_auc"] > 0.80 and best["pr_auc"] > 2 * best["base_rate"] and t.loc["baseline: base rate", "roc_auc"] == 0.5
    assert res["importance"].iloc[0]["feature"] in {"weeks_since_last", "active_weeks_13", "active_weeks_4", "baskets_13", "active_weeks_26", "baskets_26"}
    # sanity: a model trained on SHUFFLED labels has no skill on average. (A single shuffle can land far from 0.5 because the positive test
    # cluster lies outside the training range and receives one arbitrary constant; the mean over independent shuffles must centre on 0.5.)
    tr = IN.build_snapshots(B, S, hh, cfg["train_cutoffs"], 8, 26)
    te = IN.build_snapshots(B, S, hh, cfg["test_cutoffs"], 8, 26)
    aucs = []
    for seed in range(10):
        shuffled = np.random.default_rng(seed).permutation(tr["y"].to_numpy())
        m = IN._hgb(3, 0.1, 60, seed).fit(tr[IN.FEATURES], shuffled)
        aucs.append(M.binary_metrics(te["y"].to_numpy(), m.predict_proba(te[IN.FEATURES])[:, 1], 0.5)["roc_auc"])
    assert abs(np.mean(aucs) - 0.5) < 0.12 and max(aucs) - min(aucs) > 0.0


def test_window_end_scoring_marks_already_inactive_households_not_scored():
    B, S = _mats(seed=5, n=60)
    B[0, :] = 0; B[0, :10] = 1                                                                  # household 0 stopped long ago
    hh = [f"h{i}" for i in range(60)]
    cfg = dict(CFG); cfg["permutation_repeats"] = 2; cfg["train_cutoffs"] = [27, 31, 35, 39, 43, 47, 51]; cfg["val_cutoffs"] = [59, 63]; cfg["test_cutoffs"] = [71, 75, 79, 83]
    res = IN.run_inactivity(B, S, hh, set(), cfg)
    sc = IN.score_window_end(res["best_model"], B, S, hh, 26, 102, res["threshold"], 8).set_index("household_key")
    assert np.isnan(sc.loc["h0", "p_inactive_next_horizon"]) and "already inactive" in sc.loc["h0", "population_status"] and not sc.loc["h0", "high_risk_flag"]
    assert sc["p_inactive_next_horizon"].dropna().between(0, 1).all() and sc["evidence_label"].str.contains("not observed churn").all()


# ---------------- campaign response ----------------
def _campaign_inputs():
    desc = pd.DataFrame({"CAMPAIGN": [1, 2], "DESCRIPTION": ["TypeA", "TypeB"], "START_DAY": [300, 500], "END_DAY": [350, 700]})
    hh = ["a", "b", "c"]
    hc = pd.DataFrame({"household_key": ["a", "b", "a", "c"], "CAMPAIGN": [1, 1, 2, 2], "campaign_type": ["TypeA", "TypeA", "TypeB", "TypeB"],
                       "START_DAY": [300, 300, 500, 500], "END_DAY": [350, 350, 700, 700], "redeemed": [True, False, False, True]})
    ov = pd.DataFrame({"CAMPAIGN": [1, 2], "duration_days": [51, 201], "coupons": [3, 4], "coupon_products": [3, 4], "observed_fraction": [1.0, 1.0]})
    cr = pd.DataFrame({"household_key": ["a", "c"], "DAY": [320, 600], "COUPON_UPC": ["u1", "u2"], "CAMPAIGN": [1, 2]})
    bk = pd.DataFrame({"household_key": ["a", "a", "b", "c"], "day": [100, 290, 250, 520], "sales_nonfuel": [10.0, 20.0, 5.0, 8.0]})
    return desc, hh, hc, ov, cr, BasketIndex.from_baskets(bk, hh)


def test_campaign_features_use_only_information_before_the_start():
    desc, hh, hc, ov, cr, bi = _campaign_inputs()
    d = CR.build_dataset(hc, desc, ov, cr, bi, {"a"}, 182, 711).set_index(["household_key", "CAMPAIGN"])
    assert d.loc[("a", 1), "pre_spend"] == 20.0 and d.loc[("a", 1), "days_since_last_basket"] == 10 and d.loc[("a", 1), "history_baskets"] == 2
    assert d.loc[("a", 2), "n_prior_redemptions"] == 1 and d.loc[("a", 2), "n_prior_redeemed_campaigns"] == 1    # redemption on day 320 < 500
    assert d.loc[("c", 2), "n_prior_redemptions"] == 0                                                           # c's own redemption (day 600) is the LABEL, not a feature
    assert d.loc[("a", 1), "y"] == 1 and d.loc[("a", 1), "has_demographic_record"] == 1 and d.loc[("b", 1), "has_demographic_record"] == 0
    # changing data AFTER the start must not change features
    bk2 = bi.__class__(bi.households, bi.code, bi.day, bi.sales.copy()); bk2.sales[bk2.day >= 300] *= 100
    cr2 = cr.assign(DAY=cr["DAY"] + 1000)
    d2 = CR.build_dataset(hc, desc, ov, cr2, bk2, {"a"}, 182, 711).set_index(["household_key", "CAMPAIGN"])
    cols = [c for c in CR.FEATURES if c not in ("n_prior_redemptions", "n_prior_redeemed_campaigns")]
    pd.testing.assert_frame_equal(d.loc[[("a", 1), ("b", 1)], cols], d2.loc[[("a", 1), ("b", 1)], cols])


def test_campaign_split_is_purged_and_excludes_censored_campaigns():
    rows = []
    for c, (s, e, of) in {1: (100, 150, 1.0), 2: (140, 400, 1.0), 3: (410, 450, 1.0), 4: (430, 700, 1.0), 5: (600, 650, 1.0), 6: (650, 719, 0.8)}.items():
        rows.append(pd.DataFrame({"CAMPAIGN": c, "start_day": s, "end_day": e, "observed_fraction": of, "y": [0, 1] * 5}))
    sp = CR.split_campaigns(pd.concat(rows), val_start=405, test_start=600)
    assert set(sp["train"]["CAMPAIGN"]) == {1, 2} and set(sp["validation"]["CAMPAIGN"]) == {3} and set(sp["test"]["CAMPAIGN"]) == {5}
    assert sp["train"]["end_day"].max() < 405 and sp["validation"]["end_day"].max() < 600                        # labels known before the next split starts
    assert 4 not in set(sum((list(v["CAMPAIGN"]) for v in sp.values()), [])) and 6 not in set(sp["test"]["CAMPAIGN"])


# ---------------- recommenders ----------------
def test_cosine_similarity_and_metrics_hand_computed():
    b = sparse.csr_matrix(np.array([[1, 1, 0], [1, 1, 0], [1, 0, 1], [0, 0, 1]], dtype=float))
    sim = RC.cosine_item_similarity(b)
    assert sim[0, 1] == pytest.approx(2 / np.sqrt(3 * 2)) and sim[0, 2] == pytest.approx(1 / np.sqrt(3 * 2)) and sim[0, 0] == 0
    hist = np.array([[1, 0, 0], [0, 0, 0]], dtype=bool)
    truth = np.array([[0, 1, 1], [1, 0, 0]], dtype=bool)
    scores = np.array([[0.1, 0.9, 0.5], [0.3, 0.2, 0.1]])
    r = RC.evaluate_scope(scores, hist, truth, novel=True, ks=[1, 2])       # user 1 has no history -> excluded
    assert r["users"] == 1 and r["recall@1"] == 0.5 and r["hit_rate@1"] == 1.0 and r["recall@2"] == 1.0
    assert r["ndcg@2"] == pytest.approx(1.0)
    # novel scope never recommends already-bought items even if they score highest
    top, valid = RC._topk(np.array([[9.0, 1.0, 0.5]]), np.array([[True, False, False]]), 2)
    assert top.tolist() == [[1, 2]] and valid.all()
    top, valid = RC._topk(np.array([[9.0, 1.0, 0.5]]), np.array([[True, True, False]]), 3)     # only one eligible item: the rest are invalid
    assert top[0][0] == 2 and valid.tolist() == [[True, False, False]]
    assert RC._topk(np.ones((1, 3)), None, 10)[0].shape == (1, 3)                              # k larger than the catalogue


def test_min_item_support_masks_rare_commodities_for_every_method():
    b = sparse.csr_matrix(np.array([[1, 1, 0], [1, 1, 0], [1, 0, 1], [1, 1, 0]], dtype=float))
    sc = RC.score_matrices(b, b, RC.cosine_item_similarity(b), min_item_households=2)
    for name, m in sc.items():
        assert (m[:, 2] < -1e17).all(), name                       # item 2 bought by one household only


def test_selection_rule_and_final_recommendations_exclude_owned_items():
    ev = pd.DataFrame({"scope": ["novel commodities only"] * 3 + ["all next purchases"], "recommender": ["popularity", "item-item co-occurrence", "own frequency", "own frequency"],
                       "ndcg@5": [0.2, 0.3, 0.9, 0.99]})
    assert RC.select_novel_recommender(ev, 5) == "item-item co-occurrence"      # 'own frequency' is not a novel candidate
    rows = []
    for h, items in {"h1": ["A", "B"], "h2": ["A", "B", "C"], "h3": ["A", "C", "D"], "h4": ["B", "D", "E"], "h5": ["A", "B", "C", "D", "E"]}.items():
        rows += [{"household_key": h, "COMMODITY_DESC": c, "WEEK_NO": 5, "lines": 1} for c in items]
    inter = pd.DataFrame(rows)
    hh = ["h1", "h2", "h3", "h4", "h5"]
    rec = RC.final_recommendations(inter, hh, 2, "item-item co-occurrence")
    owned = set(zip(inter["household_key"], inter["COMMODITY_DESC"]))
    assert len(rec) > 0 and not any((r.household_key, r.commodity) in owned for r in rec.itertuples())     # never recommends an owned commodity
    counts = rec.groupby("household_key").size()
    assert counts["h1"] == 2 and "h5" not in counts.index                    # h5 already owns everything: no novel candidates, no rows
    assert counts.le(2).all() and rec["evidence_label"].str.startswith("Predicted").all() and (rec["because_you_buy"] != "").all()
    pd.testing.assert_frame_equal(rec, RC.final_recommendations(inter, hh, 2, "item-item co-occurrence"))      # deterministic
    none = RC.final_recommendations(inter[inter["household_key"] == "h5"], ["h5"], 3, "popularity")
    assert len(none) == 0 and list(none.columns)[:3] == ["household_key", "rank", "commodity"]


def test_market_basket_lift_hand_computed():
    items = pd.DataFrame({"basket_code": [0, 0, 1, 1, 2, 2, 3, 4], "item": ["A", "B", "A", "B", "A", "C", "C", "C"]})
    p = RC.market_basket_pairs(items, 5, 1, 0.0, {"A": "D1", "B": "D1", "C": "D2"}).set_index(["commodity_a", "commodity_b"])
    ab = p.loc[("A", "B")]
    assert ab["baskets_both"] == 2 and ab["lift"] == pytest.approx((2 / 5) / ((3 / 5) * (2 / 5))) and ab["confidence_a_to_b"] == pytest.approx(2 / 3)
    assert not ab["cross_department"] and p.loc[("A", "C"), "cross_department"]


# ---------------- forecasting ----------------
def test_forecast_prefers_trend_model_on_a_trending_series_and_intervals_are_ordered():
    t = np.arange(80)
    y = pd.Series(100 + 2.0 * t + np.random.default_rng(0).normal(0, 1.0, 80), index=np.arange(2, 82))
    cfg = {"forecast_initial_weeks": 40, "forecast_horizon": 4, "forecast_step": 4, "forecast_future_weeks": 6}
    out = FC.run_forecast(y, cfg, "trend")
    ev = out["evaluation"]
    assert ev.iloc[0]["model"] == "ETS(A,Ad,N)" and ev["mae"].is_monotonic_increasing
    f = out["forecast"]
    assert len(f) == 6 and f["WEEK_NO"].iloc[0] == 82 and (f["lo95"] < f["lo80"]).all() and (f["lo80"] < f["forecast"]).all() and (f["forecast"] < f["hi80"]).all() and (f["hi80"] < f["hi95"]).all()
    assert f["forecast"].iloc[0] > y.iloc[-1] - 5 and "calendar" in f["evidence_label"].iloc[0]


def test_forecast_baselines_on_noise_around_a_level():
    y = pd.Series(1000 + np.random.default_rng(1).normal(0, 50, 90), index=np.arange(2, 92))
    cfg = {"forecast_initial_weeks": 40, "forecast_horizon": 4, "forecast_step": 5, "forecast_future_weeks": 4}
    ev = FC.run_forecast(y, cfg, "level")["evaluation"].set_index("model")
    assert ev.loc["naive", "mae"] > ev.loc["mean of last 8 weeks", "mae"] and ev["origins"].min() > 5 and np.isfinite(ev["mase"]).all()


# ---------------- stage integration ----------------
def test_ml_stage_end_to_end_with_saved_models_and_cards(tmp_path):
    s, w = synthetic_settings(tmp_path, make_world(n_hh=250, seed=21))
    ml = dict(s.cfg["ml"]); ml.update(campaign_val_start_day=300, campaign_test_start_day=500, permutation_repeats=2, hgb_max_iter=40)
    s.cfg["ml"].update(ml)
    run = run_pipeline(s, ["marts", "customer", "promotions", "ml"], run_id="m1")
    meta = json.loads((run / "run_metadata.json").read_text())
    for key in ("inactivity", "campaign_response", "recommender", "market_basket"):
        assert key in meta["notes"], key
    for t in ("inactivity_metrics", "inactivity_scores", "inactivity_calibration", "inactivity_importance", "campaign_response_metrics", "recommendation_evaluation",
              "recommendations", "market_basket_pairs", "forecast", "forecast_evaluation"):
        assert (run / "ml" / f"{t}.parquet").is_file(), t
    card = json.loads((run / "models" / "inactivity_model_card.json").read_text())
    assert card["limitations"] and "NOT observed churn" in card["task"] and card["splits"]["test"] > 0
    model = joblib.load(run / "models" / "inactivity_model.joblib")
    sc = pd.read_parquet(run / "ml/inactivity_scores.parquet")
    X = IN.snapshot_features(np.zeros((1, 102)), np.zeros((1, 102)), 102, 26)[IN.FEATURES]
    assert hasattr(model, "predict_proba") and X.shape[1] == len(card["features"]) and sc["p_inactive_next_horizon"].dropna().between(0, 1).all()
    ev = pd.read_parquet(run / "ml/recommendation_evaluation.parquet")
    assert set(ev["split"]) == {"validation", "test"}
    ci = pd.read_parquet(run / "ml/inactivity_metrics.parquet")
    assert {"baseline: base rate", "baseline: recency rule", "baseline: state table"} <= set(ci["model"])
