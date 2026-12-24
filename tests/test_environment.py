"""Environment verification must detect missing pins and inherited packages without exposing secrets."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from scripts import verify_environment as verify


def test_pins_reject_unpinned_or_duplicate_requirements(tmp_path: Path) -> None:
    """Exact matching includes comments while invalid or duplicate specifications fail explicitly."""
    path = tmp_path / "pins.txt"
    path.write_text("# header\npytest==9.2.0 # comment\n")
    assert verify.pinned_requirements(path) == {"pytest": "9.2.0"}
    path.write_text("pytest>=9\n")
    with pytest.raises(ValueError, match="exact"):
        verify.pinned_requirements(path)
    path.write_text("pytest==9\npytest==8\n")
    with pytest.raises(ValueError, match="Duplicate"):
        verify.pinned_requirements(path)


def test_actual_versions_and_isolation(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Inspect installed metadata, missing packages, and a deliberately injected external site path."""
    path = tmp_path / "pins.txt"
    path.write_text(f"pytest=={verify.metadata.version('pytest')}\nlabellens-absent-test-package==1.0\n")
    report = verify.inspect_environment(path)
    assert report["packages"]["pytest"]["installed"] == verify.metadata.version("pytest")
    assert report["packages"]["labellens-absent-test-package"]["installed"] is None
    assert any("absent-test-package" in error for error in report["errors"])
    monkeypatch.setattr(verify.sys, "path", [*verify.sys.path, "/external/site-packages"])
    report = verify.inspect_environment(path)
    assert not report["isolated"] and "/external/site-packages" in report["inherited_site_paths"]


def test_cli_enforces_requested_checks(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                      capsys: pytest.CaptureFixture[str]) -> None:
    """Isolation and native-tool requirements affect exit status instead of only printing warnings."""
    path = tmp_path / "pins.txt"
    path.write_text("")
    monkeypatch.setattr(verify.site, "ENABLE_USER_SITE", True)
    monkeypatch.setattr(verify.shutil, "which", lambda _name: None)
    assert verify.main(["--requirements", str(path), "--require-isolation", "--require-tools"]) == 1
    result = json.loads(capsys.readouterr().out)
    assert "An isolated virtual environment is required" in result["errors"]
    assert "Native tool missing: tesseract" in result["errors"]
    assert verify.main(["--requirements", str(path)]) == 0
