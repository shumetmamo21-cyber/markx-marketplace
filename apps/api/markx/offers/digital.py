"""Digital items: what a shop sells that nobody carries (D-115, the founder's
request of 3 December 2026, part 3).

A digital item is a shop's own listing (D-114) delivered in one of three
ways (`offers.digital_delivery`):

- **file**: a file MarkX keeps in its private store, never public: a photo
  (JPEG, PNG, WebP), a document (PDF), an e-book (EPUB) or music (MP3), each
  recognised from its own first bytes, never from its name, up to
  `DIGITAL_FILE_MAX_BYTES`. Program files and archives are refused: software
  is sold as a key or through the shop's own link (PROVISIONAL P-115-2);
- **key**: a licence key or code, typed by the shop for each buyer when it
  records that buyer's payment (`markx.orders.digital`);
- **link**: the shop's own `https://` download link, kept encrypted and
  shown to nobody but the shop until a buyer's payment releases it.

The file or link lives in `digital_assets`, one current per offer; a new one
replaces it for later orders, and buyers keep the one their order was
released with. A file listing is put on sale only once its file is in
(`set_file`); until then its offer is paused.
"""

from __future__ import annotations

import hashlib
import re
import uuid
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlsplit

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from markx.audit.service import Actor, record_by
from markx.catalog.models import Product, ProductVariant
from markx.core.brand import BRAND
from markx.core.errors import Conflict, ValidationFailed
from markx.core.ids import uuid7
from markx.core.security import decrypt_text, encrypt_text
from markx.core.storage import DIGITAL_KEY_PREFIX, get_private_storage, sniff_digital_file_type
from markx.offers.models import DigitalAsset, DigitalDelivery, Offer, OfferStatus

# PROVISIONAL P-115-2: the largest file a shop may sell, the same as the
# largest object MarkX stores (`storage_max_object_bytes`, the proxy's
# upload limit).
DIGITAL_FILE_MAX_BYTES = 20_000_000
# Each type MarkX keeps for a digital item, with the extension it is given.
FILE_EXTENSIONS: dict[str, str] = {
    "image/jpeg": "jpg",
    "image/png": "png",
    "image/webp": "webp",
    "application/pdf": "pdf",
    "application/epub+zip": "epub",
    "audio/mpeg": "mp3",
}
LINK_MAX_CHARS = 500
FILE_NAME_MAX_CHARS = 100
_NOT_PLAIN = re.compile(r"[\x00-\x1f\x7f-\x9f\u2028\u2029/\\]")
_HOST = re.compile(r"^[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+$")


def _now() -> datetime:
    return datetime.now(UTC)


def check_kind(kind: str | None) -> None:
    if kind is not None and kind not in {k.value for k in DigitalDelivery}:
        raise ValidationFailed(
            "digital_delivery_invalid", "Choose a file, a licence key or a download link."
        )


def check_link(raw: str | None) -> str:
    """The shop's own download link: one plain `https://` address with a real
    host name, no user name or password in it, and nothing hidden in it."""
    link = (raw or "").strip()
    refused = ValidationFailed(
        "digital_link_invalid",
        "Give the full download link, starting with https://.",
    )
    if not link or len(link) > LINK_MAX_CHARS or any(ch.isspace() for ch in link):
        raise refused
    if _NOT_PLAIN.search(link.replace("/", "")):
        raise refused
    try:
        parts = urlsplit(link)
    except ValueError:
        raise refused from None
    host = (parts.hostname or "").lower()
    if parts.scheme != "https" or parts.username or parts.password or not _HOST.fullmatch(host):
        raise refused
    return link


def file_type(data: bytes) -> str:
    """The type of a digital item's file, from its own bytes (P-115-2)."""
    if not data:
        raise ValidationFailed("digital_file_empty", "The file is empty.")
    if len(data) > DIGITAL_FILE_MAX_BYTES:
        raise ValidationFailed(
            "digital_file_too_large",
            f"The file is too large: up to {DIGITAL_FILE_MAX_BYTES // 1_000_000} MB.",
            details={"max_bytes": DIGITAL_FILE_MAX_BYTES},
        )
    content_type = sniff_digital_file_type(data)
    if content_type not in FILE_EXTENSIONS:
        raise ValidationFailed(
            "digital_file_type",
            f"{BRAND} keeps photos (JPEG, PNG, WebP), PDF documents, EPUB e-books and MP3 music. "
            "Sell software as a licence key or through your own download link.",
            details={"allowed": sorted(FILE_EXTENSIONS.values())},
        )
    return content_type


def clean_file_name(raw: str | None, content_type: str) -> str:
    """The name the buyer's download is given: the shop's own name for the
    file, without folders or control characters, and always with the
    extension of what the bytes are (so "photo.jpg.exe" becomes a picture's
    name, never a program's)."""
    name = (raw or "").replace("\\", "/").rsplit("/", 1)[-1]
    name = " ".join(_NOT_PLAIN.sub(" ", name).split())
    stem = name.rsplit(".", 1)[0] if "." in name else name
    stem = stem.strip(" .")[:FILE_NAME_MAX_CHARS] or "file"
    return f"{stem}.{FILE_EXTENSIONS[content_type]}"


def current_asset(db: Session, offer_id: uuid.UUID) -> DigitalAsset | None:
    return db.scalar(
        select(DigitalAsset).where(
            DigitalAsset.offer_id == offer_id, DigitalAsset.replaced_at.is_(None)
        )
    )


def _replace_current(db: Session, offer_id: uuid.UUID, now: datetime) -> bool:
    """Mark the current file or link replaced. Returns whether one existed."""
    result = db.execute(
        update(DigitalAsset)
        .where(DigitalAsset.offer_id == offer_id, DigitalAsset.replaced_at.is_(None))
        .values(replaced_at=now)
    )
    return bool(getattr(result, "rowcount", 0))


def _ever_had_asset(db: Session, offer_id: uuid.UUID) -> bool:
    return (
        db.scalar(select(DigitalAsset.id).where(DigitalAsset.offer_id == offer_id).limit(1))
        is not None
    )


def set_file(
    db: Session, actor: Actor, offer: Offer, data: bytes, file_name: str | None
) -> DigitalAsset:
    """Keep the file a file listing sells, or replace it for later orders.
    The caller holds the offer's lock and has checked it is the shop's own.
    The first file puts a listing that was waiting for it on sale."""
    if offer.digital_delivery != DigitalDelivery.FILE:
        raise Conflict("digital_file_not_accepted", "This listing does not sell a file.")
    if offer.status == OfferStatus.REMOVED:
        raise Conflict("listing_not_editable", "This listing was taken down and cannot be changed.")
    content_type = file_type(data)
    now = _now()
    asset_id = uuid7()
    key = f"{DIGITAL_KEY_PREFIX}{offer.id}/{asset_id}.{FILE_EXTENSIONS[content_type]}"
    first = not _ever_had_asset(db, offer.id)
    get_private_storage().put(key, data, content_type)
    _replace_current(db, offer.id, now)
    asset = DigitalAsset(
        id=asset_id, offer_id=offer.id, kind=DigitalDelivery.FILE.value, storage_key=key,
        file_name=clean_file_name(file_name, content_type), content_type=content_type,
        size_bytes=len(data), sha256=hashlib.sha256(data).hexdigest(),
        created_by_user_id=actor.user_id,
    )  # fmt: skip
    db.add(asset)
    db.flush()
    record_by(
        db, actor, "listing.digital_file", "offer", offer.id,
        after={"asset_id": str(asset.id), "content_type": content_type, "size_bytes": len(data),
               "sha256": asset.sha256},
    )  # fmt: skip
    if first and offer.status == OfferStatus.PAUSED:
        # Waiting only for its file (`markx.offers.listings`): now on sale.
        before = {"status": offer.status}
        offer.status = OfferStatus.ACTIVE.value
        db.flush()
        record_by(
            db, actor, "listing.file_added", "offer", offer.id,
            before=before, after={"status": offer.status},
        )  # fmt: skip
    return asset


def set_link(db: Session, actor: Actor, offer: Offer, raw_link: str | None) -> DigitalAsset:
    """Keep the shop's download link (encrypted), or replace it for later
    orders. The caller holds the offer's lock and has checked it is the
    shop's own."""
    if offer.digital_delivery != DigitalDelivery.LINK:
        raise Conflict("digital_link_not_accepted", "This listing does not sell a link.")
    if offer.status == OfferStatus.REMOVED:
        raise Conflict("listing_not_editable", "This listing was taken down and cannot be changed.")
    link = check_link(raw_link)
    _replace_current(db, offer.id, _now())
    asset = DigitalAsset(
        offer_id=offer.id, kind=DigitalDelivery.LINK.value, link_encrypted=encrypt_text(link),
        created_by_user_id=actor.user_id,
    )  # fmt: skip
    db.add(asset)
    db.flush()
    # The link itself is never written to the audit log.
    record_by(
        db, actor, "listing.digital_link", "offer", offer.id, after={"asset_id": str(asset.id)}
    )
    return asset


def asset_link(asset: DigitalAsset) -> str:
    assert asset.link_encrypted is not None
    return decrypt_text(asset.link_encrypted)


def ready_to_sell(db: Session, offer: Offer) -> bool:
    """A file or link listing has its file or link; a key listing always is."""
    if offer.digital_delivery in (DigitalDelivery.FILE, DigitalDelivery.LINK):
        return current_asset(db, offer.id) is not None
    return True


def shop_view(db: Session, offer: Offer) -> dict[str, Any]:
    """What the shop sees of its own digital listing: the file it sells (name,
    type, size, when added) or its own link. Nothing for anything else."""
    if offer.digital_delivery is None:
        return {"digital_file": None, "digital_link": None}
    asset = current_asset(db, offer.id)
    if asset is None:
        return {"digital_file": None, "digital_link": None}
    if asset.kind == DigitalDelivery.FILE:
        return {
            "digital_file": {
                "file_name": asset.file_name,
                "content_type": asset.content_type,
                "size_bytes": asset.size_bytes,
                "added_at": asset.created_at,
            },
            "digital_link": None,
        }
    return {"digital_file": None, "digital_link": asset_link(asset)}


def nothing_else(
    db: Session, *, seller_id: uuid.UUID | None = None, product_slug: str | None = None
) -> bool:
    """Whether all that a shop sells, or every offer of a product, is digital: inside Telegram and in the
    app nobody can buy any of it, so its links lead to the site (D-207)."""
    asked = select(func.bool_and(Offer.digital_delivery.is_not(None))).where(
        Offer.status == OfferStatus.ACTIVE
    )
    if seller_id is not None:
        asked = asked.where(Offer.seller_id == seller_id)
    if product_slug is not None:
        asked = (
            asked.join(ProductVariant, ProductVariant.id == Offer.variant_id)
            .join(Product, Product.id == ProductVariant.product_id)
            .where(Product.slug == product_slug)
        )
    return bool(db.scalar(asked))
