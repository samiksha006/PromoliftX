"""Read-only access to published pipeline runs for the application (no Streamlit imports).

The app never recomputes analytics; it reads the immutable run folder referenced by ``latest.json`` (or any run chosen by the user)
and reports clearly when something is missing.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pandas as pd

from src.common.io import read_json
from src.settings import Settings


class RunNotFound(RuntimeError):
    """No published pipeline run is available."""


class TableMissing(RuntimeError):
    """A table is absent from the selected run."""


@dataclass(frozen=True)
class Run:
    run_id: str
    path: Path

    def table_path(self, name: str) -> Path:
        return self.path / f"{name}.parquet"

    def has(self, name: str) -> bool:
        return self.table_path(name).is_file()

    def table(self, name: str, columns: list[str] | None = None) -> pd.DataFrame:
        p = self.table_path(name)
        if not p.is_file():
            raise TableMissing(f"table '{name}' is not part of run {self.run_id}")
        return pd.read_parquet(p, columns=columns)

    def json(self, name: str) -> Any:
        p = self.path / f"{name}.json"
        if not p.is_file():
            raise TableMissing(f"'{name}.json' is not part of run {self.run_id}")
        return read_json(p)

    def metadata(self) -> dict[str, Any]:
        return read_json(self.path / "run_metadata.json")


def list_runs(settings: Settings) -> list[Run]:
    base = settings.analytics_dir
    if not base.is_dir():
        return []
    runs = [Run(p.name, p) for p in sorted(base.iterdir()) if p.is_dir() and not p.name.startswith((".", "_")) and (p / "run_metadata.json").is_file()]
    return runs


def failed_runs(settings: Settings) -> list[str]:
    d = settings.analytics_dir / "_failed"
    return sorted(p.name for p in d.iterdir() if p.is_dir()) if d.is_dir() else []


def latest_run(settings: Settings) -> Run:
    """The run referenced by ``latest.json``; falls back to the newest published run; raises RunNotFound with instructions."""
    pointer = settings.analytics_dir / "latest.json"
    runs = {r.run_id: r for r in list_runs(settings)}
    if pointer.is_file():
        rid = read_json(pointer).get("run_id")
        if rid in runs:
            return runs[rid]
    if runs:
        return sorted(runs.values(), key=lambda r: r.run_id)[-1]
    raise RunNotFound(f"No published analytics run found under {settings.analytics_dir}. Build one with: python -m src.pipeline.run")
