"""Orientation metadata is honored without rewriting source bytes or guessing label contents."""
from __future__ import annotations

import io

import numpy as np
import pytest
from PIL import Image

from src.cv.image_io import oriented_rgb

INVERSE = {
    2: Image.Transpose.FLIP_LEFT_RIGHT, 3: Image.Transpose.ROTATE_180,
    4: Image.Transpose.FLIP_TOP_BOTTOM, 5: Image.Transpose.TRANSPOSE,
    6: Image.Transpose.ROTATE_90, 7: Image.Transpose.TRANSVERSE, 8: Image.Transpose.ROTATE_270,
}


@pytest.mark.parametrize("orientation", range(1, 9))
def test_all_exif_orientations_preserve_displayed_pixels(orientation: int) -> None:
    """Use asymmetric color geometry so a wrong rotation, mirror or coordinate convention is detected."""
    pixels = np.zeros((20, 32, 3), dtype=np.uint8)
    pixels[:8, :12] = [255, 0, 0]
    pixels[11:, 17:] = [0, 255, 0]
    image = Image.fromarray(pixels)
    encoded = image.transpose(INVERSE[orientation]) if orientation in INVERSE else image.copy()
    exif = encoded.getexif()
    exif[274] = orientation
    buffer = io.BytesIO()
    encoded.save(buffer, format="PNG", exif=exif)
    source = buffer.getvalue()
    with Image.open(io.BytesIO(source)) as photo:
        normalized = oriented_rgb(photo)
        assert normalized.size == (32, 20)
        assert np.array_equal(np.asarray(normalized), pixels)
        assert normalized.getexif().get(274, 1) == 1
    assert buffer.getvalue() == source


def test_missing_orientation_preserves_pixels() -> None:
    """Ordinary existing RGB images keep exactly the same pixels and need no guessed transformation."""
    image = Image.new("RGB", (17, 11), (90, 120, 150))
    assert np.array_equal(np.asarray(oriented_rgb(image)), np.asarray(image))
