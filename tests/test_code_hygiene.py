"""Hygiene guards for the NEW code (Modules 01-05 are preserved as delivered and are excluded)."""

import ast
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LEGACY = {"source_validator", "schema_validator", "staging", "duplicate_scanner", "basket_consistency", "representative_evidence", "transaction_scan_runner",
          "dimension_builder", "fact_builder", "model_pipeline", "model_validator", "fidelity_validator", "addendum"}


def _new_files():
    return [p for folder in ("src", "app") for p in (ROOT / folder).rglob("*.py") if "__pycache__" not in p.parts and p.stem not in LEGACY and p.name != "__init__.py"]


def test_no_unused_imports_in_new_code():
    problems = []
    for p in _new_files():
        src = p.read_text(encoding="utf-8")
        tree = ast.parse(src)
        imported = {}
        for n in ast.walk(tree):
            if isinstance(n, ast.Import):
                imported.update({(a.asname or a.name).split(".")[0]: n.lineno for a in n.names})
            elif isinstance(n, ast.ImportFrom):
                imported.update({(a.asname or a.name): n.lineno for a in n.names})
        used = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)} | {n.value.id for n in ast.walk(tree) if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name)}
        for name, line in imported.items():
            if name not in used and name != "annotations" and not re.search(r"[\"']" + re.escape(name) + r"[\"']", src):
                problems.append(f"{p.relative_to(ROOT)}:{line} {name}")
    assert problems == []


def test_no_duplicate_function_names_in_new_code():
    seen: dict[str, str] = {}
    dupes = []
    for p in _new_files():
        for n in ast.parse(p.read_text(encoding="utf-8")).body:
            if isinstance(n, ast.FunctionDef) and n.name not in ("run", "main") and not n.name.startswith("test_"):
                if n.name in seen:
                    dupes.append(f"{n.name}: {seen[n.name]} and {p.relative_to(ROOT)}")
                seen[n.name] = str(p.relative_to(ROOT))
    assert dupes == []


def test_text_io_is_explicitly_utf8_in_new_code():
    bad = []
    for p in _new_files():
        for i, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1):
            if re.search(r"\.(read_text|write_text)\(", line) and "encoding" not in line:
                bad.append(f"{p.relative_to(ROOT)}:{i}")
            if re.search(r"\bopen\(", line) and "encoding" not in line and not re.search(r"[\"'][rw]b[\"']", line):
                bad.append(f"{p.relative_to(ROOT)}:{i}")
    assert bad == []


def test_new_code_has_no_bare_except_and_modules_have_docstrings():
    for p in _new_files():
        tree = ast.parse(p.read_text(encoding="utf-8"))
        assert not any(isinstance(n, ast.ExceptHandler) and n.type is None for n in ast.walk(tree)), p
        if p.parent.name != "views":
            assert ast.get_docstring(tree), f"{p.relative_to(ROOT)} lacks a module docstring"


def test_no_unix_only_modules_or_external_executables_anywhere_in_project_code():
    """Windows portability: the project must not import Unix-only modules, call external programs or hardcode /tmp."""
    bad = []
    for folder in ("src", "app", "scripts"):
        for p in (ROOT / folder).rglob("*.py"):
            if "__pycache__" in p.parts:
                continue
            src = p.read_text(encoding="utf-8")
            for i, line in enumerate(src.splitlines(), 1):
                if re.match(r"\s*(import|from)\s+(resource|fcntl|pwd|grp|termios|pty|subprocess)\b", line) or re.search(r"os\.(fork|getuid|geteuid|chown|symlink|system)\b|[\"']/tmp", line):
                    bad.append(f"{p.relative_to(ROOT)}:{i}")
    assert bad == []
