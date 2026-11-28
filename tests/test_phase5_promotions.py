import json
import warnings

import numpy as np
import pandas as pd
import pytest
from statsmodels.tools.sm_exceptions import ConvergenceWarning, PerfectSeparationWarning, SingularMatrixWarning

from src.analytics.marts import basket_mart, prepare_lines
from src.pipeline.run import run_pipeline
from src.promotions import associations as A
from src.promotions import campaigns as C
from src.promotions import did as D
from tests.synth import COVERED_STORE_IDS, make_world, synthetic_settings

PCFG = {"seed": 5, "bootstrap": 200, "min_group": 30, "min_pre_baskets": 1, "top_products_panel": 40, "panel_first_week": 9,
        "panel_last_week": 101, "min_weeks_with_sales": 30, "min_price_cv": 0.05, "promo_threshold": 0.25}
RULES = {"fuel_departments": ["KIOSK-GAS"], "fuel_commodities": ["FUEL"], "fuel_sub_commodity_contains": ["GASOLINE"]}


@pytest.fixture(autouse=True)
def statsmodels_warnings_are_errors():
    with warnings.catch_warnings():
        for w in (SingularMatrixWarning, ConvergenceWarning, PerfectSeparationWarning):
            warnings.simplefilter("error", w)
        yield


# ---------------- DiD estimator ----------------
def _arrays(effect, n=600, seed=1, pre_gap=30.0, trend_gap=0.0):
    rng = np.random.default_rng(seed)
    tr = np.r_[np.ones(n, bool), np.zeros(n, bool)]
    pre = rng.normal(100, 20, 2 * n) + np.where(tr, pre_gap, 0)               # treated already spend more (non-random assignment)
    post = pre + rng.normal(5, 10, 2 * n) + np.where(tr, effect + trend_gap, 0)
    pre2 = pre - rng.normal(5, 10, 2 * n) - np.where(tr, trend_gap, 0)
    return pre, post, tr, pre2


def test_did_recovers_a_known_effect_and_covers_it():
    pre, post, tr, pre2 = _arrays(effect=12.0)
    r = D.estimate(pre, post, tr, 300, 1, pre2)
    assert r["did_abs"] == pytest.approx(12.0, abs=2.5) and r["did_ci_low"] < 12.0 < r["did_ci_high"]
    assert r["did_ci_low"] > 0 and r["ancova_abs"] == pytest.approx(12.0, abs=3.0)
    assert r["relative_lift"] > 0 and r["smd_pre"] > 1.0                         # large baseline imbalance is reported
    assert r["pretrend_concern"] is False


def test_did_interval_coverage_under_the_null_and_with_an_effect():
    """Over many replications a 95% interval should contain the true effect about 95% of the time (accept >= 85% here)."""
    for true_effect in (0.0, 8.0):
        hits = 0
        reps = 40
        for seed in range(reps):
            pre, post, tr, _ = _arrays(effect=true_effect, n=250, seed=100 + seed)
            r = D.estimate(pre, post, tr, 120, seed)
            hits += r["did_ci_low"] <= true_effect <= r["did_ci_high"]
        assert hits / reps >= 0.85, (true_effect, hits / reps)


def test_placebo_flags_diverging_pre_trends():
    pre, post, tr, pre2 = _arrays(effect=0.0, seed=2, trend_gap=25.0)             # treated were already trending up BEFORE the campaign
    r = D.estimate(pre, post, tr, 300, 1, pre2)
    assert r["pretrend_concern"] is True and r["placebo_did_abs"] > 10


def test_overlap_flags_hand_computed():
    desc = pd.DataFrame({"CAMPAIGN": [1, 2, 3], "START_DAY": [100, 120, 400], "END_DAY": [150, 170, 450], "DESCRIPTION": ["A", "A", "A"]})
    A_m = np.array([[1, 1, 0], [1, 0, 0], [0, 0, 1], [0, 1, 1]], dtype=bool)
    ov = D.overlap_flags(desc, A_m, [1, 2, 3], 711)
    assert ov[1].tolist() == [True, False, False, True]      # campaign 2 overlaps campaign 1's window
    assert not ov[3][0] and not ov[3][2] and not ov[3][1]    # campaign 3 is far away from the others (incl. its pre-window)


def test_campaign_did_on_synthetic_world_detects_the_built_in_uplift_and_not_a_null_world():
    medians = {}
    for uplift in (1.4, 1.0):
        w = make_world(n_hh=300, uplift=uplift, seed=11)
        L = prepare_lines(w.fact.drop(columns=["source_row_id", "household_dim_key", "TRANS_TIME"]), w.dim_product, RULES)
        b = basket_mart(L)
        hh = sorted(L["household_key"].unique())
        bi = D.BasketIndex.from_baskets(b, hh)
        idx = {h: i for i, h in enumerate(hh)}
        camps = sorted(w.campaign_desc["CAMPAIGN"])
        A_m = np.zeros((len(hh), len(camps)), bool)
        for r in w.campaign_table.itertuples():
            A_m[idx[r.household_key], camps.index(r.CAMPAIGN)] = True
        ov = D.overlap_flags(w.campaign_desc, A_m, camps, 711)
        res = [D.campaign_did(bi, row, A_m[:, camps.index(int(row["CAMPAIGN"]))], ov[int(row["CAMPAIGN"])], 711, PCFG) for _, row in w.campaign_desc.iterrows()]
        ok = pd.DataFrame([r for r in res if r["status"] == "ok"])
        assert len(ok) >= 4 and (ok["evidence_label"].str.contains("not proven causal")).all()
        medians[uplift] = ok["relative_lift"].median()
    assert 0.15 < medians[1.4] < 0.7 and abs(medians[1.0]) < 0.12


def test_campaign_did_skips_small_groups_and_short_pre_windows():
    bi = D.BasketIndex(["a", "b"], np.array([0, 1]), np.array([10, 10]), np.array([5.0, 5.0]))
    row = pd.Series({"CAMPAIGN": 9, "DESCRIPTION": "TypeB", "START_DAY": 20, "END_DAY": 60})
    assert D.campaign_did(bi, row, np.array([True, False]), np.zeros(2, bool), 711, PCFG)["status"].startswith("skipped: pre-window")
    row2 = pd.Series({"CAMPAIGN": 9, "DESCRIPTION": "TypeB", "START_DAY": 300, "END_DAY": 330})
    assert "fewer than 30" in D.campaign_did(bi, row2, np.array([True, False]), np.zeros(2, bool), 711, PCFG)["status"]


# ---------------- campaign tables ----------------
def test_household_campaign_and_overview():
    desc = pd.DataFrame({"DESCRIPTION": ["TypeA", "TypeB"], "CAMPAIGN": [1, 2], "START_DAY": [100, 650], "END_DAY": [150, 719]})
    ct = pd.DataFrame({"household_key": ["a", "b", "c", "a"], "CAMPAIGN": [1, 1, 2, 2], "DESCRIPTION": ["TypeA"] * 2 + ["TypeB"] * 2})
    cr = pd.DataFrame({"household_key": ["a", "a", "z"], "DAY": [110, 120, 660], "COUPON_UPC": ["u1", "u2", "u3"], "CAMPAIGN": [1, 1, 2]})
    coupon = pd.DataFrame({"COUPON_UPC": ["u1", "u2", "u3"], "PRODUCT_ID": ["p1", "p2", "p3"], "CAMPAIGN": [1, 1, 2]})
    hc = C.household_campaign(desc, ct, cr)
    assert len(hc) == 4 and hc.set_index(["household_key", "CAMPAIGN"]).loc[("a", 1), "n_redemptions"] == 2 and bool(hc.set_index(["household_key", "CAMPAIGN"]).loc[("a", 1), "redeemed"])
    assert not hc.set_index(["household_key", "CAMPAIGN"]).loc[("b", 1), "redeemed"]
    ov = C.campaign_overview(desc, hc, cr, coupon, 711).set_index("CAMPAIGN")
    assert ov.loc[1, "redemption_rate"] == 0.5 and ov.loc[2, "observed_fraction"] == pytest.approx(62 / 70)
    assert ov.attrs["redemptions_by_unassigned_households"] == 1               # household 'z' redeemed without being assigned


def test_response_by_group_wilson_interval_brackets_the_rate():
    hc = pd.DataFrame({"household_key": [f"h{i}" for i in range(100)], "campaign_type": "TypeA", "redeemed": [True] * 20 + [False] * 80})
    g = pd.DataFrame({"household_key": hc["household_key"], "seg": "S"})
    r = C.response_by_group(hc, g, "seg").iloc[0]
    assert r["redemption_rate"] == 0.2 and r["ci_low"] < 0.2 < r["ci_high"] and "not random" in r["evidence_label"]


# ---------------- product-week panel & associations ----------------
@pytest.fixture(scope="module")
def world_panel():
    w = make_world(n_hh=250, seed=3)
    L = prepare_lines(w.fact.drop(columns=["source_row_id", "household_dim_key", "TRANS_TIME"]), w.dim_product, RULES)
    return w, L, A.build_panel(L, w.causal_product_week, PCFG, COVERED_STORE_IDS)


def test_panel_semantics(world_panel):
    w, L, p = world_panel
    assert p["WEEK_NO"].min() == 9 and p["WEEK_NO"].max() == 101 and len(p) == 40 * 93          # full grid
    assert not p["PRODUCT_ID"].isin(["9001", "9002"]).any()                                    # fuel excluded
    absent = p[~p["featured"]]
    assert len(absent) > 0 and (absent[["display_share", "mailer_share", "feature_share"]] == 0).all().all()   # missing record = not featured
    assert p["feature_share"].between(0, 1).all()
    r = p[p["featured"]].iloc[0]
    assert r["display_share"] == pytest.approx(min(1, r["display_rows"] / 12))
    assert (p.loc[~p["has_sale"], "units"] == 0).all()
    assert p["units"].sum() <= L.loc[~L["is_fuel"], "QUANTITY"].sum()


def test_panel_only_uses_covered_stores():
    w = make_world(n_hh=60, seed=2)
    L = prepare_lines(w.fact.drop(columns=["source_row_id", "household_dim_key", "TRANS_TIME"]), w.dim_product, RULES)
    none_covered = A.build_panel(L, w.causal_product_week, PCFG, ["zzz"])
    assert none_covered["units"].sum() == 0


def test_promo_models_find_the_built_in_positive_association(world_panel):
    _, _, p = world_panel
    m = A.promo_models(p)
    assert set(m["model"]) == {"product + week fixed effects", "product fixed effects only"}
    row = m[(m["model"] == "product + week fixed effects") & (m["term"] == "display_share")].iloc[0]
    assert row["rate_ratio"] > 1.2 and row["rr_ci_low"] > 1.0 and "not a causal effect" in row["evidence_label"]


def test_pooled_price_association_is_negative_and_labelled(world_panel):
    _, _, p = world_panel
    e = A.elasticity_pooled(p).set_index("term")
    assert e.loc["log_price", "coef"] < 0 and e.loc["log_price", "ci_high"] < 0
    assert "strong assumptions" in e.loc["log_price", "note"]


def test_per_product_elasticity_filters_and_corrects_for_multiplicity(world_panel):
    _, _, p = world_panel
    pe = A.elasticity_by_product(p, PCFG)
    est = pe[pe["status"] == "estimated"]
    assert len(est) > 5 and (est["q_value_fdr"] >= est["p_value"] - 1e-12).all()
    assert (est["weeks_with_sales"] >= 30).all() and (est["price_cv"] >= 0.05).all()
    thin = p.copy(); thin["display_share"] = 0.3; thin["mailer_share"] = 0.3               # constant controls must not break the fit
    assert (A.elasticity_by_product(thin, PCFG)["status"] == "estimated").any()


def test_price_response_curve_is_decreasing_in_price(world_panel):
    _, _, p = world_panel
    c = A.price_response_curve(p, 60, 1).set_index("price_index_bucket")["mean_units_index"].dropna()
    assert c.iloc[0] > c.iloc[-1] and c.is_monotonic_decreasing


def test_product_comparison_and_commodity_summary(world_panel):
    _, L, p = world_panel
    comp = A.product_promo_comparison(p, PCFG, min_weeks=5)
    assert len(comp) > 5 and (comp["raw_ratio_featured_vs_not"] > 1).mean() > 0.8 and comp["evidence_label"].str.contains("not causal").all()
    from src.analytics.marts import commodity_mart
    s = A.commodity_promo_summary(commodity_mart(L), p, PCFG)
    assert s["share_of_panel_sales_in_promoted_weeks"].dropna().between(0, 1).all()


# ---------------- stage integration ----------------
def test_promotions_stage_end_to_end_and_every_estimate_table_is_labelled(tmp_path):
    s, w = synthetic_settings(tmp_path)
    run = run_pipeline(s, ["marts", "customer", "promotions"], run_id="p1")
    meta = json.loads((run / "run_metadata.json").read_text())
    assert meta["notes"]["did"]["campaigns_total"] == 6 and meta["notes"]["panel"]["products"] > 0
    for name in ("did_campaign", "did_campaign_segment", "promo_models", "elasticity_pooled", "elasticity_by_product", "price_response_curve",
                 "product_promo_comparison", "response_by_segment", "response_by_demographic_record", "campaign_overview", "household_campaign", "product_week_panel"):
        assert (run / "promotions" / f"{name}.parquet").is_file(), name
    for name in ("did_campaign", "promo_models", "elasticity_pooled", "elasticity_by_product", "price_response_curve", "product_promo_comparison"):
        t = pd.read_parquet(run / "promotions" / f"{name}.parquet")
        assert "evidence_label" in t.columns and t["evidence_label"].notna().all(), name
        assert not t["evidence_label"].str.contains("causal effect of|proven causal impact", case=False).any() or "not" in t["evidence_label"].iloc[0].lower()
