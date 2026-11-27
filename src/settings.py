"""Configuration: TOML file + environment overrides. No machine-specific paths."""

from __future__ import annotations

import hashlib
import json
import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Mapping

from src.common.errors import MissingInputError
from src.config import PROJECT_ROOT

DEFAULT_CONFIG = PROJECT_ROOT / "config" / "promolift.toml"
ENV_PREFIX = "PROMOLIFTX_"
_PATH_KEYS = ("raw_dir", "module05_dir", "staged_promotions_dir", "analytics_dir", "models_dir", "logs_dir")


@dataclass(frozen=True)
class Settings:
    project_root: Path
    raw_dir: Path | None
    module05_dir: Path
    module05_run: str
    staged_promotions_dir: Path
    analytics_dir: Path
    models_dir: Path
    logs_dir: Path
    cfg: Mapping[str, Any] = field(default_factory=dict)

    def get(self, section: str, key: str, default: Any = None) -> Any:
        return self.cfg.get(section, {}).get(key, default)

    def params_hash(self) -> str:
        """Hash of everything that changes analytical results (excludes machine paths)."""
        payload = {k: v for k, v in self.cfg.items() if k != "paths"}
        return hashlib.sha256(json.dumps(payload, sort_keys=True, default=str).encode()).hexdigest()

    def module05_run_dir(self) -> Path:
        """Return the Module 05 production run folder, or raise a helpful error."""
        base = self.module05_dir
        if self.module05_run:
            run = base / self.module05_run
            if not run.is_dir():
                raise MissingInputError(f"Module 05 run not found: {run}")
            return run
        runs = sorted(p for p in base.glob("*") if (p / "module05_metadata.json").is_file()) if base.is_dir() else []
        if len(runs) != 1:
            raise MissingInputError(
                f"Expected exactly one Module 05 run under {base} (found {len(runs)}). "
                "Set [paths].module05_run in config/promolift.toml.")
        return runs[0]

    def require_raw_dir(self) -> Path:
        if self.raw_dir is None or not self.raw_dir.is_dir():
            raise MissingInputError(
                "Raw data folder is not configured. Set PROMOLIFTX_RAW_DIR (or [paths].raw_dir) to the folder "
                "containing campaign_desc.csv, campaign_table.csv, causal_data.csv, coupon.csv, "
                "coupon_redempt.csv, hh_demographic.csv, product.csv and transaction_data.csv.")
        return self.raw_dir


def _resolve(root: Path, value: str) -> Path:
    p = Path(value)
    return p if p.is_absolute() else (root / p)


def load_settings(config_path: Path | None = None, env: Mapping[str, str] | None = None,
                  project_root: Path | None = None) -> Settings:
    root = project_root or PROJECT_ROOT
    path = config_path or (root / "config" / "promolift.toml")
    with path.open("rb") as f:
        cfg = tomllib.load(f)
    env = os.environ if env is None else env
    paths = dict(cfg.get("paths", {}))
    for key in _PATH_KEYS:
        override = env.get(ENV_PREFIX + key.upper())
        if override:
            paths[key] = override
    if env.get(ENV_PREFIX + "MODULE05_RUN"):
        paths["module05_run"] = env[ENV_PREFIX + "MODULE05_RUN"]
    cfg["paths"] = paths
    raw = paths.get("raw_dir", "")
    return Settings(
        project_root=root,
        raw_dir=_resolve(root, raw) if raw else None,
        module05_dir=_resolve(root, paths["module05_dir"]),
        module05_run=paths.get("module05_run", ""),
        staged_promotions_dir=_resolve(root, paths["staged_promotions_dir"]),
        analytics_dir=_resolve(root, paths["analytics_dir"]),
        models_dir=_resolve(root, paths["models_dir"]),
        logs_dir=_resolve(root, paths["logs_dir"]),
        cfg=cfg,
    )
