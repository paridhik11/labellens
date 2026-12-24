"""Assemble extraction for the single synthetic test-device template family."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

from src.common.schemas import BarcodeResult, LabelExtraction, OcrBlock
from src.cv._optional import LazyModule, deferred
from src.cv.budget import Deadline, expired
from src.cv.fields import normalise_field, reconcile_with_barcode
from src.cv.photo_fields import map_photo_fields

if TYPE_CHECKING:
    import numpy as np

    from src.cv.photo_ocr import PhotoReading

cv2 = LazyModule("cv2")
np = LazyModule("numpy")
Image = LazyModule("PIL.Image")
read_text = deferred("src.cv.ocr", "read_text_default")
warp_label = deferred("src.cv.perspective", "warp_label")
read_photo = deferred("src.cv.photo_ocr", "read_photo")
read_cv2 = deferred("src.cv.photo_cv2", "read_cv2")
map_cv2_fields = deferred("src.cv.photo_cv2", "map_cv2_fields")
project_blocks = deferred("src.cv.photo_ocr", "project_blocks")
_validate_image = deferred("src.cv.preprocess", "_validate_image")
find_label_corners = deferred("src.cv.preprocess", "find_label_corners")
find_label_corners_fallback = deferred("src.cv.preprocess", "find_label_corners_fallback")
decode_barcode_slot = deferred("src.cv.barcode", "decode_barcode_slot")
decode_barcodes = deferred("src.cv.barcode", "decode_barcodes")
decode_barcode_slot_enhanced = deferred("src.cv.barcode_blind", "decode_barcode_slot_enhanced")
decode_barcodes_blind = deferred("src.cv.barcode_blind", "decode_barcodes_blind")
detect_symbols = deferred("src.cv.symbols", "detect_symbols")
detect_symbols_blind = deferred("src.cv.symbols", "detect_symbols_blind")
NAMES = ("manufacturer", "expiry")

TEMPLATE_PATH = Path(__file__).resolve().parents[1] / "gen" / "templates" / "test_device.json"
Mode = Literal["template", "blind"]
DEFAULT_PHOTO_PROFILE = "cv2"


def map_fields(
    blocks: list[OcrBlock], image_size: tuple[int, int], template: dict[str, Any]
) -> tuple[dict[str, str], list[str]]:
    """Assign one OCR block per text slot using normalized corrected-image centres.

    Preserve text verbatim. Missing or multiple candidate blocks leave a field
    absent with a warning. Text outside the template's text slots is retained
    by the caller as an OCR observation, without becoming a product field.
    """
    width, height = image_size
    if width < 2 or height < 2:
        raise ValueError("Corrected image must have at least two pixels per side")
    slots = [slot for slot in template["slots"] if slot["type"] == "text"]
    candidates: dict[str, list[OcrBlock]] = {slot["field"]: [] for slot in slots}
    warnings = []
    for index, block in enumerate(blocks):
        if not block.text.strip():
            continue
        x, y, box_width, box_height = block.bbox
        centre_x = (x + box_width / 2) / (width - 1) * template["size_mm"]["w"]
        centre_y = (y + box_height / 2) / (height - 1) * template["size_mm"]["h"]
        matches = []
        for slot in slots:
            sx, sy, sw, sh = slot["bbox_mm"]
            if sx <= centre_x <= sx + sw and sy <= centre_y <= sy + sh:
                matches.append(slot["field"])
        if len(matches) > 1:
            warnings.append(f"FIELD_AMBIGUOUS: OCR block {index} matches multiple slots")
        elif matches:
            candidates[matches[0]].append(block)
    fields = {}
    for field, matching in candidates.items():
        if len(matching) == 1:
            fields[field] = matching[0].text
        elif not matching:
            warnings.append(f"FIELD_MISSING: {field}")
        else:
            warnings.append(f"FIELD_AMBIGUOUS: {field} has {len(matching)} candidate blocks")
    return fields, warnings


def project_box(
    box: tuple[float, float, float, float], matrix: np.ndarray, image_size: tuple[int, int]
) -> tuple[float, float, float, float]:
    """Project all four box corners and enclose them in the target image.

    The matrix maps the box's current coordinates to target-image coordinates.
    Return x, y, width, height clipped to the target canvas. Reject degenerate,
    nonfinite or infinity-crossing transformations instead of fabricating a box.
    """
    values = np.asarray(box, dtype=float)
    transform = np.asarray(matrix, dtype=float)
    width, height = image_size
    if values.shape != (4,) or not np.isfinite(values).all() or (values[2:] <= 0).any():
        raise ValueError("Box must have finite coordinates and positive width and height")
    if transform.shape != (3, 3) or not np.isfinite(transform).all() or width <= 0 or height <= 0:
        raise ValueError("Expected a finite 3 by 3 matrix and positive target dimensions")
    if np.linalg.matrix_rank(transform) < 3:
        raise ValueError("Projection matrix must be invertible")
    x, y, w, h = values
    corners = np.array([[x, y, 1], [x + w, y, 1], [x + w, y + h, 1], [x, y + h, 1]])
    homogeneous = corners @ transform.T
    denominator = homogeneous[:, 2]
    if not ((denominator > 1e-10).all() or (denominator < -1e-10).all()):
        raise ValueError("Box projection crosses infinity")
    points = homogeneous[:, :2] / denominator[:, None]
    if not np.isfinite(points).all():
        raise ValueError("Box projection is nonfinite")
    points[:, 0] = np.clip(points[:, 0], 0, width)
    points[:, 1] = np.clip(points[:, 1], 0, height)
    left, top = points.min(axis=0)
    right, bottom = points.max(axis=0)
    if left >= right or top >= bottom:
        raise ValueError("Projected box does not overlap the target image")
    return float(left), float(top), float(right - left), float(bottom - top)


def blur_score(image: np.ndarray) -> float:
    """Return grayscale Laplacian variance as a provisional sharpness indicator.

    Larger values generally indicate more edges. Noise also raises this score,
    so it does not establish whether text is readable or guarantee lack of blur.
    """
    _validate_image(image)
    gray = cv2.cvtColor(image, cv2.COLOR_RGB2GRAY)
    return float(cv2.Laplacian(gray, cv2.CV_64F).var())


def _decode_safely(image: np.ndarray) -> tuple[list[BarcodeResult], list[str]]:
    """Keep a decoder failure explicit while allowing the remaining extraction."""
    try:
        return decode_barcodes(image)
    except Exception as error:
        return [], [f"BARCODE_ENGINE_FAILED: {type(error).__name__}: {error}"]


def _project_barcodes(
    results: list[BarcodeResult], inverse: np.ndarray, image_size: tuple[int, int]
) -> list[BarcodeResult]:
    """Map barcode boxes from the corrected label back to original-photo pixels."""
    return [
        result.model_copy(update={
            "bbox": project_box(result.bbox, inverse, image_size) if result.bbox is not None else None,
        })
        for result in results
    ]


def _without_not_decoded(warnings: list[str]) -> list[str]:
    """Drop earlier "not decoded" notes once a later attempt has succeeded."""
    return [warning for warning in warnings if not warning.startswith("BARCODE_NOT_DECODED:")]


def _template_barcodes(
    barcodes: list[BarcodeResult], warnings: list[str], corrected: np.ndarray, inverse: np.ndarray,
    image_size: tuple[int, int],
) -> tuple[list[BarcodeResult], list[str], str | None]:
    """Template-assisted barcode chain: rectified label, then the known slot, then the deblurred slot."""
    if barcodes:
        return barcodes, warnings, "original_image"
    retried, retry_warnings = _decode_safely(corrected)
    if retried:
        return (
            _project_barcodes(retried, inverse, image_size),
            [*_without_not_decoded(warnings), *retry_warnings, "BARCODE_DECODED_AFTER_RECTIFICATION"],
            "rectified_image",
        )
    try:
        slot_results, slot_warnings = decode_barcode_slot(corrected)
        method = "template_slot"
        if not slot_results:
            enhanced, enhanced_warnings, attempt = decode_barcode_slot_enhanced(corrected)
            if enhanced:
                slot_results, slot_warnings, method = enhanced, enhanced_warnings, f"template_slot_{attempt}"
    except Exception as error:
        slot_results = []
        slot_warnings = [f"BARCODE_SLOT_ENGINE_FAILED: {type(error).__name__}: {error}"]
    if slot_results:
        return (
            _project_barcodes(slot_results, inverse, image_size),
            [
                *_without_not_decoded([*warnings, *retry_warnings, *slot_warnings]),
                "BARCODE_DECODED_FROM_TEMPLATE_SLOT",
            ],
            method,
        )
    return [], [*warnings, *retry_warnings, *slot_warnings], None


def _blind_barcodes(
    barcodes: list[BarcodeResult], warnings: list[str], image: np.ndarray, corrected: np.ndarray | None,
    inverse: np.ndarray | None, image_size: tuple[int, int], deadline: Deadline | None = None,
) -> tuple[list[BarcodeResult], list[str], str | None]:
    """Blind barcode chain: no slot position. Located regions on the label, then on the photo."""
    if barcodes:
        return barcodes, warnings, "original_image"
    try:
        if corrected is not None and inverse is not None:
            results, blind_warnings, attempt = decode_barcodes_blind(corrected, deadline=deadline)
            if results:
                return (
                    _project_barcodes(results, inverse, image_size),
                    [*_without_not_decoded(warnings), *blind_warnings, "BARCODE_DECODED_BLIND"],
                    f"rectified_{attempt}",
                )
        if expired(deadline):
            return [], [*warnings, "BARCODE_TIME_BUDGET: barcode search stopped by the time budget"], None
        results, blind_warnings, attempt = decode_barcodes_blind(image, deadline=deadline)
        if results:
            return (
                results, [*_without_not_decoded(warnings), *blind_warnings, "BARCODE_DECODED_BLIND"],
                f"photo_{attempt}",
            )
    except Exception as error:
        return [], [*warnings, f"BARCODE_ENGINE_FAILED: {type(error).__name__}: {error}"], None
    return [], warnings, None


def _postcorrect(fields: dict[str, str], barcodes: list[BarcodeResult]) -> tuple[dict[str, str], list[str]]:
    """Apply format rules, then let a single decoded barcode settle 0/O style doubts."""
    corrected = {field: normalise_field(field, text) for field, text in fields.items()}
    notes: list[str] = []
    if len(barcodes) == 1 and barcodes[0].parsed:
        corrected, notes = reconcile_with_barcode(corrected, barcodes[0].parsed)
    return corrected, notes


def resolve_photo_profile(profile: str) -> str:
    """Keep the tested baseline when the selected optional engine is unavailable."""
    import shutil

    if profile not in {"baseline", "upscale", "cv2"}:
        raise ValueError("Unknown photo profile")
    if profile == "cv2" and shutil.which("tesseract") is None:
        return "baseline"
    return profile


def _read_blind_photo(
    image: np.ndarray, corrected: np.ndarray | None, inverse: np.ndarray | None,
    profile: str = "baseline", deadline: Deadline | None = None, search_side: int | None = None,
) -> tuple[PhotoReading | None, list[str]]:
    """Choose original or rectified evidence using visible fields and OCR coverage only."""
    readings, warnings = [], []
    views = [("original", image, np.eye(3))]
    if corrected is not None and inverse is not None:
        views.append(("rectified", corrected, inverse))
    cut_short = False
    for view, pixels, transform in views:
        if readings and expired(deadline):  # one complete view is read first; the second is optional
            cut_short = True
            continue
        try:
            if profile == "baseline":
                readings.append(read_photo(pixels, view=view, to_original=transform, deadline=deadline))
            else:
                readings.append(read_cv2(pixels, view=view, to_original=transform,
                                         second_engine=profile == "cv2", deadline=deadline,
                                         search_side=search_side))
        except Exception as error:
            warnings.append(f"OCR_VIEW_FAILED: {view}: {type(error).__name__}: {error}")
    if cut_short or any(not getattr(r, "complete", True) for r in readings):
        warnings.append("OCR_TIME_BUDGET: text reading was stopped by the time budget; evidence is incomplete")
    if not readings:
        return None, [*warnings, "OCR_FAILED: no usable photo view"]
    ranked = []
    for reading in readings:
        mapper = map_photo_fields if profile == "baseline" else map_cv2_fields
        fields, _ = mapper(reading.blocks)
        target_count = sum(bool(fields.get(field)) for field in ("product_name", "lot", "expiry"))
        ranked.append((target_count, reading.score, reading.view == "original", reading))
    best = max(ranked, key=lambda item: item[:3])[3]
    protocol = "v1" if profile == "baseline" else profile
    warnings.append(f"PHOTO_OCR: view={best.view}, quarter_turns={best.quarter_turns}; fixed protocol {protocol}")
    return best, warnings


def extract_label_modes(
    image_path: str | Path,
    *,
    modes: tuple[Mode, ...] = ("template",),
    min_confidence: float = 0.8,
    blur_threshold: float = 100.0,
    postcorrect: bool = False,
    field_confidence: float = 0.5,
    symbol_detector: str = "v1",
    photo_profile: str = DEFAULT_PHOTO_PROFILE,
    cv3_stage: int = 0,
    cv3_prefill: bool = True,
    max_side: int | None = None,
    budget_s: float | None = None,
    search_side: int | None = None,
) -> dict[str, tuple[LabelExtraction, dict[str, Any]]]:
    """Run the extraction once and return one result per requested mode.

    ``max_side`` (pixels, default off) shrinks the photo's long side before any stage runs and maps every output
    box back to the original photo. ``budget_s`` (seconds, default off) is a cooperative wall-clock budget: text
    reading may use 80 percent of it, symbol and barcode search only run while time remains, and a reading cut
    short adds the warning ``OCR_TIME_BUDGET``. Native calls cannot be interrupted, so the overshoot is at most
    one engine call. ``search_side`` (default off, cv2 profile only) picks the quarter turn on a copy shrunk to that
    long side. All three options are off by default and then behaviour is unchanged.

    Label detection, rectification, the plain barcode attempt and OCR are
    shared, so asking for both modes costs little more than one. Each value is
    the ``LabelExtraction`` and a details dictionary with the detected label
    corners, the corner method, the name of the barcode attempt that worked and
    the fields before post-correction (for evaluation only).

    Mode "template" uses the known test-device layout for the barcode slot,
    the field slots and the symbol windows. Mode "blind" uses none of it:
    barcodes are located in the pixels, fields are named from their text and
    arrangement, symbols are searched over the whole label, and when no label
    boundary is found the whole photo is read instead.

    ``cv3_stage`` zero preserves CV2; one opts into separately sourced record
    suggestions. Rejected keyed crops are outside the extractor. Existing
    perspective correction and the installed OCR models remain unchanged.
    """
    if cv3_stage not in (0, 1):
        raise ValueError("cv3_stage must be 0 or 1; other experimental stages were not retained")
    if not np.isfinite(min_confidence) or not 0 <= min_confidence <= 1:
        raise ValueError("min_confidence must be finite and between zero and one")
    if not np.isfinite(blur_threshold) or blur_threshold < 0:
        raise ValueError("blur_threshold must be finite and nonnegative")
    if not modes or set(modes) - {"template", "blind"}:
        raise ValueError("modes must be chosen from template and blind")
    requested_profile = photo_profile
    photo_profile = resolve_photo_profile(photo_profile)
    if symbol_detector not in ("v1", "v2"):
        raise ValueError("symbol_detector must be v1 or v2")
    path = Path(image_path)
    budget = Deadline(budget_s)
    ocr_budget = budget.stage(0.8)
    with Image.open(path) as photo:
        from src.cv.image_io import oriented_rgb

        photo = oriented_rgb(photo)
        shrink = 1.0
        if max_side is not None and max(photo.size) > max_side:
            shrink = max_side/max(photo.size)
            photo = photo.resize((round(photo.width*shrink), round(photo.height*shrink)), Image.LANCZOS)
        image = np.asarray(photo)
    _validate_image(image)
    image_size = (image.shape[1], image.shape[0])
    plain_barcodes, plain_warnings = _decode_safely(image)
    shared_warnings: list[str] = []
    if requested_profile != photo_profile:
        shared_warnings.append("PHOTO_PROFILE_FALLBACK: Tesseract unavailable; using baseline")
    corners = find_label_corners(image)
    corner_method = "contour" if corners is not None else None
    if corners is None:
        corners = find_label_corners_fallback(image)
        if corners is not None:
            corner_method = "hull_fallback"
            shared_warnings.append("LABEL_FOUND_BY_FALLBACK: boundary rebuilt from a partly hidden outline")
    corrected = inverse = None
    template = json.loads(TEMPLATE_PATH.read_text(encoding="utf-8"))
    if corners is not None:
        # Only the explicit template path knows physical proportions. Blind photos do not.
        ratio = template["size_mm"]["w"] / template["size_mm"]["h"] if modes == ("template",) else None
        perspective = warp_label(image, corners, ratio)
        corrected = perspective.image
        inverse = np.linalg.inv(perspective.homography)
    need_photo_ocr = corrected is None and "blind" in modes
    ocr_image = corrected if corrected is not None else (image if need_photo_ocr else None)
    blocks: list[OcrBlock] = []
    ocr_warnings: list[str] = []
    if ocr_image is not None and "template" in modes:
        score = blur_score(ocr_image)
        if score < blur_threshold:
            ocr_warnings.append(
                f"BLUR_SUSPECTED: Laplacian variance={score:.3f} below threshold={blur_threshold:.3f}"
            )
        try:
            blocks = read_text(ocr_image)
        except Exception as error:
            ocr_warnings.append(f"OCR_FAILED: {type(error).__name__}: {error}")
        if not blocks:
            ocr_warnings.append("OCR_NO_TEXT: no text observations available")
        for index, block in enumerate(blocks):
            if block.conf < min_confidence:
                ocr_warnings.append(
                    f"LOW_OCR_CONFIDENCE: block {index} score={block.conf:.3f} below {min_confidence:.3f}"
                )
    projected_blocks = [
        block if inverse is None else block.model_copy(update={"bbox": project_box(block.bbox, inverse, image_size)})
        for block in blocks
    ]
    photo_reading, photo_warnings = (None, [])
    if "blind" in modes:
        photo_reading, photo_warnings = _read_blind_photo(
            image, corrected, inverse, photo_profile, ocr_budget, search_side
        )
    outputs: dict[str, tuple[LabelExtraction, dict[str, Any]]] = {}
    for mode in modes:
        output = LabelExtraction(label_id=path.stem)
        details: dict[str, Any] = {
            "corners": None if corners is None else np.asarray(corners).tolist(),
            "corner_method": corner_method,
            "barcode_method": None,
            "raw_fields": {},
        }
        if mode == "template":
            output.warnings.append("TEMPLATE_ASSUMED: test_device_v1; template identity has not been verified")
        else:
            output.warnings.append("BLIND_MODE: no template layout used; field names come from text rules")
        if corrected is None and mode == "template":
            output.barcodes = plain_barcodes
            details["barcode_method"] = "original_image" if plain_barcodes else None
            output.warnings.extend(plain_warnings)
            output.warnings.extend([
                "SYMBOL_DETECTION_NOT_RUN",
                "LABEL_NOT_FOUND: no suitable boundary; needs human review",
                "OCR_NOT_RUN: no corrected label geometry",
                "FIELD_MAPPING_SKIPPED: no corrected label geometry",
            ])
            output.warnings = list(dict.fromkeys(output.warnings))
            outputs[mode] = (output, details)
            continue
        output.warnings.extend(shared_warnings)
        if corrected is None:
            output.warnings.append("LABEL_NOT_FOUND: no suitable boundary; the whole photo was read instead")
        try:
            if expired(budget):
                detected = []
                output.warnings.append("SYMBOL_TIME_BUDGET: symbol search skipped by the time budget")
            elif symbol_detector == "v2":
                from src.cv.symbols_v2 import detect_symbols_v2

                detected = detect_symbols_v2(corrected if corrected is not None else image)
            elif mode == "template":
                detected = detect_symbols(corrected)
            else:
                detected = detect_symbols_blind(corrected if corrected is not None else image)
            output.symbols = [
                symbol if inverse is None
                else symbol.model_copy(update={"bbox": project_box(symbol.bbox, inverse, image_size)})
                for symbol in detected
            ]
            for name in NAMES:
                if not any(symbol.name == name for symbol in detected):
                    output.warnings.append(f"SYMBOL_NOT_DETECTED: {name}")
        except Exception as error:
            output.warnings.append(f"SYMBOL_DETECTION_FAILED: {type(error).__name__}: {error}")
        if mode == "template":
            barcodes, barcode_warnings, method = _template_barcodes(
                plain_barcodes, list(plain_warnings), corrected, inverse, image_size
            )
        else:
            barcodes, barcode_warnings, method = _blind_barcodes(
                plain_barcodes, list(plain_warnings), image, corrected, inverse, image_size, budget
            )
        output.barcodes = barcodes
        details["barcode_method"] = method
        output.warnings.extend(barcode_warnings)
        if len(barcodes) > 1:
            output.warnings.append(
                f"MULTIPLE_BARCODES: {len(barcodes)} symbols decoded; none selected automatically"
            )
        if mode == "blind":
            output.warnings.extend(photo_warnings)
            evidence = photo_reading.blocks if photo_reading else []
            output.ocr_blocks = project_blocks(evidence, photo_reading.to_original, image_size) if photo_reading else []
            if any(block.conf < min_confidence for block in evidence):
                output.warnings.append("LOW_OCR_CONFIDENCE: photo observations require review")
        else:
            evidence = blocks
            output.warnings.extend(ocr_warnings)
            output.ocr_blocks = list(projected_blocks)
        usable = [block for block in evidence if block.conf >= field_confidence]
        if mode == "template":
            fields, field_warnings = map_fields(usable, (corrected.shape[1], corrected.shape[0]), template)
        else:
            mapper = map_photo_fields if photo_profile == "baseline" else map_cv2_fields
            fields, field_warnings = mapper(evidence, min_confidence=field_confidence)
        details["raw_fields"] = dict(fields)
        printed = dict(fields)
        if postcorrect:
            fields, notes = _postcorrect(fields, barcodes)
            field_warnings = [*field_warnings, *notes]
        output.fields = fields
        if cv3_stage:
            from src.cv.cv3 import barcode_prefill

            prefill = barcode_prefill(barcodes) if cv3_prefill else {}
            details["record_prefill"] = prefill
            for field in ("lot", "expiry"):
                if field in printed:
                    output.fields[f"printed_{field}"] = printed[field]
                if field in prefill:
                    output.fields[f"prefill_{field}"] = prefill[field]["value"]
                    field_warnings.append(f"BARCODE_PREFILL_AVAILABLE: {field}; source=GS1 AI {prefill[field]['ai']}")
        output.warnings.extend(field_warnings)
        output.warnings = list(dict.fromkeys(output.warnings))
        if shrink < 1.0:
            _rescale_boxes(output, 1.0/shrink)
            output.warnings.append(f"IMAGE_DOWNSCALED: long side {max_side} px; boxes are in original-photo pixels")
            if details["corners"] is not None:
                details["corners"] = (np.asarray(details["corners"])/shrink).tolist()
        outputs[mode] = (output, details)
    return outputs


def _rescale_boxes(output: LabelExtraction, factor: float) -> None:
    """Multiply every box of an extraction by ``factor`` (maps a downscaled read back to the original photo)."""
    def scaled(box: tuple[float, float, float, float]) -> tuple[float, float, float, float]:
        return (box[0]*factor, box[1]*factor, box[2]*factor, box[3]*factor)

    output.ocr_blocks = [b.model_copy(update={"bbox": scaled(b.bbox)}) for b in output.ocr_blocks]
    output.barcodes = [b if b.bbox is None else b.model_copy(update={"bbox": scaled(b.bbox)})
                       for b in output.barcodes]
    output.symbols = [s.model_copy(update={"bbox": scaled(s.bbox)}) for s in output.symbols]


def extract_label(
    image_path: str | Path,
    *,
    min_confidence: float = 0.8,
    blur_threshold: float = 100.0,
    mode: Mode = "template",
    postcorrect: bool = False,
    symbol_detector: str = "v1",
    photo_profile: str = DEFAULT_PHOTO_PROFILE,
    cv3_stage: int = 0,
    cv3_prefill: bool = True,
    max_side: int | None = None,
    budget_s: float | None = None,
    search_side: int | None = None,
) -> LabelExtraction:
    """Extract one label photo into the unchanged shared schema.

    All returned boxes use original-image x, y, width, height coordinates.
    Read only the image (and, in "template" mode, the fixed template layout),
    never a ground-truth sidecar. Warning thresholds are provisional settings,
    not calibrated accuracy claims. Unreadable files and unrecoverable
    geometry errors raise; OCR and barcode engine failures become warnings.

    ``mode`` is "template" (uses the known test-device layout) or "blind"
    (uses no layout knowledge, see ``extract_label_modes``). With
    ``postcorrect`` the field texts are normalised by format rules and
    0/O style doubts in lot and expiry are settled by the barcode; without it
    the fields are exactly what OCR read.

    ``symbol_detector`` is "v1" (the default, behaviour unchanged: slot windows in template mode, whole-label
    template matching in blind mode) or "v2" (``src.cv.symbols_v2``, whole-label search in either mode).
    ``cv3_stage`` opts into the isolated CV3 experiment; see ``extract_label_modes``.
    Barcode suggestions use ``prefill_lot``/``prefill_expiry`` and observed OCR uses
    ``printed_lot``/``printed_expiry``. Existing ``lot``/``expiry`` remain checker inputs.
    Call ``extract_label_modes`` for the full suggestion provenance dictionary.
    """
    return extract_label_modes(
        image_path, modes=(mode,), min_confidence=min_confidence, blur_threshold=blur_threshold,
        postcorrect=postcorrect, symbol_detector=symbol_detector, photo_profile=photo_profile,
        cv3_stage=cv3_stage, cv3_prefill=cv3_prefill, max_side=max_side, budget_s=budget_s,
        search_side=search_side,
    )[mode][0]


def main(argv: list[str] | None = None) -> int:
    """Print one extraction as JSON, declaring original-image box coordinates."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--image", type=Path, required=True)
    parser.add_argument("--min-confidence", type=float, default=0.8)
    parser.add_argument("--blur-threshold", type=float, default=100.0)
    parser.add_argument("--mode", choices=["template", "blind"], default="template")
    parser.add_argument("--postcorrect", action="store_true", help="Apply format rules to the field texts")
    parser.add_argument("--symbol-detector", choices=["v1", "v2"], default="v1")
    parser.add_argument("--photo-profile", choices=["baseline", "upscale", "cv2"],
                        default=DEFAULT_PHOTO_PROFILE, help="Select the photo OCR protocol")
    args = parser.parse_args(argv)
    try:
        result = extract_label(
            args.image, min_confidence=args.min_confidence, blur_threshold=args.blur_threshold,
            mode=args.mode, postcorrect=args.postcorrect, symbol_detector=args.symbol_detector,
            photo_profile=args.photo_profile,
        )
    except (OSError, ValueError, np.linalg.LinAlgError) as error:
        parser.error(str(error))
    print("Coordinates: input_image; boxes=x,y,width,height")
    print(result.model_dump_json(indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
