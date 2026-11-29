"""Guard: source, tests, scripts and SQL must not hardcode machine-specific absolute paths."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PATTERN = re.compile(r"(?<![A-Za-z0-9])[A-Za-z]:[\\/](?![\\/]*$)|/home/[a-z]|/Users/[A-Za-z]|\\Users\\")
SELF = Path(__file__).resolve()
# Synthetic Windows/POSIX path strings used as INPUT FIXTURES for the metadata path normalizer.
# They are test data, not machine-specific configuration. Do not extend this list without review.
FIXTURE_ALLOWLIST = {"tests/test_module05_addendum.py"}


def _hits():
    found = []
    for folder, globs in (("src", ("*.py",)), ("app", ("*.py",)), ("tests", ("*.py",)), ("scripts", ("*.py",)), ("sql", ("*.sql",))):
        for g in globs:
            for p in (ROOT / folder).rglob(g):
                if p.resolve() == SELF or "__pycache__" in p.parts or p.relative_to(ROOT).as_posix() in FIXTURE_ALLOWLIST:
                    continue
                for n, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1):
                    if PATTERN.search(line):
                        found.append(f"{p.relative_to(ROOT).as_posix()}:{n}: {line.strip()[:80]}")
    return found


def test_no_hardcoded_absolute_paths():
    assert _hits() == []


def test_guard_detects_a_windows_path(tmp_path):
    assert PATTERN.search(r'root = "D:\promoliftX"') and PATTERN.search("/home/someone/x")
    assert not PATTERN.search("PROJECT_ROOT / 'data'")
