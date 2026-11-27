"""Pipeline runner: executes stages into an immutable run folder.

    python -m src.pipeline.run [--stages marts quality ...]

A run is written to a temporary folder and published atomically; failed runs are moved to
``_failed/`` and never become ``latest``. Existing runs are never modified.
"""

from __future__ import annotations

import argparse
import importlib
import json
import platform
import sys
import traceback
from datetime import datetime, timezone
from pathlib import Path
from typing import Sequence

from src.common.errors import PipelineError
from src.common.io import (RunContext, atomic_write_json, code_hash, library_versions, new_run_id, publish_run,
                           read_json, rmtree_quiet, sha256_file, write_json)
from src.logging_setup import configure_logging, get_logger
from src.settings import Settings, load_settings

ALL_STAGES: tuple[str, ...] = ("marts", "quality", "customer", "promotions", "ml", "optimization")
log = get_logger("run")


def _available(stage: str) -> bool:
    try:
        importlib.import_module(f"src.pipeline.stages.{stage}")
        return True
    except ModuleNotFoundError as e:
        if e.name == f"src.pipeline.stages.{stage}":
            return False
        raise


def _inputs(settings: Settings) -> dict:
    run_dir = settings.module05_run_dir()
    meta = read_json(run_dir / "module05_metadata.json")
    staged = settings.staged_promotions_dir / "staging_promotions_metadata.json"
    return {
        "module05_run": run_dir.name,
        "module05_outputs": {k: v["sha256"] for k, v in meta["outputs"].items()},
        "module05_metadata_sha256": sha256_file(run_dir / "module05_metadata.json"),
        "staged_promotions_metadata_sha256": sha256_file(staged) if staged.is_file() else None,
    }


def run_pipeline(settings: Settings, stages: Sequence[str] | None = None, run_id: str | None = None) -> Path:
    requested = list(stages) if stages else [s for s in ALL_STAGES if _available(s)]
    unknown = [s for s in requested if s not in ALL_STAGES]
    if unknown:
        raise PipelineError(f"unknown stages: {unknown}")
    run_id = run_id or new_run_id(settings.params_hash())
    base = settings.analytics_dir
    tmp = base / f".tmp_{run_id}"
    final = base / run_id
    if final.exists() or tmp.exists():
        raise PipelineError(f"run id already used: {run_id}")
    tmp.mkdir(parents=True)
    configure_logging(run_id, settings.logs_dir / f"pipeline_{run_id}.log")
    ctx = RunContext(run_id=run_id, out_dir=tmp)
    state: dict = {}
    started = datetime.now(timezone.utc)
    log.info("run %s: stages %s", run_id, requested)
    try:
        for stage in requested:
            mod = importlib.import_module(f"src.pipeline.stages.{stage}")
            log.info("stage %s ...", stage)
            with ctx.timed(stage):
                mod.run(ctx, state, settings)
        meta = {
            "run_id": run_id, "status": "success", "started_utc": started.isoformat(),
            "finished_utc": datetime.now(timezone.utc).isoformat(), "stages": ctx.stage_timings,
            "inputs": _inputs(settings), "params_hash": settings.params_hash(),
            "parameters": {k: v for k, v in settings.cfg.items() if k != "paths"},
            "code_hash": code_hash(settings.project_root), "libraries": library_versions(),
            "platform": platform.platform(), "notes": ctx.notes, "outputs": ctx.outputs,
        }
        write_json(meta, tmp / "run_metadata.json")
        publish_run(tmp, final)
        atomic_write_json({"run_id": run_id, "path": final.relative_to(settings.project_root).as_posix() if final.is_relative_to(settings.project_root) else final.name,
                           "published_utc": datetime.now(timezone.utc).isoformat()}, base / "latest.json")
        log.info("run %s published", run_id)
        return final
    except Exception as exc:
        failed = base / "_failed" / run_id
        failed.parent.mkdir(parents=True, exist_ok=True)
        write_json({"run_id": run_id, "error": repr(exc), "traceback": traceback.format_exc(), "stages": ctx.stage_timings}, tmp / "error.json")
        if failed.exists():
            rmtree_quiet(failed)
        tmp.replace(failed)
        log.error("run %s FAILED: %s (kept in %s)", run_id, exc, failed)
        raise


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--stages", nargs="*", choices=ALL_STAGES)
    a = ap.parse_args(argv)
    try:
        out = run_pipeline(load_settings(), a.stages)
    except Exception as e:  # message already logged
        print(f"FAILED: {e}", file=sys.stderr)
        return 1
    print(out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
