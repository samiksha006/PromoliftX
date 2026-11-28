"""Stage ``ml``: inactivity risk, campaign response, recommendations, market basket, demand forecast. Saves models + model cards."""

from __future__ import annotations

import json
from pathlib import Path

import joblib
import numpy as np
import pandas as pd

from src.common.errors import MissingInputError
from src.common.io import RunContext, sha256_file
from src.logging_setup import get_logger
from src.ml import campaign_response as CR
from src.ml import forecast as FC
from src.ml import inactivity as IN
from src.ml import recommend as RC
from src.promotions import campaigns as C
from src.promotions.did import BasketIndex
from src.settings import Settings

log = get_logger("stage.ml")


def _save_model(ctx: RunContext, name: str, model, card: dict) -> None:
    path = ctx.out_dir / "models" / f"{name}.joblib"
    path.parent.mkdir(parents=True, exist_ok=True)
    joblib.dump(model, path)
    ctx.outputs[f"models/{name}.joblib"] = {"bytes": path.stat().st_size, "sha256": sha256_file(path)}
    ctx.save_json(f"models/{name}_card", card)


def _tables(ctx: RunContext, prefix: str, res: dict, keys: dict[str, str]) -> None:
    for key, name in keys.items():
        ctx.save_table(f"{prefix}/{name}", res[key])


def _summary(metrics: pd.DataFrame, best: str) -> dict:
    t = metrics[metrics["split"] == "test"].set_index("model")
    return {m: {k: (None if pd.isna(t.loc[m, k]) else float(t.loc[m, k])) for k in ("roc_auc", "pr_auc", "brier", "f1", "lift_top_decile", "base_rate")} for m in t.index}


def run(ctx: RunContext, state: dict, settings: Settings) -> None:
    cfg = settings.cfg["ml"]
    a = settings.cfg["analysis"]
    marts, lines = state["marts"], state["lines"]
    hh = marts["marts/household"]
    households = hh["household_key"].tolist()
    demo = set(hh.loc[hh["has_demographic_record"], "household_key"])
    n_weeks = a["last_week"] - a["first_week"] + 1
    hw = marts["marts/household_week"]
    idx = {h: i for i, h in enumerate(households)}
    r = hw["household_key"].map(idx).to_numpy()
    B = np.zeros((len(households), n_weeks)); S = np.zeros((len(households), n_weeks))
    B[r, hw["week"].to_numpy() - 1] = hw["baskets"].to_numpy(); S[r, hw["week"].to_numpy() - 1] = hw["sales_nonfuel"].to_numpy()

    # ---- 1. inactivity risk ----
    log.info("inactivity risk")
    res = IN.run_inactivity(B, S, households, demo, cfg)
    _tables(ctx, "ml", res, {"metrics": "inactivity_metrics", "grid": "inactivity_tuning", "calibration": "inactivity_calibration", "importance": "inactivity_importance",
                             "subgroups": "inactivity_subgroups", "household_disjoint": "inactivity_household_disjoint", "test_predictions": "inactivity_test_predictions"})
    ctx.save_table("ml/inactivity_scores", IN.score_window_end(res["best_model"], B, S, households, int(cfg["trailing_active_weeks"]), n_weeks, res["threshold"], int(cfg["horizon_weeks"])))
    _save_model(ctx, "inactivity_model", res["best_model"], {
        "task": "operational inactivity: no purchase in the next horizon (NOT observed churn)", "model": res["best_name"], "features": IN.FEATURES,
        "horizon_weeks": int(cfg["horizon_weeks"]), "seed": int(cfg["seed"]), "splits": res["sizes"], "threshold_f1_on_validation": res["threshold"],
        "test_metrics": _summary(res["metrics"], res["best_name"]),
        "intended_use": "rank currently active households by risk of a purchase gap; prioritise retention outreach",
        "limitations": ["observational history of one retailer's loyalty panel", "inactivity is a purchase gap, households may return", "window-end scoring extrapolates beyond the observed data",
                        "no calendar/seasonality information"]})
    ctx.notes["inactivity"] = {"best_model": res["best_name"], **res["sizes"]}

    # ---- 2. campaign response ----
    log.info("campaign response")
    staged = settings.staged_promotions_dir
    need = ["campaign_desc", "campaign_table", "coupon", "coupon_redempt"]
    if not all((staged / f"{n}.parquet").is_file() for n in need):
        raise MissingInputError("staged promotion sources missing; run python -m src.pipeline.stage_sources")
    desc, ct, coupon, cr = (pd.read_parquet(staged / f"{n}.parquet") for n in need)
    hc = C.household_campaign(desc, ct, cr)
    ov = C.campaign_overview(desc, hc, cr, coupon, int(a["reference_day"]))
    bi = BasketIndex.from_baskets(marts["marts/basket"], households)
    ds = CR.build_dataset(hc, desc, ov, cr, bi, demo, int(cfg["campaign_history_days"]), int(a["reference_day"]))
    cres = CR.run_campaign_response(ds, cfg)
    _tables(ctx, "ml", cres, {"metrics": "campaign_response_metrics", "grid": "campaign_response_tuning", "calibration": "campaign_response_calibration",
                              "importance": "campaign_response_importance", "household_disjoint": "campaign_response_household_disjoint", "test_predictions": "campaign_response_test_predictions"})
    ctx.save_table("ml/campaign_response_dataset", ds.drop(columns=["observed_fraction"]))
    _save_model(ctx, "campaign_response_model", cres["best_model"], {
        "task": "redemption of >= 1 coupon among households ASSIGNED to a campaign", "model": cres["best_name"], "features": CR.FEATURES, "seed": int(cfg["seed"]),
        "splits": cres["sizes"], "threshold_f1_on_validation": cres["threshold"], "test_metrics": _summary(cres["metrics"], cres["best_name"]),
        "intended_use": "rank assigned households by likelihood to redeem; compare with observed redemption rates",
        "limitations": ["campaign assignment is not random", "only fully observed campaigns", "overlapping campaigns", "exposure to the mailer is not observed",
                        "predicts redemption, not incremental sales"]})
    ctx.notes["campaign_response"] = {"best_model": cres["best_name"], **{k: v for k, v in cres["sizes"].items()}}

    # ---- 3. recommendations & market basket ----
    log.info("recommendations")
    inter = RC.interactions(lines)
    ks = list(cfg["rec_k"])
    val_eval = RC.evaluate_recommenders(inter, households, int(cfg["rec_val_cutoff_week"]), int(cfg["rec_val_end_week"]), ks, "validation", int(cfg["rec_min_item_households"]))
    test_eval = RC.evaluate_recommenders(inter, households, int(cfg["rec_cutoff_week"]), int(cfg["rec_eval_end_week"]), ks, "test", int(cfg["rec_min_item_households"]))
    chosen = RC.select_novel_recommender(val_eval, int(cfg["rec_final_k"]) if int(cfg["rec_final_k"]) in ks else ks[0])
    ctx.save_table("ml/recommendation_evaluation", pd.concat([val_eval, test_eval], ignore_index=True))
    ctx.save_table("ml/recommendations", RC.final_recommendations(inter, households, int(cfg["rec_final_k"]), chosen, int(cfg["rec_min_item_households"])))
    ctx.notes["recommender"] = {"selected_on_validation": chosen, "rule": "highest novel-scope NDCG@k on the validation window"}
    nf = lines.loc[~lines["is_fuel"], ["BASKET_ID", "COMMODITY_DESC"]].drop_duplicates()
    codes, _ = pd.factorize(nf["BASKET_ID"])
    bitems = pd.DataFrame({"basket_code": codes, "item": nf["COMMODITY_DESC"].to_numpy()})
    dept = marts["marts/commodity"].drop_duplicates("COMMODITY_DESC").set_index("COMMODITY_DESC")["DEPARTMENT"].to_dict()
    pairs = RC.market_basket_pairs(bitems, int(codes.max()) + 1, int(cfg["basket_min_pair_baskets"]), float(cfg["basket_min_lift"]), dept)
    ctx.save_table("ml/market_basket_pairs", pairs)
    ctx.notes["market_basket"] = {"baskets_with_non_fuel_items": int(codes.max()) + 1, "pairs_reported": int(len(pairs))}

    # ---- 4. demand forecast ----
    log.info("forecast")
    w = marts["marts/weekly"]
    full = w[~w["is_partial_week"]].set_index("WEEK_NO")["sales_nonfuel"]
    outs = [FC.run_forecast(full, cfg, "total non-fuel net sales")]
    dep = lines.loc[~lines["is_fuel"]].groupby(["DEPARTMENT", "WEEK_NO"], observed=True)["SALES_VALUE"].sum().unstack("DEPARTMENT").reindex(full.index).fillna(0.0)
    for d in dep.sum().sort_values(ascending=False).head(4).index:
        outs.append(FC.run_forecast(dep[d], cfg, f"department: {d}"))
    ctx.save_table("ml/forecast_evaluation", pd.concat([o["evaluation"] for o in outs], ignore_index=True))
    ctx.save_table("ml/forecast", pd.concat([o["forecast"] for o in outs], ignore_index=True))
    state["ml_models"] = {"inactivity": res["best_model"], "campaign_response": cres["best_model"]}
