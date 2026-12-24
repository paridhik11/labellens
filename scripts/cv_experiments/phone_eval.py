"""Evaluate declared human-referenced device phone captures without exposing references to extraction."""
from __future__ import annotations

import argparse
import hashlib
import json
import platform
import shutil
import subprocess
from importlib import metadata
from pathlib import Path
from typing import Any

from scripts.cv_experiments.bounded import run_bounded
from scripts.cv_experiments.cv3_eval import canonical

ROOT = Path(__file__).resolve().parents[2]
FIELDS = ("product_name", "lot", "expiry")


def load_manifest(path: Path) -> list[dict[str, Any]]:
    """Validate declared capture provenance, exact bytes and disjoint product/session splits."""
    data = json.loads(path.read_text())
    if data.get("module") != "device" or data.get("reference_provenance") != "human":
        raise ValueError("Require a separate device manifest with human references")
    rows = data.get("records", [])
    if not rows or {r.get("split") for r in rows} != {"development", "validation"}:
        raise ValueError("Require nonempty development and validation splits")
    families: dict[str, str] = {}
    sessions: dict[str, str] = {}
    hashes = set()
    result = []
    for row in rows:
        if row.get("capture_kind") != "phone" or not row.get("reviewer") or row.get("consent") is not True:
            raise ValueError("Each image requires declared phone capture, reviewer and consent")
        if row.get("condition") not in ("clean", "scan", "photo"):
            raise ValueError("Declare each condition separately: clean, scan or photo")
        for key, groups in (("family", families), ("capture_session", sessions)):
            value = row.get(key)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"Missing {key}")
            if value in groups and groups[value] != row["split"]:
                raise ValueError(f"{key} leaks across splits")
            groups[value] = row["split"]
        fields = row.get("fields", {})
        if set(fields) != set(FIELDS) or any(v is not None and (not isinstance(v, str) or not v.strip())
                                            for v in fields.values()):
            raise ValueError("Provide all three reference fields; unreadable fields must be null")
        image = (path.parent / row["file"]).resolve()
        if not image.is_relative_to(path.parent.resolve()) or image.suffix.lower() not in (".jpg", ".jpeg", ".png"):
            raise ValueError("Images must be JPEG/PNG files inside the manifest folder")
        digest = hashlib.sha256(image.read_bytes()).hexdigest()
        if digest != row.get("sha256") or digest in hashes:
            raise ValueError("Image checksum differs or image is duplicated")
        hashes.add(digest)
        result.append({**row, "image": str(image)})
    return result


def software_policy() -> dict[str, Any]:
    """Fingerprint extraction code, bundled OCR models and runtime versions before opening validation."""
    sources = [*ROOT.glob("src/cv/**/*.py"), *ROOT.glob("src/gen/templates/*.json"),
               ROOT / "src/common/schemas.py", ROOT / "src/api/extractor.py", Path(__file__),
               ROOT / "scripts/cv_experiments/cv3_eval.py", ROOT / "scripts/cv_experiments/bounded.py",
               *ROOT.glob("data/symbols/**/*")]
    package = metadata.distribution("rapidocr-onnxruntime")
    models = {str(p): hashlib.sha256(Path(package.locate_file(p)).read_bytes()).hexdigest()
              for p in package.files or [] if str(p).endswith(".onnx")}
    if not models:
        raise ValueError("Bundled OCR models are missing")
    tool = shutil.which("tesseract")
    native = subprocess.check_output([tool, "--version"], text=True, timeout=5).splitlines()[0] if tool else None
    return {"python": platform.python_version(), "platform": platform.platform(),
            "settings": {"extractor": "src.api.extractor.extract_with_cv", "timeout_s": 180, "workers": 1},
            "packages": {n: metadata.version(n) for n in ("rapidocr-onnxruntime", "onnxruntime", "numpy",
                                                         "pillow", "opencv-python", "zxing-cpp", "pydantic")},
            "source_sha256": {str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest()
                              for p in sorted(set(sources)) if p.is_file()},
            "ocr_models": models, "tesseract": native}


def predict(image: str) -> dict[str, Any]:
    """Give the actual API extractor only an image path, never names, references or catalog text."""
    from src.api.extractor import extract_with_cv

    extraction, mode = extract_with_cv(Path(image))
    return {**extraction.model_dump(), "mode": mode}


def evaluate(manifest: Path, split: str, output: Path, policy: Path | None = None) -> dict[str, Any]:
    """Measure exact fields per condition, counting failed extraction as misses and never overwriting a run."""
    rows = [row for row in load_manifest(manifest) if row["split"] == split]
    if split not in ("development", "validation") or not rows:
        raise ValueError("Unknown or empty evaluation split")
    software = software_policy()
    if split == "validation" and (policy is None or json.loads(policy.read_text()) != software):
        raise ValueError("Validation requires a frozen policy matching the current code and runtime")
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("x") as handle:
        handle.write(json.dumps({"state": "running", "split": split}) + "\n")
    fingerprint = hashlib.sha256(manifest.read_bytes() + json.dumps(software, sort_keys=True).encode()).hexdigest()
    predictions = run_bounded([row["image"] for row in rows], workers=1, timeout=180,
                              journal=output.with_suffix(output.suffix + ".journal"),
                              fingerprint=fingerprint, predict=predict)
    totals: dict[str, Any] = {}
    for row, prediction in zip(rows, predictions, strict=True):
        condition = totals.setdefault(row["condition"], {"images": 0, "errors": 0, "fields": {
            field: {"correct": 0, "scored": 0, "unreadable": 0} for field in FIELDS}})
        condition["images"] += 1
        failed = bool(prediction.get("error"))
        condition["errors"] += int(failed)
        for field, expected in row["fields"].items():
            cell = condition["fields"][field]
            if expected is None:
                cell["unreadable"] += 1
            else:
                cell["scored"] += 1
                actual = prediction.get("fields", {}).get(field, "")
                cell["correct"] += int(not failed and canonical(field, actual) == canonical(field, expected))
    result = {"state": "complete", "split": split, "fingerprint": fingerprint, "software": software,
              "reference_provenance": "human-declared, not independently verified by this tool",
              "totals": totals, "rows": [{"record": row, "prediction": prediction}
                                           for row, prediction in zip(rows, predictions, strict=True)]}
    output.write_text(json.dumps(result, indent=2) + "\n")
    return result


def main(argv: list[str] | None = None) -> int:
    """Freeze the current pipeline or run a declared split with a protected validation policy."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--freeze-policy", type=Path)
    parser.add_argument("--manifest", type=Path)
    parser.add_argument("--split", choices=("development", "validation"))
    parser.add_argument("--out", type=Path)
    parser.add_argument("--policy", type=Path)
    args = parser.parse_args(argv)
    if args.freeze_policy:
        with args.freeze_policy.open("x") as handle:
            json.dump(software_policy(), handle, indent=2)
        print("Extraction policy frozen.")
    else:
        if not args.manifest or not args.split or not args.out:
            parser.error("Evaluation requires --manifest, --split and --out")
        result = evaluate(args.manifest, args.split, args.out, args.policy)
        print(json.dumps(result["totals"], indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
