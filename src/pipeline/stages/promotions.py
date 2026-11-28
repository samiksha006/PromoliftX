"""Stage ``promotions``: campaign tables, observational DiD, promotion/price associations."""

from __future__ import annotations

import numpy as np
import pandas as pd

from src.common.errors import MissingInputError
from src.common.io import RunContext, read_json
from src.logging_setup import get_logger
from src.promotions import associations as A
from src.promotions import campaigns as C
from src.promotions import did as D
from src.settings import Settings

log = get_logger("stage.promotions")


def _staged(settings: Settings, name: str) -> pd.DataFrame:
    p = settings.staged_promotions_dir / f"{name}.parquet"
    if not p.is_file():
        raise MissingInputError(f"staged promotion source missing: {p.name}. Run: python -m src.pipeline.stage_sources (needs PROMOLIFTX_RAW_DIR)")
    return pd.read_parquet(p)


def run(ctx: RunContext, state: dict, settings: Settings) -> None:
    cfg = settings.cfg["promotions"]
    last_day = int(settings.cfg["analysis"]["reference_day"])
    desc, ct, cr, coupon, causal = (_staged(settings, n) for n in ("campaign_desc", "campaign_table", "coupon_redempt", "coupon", "causal_product_week"))
    cr = _staged(settings, "coupon_redempt")
    marts, lines = state["marts"], state["lines"]
    hc = C.household_campaign(desc, ct, cr)
    ov = C.campaign_overview(desc, hc, cr, coupon, last_day)
    ctx.save_table("promotions/household_campaign", hc)
    ctx.save_table("promotions/campaign_overview", ov)
    ctx.notes["redemptions_by_unassigned_households"] = ov.attrs.get("redemptions_by_unassigned_households")
    segs = state.get("segments")
    if segs is not None:
        ctx.save_table("promotions/response_by_segment", C.response_by_group(hc, segs, "segment_label"))
    rfm_like = marts["marts/household"][["household_key", "has_demographic_record"]].assign(demographic_status=lambda d: np.where(d["has_demographic_record"], "has demographic record", "no demographic record"))
    ctx.save_table("promotions/response_by_demographic_record", C.response_by_group(hc, rfm_like, "demographic_status"))

    # --- observational DiD per campaign (and per segment) ---
    households = marts["marts/household"]["household_key"].tolist()
    bi = D.BasketIndex.from_baskets(marts["marts/basket"], households)
    campaigns = sorted(desc["CAMPAIGN"].tolist())
    hidx = {h: i for i, h in enumerate(households)}
    A_mat = np.zeros((len(households), len(campaigns)), dtype=bool)
    ccol = {c: j for j, c in enumerate(campaigns)}
    rows_i = ct["household_key"].map(hidx)
    ok = rows_i.notna()
    A_mat[rows_i[ok].astype(int).to_numpy(), ct.loc[ok, "CAMPAIGN"].map(ccol).to_numpy()] = True
    overlaps = D.overlap_flags(desc, A_mat, campaigns, last_day)
    did_rows, seg_rows = [], []
    for r in desc.sort_values("CAMPAIGN").itertuples():
        row = pd.Series(r._asdict())
        row = row.rename({"Index": "idx"})
        c = int(r.CAMPAIGN)
        did_rows.append(D.campaign_did(bi, row, A_mat[:, ccol[c]], overlaps[c], last_day, cfg))
        if segs is not None:
            lab = segs.set_index("household_key").reindex(households)["segment_label"].to_numpy()
            for sl in sorted(set(lab[~pd.isna(lab)])):
                res = D.campaign_did(bi, row, A_mat[:, ccol[c]], overlaps[c], last_day, cfg, subset=(lab == sl))
                seg_rows.append({"segment_label": sl, **res})
    did = pd.DataFrame(did_rows)
    ctx.save_table("promotions/did_campaign", did)
    if seg_rows:
        ctx.save_table("promotions/did_campaign_segment", pd.DataFrame(seg_rows))
    ok_n = int((did["status"] == "ok").sum())
    ctx.notes["did"] = {"campaigns_estimated": ok_n, "campaigns_total": int(len(did)),
                        "median_relative_lift": float(did.loc[did["status"] == "ok", "relative_lift"].median()) if ok_n else None,
                        "campaigns_with_pretrend_concern": int(did.get("pretrend_concern", pd.Series(dtype=bool)).fillna(False).sum())}
    log.info("DiD: %s", ctx.notes["did"])

    # --- product-week associations ---
    staged_meta = read_json(settings.staged_promotions_dir / "staging_promotions_metadata.json")
    covered = list(staged_meta["tables"]["causal_product_week"]["store_ids"])
    panel = A.build_panel(lines, causal, cfg, covered)
    ctx.save_table("promotions/product_week_panel", panel)
    ctx.save_table("promotions/promo_models", A.promo_models(panel))
    pooled = A.elasticity_pooled(panel)
    by_product = A.elasticity_by_product(panel, cfg)
    ctx.save_table("promotions/elasticity_pooled", pooled)
    ctx.save_table("promotions/elasticity_by_product", by_product)
    state["elasticity_pooled"], state["elasticity_by_product"] = pooled, by_product
    ctx.save_table("promotions/price_response_curve", A.price_response_curve(panel, int(cfg["bootstrap"]) // 2, int(cfg["seed"])))
    ctx.save_table("promotions/product_promo_comparison", A.product_promo_comparison(panel, cfg))
    ctx.save_table("promotions/commodity_promo_summary", A.commodity_promo_summary(marts["marts/commodity"], panel, cfg))
    ctx.notes["panel"] = {"rows": int(len(panel)), "products": int(panel["PRODUCT_ID"].nunique())}
