import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import pandas as pd
import plotly.express as px
import streamlit as st

from app import ui
from src.app_services import store
from src.common.io import read_json, sha256_file
from src.evidence_registry import ENV_VAR, check_module04_evidence

ui.header("Data Quality & Pipeline Monitoring", "Dataset availability, validation results, processing status, model status and warnings for the selected run.")
s = ui.settings()
run = ui.current_run()
meta = run.metadata()
checks = ui.table("quality/checks")

tot_sec = sum(x["seconds"] for x in meta["stages"])
c = st.columns(5)
c[0].metric("Run status", meta["status"].upper())
c[1].metric("Run id", run.run_id.split("-")[0][:16], help=run.run_id)
c[2].metric("Duration", f"{tot_sec:.0f} s")
c[3].metric("Stages", f"{len(meta['stages'])}", help=", ".join(x["stage"] for x in meta["stages"]))
c[4].metric("Outputs", f"{len(meta['outputs'])}")
latest = s.analytics_dir / "latest.json"
if latest.is_file():
    lj = read_json(latest)
    st.caption(f"Last successful pipeline execution (latest pointer): **{lj['run_id']}**, published {lj['published_utc']}")

tabs = st.tabs(["Validation results", "Processing", "Datasets & lineage", "Models", "Runs & failures", "External evidence", "Environment"])

with tabs[0]:
    counts = checks["status"].value_counts()
    k = st.columns(4)
    for col, name in zip(k, ("PASS", "WARN", "FAIL", "INFO")):
        col.metric(name, int(counts.get(name, 0)))
    if counts.get("FAIL", 0):
        st.error("Failed contract checks exist in this run.")
    elif counts.get("WARN", 0):
        st.warning("Warnings present.")
    else:
        st.success("All contract and reconciliation checks passed. Anomalies are documented below (INFO), never silently removed.")
    c1, c2 = st.columns(2)
    cat = c1.multiselect("Category", sorted(checks["category"].unique()), default=[], placeholder="All categories")
    stat = c2.multiselect("Status", ["PASS", "WARN", "FAIL", "INFO"], default=[], placeholder="All statuses")
    f = checks
    if cat:
        f = f[f["category"].isin(cat)]
    if stat:
        f = f[f["status"].isin(stat)]
    ui.show_df(f[["check_id", "category", "status", "value", "expected", "description", "detail"]], "quality_checks")
    st.subheader("Missing and incomplete data")
    cov = checks[checks["check_id"].isin(["demographic_coverage", "zero_sales_lines", "zero_quantity_lines", "extreme_quantity", "positive_retail_disc", "fuel_lines"])]
    st.dataframe(cov[["description", "value", "detail"]], hide_index=True, width="stretch")
    st.caption("Missing demographic records are kept missing (never imputed). Fuel/extreme-quantity lines are flagged and reported separately.")

with tabs[1]:
    t = pd.DataFrame(meta["stages"])
    ui.plot(px.bar(t, x="seconds", y="stage", color="status", orientation="h", labels={"seconds": "Seconds"}).update_yaxes(autorange="reversed"), key="mon_stage", height=300)
    ui.show_df(t, "stage_timings")
    st.markdown("Parameters hash: `" + meta["params_hash"][:16] + "…` · code hash: `" + meta["code_hash"][:16] + "…` — together with the input hashes these identify exactly how this run was produced.")
    log = s.logs_dir / f"pipeline_{run.run_id}.log"
    with st.expander("Pipeline log"):
        if log.is_file():
            st.code("\n".join(log.read_text(encoding="utf-8").splitlines()[-60:]))
        else:
            st.info("The log file for this run is not available on this machine (logs are not shipped with the project).")

with tabs[2]:
    st.subheader("Inputs recorded for this run")
    inp = meta["inputs"]
    st.markdown(f"Module 05 production run: `{inp['module05_run']}`")
    rows = [{"table": k, "sha256 recorded at production": v[:16] + "…"} for k, v in inp["module05_outputs"].items()]
    st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")
    prod = s.module05_run_dir() if s.module05_dir.is_dir() else None
    if prod is not None and st.button("Verify production data hashes now"):
        bad = [k for k in inp["module05_outputs"] if (prod / f"{k}.parquet").is_file() and sha256_file(prod / f"{k}.parquet") != inp["module05_outputs"][k]]
        (st.error(f"Hash mismatch: {bad}") if bad else st.success("All production tables match the hashes recorded in this run."))
    elif prod is None:
        st.info("The Module 05 production data are not present on this machine; recorded hashes are shown above.")
    st.subheader("Staged promotion sources")
    sm = s.staged_promotions_dir / "staging_promotions_metadata.json"
    if sm.is_file():
        m = read_json(sm)
        st.dataframe(pd.DataFrame([{"table": k, "rows": v["rows"], "source": v.get("source", "")} for k, v in m["tables"].items()]), hide_index=True, width="stretch")
    else:
        st.warning("Staged promotion sources are not available; promotion stages cannot be re-run until `python -m src.pipeline.stage_sources` is executed.")
    st.subheader("Published outputs")
    out = pd.DataFrame([{"output": k, **{kk: v.get(kk) for kk in ("rows", "bytes")}} for k, v in meta["outputs"].items()])
    ui.show_df(out, "run_outputs")

with tabs[3]:
    mods = sorted((run.path / "models").glob("*.joblib")) if (run.path / "models").is_dir() else []
    if not mods:
        ui.empty_state("No saved models in this run.")
    for p in mods:
        card = run.json(f"models/{p.stem}_card")
        tm = card["test_metrics"].get(card["model"], {})
        st.markdown(f"**{p.stem}** — `{card['model']}` · file {p.stat().st_size / 1024:.0f} KB · ROC-AUC {tm.get('roc_auc', float('nan')):.3f} · PR-AUC {tm.get('pr_auc', float('nan')):.3f} · seed {card['seed']}")
    st.caption("Models are re-trained deterministically by the pipeline; they are artefacts of a run, not separately versioned software.")

with tabs[4]:
    runs = store.list_runs(s)
    rows = []
    for r in runs:
        m = r.metadata()
        rows.append({"run_id": r.run_id, "status": m["status"], "started_utc": m["started_utc"], "stages": len(m["stages"]), "outputs": len(m["outputs"]), "params_hash": m["params_hash"][:8]})
    ui.show_df(pd.DataFrame(rows).iloc[::-1], "runs")
    failed = store.failed_runs(s)
    if failed:
        st.warning(f"{len(failed)} failed run(s) quarantined (never published): " + ", ".join(failed))
    else:
        st.success("No failed runs on record.")

with tabs[5]:
    ev = check_module04_evidence()
    st.markdown("The Module 04 investigation evidence (~1.7 GB) is **external** by design; nothing in the application requires it.")
    (st.success if ev.usable else st.info)(f"Status: **{ev.status}** — {ev.message}")
    st.code(f"set {ENV_VAR}=<path to the original promoliftX folder>\npython -m src.evidence_registry")

with tabs[6]:
    st.dataframe(pd.DataFrame(list(meta["libraries"].items()), columns=["package", "version"]), hide_index=True, width="stretch")
    st.caption(f"Platform recorded for the run: {meta['platform']}")
ui.footer()
