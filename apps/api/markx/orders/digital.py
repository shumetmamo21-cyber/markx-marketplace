"""What a buyer gets once a digital item is released (D-115, the founder's
request of 3 December 2026, part 3).

The shop records the buyer's payment and MarkX releases the item at once
(`service._record_digital_payment`). From then on, on the buyer's own order
page, signed in:

- a **file** or the shop's **link** is opened through a download link MarkX
  makes on request: it lives `DOWNLOAD_LINK_SECONDS` and works only for the
  signed-in buyer it was made for (the link alone is not enough, as for
  documents and problem photos). A file comes back as an attachment with its
  own type; a link answers with a redirect to the shop's address;
- a **licence key** is shown on the page (and in the buyer's Telegram
  message, `notifications.delivery`).

An item may be used while its part is delivered, completed or under a
problem report, and while staff have not taken the listing down (a listing
taken down for breaking the rules stops being handed out; lifting the hold
lets it be used again). A refunded part is not used any more. The buyer can
ask for a new link at any time; there is no limit on how long after the
purchase (PROVISIONAL P-115-4).
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from markx.audit.service import Actor, record_by
from markx.core.brand import BRAND
from markx.core.errors import Conflict, NotFound, PermissionDenied
from markx.core.security import constant_time_equal, decrypt_text, sign
from markx.core.storage import get_private_storage
from markx.offers import digital as digital_items
from markx.offers.models import DigitalAsset, DigitalDelivery, Offer
from markx.orders.models import Order, OrderItem, SellerOrder, SellerOrderStatus

# PROVISIONAL P-115-4: how long one download link works.
DOWNLOAD_LINK_SECONDS = 600
# The part's states in which a released item may be used.
USABLE = frozenset(
    {SellerOrderStatus.DELIVERED, SellerOrderStatus.COMPLETED, SellerOrderStatus.DISPUTED}
)


def _now() -> datetime:
    return datetime.now(UTC)


def _signature(item_id: uuid.UUID, user_id: uuid.UUID, expires: int) -> str:
    return sign("digital-download", str(item_id), str(user_id), str(expires), length=43)


def usable(item: OrderItem, seller_order: SellerOrder, offer: Offer) -> bool:
    return (
        item.digital_released_at is not None
        and seller_order.status in USABLE
        and offer.removed_by_staff_at is None
    )


def buyer_item_fields(
    db: Session, items: list[OrderItem], seller_order: SellerOrder
) -> dict[uuid.UUID, dict[str, Any]]:
    """For the signed-in buyer's own order page: each digital line's key, or
    whether a download link may be asked for, with the file's name and size."""
    digital = [item for item in items if item.digital_delivery is not None]
    if not digital:
        return {}
    offers = {
        offer.id: offer
        for offer in db.scalars(select(Offer).where(Offer.id.in_({i.offer_id for i in digital})))
    }
    asset_ids = {item.digital_asset_id for item in digital if item.digital_asset_id is not None}
    assets = (
        {a.id: a for a in db.scalars(select(DigitalAsset).where(DigitalAsset.id.in_(asset_ids)))}
        if asset_ids
        else {}
    )
    out: dict[uuid.UUID, dict[str, Any]] = {}
    for item in digital:
        if not usable(item, seller_order, offers[item.offer_id]):
            continue
        fields: dict[str, Any] = {}
        if item.digital_delivery == DigitalDelivery.KEY:
            assert item.digital_key_encrypted is not None
            fields["digital_key"] = decrypt_text(item.digital_key_encrypted)
        else:
            fields["can_download"] = True
            asset = assets.get(item.digital_asset_id) if item.digital_asset_id else None
            if asset is not None and asset.kind == DigitalDelivery.FILE:
                fields["digital_file_name"] = asset.file_name
                fields["digital_size_bytes"] = asset.size_bytes
        out[item.id] = fields
    return out


def released_keys(
    db: Session, user_id: uuid.UUID, order_id: uuid.UUID, seller_order_id: uuid.UUID
) -> list[str]:
    """The licence keys of one part of an order, for the buyer's Telegram
    message (`notifications.delivery`): only the keys of `user_id`'s own
    order that may be used now, read when the message is sent."""
    rows = db.execute(
        select(OrderItem, SellerOrder, Offer)
        .join(SellerOrder, SellerOrder.id == OrderItem.seller_order_id)
        .join(Order, Order.id == SellerOrder.order_id)
        .join(Offer, Offer.id == OrderItem.offer_id)
        .where(
            SellerOrder.id == seller_order_id,
            Order.id == order_id,
            Order.buyer_user_id == user_id,
            OrderItem.digital_delivery == DigitalDelivery.KEY.value,
        )
        .order_by(OrderItem.id)
    ).all()
    return [
        decrypt_text(item.digital_key_encrypted)
        for item, seller_order, offer in rows
        if item.digital_key_encrypted is not None and usable(item, seller_order, offer)
    ]


@dataclass(frozen=True, slots=True)
class _Released:
    item: OrderItem
    seller_order: SellerOrder
    order: Order
    asset: DigitalAsset


def _released(db: Session, user_id: uuid.UUID, item_id: uuid.UUID) -> _Released | None:
    """The buyer's own released file or link line, if it may be used now."""
    row = db.execute(
        select(OrderItem, SellerOrder, Order, Offer)
        .join(SellerOrder, SellerOrder.id == OrderItem.seller_order_id)
        .join(Order, Order.id == SellerOrder.order_id)
        .join(Offer, Offer.id == OrderItem.offer_id)
        .where(OrderItem.id == item_id, Order.buyer_user_id == user_id)
    ).first()
    if row is None:
        return None
    item, seller_order, order, offer = row
    if item.digital_delivery not in (DigitalDelivery.FILE, DigitalDelivery.LINK):
        return None
    if not usable(item, seller_order, offer) or item.digital_asset_id is None:
        return None
    asset = db.get(DigitalAsset, item.digital_asset_id)
    if asset is None:
        return None
    return _Released(item, seller_order, order, asset)


def issue_download_link(
    db: Session, user_id: uuid.UUID, order_id: uuid.UUID, item_id: uuid.UUID
) -> dict[str, Any]:
    """A new download link for one of the buyer's released items."""
    released = _released(db, user_id, item_id)
    if released is None or released.order.id != order_id:
        # The same answer for another buyer's line, a line not released or
        # no longer usable, and one that does not exist.
        raise NotFound("download_not_available", "There is nothing to download for this line.")
    expires = int(_now().timestamp()) + DOWNLOAD_LINK_SECONDS
    return {
        "url": f"/api/v1/downloads/{item_id}?expires={expires}"
        f"&signature={_signature(item_id, user_id, expires)}",
        "expires_at": datetime.fromtimestamp(expires, UTC),
    }


@dataclass(frozen=True, slots=True)
class Download:
    """A file to send as an attachment, or the shop's link to send the buyer to."""

    data: bytes | None
    content_type: str | None
    file_name: str | None
    redirect_to: str | None


def open_download(
    db: Session, actor: Actor, item_id: uuid.UUID, *, expires: int, signature: str
) -> Download:
    """What a download link opens. The link must be unexpired and signed for
    this signed-in person, who must still be the buyer, and the item must
    still be usable. Every failure gives the same answer. Each download is
    written to the audit log, without the link or key."""
    assert actor.user_id is not None
    invalid = PermissionDenied("download_link_invalid", "This download link is not valid any more.")
    now = int(_now().timestamp())
    if not constant_time_equal(signature, _signature(item_id, actor.user_id, expires)):
        raise invalid
    if expires < now or expires > now + DOWNLOAD_LINK_SECONDS:
        raise invalid
    released = _released(db, actor.user_id, item_id)
    if released is None:
        raise invalid
    asset = released.asset
    record_by(
        db, actor, "digital.download", "order_item", item_id,
        after={"asset_id": str(asset.id), "kind": asset.kind},
    )  # fmt: skip
    if asset.kind == DigitalDelivery.LINK:
        return Download(None, None, None, digital_items.asset_link(asset))
    assert asset.storage_key is not None
    try:
        data = get_private_storage().get(asset.storage_key)
    except LookupError as exc:
        raise Conflict(
            "download_file_missing", f"This file cannot be found. Please contact {BRAND} support."
        ) from exc
    return Download(data, asset.content_type, asset.file_name, None)
