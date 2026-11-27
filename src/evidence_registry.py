"""Status check for EXTERNAL evidence that is deliberately kept outside this project.

The Module 04 investigation evidence (about 1.7 GB) lives in the original
``promoliftX`` project. No runtime code, test or UI feature may *require* it.
This module lets any component ask "is the evidence reachable?" and receive a
clear, truthful status instead of an exception. It never substitutes,
regenerates or fabricates evidence.

Configure the location with the environment variable
``PROMOLIFTX_EVIDENCE_PROJECT_ROOT`` (the folder that contains
``reports/data_cleaning``) or pass ``root=`` explicitly. There is deliberately
no guessed default location.

CLI:  python -m src.evidence_registry [--root <path>] [--verify-hashes]
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path

from src.config import PROJECT_ROOT

ENV_VAR = "PROMOLIFTX_EVIDENCE_PROJECT_ROOT"
DEFAULT_MANIFEST = PROJECT_ROOT / "docs" / "external_evidence" / "module04_evidence_manifest.tsv"
MAX_EXAMPLES = 10

NOT_CONFIGURED = "NOT_CONFIGURED"
ROOT_NOT_FOUND = "ROOT_NOT_FOUND"
MANIFEST_UNAVAILABLE = "MANIFEST_UNAVAILABLE"
AVAILABLE = "AVAILABLE"
PARTIAL = "PARTIAL"
MISMATCH = "MISMATCH"


@dataclass
class EvidenceStatus:
    status: str
    message: str
    root: str | None = None
    expected_files: int = 0
    present_files: int = 0
    missing_files: int = 0
    size_mismatches: int = 0
    hash_checked: bool = False
    hash_mismatches: int = 0
    by_category: dict[str, dict[str, int]] = field(default_factory=dict)
    examples: list[str] = field(default_factory=list)

    @property
    def usable(self) -> bool:
        return self.status == AVAILABLE

    def to_dict(self) -> dict:
        return asdict(self)


def read_manifest(path: Path) -> list[tuple[str, int, str, str]]:
    """Return (sha256, size_bytes, category, relative_path) rows."""
    rows = []
    with path.open("r", encoding="utf-8") as f:
        next(f)  # header
        for line in f:
            digest, size, category, rel = line.rstrip("\n").split("\t")
            rows.append((digest, int(size), category, rel))
    return rows


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(4 * 1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def resolve_root(root: str | Path | None = None) -> Path | None:
    value = root if root is not None else os.environ.get(ENV_VAR)
    return Path(value) if value else None


def check_module04_evidence(root: str | Path | None = None, *, manifest_path: Path | None = None,
                            verify_hashes: bool = False) -> EvidenceStatus:
    """Compare the external evidence folder with the recorded manifest. Never raises for absence."""
    manifest_path = manifest_path or DEFAULT_MANIFEST
    resolved = resolve_root(root)
    if resolved is None:
        return EvidenceStatus(NOT_CONFIGURED,
                              f"External Module 04 evidence is not configured. Set {ENV_VAR} to the original "
                              "promoliftX project folder to enable evidence checks. Nothing in this project requires it.")
    if not manifest_path.is_file():
        return EvidenceStatus(MANIFEST_UNAVAILABLE, f"Evidence manifest not found: {manifest_path.name}", root=str(resolved))
    if not resolved.is_dir():
        return EvidenceStatus(ROOT_NOT_FOUND, "Configured evidence location does not exist or is not a folder.", root=str(resolved))

    rows = read_manifest(manifest_path)
    present = missing = size_bad = hash_bad = 0
    cats: dict[str, dict[str, int]] = {}
    examples: list[str] = []
    for digest, size, category, rel in rows:
        bucket = cats.setdefault(category, {"expected": 0, "present": 0, "missing": 0, "changed": 0})
        bucket["expected"] += 1
        p = resolved / rel
        if not p.is_file():
            missing += 1
            bucket["missing"] += 1
            if len(examples) < MAX_EXAMPLES:
                examples.append(f"missing: {rel}")
            continue
        if p.stat().st_size != size:
            size_bad += 1
            bucket["changed"] += 1
            if len(examples) < MAX_EXAMPLES:
                examples.append(f"size differs: {rel}")
            continue
        if verify_hashes and _sha256(p) != digest:
            hash_bad += 1
            bucket["changed"] += 1
            if len(examples) < MAX_EXAMPLES:
                examples.append(f"hash differs: {rel}")
            continue
        present += 1
        bucket["present"] += 1

    if size_bad or hash_bad:
        status, msg = MISMATCH, "Evidence files exist but differ from the recorded manifest; they must not be cited as the original evidence."
    elif missing and present:
        status, msg = PARTIAL, "Some recorded evidence files are missing; findings that depend on them cannot be re-checked."
    elif missing:
        status, msg = PARTIAL, "No recorded evidence files were found at the configured location."
    else:
        status = AVAILABLE
        msg = "All recorded evidence files are present" + (" and hashes match." if verify_hashes else " (sizes match; hashes not verified).")
    return EvidenceStatus(status, msg, root=str(resolved), expected_files=len(rows), present_files=present,
                          missing_files=missing, size_mismatches=size_bad, hash_checked=verify_hashes,
                          hash_mismatches=hash_bad, by_category=cats, examples=examples)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--root", help="original promoliftX project folder")
    ap.add_argument("--verify-hashes", action="store_true", help="also verify SHA-256 (reads ~1.8 GB)")
    a = ap.parse_args(argv)
    result = check_module04_evidence(a.root, verify_hashes=a.verify_hashes)
    print(json.dumps(result.to_dict(), indent=2))
    return 0 if result.usable else 2


if __name__ == "__main__":
    sys.exit(main())
