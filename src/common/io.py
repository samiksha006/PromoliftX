"""I/O helpers: hashing, deterministic Parquet/JSON writing, atomic publication, run contexts."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pandas as pd

from src.common.errors import PipelineError


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with Path(path).open("rb") as f:
        for chunk in iter(lambda: f.read(4 * 1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def code_hash(root: Path) -> str:
    """Hash of all Python source under ``src`` (identifies the code that produced a run)."""
    h = hashlib.sha256()
    for p in sorted((root / "src").rglob("*.py")):
        if "__pycache__" in p.parts:
            continue
        h.update(p.relative_to(root).as_posix().encode())
        h.update(p.read_bytes().replace(b"\r\n", b"\n"))
    return h.hexdigest()


def write_json(obj: Any, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, indent=2, sort_keys=True, default=str) + "\n", encoding="utf-8")


def read_json(path: Path) -> Any:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def write_parquet(df: pd.DataFrame, path: Path) -> dict[str, Any]:
    path.parent.mkdir(parents=True, exist_ok=True)
    df.to_parquet(path, index=False, engine="pyarrow", compression="zstd")
    return {"rows": int(len(df)), "columns": list(map(str, df.columns)),
            "bytes": path.stat().st_size, "sha256": sha256_file(path)}


def atomic_write_json(obj: Any, path: Path) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    write_json(obj, tmp)
    os.replace(tmp, path)


def new_run_id(params_hash: str, now: datetime | None = None) -> str:
    now = now or datetime.now(timezone.utc)
    return f"{now.strftime('%Y%m%dT%H%M%SZ')}-{params_hash[:8]}"


@dataclass
class RunContext:
    """Collects outputs and timings of one pipeline run inside a temporary folder."""

    run_id: str
    out_dir: Path
    outputs: dict[str, dict[str, Any]] = field(default_factory=dict)
    stage_timings: list[dict[str, Any]] = field(default_factory=list)
    notes: dict[str, Any] = field(default_factory=dict)

    def save_table(self, name: str, df: pd.DataFrame) -> None:
        """Save ``name`` (relative path without extension, e.g. ``marts/household``)."""
        if name in self.outputs:
            raise PipelineError(f"output written twice: {name}")
        self.outputs[name] = write_parquet(df, self.out_dir / f"{name}.parquet")

    def save_json(self, name: str, obj: Any) -> None:
        path = self.out_dir / f"{name}.json"
        write_json(obj, path)
        self.outputs[name] = {"bytes": path.stat().st_size, "sha256": sha256_file(path)}

    def timed(self, stage: str):
        return _StageTimer(self, stage)


class _StageTimer:
    def __init__(self, ctx: RunContext, stage: str) -> None:
        self.ctx, self.stage = ctx, stage

    def __enter__(self):
        self.t0 = time.perf_counter()
        return self

    def __exit__(self, exc_type, exc, tb):
        self.ctx.stage_timings.append({"stage": self.stage, "seconds": round(time.perf_counter() - self.t0, 2),
                                       "status": "failed" if exc_type else "ok"})
        return False


def publish_run(tmp_dir: Path, final_dir: Path) -> None:
    """Atomically publish a finished run folder. Never overwrites an existing run."""
    if final_dir.exists():
        raise PipelineError(f"run folder already exists (runs are immutable): {final_dir}")
    final_dir.parent.mkdir(parents=True, exist_ok=True)
    os.replace(tmp_dir, final_dir)


def library_versions() -> dict[str, str]:
    import importlib.metadata as md
    names = ["pandas", "numpy", "scipy", "statsmodels", "scikit-learn", "pyarrow", "streamlit", "plotly"]
    out = {"python": sys.version.split()[0]}
    for n in names:
        try:
            out[n] = md.version(n)
        except md.PackageNotFoundError:
            out[n] = "not installed"
    return out


def rmtree_quiet(path: Path) -> None:
    shutil.rmtree(path, ignore_errors=True)
