"""Validate and encode the exact card image that will be previewed and uploaded."""
from __future__ import annotations

import io
from contextlib import closing

from PIL import Image, UnidentifiedImageError, features

from .repository import StateError


MAX_INPUT_BYTES = 2 * 1024 * 1024
TARGET_BYTES = 60_000
MAX_CARD_BYTES = 100_000
IMAGE_TYPES = {"png": "image/png", "webp": "image/webp"}


def decode_image(content: bytes, extension: str) -> Image.Image:
    if not 1 <= len(content) <= MAX_INPUT_BYTES or extension not in IMAGE_TYPES:
        raise StateError("INVALID_IMAGE")
    try:
        with Image.open(io.BytesIO(content), formats=[extension.upper()]) as image:
            if image.width * image.height > 16_000_000 or getattr(image, "n_frames", 1) != 1:
                raise ValueError()
            image.verify()
        with Image.open(io.BytesIO(content), formats=[extension.upper()]) as image:
            return image.convert("RGBA")
    except (UnidentifiedImageError, Image.DecompressionBombError, OSError, SyntaxError, ValueError):
        raise StateError("INVALID_IMAGE") from None


def _encode(image: Image.Image, format: str, **options) -> bytes:
    with io.BytesIO() as output:
        image.save(output, format=format, **options)
        return output.getvalue()


def _png_candidates(image: Image.Image):
    yield _encode(image, "PNG", optimize=True), image.size
    for width in dict.fromkeys(min(image.width, limit) for limit in (440, 400, 360, 320)):
        with image.copy() as candidate:
            candidate.thumbnail((width, image.height), Image.LANCZOS)
            for colors in (256, 192, 128):
                with candidate.quantize(colors=colors, method=Image.FASTOCTREE) as palette:
                    yield _encode(palette, "PNG", optimize=True), palette.size


def _webp_candidates(image: Image.Image):
    if not features.check("webp"):
        raise StateError("IMAGE_ENCODER_UNAVAILABLE")
    for quality in range(80, 19, -5):
        yield _encode(image, "WEBP", quality=quality, method=6), image.size


def encode_card_image(content: bytes, extension: str, output_format: str) -> tuple[bytes, tuple[int, int]]:
    if output_format not in IMAGE_TYPES:
        raise StateError("IMAGE_ENCODER_UNAVAILABLE")
    with decode_image(content, extension) as image:
        original_size = image.size
        image.thumbnail((440, image.height), Image.LANCZOS)
        if extension == output_format and len(content) <= TARGET_BYTES and image.size == original_size:
            return content, image.size
        candidates = _webp_candidates(image) if output_format == "webp" else _png_candidates(image)
        best = None
        with closing(candidates):
            for encoded, size in candidates:
                if len(encoded) <= TARGET_BYTES:
                    return encoded, size
                if best is None and len(encoded) <= MAX_CARD_BYTES:
                    best = (encoded, size)
            if best is not None:
                return best
    raise StateError("IMAGE_OUTPUT_TOO_LARGE")
