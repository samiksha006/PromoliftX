import hashlib
from pathlib import Path

from src import evidence_registry as er


def _manifest(tmp_path: Path, files: dict[str, bytes]) -> Path:
    m = tmp_path / "manifest.tsv"
    lines = ["sha256\tsize_bytes\tcategory\trelative_path"]
    for rel, data in files.items():
        lines.append(f"{hashlib.sha256(data).hexdigest()}\t{len(data)}\tmodule04_evidence\t{rel}")
    m.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return m


def _tree(root: Path, files: dict[str, bytes]) -> None:
    for rel, data in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)


FILES = {"reports/data_cleaning/module04/a.json": b"{}", "reports/data_cleaning/module04/b.md": b"hello"}


def test_not_configured_is_reported_without_exception(monkeypatch, tmp_path):
    monkeypatch.delenv(er.ENV_VAR, raising=False)
    s = er.check_module04_evidence(manifest_path=_manifest(tmp_path, FILES))
    assert s.status == er.NOT_CONFIGURED and not s.usable
    assert er.ENV_VAR in s.message


def test_missing_root_is_reported(tmp_path):
    s = er.check_module04_evidence(tmp_path / "nope", manifest_path=_manifest(tmp_path, FILES))
    assert s.status == er.ROOT_NOT_FOUND


def test_available_partial_and_mismatch(tmp_path):
    m = _manifest(tmp_path, FILES)
    root = tmp_path / "orig"
    _tree(root, FILES)
    assert er.check_module04_evidence(root, manifest_path=m, verify_hashes=True).status == er.AVAILABLE
    (root / "reports/data_cleaning/module04/b.md").unlink()
    s = er.check_module04_evidence(root, manifest_path=m)
    assert s.status == er.PARTIAL and s.missing_files == 1 and s.present_files == 1
    _tree(root, {"reports/data_cleaning/module04/b.md": b"HELLO"})  # same size, different content
    assert er.check_module04_evidence(root, manifest_path=m).status == er.AVAILABLE      # size-only check
    assert er.check_module04_evidence(root, manifest_path=m, verify_hashes=True).status == er.MISMATCH


def test_environment_variable_is_used(monkeypatch, tmp_path):
    m = _manifest(tmp_path, FILES)
    root = tmp_path / "orig"
    _tree(root, FILES)
    monkeypatch.setenv(er.ENV_VAR, str(root))
    assert er.check_module04_evidence(manifest_path=m).status == er.AVAILABLE


def test_real_manifest_is_wellformed_and_checks_never_raise(monkeypatch, tmp_path):
    monkeypatch.delenv(er.ENV_VAR, raising=False)
    rows = er.read_manifest(er.DEFAULT_MANIFEST)
    assert len(rows) == 489 and {r[2] for r in rows} == {"module04_evidence", "quarantined_fragments"}
    assert all(len(r[0]) == 64 for r in rows)
    assert er.check_module04_evidence().status == er.NOT_CONFIGURED
    assert er.check_module04_evidence(tmp_path).status == er.PARTIAL   # empty folder: reported, not fatal
