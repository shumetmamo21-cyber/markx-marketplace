"""A shop applies in one sitting: its papers (D-156).

* A photo as a phone's own camera writes it is taken, also one of 50 or 200 megapixels; one
  that is still refused because of its pixels is told so.
* A photo can be replaced until the application goes out; the older one is kept and shown to
  nobody. The day on which a paper ends is written afterwards, beside its photo.

Every test here fails on the code before D-156.
"""

from __future__ import annotations

import asyncio
import io
import subprocess
import sys
import uuid
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from PIL import Image
from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession
from starlette.types import Receive, Scope, Send

from markx.accounts.models import StaffRole
from markx.audit.models import AuditLog
from markx.core import images, uploads
from markx.core.images import NotAnImage, TooManyPixels, sanitize_image
from markx.core.storage import get_private_storage
from markx.sellers import service
from markx.sellers.models import SellerDocument
from tests.conftest import ApiClient, error_code
from tests.factories import (
    approve_seller,
    image_bytes,
    make_seller,
    payout_body,
    staff_client,
    start_application,
    submit_application,
    upload_document,
)

OPS = "0911990300"
OWNER = "0911990301"


@pytest.fixture
def staff(db: DbSession) -> ApiClient:
    return staff_client(db, OPS, StaffRole.OPERATIONS)


def camera(width: int, height: int, **options: Any) -> bytes:
    """A JPEG as a phone's camera writes it, as large as it says and quick to make."""
    out = io.BytesIO()
    Image.linear_gradient("L").resize((width, height)).convert("RGB").save(out, "JPEG", **options)
    return out.getvalue()


# -- how large a photo may be ---------------------------------------------------------------------


_MEASURE = """
import io, resource, sys
from PIL import Image
from markx.core.images import sanitize_image
peak = lambda: resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024
class File(io.BytesIO):
    pass
data = File(sys.stdin.buffer.read())
Image.new("RGB", (8, 8)).save(io.BytesIO(), "JPEG")
before = peak()
clean, kind = sanitize_image(data)
print(kind, *Image.open(io.BytesIO(clean)).size, peak() - before)
"""


@pytest.mark.parametrize("size", [(8160, 6144), (16320, 12240)])
def test_the_largest_photo_of_a_phone_is_read_and_needs_little_memory(
    size: tuple[int, int],
) -> None:
    done = subprocess.run(
        [sys.executable, "-c", _MEASURE], input=camera(*size, quality=60), capture_output=True,
        cwd=Path(__file__).resolve().parents[2], timeout=120, check=True,
    )  # fmt: skip
    kind, width, height, megabytes = done.stdout.split()
    assert (kind, int(width), int(height)) == (b"image/jpeg", 3000, round(3000 * size[1] / size[0]))
    assert int(megabytes) < 150


def test_a_large_picture_that_would_stand_in_memory_as_a_whole_is_refused_as_that() -> None:
    """In several passes, or no JPEG at all: said to be too many pixels, not no photo."""
    out = io.BytesIO()
    Image.new("1", (8160, 6144)).save(out, "PNG")
    for data in (camera(8160, 6144, progressive=True, quality=30), out.getvalue()):
        with pytest.raises(TooManyPixels):
            sanitize_image(data)
    with pytest.raises(NotAnImage) as refused:
        sanitize_image(b"no picture at all")
    assert not isinstance(refused.value, TooManyPixels)


def test_only_a_picture_as_a_camera_writes_it_counts_as_one() -> None:
    def counts(data: bytes, size: tuple[int, int] = (64, 48)) -> bool:
        return images._read_in_lines(io.BytesIO(data), size)

    whole = camera(64, 48)
    assert counts(whole)
    assert counts(camera(64, 48, exif=b"Exif\0\0" + b"x" * 500, comment="a note"))
    assert not counts(whole, (64, 64))
    assert not counts(camera(64, 48, progressive=True))
    # The first pass says that it holds one colour of three.
    at = whole.index(b"\xff\xda") + 4
    assert whole[at] == 3
    assert not counts(whole[:at] + b"\x01" + whole[at + 1 :])
    assert not counts(whole[:40])
    # Whatever a decoder may read otherwise than this does: a sign without a length, a fill
    # byte, a length that is none, a second frame.
    frame = whole.index(b"\xff\xc0")
    second = whole[frame : frame + 19]
    for odd in (b"\xff\xd0", b"\xff\x01", b"\xff", b"\xff\xfe\x00\x01", second):
        assert not counts(whole[:frame] + odd + whole[frame:]), odd


def test_a_picture_in_several_passes_does_not_pass_for_a_cameras() -> None:
    """A sign without a length stands before its frame, and a frame of a small camera's
    picture inside a note further on."""
    small = camera(64, 48, progressive=True, subsampling=0)
    at = small.index(b"\xff\xc2")
    frame = bytearray(small[at : at + 19])
    frame[5:9] = (8000).to_bytes(2, "big") * 2
    fake = b"\xff\xc0\x00\x11\x08\x00\x10\x00\x10\x03\x01\x11\x00\x02\x11\x01\x03\x11\x01"
    fake += b"\xff\xda\x00\x0c\x03"
    # Where a reader lands who takes the frame's own sign for a length.
    behind = 0xFFC2 - 2 - (len(frame) - 2)
    first = b"\xff\xfe" + (59_998).to_bytes(2, "big") + bytes(59_996)
    gap = behind - len(first) - 4
    note = b"\xff\xfe" + (gap + len(fake) + 22).to_bytes(2, "big") + bytes(gap) + fake + bytes(20)
    odd = small[:at] + b"\xff\xd0" + bytes(frame) + first + note + small[at + 19 :]
    assert Image.open(io.BytesIO(odd)).size == (8000, 8000)
    with pytest.raises(TooManyPixels):
        sanitize_image(odd)


def test_one_very_large_photo_is_read_at_a_time(monkeypatch: pytest.MonkeyPatch) -> None:
    """The others wait for their turn, a small one does not, and nobody waits for ever."""
    running: list[int] = []
    most: list[int] = []

    async def reads(scope: Scope, _receive: Receive, send: Send) -> None:
        running.append(1)
        most.append(len(running))
        await asyncio.sleep(0.05)
        running.pop()
        await send({"type": "http.response.start", "status": 201, "headers": []})
        await send({"type": "http.response.body", "body": b""})

    turns = uploads.LargeUploadsInTurn(reads)

    async def send_one(size: int) -> int:
        answered: list[int] = []

        async def note(message: Any) -> None:
            if message["type"] == "http.response.start":
                answered.append(message["status"])

        async def receive() -> Any:
            return {"type": "http.request"}

        await turns(
            {"type": "http", "method": "POST", "path": "/api/v1/seller/x/documents",
             "headers": [(b"content-length", str(size).encode())]},
            receive, note,
        )  # fmt: skip
        return answered[0]

    async def together(*sizes: int) -> list[int]:
        return list(await asyncio.gather(*(send_one(size) for size in sizes)))

    assert asyncio.run(together(30_000_000, 30_000_000, 30_000_000)) == [201] * 3
    assert max(most) == 1
    most.clear()
    assert asyncio.run(together(30_000_000, 2_000_000, 2_000_000)) == [201] * 3
    assert max(most) == 3
    monkeypatch.setattr(uploads, "WAIT_SECONDS", 0.01)
    assert sorted(asyncio.run(together(30_000_000, 30_000_000))) == [201, 503]


def test_every_photo_with_too_many_pixels_is_told_so(staff: ApiClient) -> None:
    out = io.BytesIO()
    Image.new("1", (8160, 6144)).save(out, "PNG")
    owner, seller_id = start_application(staff, OWNER)
    paper = upload_document(owner, seller_id, "owner_id", data=out.getvalue())
    assert (paper.status_code, error_code(paper)) == (422, "image_too_many_pixels")
    submit_application(owner, seller_id)
    approve_seller(staff, seller_id)
    # A shop's logo and a product's photo go through the two other ways.
    file = {"file": ("photo.png", out.getvalue(), "image/png")}
    assert error_code(owner.post(f"/seller/{seller_id}/store/logo", files=file)) == (
        "image_too_many_pixels"
    )


def test_a_paper_above_the_old_limit_of_five_megabytes_is_taken(
    staff: ApiClient, db: DbSession
) -> None:
    noise = Image.effect_noise((3600, 2700), 90).convert("RGB")
    out = io.BytesIO()
    noise.save(out, "JPEG", quality=97)
    assert len(out.getvalue()) > 5_000_000
    owner, seller_id = start_application(staff, OWNER)
    sent = upload_document(owner, seller_id, "business_licence", data=out.getvalue())
    assert sent.status_code == 201, sent.text
    # A picture without a camera's saving is kept as a camera's when it would be huge.
    out = io.BytesIO()
    Image.effect_noise((2400, 2400), 200).convert("RGB").save(out, "PNG")
    clean, kind = sanitize_image(out.getvalue(), most_bytes=1_000_000)
    assert kind == "image/jpeg"
    assert Image.open(io.BytesIO(clean)).size == (2400, 2400)


# -- replacing --------------------------------------------------------------------------------------


def _types(client: ApiClient, path: str) -> list[tuple[str, str]]:
    body = client.get(path).json()
    return [
        (d["doc_type"], d["review_status"])
        for d in (body if isinstance(body, list) else body["documents"])
    ]


def test_a_photo_can_be_replaced_until_the_application_goes_out(
    staff: ApiClient, db: DbSession
) -> None:
    owner, seller_id = start_application(staff, OWNER)
    mine = f"/seller/{seller_id}/documents"
    day = (date.today() + timedelta(days=300)).isoformat()
    first = upload_document(owner, seller_id, "owner_id", expires_on=day).json()["id"]
    better = upload_document(owner, seller_id, "owner_id").json()
    second = better["id"]
    # The day that was written beside the first photo stays with the better one.
    assert better["expires_on"] == day
    for _ in range(2):  # other papers are each a paper of their own
        assert upload_document(owner, seller_id, "other").status_code == 201
    assert owner.get(mine).json()[0]["id"] == second
    assert _types(owner, mine) == [
        ("owner_id", "pending"),
        ("other", "pending"),
        ("other", "pending"),
    ]
    # Nothing is deleted: the row and its file stay.
    db.rollback()
    old = db.get_one(SellerDocument, uuid.UUID(first))
    assert old.replaced_at is not None
    assert get_private_storage().get(old.file_key)

    submit_application(owner, seller_id)
    base = f"/admin/sellers/{seller_id}"
    seen = {one["doc_type"]: one["id"] for one in staff.get(base).json()["documents"]}
    refused = staff.post(f"{base}/documents/{second}/review", json={"decision": "accepted"})
    assert (refused.status_code, error_code(refused)) == (409, "document_replaced")
    # Once it is out, another photo is another photo, as before.
    assert upload_document(owner, seller_id, "shop_photo").status_code == 201
    assert _types(owner, mine).count(("shop_photo", "pending")) == 2

    # Sent back: what was right stays, what was not is replaced.
    for name, decision in (("owner_id", "accepted"), ("business_licence", "rejected")):
        body = {"decision": decision, "note": "Unreadable"}
        done = staff.post(f"{base}/documents/{seen[name]}/review", json=body)
        assert done.status_code == 200, done.text
    assert staff.post(f"{base}/request-documents", json={"reason": "Unreadable"}).status_code == 200
    assert owner.get(f"/seller/{seller_id}").json()["missing"] == ["document:business_licence"]
    for name in ("owner_id", "business_licence"):
        assert upload_document(owner, seller_id, name).status_code == 201
    assert owner.get(f"/seller/{seller_id}").json()["missing"] == []
    now = _types(staff, base)
    assert now.count(("owner_id", "accepted")) == now.count(("owner_id", "pending")) == 1
    assert [one for one in now if one[0] == "business_licence"] == [("business_licence", "pending")]


def test_the_papers_of_a_shop_that_sells_are_added_as_before(staff: ApiClient) -> None:
    owner, seller_id = make_seller(staff, OWNER)
    for _ in range(2):
        assert upload_document(owner, seller_id, "business_licence").status_code == 201
    kinds = _types(owner, f"/seller/{seller_id}/documents")
    assert kinds.count(("business_licence", "pending")) == 2
    assert kinds.count(("business_licence", "accepted")) == 1


# -- the day on which a paper ends --------------------------------------------------------------------


def test_the_day_on_which_a_paper_ends_is_written_beside_its_photo(
    staff: ApiClient, db: DbSession
) -> None:
    owner, seller_id = start_application(staff, OWNER)
    licence = upload_document(owner, seller_id, "business_licence").json()["id"]
    end = f"/seller/{seller_id}/documents/{licence}/end"
    day = date.today() + timedelta(days=200)
    written = owner.put(end, json={"expires_on": day.isoformat()})
    assert written.json()["expires_on"] == day.isoformat()
    past = owner.put(end, json={"expires_on": "2020-01-01"})
    assert (past.status_code, error_code(past)) == (422, "document_expired")
    assert owner.put(end, json={"expires_on": None}).json()["expires_on"] is None
    assert owner.put(end, json={"expires_on": day.isoformat()}).status_code == 200
    written_down = db.scalars(
        select(AuditLog).where(AuditLog.action == "seller_document.set_end").order_by(AuditLog.id)
    ).all()
    assert [(one.after or {})["expires_on"] for one in written_down] == [
        day.isoformat(), None, day.isoformat(),
    ]  # fmt: skip

    # Nobody else's, and not once the application is out.
    stranger, other_id = start_application(staff, "0911990302", tin="0000000302")
    foreign = f"/seller/{other_id}/documents/{licence}/end"
    assert error_code(stranger.put(foreign, json={"expires_on": None})) == "document_not_found"
    for name in ("owner_id", "tin_certificate", "shop_photo"):
        assert upload_document(owner, seller_id, name).status_code == 201
    assert owner.put(f"/seller/{seller_id}/payout-account", json=payout_body()).status_code == 200
    assert owner.post(f"/seller/{seller_id}/submit").status_code == 200
    assert owner.put(end, json={"expires_on": day.isoformat()}).status_code == 200  # as it is
    assert error_code(owner.put(end, json={"expires_on": None})) == "application_locked"


def test_a_replaced_photo_says_nothing_about_the_shop_any_more(
    staff: ApiClient, db: DbSession
) -> None:
    owner, seller_id = start_application(staff, OWNER)
    upload_document(owner, seller_id, "owner_id", data=image_bytes("JPEG"))
    db.rollback()
    row = db.scalars(select(SellerDocument)).one()
    row.replaced_at = datetime.now(UTC)
    db.commit()
    assert "document:owner_id" in service.application_missing(
        db, service.get_seller(db, uuid.UUID(seller_id))
    )
