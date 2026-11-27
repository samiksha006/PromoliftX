"""Module 05 addendum helpers (additive; the production run is never modified).

``normalize_metadata`` produces a *sidecar* copy of ``module05_metadata.json``
with machine-independent paths and an unambiguous name for the unknown-member
row count. The original metadata file is read only.
"""

from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Any

PROJECT_DIR_NAME = "promoliftx"


def project_relative(path_text: str) -> str:
    """Return a project-relative POSIX path, or the bare file name if the
    project directory cannot be located inside ``path_text``."""
    if "\\" in path_text or (len(path_text) > 1 and path_text[1] == ":"):
        parts = PureWindowsPath(path_text).parts
    else:
        parts = PurePosixPath(path_text).parts
    lowered = [p.lower() for p in parts]
    if PROJECT_DIR_NAME in lowered:
        idx = len(lowered) - 1 - lowered[::-1].index(PROJECT_DIR_NAME)
        rest = parts[idx + 1:]
        if rest:
            return "/".join(rest)
    return parts[-1] if parts else path_text


def _rewrite_paths(node: Any) -> Any:
    if isinstance(node, dict):
        return {k: (project_relative(v) if k in {"path", "source_path", "output_path", "output_directory"}
                    and isinstance(v, str) else _rewrite_paths(v)) for k, v in node.items()}
    if isinstance(node, list):
        return [_rewrite_paths(v) for v in node]
    return node


def normalize_metadata(metadata: dict[str, Any], original_sha256: str) -> dict[str, Any]:
    """Return a normalized copy of Module 05 run metadata (input is not mutated)."""
    result = _rewrite_paths(copy.deepcopy(metadata))
    lineage = result.get("fact_lineage", {})
    if "unmatched_household_rows" in lineage:
        lineage["rows_mapped_to_unknown_member"] = lineage.pop("unmatched_household_rows")
        lineage["rows_mapped_to_unknown_member_note"] = (
            "Rows whose household_key has no hh_demographic record. Renamed from "
            "'unmatched_household_rows' to avoid confusion with referential-integrity "
            "failures; validation.unmatched_household_rows (0) counts dimension-key "
            "orphans and is 0 by construction because the unknown member absorbs every mismatch.")
    result["normalization"] = {
        "applied": ["project_relative_paths", "rename_unmatched_household_rows_in_fact_lineage"],
        "original_metadata_sha256": original_sha256,
        "note": "Sidecar produced by the Module 05 addendum. The original production metadata is unchanged.",
    }
    return result


def write_normalized_metadata(metadata_path: str | Path, output_path: str | Path) -> dict[str, Any]:
    src, dst = Path(metadata_path), Path(output_path)
    if dst.exists():
        raise FileExistsError(f"Refusing to overwrite: {dst}")
    raw = src.read_bytes()
    normalized = normalize_metadata(json.loads(raw.decode("utf-8")), hashlib.sha256(raw).hexdigest())
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_text(json.dumps(normalized, indent=2) + "\n", encoding="utf-8")
    return normalized
