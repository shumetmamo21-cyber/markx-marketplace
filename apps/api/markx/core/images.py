"""Checking and cleaning an uploaded photo (blueprint F.6: images only).

The declared file name and content type are ignored. The bytes are decoded,
and the picture is written out again, which drops location data and anything
hidden after the image. A photo that carries a second picture (a brighter copy,
a depth map), as many phones write it, is read as the photo it shows.

**One picture at a time (D-133).** A picture of 40 megapixels needs up to a
few hundred megabytes while it is decoded, whatever its file weighs. So a
process decodes one picture at a time, and makes it no larger than `KEPT_SIDE`
before anything else is done with it; what is kept, and what the worker draws
from it, is that small. Whoever waits longer than `WAIT_SECONDS` for their turn
is asked to send the photo again.
"""

from __future__ import annotations

import io
import threading
import warnings
from collections.abc import Iterator
from contextlib import contextmanager

from PIL import Image, ImageOps, UnidentifiedImageError

from markx.core.errors import AppError

_FORMATS = {"JPEG": "image/jpeg", "PNG": "image/png", "WEBP": "image/webp"}
MAX_PIXELS = 40_000_000  # a 40-megapixel phone photo
# The same memory for a picture with a fourth channel (see-through, or for print).
MAX_PIXELS_OF_FOUR = 30_000_000  # PROVISIONAL (P-133-2)
# Reading a WebP takes four times the memory of any other picture of its size.
MAX_WEBP_PIXELS = 16_000_000  # PROVISIONAL (P-133-2)
# PROVISIONAL (P-133-2, D-133): the longest side of a picture MarkX keeps. The
# largest one it ever shows is far smaller, and a paper photographed at this
# size is still easy to read.
#   The engineer's guess; THE FOUNDER MUST CONFIRM OR CHANGE IT BEFORE MARKX
#   GOES LIVE.
KEPT_SIDE = 3_000
# PROVISIONAL (P-133-3, D-133): how long a photo waits for its turn.
WAIT_SECONDS = 15.0
_one_at_a_time = threading.Lock()
# PROVISIONAL (P-133-3): more than this many waiting are asked to come back at
# once, so photos never keep the API from everything else it has to do.
WAITING_AT_MOST = 8
_waiting = threading.BoundedSemaphore(WAITING_AT_MOST)
# The modes whose colours can be mixed as they are.
_FOUR = ("CMYK", "P")
_MIXED = ("L", "LA", "RGB", "RGBA", "CMYK", "YCbCr")


class NotAnImage(ValueError):
    pass


def _busy() -> AppError:
    return AppError(
        "pictures_busy",
        "Many photos are being sent right now. Please send yours again in a moment.",
        status_code=503,
    )


@contextmanager
def _turn() -> Iterator[None]:
    """This process's turn to decode a picture."""
    if not _waiting.acquire(blocking=False):
        raise _busy()
    try:
        if not _one_at_a_time.acquire(timeout=WAIT_SECONDS):
            raise _busy()
    finally:
        _waiting.release()
    try:
        yield
    finally:
        _one_at_a_time.release()


def _has_alpha(image: Image.Image) -> bool:
    return image.mode in ("RGBA", "LA", "PA") or (
        image.mode == "P" and "transparency" in image.info
    )


def _decode(data: bytes) -> tuple[Image.Image, str]:
    """The picture and its format, no larger than `KEPT_SIDE`. The caller has
    this process's turn. A JPEG is read at a smaller scale from the start, and
    any other picture is made smaller before a second copy of it exists."""
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            image: Image.Image = Image.open(io.BytesIO(data), formats=list(_FORMATS))
            image_format = "JPEG" if image.format == "MPO" else image.format or ""
            most = MAX_PIXELS_OF_FOUR if image.mode in _FOUR or _has_alpha(image) else MAX_PIXELS
            if image_format == "WEBP":
                most = MAX_WEBP_PIXELS
            if image.width * image.height > most:
                raise NotAnImage("the picture is too large")
            scale = KEPT_SIDE / max(image.width, image.height)
            size = image.size
            if scale < 1:
                size = (max(1, round(image.width * scale)), max(1, round(image.height * scale)))
                image.draft(None, size)
            image.load()
    except NotAnImage:
        raise
    except (
        UnidentifiedImageError,
        OSError,
        ValueError,
        SyntaxError,
        Image.DecompressionBombWarning,
        Image.DecompressionBombError,
    ) as exc:
        raise NotAnImage("not a JPEG, PNG or WebP picture") from exc
    if image_format not in _FORMATS:
        raise NotAnImage("not a JPEG, PNG or WebP picture")
    if image.width > size[0] or image.height > size[1]:
        # Its camera data stays in `info` until it has been turned upright.
        if image.mode not in _MIXED:
            # A palette or a rare mode has no colours to mix until it gets them.
            image = image.convert("RGBA" if _has_alpha(image) else "RGB")
        step = min(image.width // size[0], image.height // size[1])
        if step > 1:
            # By whole steps first: that needs next to no memory of its own.
            image = image.reduce(step)
        if image.size != size:
            image = image.resize(size, Image.Resampling.LANCZOS)
    return image, image_format


def sanitize_image(data: bytes) -> tuple[bytes, str]:
    """Return the cleaned image and its content type, or raise NotAnImage."""
    clean, content_type, _ = sanitize_photo(data)
    return clean, content_type


def sanitize_photo(data: bytes) -> tuple[bytes, str, tuple[int, int]]:
    """The same, with the width and height of what is kept: one turn."""
    with _turn():
        return _sanitized(data)


def _sanitized(data: bytes) -> tuple[bytes, str, tuple[int, int]]:
    image, image_format = _decode(data)
    # Apply the camera's rotation before its metadata is dropped.
    image = ImageOps.exif_transpose(image)
    out = io.BytesIO()
    if image_format == "JPEG":
        image.convert("RGB").save(out, "JPEG", quality=90)
    elif image_format == "PNG":
        if image.mode not in ("RGB", "RGBA", "L"):
            image = image.convert("RGBA")
        image.save(out, "PNG")
    else:
        if image.mode not in ("RGB", "RGBA"):
            image = image.convert("RGBA")
        image.save(out, "WEBP", quality=90)
    return out.getvalue(), _FORMATS[image_format], image.size


# -- the product image pipeline (blueprint F.6, D.26, P5; D-062) ----------------------


class ImageTooComplex(ValueError):
    """The picture could not be brought under its byte budget at any size."""


class RenderedImage:
    """One WebP file the pipeline produced."""

    __slots__ = ("data", "height", "width")

    def __init__(self, data: bytes, width: int, height: int) -> None:
        self.data = data
        self.width = width
        self.height = height


# Quality steps tried at each size before the picture is made smaller.
_QUALITIES = (82, 74, 66, 58, 50, 42)
_SHRINK = 0.85
_SMALLEST_SIDE = 64


def decode_clean(data: bytes) -> Image.Image:
    """Decode a picture and return it upright, in RGB or RGBA, with nothing but pixels: no EXIF, XMP, ICC
    profile or comments survive into what is rendered from it."""
    with _turn():
        return _clean_pixels(data)


def _clean_pixels(data: bytes) -> Image.Image:
    image, _ = _decode(data)
    image = ImageOps.exif_transpose(image)
    mode = "RGBA" if _has_alpha(image) else "RGB"
    clean = Image.new(mode, image.size)
    # A new image carries no `info` at all: only the pixels are put into it.
    clean.paste(image.convert(mode))
    return clean


def render_webp(image: Image.Image, *, longest_side: int, max_bytes: int) -> RenderedImage:
    """The picture as WebP, fitted inside a square of `longest_side` pixels
    (never enlarged) and no larger than `max_bytes`: lower quality first,
    then smaller, until it fits. Nothing but pixels is written."""
    scale = min(1.0, longest_side / max(image.width, image.height))
    while True:
        width = max(1, round(image.width * scale))
        height = max(1, round(image.height * scale))
        if min(width, height) < _SMALLEST_SIDE and scale < 1.0:
            raise ImageTooComplex(f"could not fit the picture in {max_bytes} bytes")
        sized = image if (width, height) == image.size else image.resize(
            (width, height), Image.Resampling.LANCZOS
        )  # fmt: skip
        for quality in _QUALITIES:
            out = io.BytesIO()
            sized.save(out, "WEBP", quality=quality, method=6, exif=b"", xmp=b"", icc_profile=b"")
            if out.tell() <= max_bytes:
                return RenderedImage(out.getvalue(), width, height)
        scale *= _SHRINK
