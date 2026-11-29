"""Guardrail: household_dim_key must not be used for household-level analytics.

Allowed: Module 05 builders/validators, tests, docs, and lines carrying the
marker ``policy-allow`` (legitimate dimension-FK joins). Everything else under
``src/`` (outside ``src/data/module05``) and ``sql/analytical`` is scanned.
Future analytics modules (06+) are covered automatically.
"""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TOKEN = "household_dim_key"
ALLOWED_DIRS = (ROOT / "src" / "data" / "module05",)


def _violations() -> list[str]:
    found = []
    targets = list((ROOT / "src").rglob("*.py")) + list((ROOT / "app").rglob("*.py")) + list((ROOT / "sql" / "analytical").rglob("*.sql"))
    for path in targets:
        if any(d in path.parents for d in ALLOWED_DIRS):
            continue
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
            if TOKEN in line and "policy-allow" not in line and not line.lstrip().startswith(("--", "#")):
                found.append(f"{path.relative_to(ROOT)}:{number}")
    return found


def test_household_dim_key_not_used_outside_allowed_places():
    assert _violations() == []


def test_guard_actually_detects_a_violation(tmp_path, monkeypatch):
    bad = ROOT / "sql" / "analytical" / "_tmp_policy_probe.sql"
    bad.write_text("SELECT COUNT(DISTINCT household_dim_key) FROM fact_transactions;\n", encoding="utf-8")
    try:
        assert any("_tmp_policy_probe.sql" in v for v in _violations())
    finally:
        bad.unlink()
