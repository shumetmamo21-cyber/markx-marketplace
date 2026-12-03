"""The files of digital items (D-115): the one exception to "images only"
(blueprint F.6), and only in the private store, under `digital/`.

A digital item may be a photo, a PDF document, an EPUB e-book or MP3 music,
each recognised from its own bytes. Programs and archives are never kept,
and a picture stays the only thing stored anywhere else. These fail on the
code before D-115: it refused every type but a picture.
"""

from __future__ import annotations

import io
import zipfile
from collections.abc import Iterator
from pathlib import Path

import pytest
from PIL import Image

from markx.core.storage import (
    LocalPrivateStorage,
    LocalPublicStorage,
    ObjectStore,
    StoredFileRefused,
    sniff_digital_file_type,
)

PDF = b"%PDF-1.7\n%\xe2\xe3\xcf\xd3\n1 0 obj\n<< >>\nendobj\n"
MP3_TAGGED = b"ID3\x04\x00\x00\x00\x00\x00\x00" + b"\x00" * 64
MP3_FRAME = b"\xff\xfb\x90\x64" + b"\x00" * 64
PROGRAM = b"MZ\x90\x00\x03\x00\x00\x00" + b"\x00" * 64
ELF = b"\x7fELF\x02\x01\x01" + b"\x00" * 64


def picture(fmt: str = "PNG") -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (24, 16), (30, 160, 90)).save(buffer, fmt)
    return buffer.getvalue()


def epub() -> bytes:
    """An EPUB as the standard makes it: its first entry is `mimetype`,
    stored uncompressed."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as book:
        book.writestr(
            zipfile.ZipInfo("mimetype"), "application/epub+zip", compress_type=zipfile.ZIP_STORED
        )
        book.writestr("OEBPS/content.opf", "<package/>", compress_type=zipfile.ZIP_DEFLATED)
    return buffer.getvalue()


def archive() -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as zipped:
        zipped.writestr("setup.exe", PROGRAM)
    return buffer.getvalue()


@pytest.fixture(params=["local", "minio"])
def store(request: pytest.FixtureRequest, tmp_path: Path) -> Iterator[ObjectStore]:
    """The private store of each adapter."""
    if request.param == "local":
        yield LocalPrivateStorage(tmp_path / "private")
    else:
        private, _ = request.getfixturevalue("stores")
        yield private


def test_each_kind_of_file_is_known_by_its_own_bytes() -> None:
    assert sniff_digital_file_type(picture("PNG")) == "image/png"
    assert sniff_digital_file_type(picture("JPEG")) == "image/jpeg"
    assert sniff_digital_file_type(picture("WEBP")) == "image/webp"
    assert sniff_digital_file_type(PDF) == "application/pdf"
    assert sniff_digital_file_type(epub()) == "application/epub+zip"
    assert sniff_digital_file_type(MP3_TAGGED) == "audio/mpeg"
    assert sniff_digital_file_type(MP3_FRAME) == "audio/mpeg"
    # Programs, other archives, scripts and nothing at all are none of them.
    for refused in (PROGRAM, ELF, archive(), b"#!/bin/sh\nrm -rf /\n", b"<html>", b"", b"PK"):
        assert sniff_digital_file_type(refused) is None, refused[:8]


@pytest.mark.parametrize(
    ("data", "content_type", "name"),
    [
        (PDF, "application/pdf", "guide.pdf"),
        (epub(), "application/epub+zip", "book.epub"),
        (MP3_TAGGED, "audio/mpeg", "song.mp3"),
        (picture("PNG"), "image/png", "photo.png"),
    ],
)
def test_a_digital_items_file_is_kept_privately_under_digital(
    store: ObjectStore, data: bytes, content_type: str, name: str
) -> None:
    key = f"digital/offer-1/{name}"
    store.put(key, data, content_type)
    assert store.get(key) == data
    store.delete(key)


@pytest.mark.parametrize(
    ("data", "content_type", "reason"),
    [
        (PROGRAM, "application/x-msdownload", "not an allowed file type"),
        (archive(), "application/zip", "not an allowed file type"),
        # The declared type must be what the bytes are.
        (PROGRAM, "application/pdf", "not a application/pdf file"),
        (archive(), "application/epub+zip", "not a application/epub\\+zip file"),
        (ELF, "audio/mpeg", "not a audio/mpeg file"),
        (b"", "application/pdf", "empty"),
    ],
)
def test_no_program_or_archive_is_kept_even_as_a_digital_item(
    store: ObjectStore, data: bytes, content_type: str, reason: str
) -> None:
    with pytest.raises(StoredFileRefused, match=reason):
        store.put("digital/offer-1/refused", data, content_type)
    assert not store.exists("digital/offer-1/refused")


def test_anywhere_else_only_pictures_are_kept(tmp_path: Path) -> None:
    private = LocalPrivateStorage(tmp_path / "private")
    public = LocalPublicStorage(tmp_path / "public")
    # Outside `digital/`, a document is refused as before.
    with pytest.raises(StoredFileRefused, match="not an allowed picture type"):
        private.put("seller-documents/s/guide", PDF, "application/pdf")
    # And never in the public store, whatever the key.
    with pytest.raises(StoredFileRefused, match="not an allowed picture type"):
        public.put("digital/offer-1/guide.pdf", PDF, "application/pdf")
    assert not public.exists("digital/offer-1/guide.pdf")
