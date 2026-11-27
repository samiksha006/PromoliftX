"""Stage ``quality``: contract checks, reconciliation and anomaly documentation. FAIL aborts the run."""

from __future__ import annotations

from src.common.errors import PipelineError
from src.common.io import RunContext, read_json
from src.evidence_registry import check_module04_evidence
from src.logging_setup import get_logger
from src.pipeline.quality import build_quality_report, summarize
from src.settings import Settings

log = get_logger("stage.quality")


def run(ctx: RunContext, state: dict, settings: Settings) -> None:
    meta_path = settings.staged_promotions_dir / "staging_promotions_metadata.json"
    staged_meta = read_json(meta_path) if meta_path.is_file() else None
    evidence = check_module04_evidence().to_dict()
    report = build_quality_report(state["lines"], state["marts"], state["run_dir"], state["dim_household"],
                                  settings.cfg, staged_meta, evidence)
    ctx.save_table("quality/checks", report)
    counts = summarize(report)
    ctx.notes["quality_counts"] = counts
    log.info("quality: %s", counts)
    fails = report.loc[report["status"] == "FAIL", "check_id"].tolist()
    if fails:
        raise PipelineError(f"data quality checks failed: {fails}")
