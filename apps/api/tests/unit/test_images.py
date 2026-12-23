"""The picture renderer (blueprint F.6, D.26; D-062): two fixed sizes within
their byte budgets, upright, and with nothing but pixels inside."""

from __future__ import annotations

import io
import random
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from PIL import ExifTags, Image, JpegImagePlugin

from markx.core import images
from markx.core.errors import AppError
from markx.core.images import (
    KEPT_SIDE,
    ImageTooComplex,
    NotAnImage,
    decode_clean,
    render_webp,
    sanitize_image,
)
from markx.images.service import MAIN_MAX_BYTES, MAIN_SIDE, THUMB_MAX_BYTES, THUMB_SIDE


def noisy_photo(width: int = 4000, height: int = 3000, *, seed: int = 7) -> Image.Image:
    """Random noise compresses worst of all: the hardest case for a budget."""
    rng = random.Random(seed)  # noqa: S311 - test pixels, not secrets
    return Image.frombytes("RGB", (width, height), rng.randbytes(width * height * 3))


def phone_jpeg(
    width: int = 400, height: int = 300, *, orientation: int = 6, gps: bool = True
) -> bytes:
    """A JPEG as a phone writes it: a rotation flag and the place it was taken."""
    image = Image.new("RGB", (width, height), "white")
    image.paste((200, 30, 30), (0, 0, width // 2, height))  # left half red
    exif = Image.Exif()
    exif[ExifTags.Base.Orientation] = orientation
    exif[ExifTags.Base.Make] = "PhoneCo"
    if gps:
        place = exif.get_ifd(ExifTags.IFD.GPSInfo)
        place[ExifTags.GPS.GPSLatitudeRef] = "N"
        place[ExifTags.GPS.GPSLatitude] = (9.0, 1.0, 30.0)
        place[ExifTags.GPS.GPSLongitudeRef] = "E"
        place[ExifTags.GPS.GPSLongitude] = (38.0, 45.0, 10.0)
    out = io.BytesIO()
    image.save(out, "JPEG", exif=exif.tobytes(), quality=90)
    return out.getvalue()


def assert_bare(data: bytes) -> Image.Image:
    """A WebP with no EXIF, XMP or ICC profile: nothing but pixels."""
    image = Image.open(io.BytesIO(data))
    assert image.format == "WEBP"
    assert not {"exif", "xmp", "icc_profile"} & set(image.info), image.info
    assert dict(image.getexif()) == {}
    return image


def test_both_sizes_fit_their_budgets_even_for_the_worst_picture() -> None:
    picture = noisy_photo()
    thumb = render_webp(picture, longest_side=THUMB_SIDE, max_bytes=THUMB_MAX_BYTES)
    main = render_webp(picture, longest_side=MAIN_SIDE, max_bytes=MAIN_MAX_BYTES)
    assert len(thumb.data) <= 30_000
    assert len(main.data) <= 150_000
    assert max(thumb.width, thumb.height) <= 320
    assert max(main.width, main.height) <= 1200
    # The shape is kept.
    assert abs(main.width / main.height - 4 / 3) < 0.02
    for rendered in (thumb, main):
        image = assert_bare(rendered.data)
        assert image.size == (rendered.width, rendered.height)


def test_a_small_picture_is_never_enlarged() -> None:
    small = Image.new("RGB", (200, 100), "green")
    main = render_webp(small, longest_side=MAIN_SIDE, max_bytes=MAIN_MAX_BYTES)
    assert (main.width, main.height) == (200, 100)


def test_location_and_camera_data_never_survive_and_the_photo_is_upright() -> None:
    original = phone_jpeg()
    assert Image.open(io.BytesIO(original)).getexif().get_ifd(ExifTags.IFD.GPSInfo)
    clean, content_type = sanitize_image(original)
    assert content_type == "image/jpeg"
    cleaned = Image.open(io.BytesIO(clean))
    assert dict(cleaned.getexif()) == {}
    upright = decode_clean(clean)
    # Orientation 6 means "turn 90 degrees": 400 x 300 becomes 300 x 400.
    assert upright.size == (300, 400)
    main = render_webp(upright, longest_side=MAIN_SIDE, max_bytes=MAIN_MAX_BYTES)
    rendered = assert_bare(main.data).convert("RGB")
    # The red half is now on top, as the photographer saw it.
    red, green, blue = rendered.getpixel((150, 50))  # type: ignore[misc]
    assert red > 150
    assert green < 100
    assert blue < 100


def test_transparency_is_kept() -> None:
    clear = Image.new("RGBA", (100, 100), (0, 0, 0, 0))
    main = render_webp(decode_clean(_png(clear)), longest_side=MAIN_SIDE, max_bytes=MAIN_MAX_BYTES)
    assert assert_bare(main.data).mode == "RGBA"


def _png(image: Image.Image) -> bytes:
    out = io.BytesIO()
    image.save(out, "PNG")
    return out.getvalue()


@pytest.mark.parametrize(
    "data",
    [b"", b"not a picture", b"\x89PNG\r\n\x1a\n" + b"\x00" * 64, b"GIF89a" + b"\x00" * 64],
)
def test_anything_but_a_jpeg_png_or_webp_is_refused(data: bytes) -> None:
    with pytest.raises(NotAnImage):
        sanitize_image(data)
    with pytest.raises(NotAnImage):
        decode_clean(data)


def test_an_impossible_budget_is_reported_not_looped_forever() -> None:
    with pytest.raises(ImageTooComplex):
        render_webp(noisy_photo(800, 600), longest_side=800, max_bytes=50)


# -- what a picture may cost while it is decoded (D-133) ------------------------------------------

# Measured in a process of its own, as the API and the worker are; it writes
# down the most memory it ever had. Before D-133 one such picture took more
# than 600 MB, and a server gives the API 512.
_MEASURE = """
import io, re, sys
from PIL import Image
from markx.core.images import decode_clean, sanitize_image
data = sys.stdin.buffer.read()
clean, _ = sanitize_image(data)
picture = decode_clean(clean)
most = int(re.search(r"VmHWM:\\s+(\\d+)", open("/proc/self/status").read()).group(1))
print(*picture.size, picture.mode, most // 1024)
"""


@pytest.mark.parametrize(
    ("mode", "fmt", "options"),
    [
        ("RGB", "PNG", {}),
        ("RGBA", "PNG", {}),
        ("P", "PNG", {}),
        ("RGB", "JPEG", {}),
        ("RGB", "JPEG", {"progressive": True, "subsampling": 0}),
        ("CMYK", "JPEG", {"progressive": True, "subsampling": 0}),
        ("RGB", "WEBP", {}),
    ],
)
def test_the_largest_picture_never_needs_more_memory_than_the_api_has(
    mode: str, fmt: str, options: dict[str, object]
) -> None:
    size = {"RGB": (8000, 5000)}.get(mode, (7300, 4100)) if fmt != "WEBP" else (5000, 3200)
    out = io.BytesIO()
    Image.linear_gradient("L").resize(size).convert(mode).save(out, fmt, **options)
    done = subprocess.run(
        [sys.executable, "-c", _MEASURE], input=out.getvalue(), capture_output=True,
        cwd=Path(__file__).resolve().parents[2], timeout=120, check=True,
    )  # fmt: skip
    width, height, kept, megabytes = done.stdout.split()
    assert (int(width), kept) == (KEPT_SIDE, b"RGBA" if mode == "RGBA" else b"RGB")
    assert abs(int(width) / int(height) - size[0] / size[1]) < 0.01
    assert int(megabytes) < 450


def test_a_large_photo_is_kept_smaller_upright_and_without_its_place() -> None:
    clean, content_type = sanitize_image(phone_jpeg(4400, 3300))
    assert content_type == "image/jpeg"
    kept = Image.open(io.BytesIO(clean))
    # Orientation 6: turned by 90 degrees, and its red half is on top.
    assert (kept.size, dict(kept.getexif())) == ((KEPT_SIDE * 3 // 4, KEPT_SIDE), {})
    red, green, blue = kept.convert("RGB").getpixel((1000, 300))  # type: ignore[misc]
    assert (red > 150, green < 100, blue < 100) == (True, True, True)


@pytest.mark.parametrize("mode", ["1", "L", "LA", "P", "RGB", "RGBA", "I;16"])
def test_every_kind_of_png_is_read_large_and_small(mode: str) -> None:
    for size in ((90, 60), (3600, 2400)):
        out = io.BytesIO()
        Image.new("L", size, 200).convert(mode).save(out, "PNG")
        clean, content_type = sanitize_image(out.getvalue())
        assert content_type == "image/png"
        assert max(decode_clean(clean).size) == min(max(size), KEPT_SIDE)


def test_a_webp_with_too_many_pixels_is_refused_before_it_is_read() -> None:
    out = io.BytesIO()
    Image.new("RGB", (5000, 4000)).save(out, "WEBP")
    with pytest.raises(NotAnImage):
        sanitize_image(out.getvalue())


def test_a_photo_that_carries_a_second_one_is_read_as_the_photo_it_shows() -> None:
    """Many phones put a brighter copy or a depth map behind the photo (MPO)."""
    out = io.BytesIO()
    shown, behind = Image.new("RGB", (4200, 2800), "red"), Image.new("RGB", (90, 60), "blue")
    shown.save(out, "MPO", save_all=True, append_images=[behind])
    clean, content_type = sanitize_image(out.getvalue())
    kept = Image.open(io.BytesIO(clean))
    assert (content_type, kept.format, kept.size) == ("image/jpeg", "JPEG", (KEPT_SIDE, 2000))
    red, _, blue = kept.convert("RGB").getpixel((50, 50))  # type: ignore[misc]
    assert (red > 200, blue < 50) == (True, True)


def test_a_large_jpeg_is_read_small_from_the_start(monkeypatch: pytest.MonkeyPatch) -> None:
    asked: list[object] = []
    real = JpegImagePlugin.JpegImageFile.draft

    def draft(self: Any, mode: Any, size: Any) -> Any:
        asked.append(size)
        return real(self, mode, size)

    monkeypatch.setattr(JpegImagePlugin.JpegImageFile, "draft", draft)
    decode_clean(phone_jpeg(4400, 3300))
    assert asked == [(KEPT_SIDE, 2250)]


def test_drawing_from_a_kept_picture_takes_a_turn_too(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(images, "WAIT_SECONDS", 0.05)
    data = phone_jpeg()
    with images._turn(), pytest.raises(AppError) as refused:
        decode_clean(data)
    assert refused.value.code == "pictures_busy"
    assert decode_clean(data).size


def test_more_waiting_photos_than_there_is_room_for_are_sent_away_at_once() -> None:
    data = phone_jpeg()
    taken = [images._waiting.acquire(blocking=False) for _ in range(images.WAITING_AT_MOST)]
    try:
        assert all(taken)
        with pytest.raises(AppError) as refused:
            sanitize_image(data)
        assert (refused.value.code, refused.value.status_code) == ("pictures_busy", 503)
    finally:
        for _ in taken:
            images._waiting.release()
    assert sanitize_image(data)[1] == "image/jpeg"
