"""A stalled PDF preview must not leave a half-written draft or wait forever."""
from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

import pytest

for _module in ("cv2", "PIL", "zxingcpp", "reportlab"):
    pytest.importorskip(_module)

from src.common.schemas import ProductRecord  # noqa: E402
from src.gen import render  # noqa: E402


def test_preview_timeout_removes_partial_package(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Simulate a timed-out native renderer after PDF/SVG writes and verify atomic output cleanup."""
    def renderer(_name: str) -> str:
        """Provide a renderer path without requiring a system Poppler install."""
        return "test-pdftoppm"

    def timeout(command: list[str], **kwargs: Any) -> None:
        """Ensure the real call is bounded, then simulate a renderer exceeding that bound."""
        assert kwargs["timeout"] == render.PREVIEW_TIMEOUT_S
        raise subprocess.TimeoutExpired(command, kwargs["timeout"])

    monkeypatch.setattr(render.shutil, "which", renderer)
    monkeypatch.setattr(render.subprocess, "run", timeout)
    template = json.loads(Path("src/gen/templates/test_device.json").read_text())
    record = ProductRecord(
        product_id="test-preview", name="TEST DEVICE", model="TEST-M001",
        manufacturer="Example Manufacturer", manufacturer_address="123 Example Road",
        udi_di="00000000000000",
        extra={"lot": "TESTLOT001", "expiry": "2027-12-31", "serial": "TESTSER001"},
    )
    output = tmp_path / "draft"
    with pytest.raises(RuntimeError, match="PDF preview timed out"):
        render.render_label(template, record, output, actor="test", reason="timeout test", test_data=True)
    assert not output.exists()
    assert not list(tmp_path.glob("labellens_draft_*"))
