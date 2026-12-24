"""Paired OCR orientation probe on frozen synthetic clean/scan/photo variants, not real phone accuracy."""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
import tempfile
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from src.common.schemas import OcrBlock  # noqa: E402
from src.cv.image_io import oriented_rgb  # noqa: E402
from src.gen.augment import augment_label  # noqa: E402
from src.gen.smoke_label import build_label  # noqa: E402

PROTOCOL = ROOT / "reports/exif_protocol.json"
FIELDS = ("product_name", "manufacturer", "manufacturer_address", "model", "lot", "expiry")
INVERSE = {1: None, 2: Image.Transpose.FLIP_LEFT_RIGHT, 6: Image.Transpose.ROTATE_90}


def canonical(text: str) -> str:
    """Normalize only case and whitespace, without barcode substitutions or spelling corrections."""
    return " ".join(text.upper().split())


def encode_orientation(image: Image.Image, orientation: int, path: Path) -> None:
    """Encode storage-order pixels whose EXIF metadata describes the original upright image."""
    if orientation not in INVERSE:
        raise ValueError("Orientation is outside the frozen protocol")
    stored = image.transpose(INVERSE[orientation]) if INVERSE[orientation] is not None else image.copy()
    exif = stored.getexif()
    exif[274] = orientation
    stored.save(path, quality=95, subsampling=0, exif=exif)


def condition_views(image: Image.Image, seed: int) -> dict[str, Image.Image]:
    """Apply the predeclared independent raster effects, without changing any expected field text."""
    small = image.resize((round(image.width * .75), round(image.height * .75)), Image.Resampling.BILINEAR)
    scan = small.resize(image.size, Image.Resampling.BILINEAR)
    photo, _matrix, _details = augment_label(image, "moderate", seed)
    return {"clean": image.copy(), "scan": scan, "photo": photo}


def evaluate(
    split: str, output: Path, reader: Callable[[np.ndarray], list[OcrBlock]] | None = None,
) -> dict[str, Any]:
    """Compare raw and orientation-aware inputs with the same OCR; refuse to overwrite measured results."""
    if split not in ("development", "validation"):
        raise ValueError("Choose development or validation")
    if output.exists():
        raise FileExistsError(f"Refusing to overwrite measured results: {output}")
    if reader is None:
        from src.cv.ocr import read_text

        reader = read_text
    protocol = json.loads(PROTOCOL.read_text())
    rows = []
    with tempfile.TemporaryDirectory(prefix="labellens_exif_") as temporary:
        folder = Path(temporary)
        for seed in protocol[f"{split}_seeds"]:
            source = build_label(folder / str(seed), label_id=f"test_exif_{seed}", field_values={
                "product_name": f"TEST SENSOR {seed}", "model": f"REF: TEST-M{seed}",
            })
            truth = json.loads(Path(source["ground_truth"]).read_text())["fields"]
            with Image.open(source["image"]) as image:
                views = condition_views(image.convert("RGB"), seed)
            for condition, view in views.items():
                for orientation in protocol["orientations"]:
                    path = folder / f"{seed}_{condition}_{orientation}.jpg"
                    encode_orientation(view, orientation, path)
                    row: dict[str, Any] = {"seed": seed, "condition": condition, "orientation": orientation,
                                           "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
                    for name, normalize in (("baseline", False), ("candidate", True)):
                        with Image.open(path) as photo:
                            pixels = np.asarray(oriented_rgb(photo) if normalize else photo.convert("RGB"))
                        started = time.monotonic()
                        blocks = reader(pixels)
                        lines = {canonical(block.text) for block in blocks}
                        row[name] = {"correct": {field: canonical(truth[field]) in lines for field in FIELDS},
                                     "lines": [b.text for b in blocks], "seconds": round(time.monotonic() - started, 4)}
                    rows.append(row)
    totals = {}
    for condition in protocol["conditions"]:
        subset = [row for row in rows if row["condition"] == condition]
        totals[condition] = {"images": len(subset), "expected_field_lines": len(subset) * len(FIELDS)}
        for name in ("baseline", "candidate"):
            totals[condition][name] = sum(sum(row[name]["correct"].values()) for row in subset)
    result = {"split": split, "protocol_sha256": hashlib.sha256(PROTOCOL.read_bytes()).hexdigest(),
              "scope": protocol["scope"],
              "metric": "expected field-line recall; extra false OCR lines are not penalized",
              "totals": totals, "rows": rows}
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, indent=2) + "\n")
    for condition, counts in totals.items():
        print(f"{split} {condition}: {counts['images']} images, expected lines {counts['expected_field_lines']}, "
              f"baseline {counts['baseline']}, candidate {counts['candidate']}", flush=True)
    return result


def main(argv: list[str] | None = None) -> int:
    """Run the frozen probe, storing all actual OCR strings beside the per-condition counts."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--split", required=True, choices=("development", "validation"))
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args(argv)
    evaluate(args.split, args.out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
