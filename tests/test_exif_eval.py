"""Probe plumbing uses generated ground truth for scoring only; these unit stubs are not accuracy results."""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest
from PIL import Image

pytest.importorskip("zxingcpp")
pytest.importorskip("cv2")

from scripts.cv_experiments import exif_eval  # noqa: E402
from src.common.schemas import OcrBlock  # noqa: E402


def test_orientation_encoder_and_condition_views(tmp_path: Path) -> None:
    """Exercise the declared storage orientations and condition definitions without an OCR model."""
    image = Image.new("RGB", (120, 80), "white")
    views = exif_eval.condition_views(image, 713)
    assert set(views) == {"clean", "scan", "photo"}
    assert views["scan"].size == image.size
    for value in (1, 2, 6):
        path = tmp_path / f"{value}.jpg"
        exif_eval.encode_orientation(image, value, path)
        with Image.open(path) as stored:
            assert stored.getexif()[274] == value
    with pytest.raises(ValueError):
        exif_eval.encode_orientation(image, 9, tmp_path / "invalid.jpg")
    assert exif_eval.canonical("  Lot:  value ") == "LOT: VALUE"


def test_probe_counts_each_condition_and_refuses_overwrite(tmp_path: Path) -> None:
    """A stub verifies bookkeeping only; it receives pixels, never the generator's reference fields."""
    def no_text(pixels: np.ndarray) -> list[OcrBlock]:
        """Return no observations so fabricated correct readings cannot enter a result."""
        assert pixels.ndim == 3
        return []

    output = tmp_path / "unit.json"
    result = exif_eval.evaluate("development", output, no_text)
    for counts in result["totals"].values():
        assert counts == {"images": 6, "expected_field_lines": 36, "baseline": 0, "candidate": 0}
    assert len(result["rows"]) == 18
    with pytest.raises(FileExistsError):
        exif_eval.evaluate("development", output, no_text)
    with pytest.raises(ValueError):
        exif_eval.evaluate("invalid", tmp_path / "bad.json", no_text)
    with pytest.raises(SystemExit):
        exif_eval.main(["--help"])
