"""Normalize camera orientation before geometry, text reading or barcode decoding."""
from __future__ import annotations

from PIL import Image, ImageOps


def oriented_rgb(photo: Image.Image) -> Image.Image:
    """Apply all eight EXIF orientations, including mirrors, and return loaded RGB pixels.

    The output uses the orientation displayed by normal image viewers. Detection boxes therefore
    refer to this displayed image, rather than the JPEG's unrotated storage order. The source file
    is never modified, and an absent/unknown orientation leaves its pixel arrangement unchanged.
    """
    return ImageOps.exif_transpose(photo).convert("RGB")
