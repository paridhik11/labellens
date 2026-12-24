"""Validate phone evaluation provenance, split protection and image-only predictions without inventing accuracy."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest

from scripts.cv_experiments import phone_eval as probe
from src.common.schemas import LabelExtraction


@pytest.fixture
def manifest(tmp_path: Path) -> Path:
    """Create two distinct fixture files and declared test-only annotations, never a measured photo dataset."""
    rows = []
    for index, split in enumerate(("development", "validation")):
        image = tmp_path / f"fixture_{index}.jpg"
        image.write_bytes(f"fixture bytes {index}".encode())
        rows.append({"file": image.name, "sha256": hashlib.sha256(image.read_bytes()).hexdigest(),
                     "split": split, "family": f"family{index}", "capture_session": f"session{index}",
                     "capture_kind": "phone", "condition": "photo", "reviewer": "test fixture",
                     "consent": True, "fields": {"product_name": "TEST DEVICE", "lot": "LOT1", "expiry": None}})
    path = tmp_path / "manifest.json"
    path.write_text(json.dumps({"module": "device", "reference_provenance": "human", "records": rows}))
    return path


def test_valid_manifest_and_reference_restrictions(manifest: Path) -> None:
    """Human provenance is an explicit declaration and an AI reference cannot silently become human."""
    assert len(probe.load_manifest(manifest)) == 2
    data = json.loads(manifest.read_text())
    data["reference_provenance"] = "llm"
    manifest.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="human"):
        probe.load_manifest(manifest)


@pytest.mark.parametrize("key,value,reason", [
    ("family", "family0", "leaks"), ("capture_session", "session0", "leaks"),
    ("capture_kind", "artwork", "phone"), ("consent", False, "consent"),
    ("condition", "unknown", "condition"), ("sha256", "0" * 64, "checksum"),
    ("file", "../outside.jpg", "inside"), ("fields", {"product_name": ""}, "fields"),
])
def test_invalid_capture_is_rejected(manifest: Path, key: str, value: Any, reason: str) -> None:
    """Reject provenance gaps, path traversal, changed pixels and family/session contamination."""
    data = json.loads(manifest.read_text())
    data["records"][1][key] = value
    manifest.write_text(json.dumps(data))
    with pytest.raises(ValueError, match=reason):
        probe.load_manifest(manifest)


def test_duplicate_pixels_and_missing_split(manifest: Path) -> None:
    """Different filenames cannot disguise repeated image bytes or a missing validation population."""
    data = json.loads(manifest.read_text())
    data["records"][1].update({key: data["records"][0][key] for key in ("file", "sha256")})
    manifest.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="duplicated"):
        probe.load_manifest(manifest)
    data["records"] = data["records"][:1]
    manifest.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="splits"):
        probe.load_manifest(manifest)


def test_policy_fingerprints_actual_sources_and_models() -> None:
    """Inspect bundled bytes without starting an OCR inference or downloading a model."""
    pytest.importorskip("rapidocr_onnxruntime")
    policy = probe.software_policy()
    assert policy["ocr_models"]
    assert "src/cv/extract.py" in policy["source_sha256"]
    assert policy["settings"]["workers"] == 1


def test_predict_uses_only_image_path(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """No manifest field is passed to the real extraction interface."""
    from src.api import extractor

    paths = []

    def extract(path: Path) -> tuple[LabelExtraction, str]:
        """Record the image-only interface using an explicitly artificial extraction."""
        paths.append(path)
        return LabelExtraction(label_id="fixture", fields={"lot": "TEST"}), "blind"

    monkeypatch.setattr(extractor, "extract_with_cv", extract)
    assert probe.predict(str(tmp_path / "fixture.jpg"))["mode"] == "blind"
    assert paths == [tmp_path / "fixture.jpg"]


def test_evaluation_counts_misses_and_requires_frozen_validation(
    manifest: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Exercise scoring bookkeeping with fake observations, never presenting fixture counts as real accuracy."""
    monkeypatch.setattr(probe, "software_policy", lambda: {"fixture": "policy"})

    def bounded(tasks: list[str], **kwargs: Any) -> list[dict[str, Any]]:
        """Assert that tasks contain only paths and return an explicit failed inference."""
        assert len(tasks) == 1 and isinstance(tasks[0], str)
        assert kwargs["workers"] == 1 and kwargs["timeout"] == 180
        return [{"error": "test-only simulated timeout"}]

    monkeypatch.setattr(probe, "run_bounded", bounded)
    output = tmp_path / "dev.json"
    result = probe.evaluate(manifest, "development", output)
    assert result["totals"]["photo"]["errors"] == 1
    assert result["totals"]["photo"]["fields"]["lot"] == {"correct": 0, "scored": 1, "unreadable": 0}
    assert result["totals"]["photo"]["fields"]["expiry"]["unreadable"] == 1
    with pytest.raises(FileExistsError):
        probe.evaluate(manifest, "development", output)
    with pytest.raises(ValueError, match="frozen"):
        probe.evaluate(manifest, "validation", tmp_path / "validation.json")
    policy = tmp_path / "policy.json"
    assert probe.main(["--freeze-policy", str(policy)]) == 0
    assert probe.main(["--manifest", str(manifest), "--split", "validation", "--out",
                       str(tmp_path / "validation.json"), "--policy", str(policy)]) == 0
    policy.write_text(json.dumps({"fixture": "changed"}))
    with pytest.raises(ValueError, match="frozen"):
        probe.evaluate(manifest, "validation", tmp_path / "other.json", policy)
    with pytest.raises(SystemExit):
        probe.main([])


def test_successful_observations_are_separated_by_condition(
    manifest: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A successful fixture and a wrong scan cannot inflate each other's per-condition counts."""
    data = json.loads(manifest.read_text())
    image = tmp_path / "scan_fixture.jpg"
    image.write_bytes(b"distinct simulated scan fixture")
    data["records"].append({**data["records"][0], "file": image.name,
                            "sha256": hashlib.sha256(image.read_bytes()).hexdigest(), "condition": "scan"})
    manifest.write_text(json.dumps(data))
    monkeypatch.setattr(probe, "software_policy", lambda: {"fixture": "policy"})
    monkeypatch.setattr(probe, "run_bounded", lambda *_args, **_kwargs: [
        {"fields": {"product_name": "test device", "lot": "LOT: LOT1"}},
        {"fields": {"product_name": "wrong", "lot": "wrong"}},
    ])
    totals = probe.evaluate(manifest, "development", tmp_path / "separate.json")["totals"]
    assert totals["photo"]["fields"]["lot"]["correct"] == 1
    assert totals["scan"]["fields"]["lot"]["correct"] == 0
    assert totals["photo"]["images"] == totals["scan"]["images"] == 1
