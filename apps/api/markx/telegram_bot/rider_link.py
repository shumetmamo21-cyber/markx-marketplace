"""The message that the shop forwards to its rider (D-161).

Whoever presses "On its way" in MarkX's bot gets a second message right after: the shop, the
order and the link of this one delivery, and no word about the buyer. The outbox keeps only
which link and for whom; the message is written when it goes out, and only while the link still
works and its reader still may see how to reach the buyers of this shop.
"""

from __future__ import annotations

import logging
import uuid
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from markx.accounts.deps import seller_membership
from markx.accounts.models import User, UserStatus
from markx.accounts.permissions import SellerCapability, seller_can
from markx.core.errors import AppError
from markx.delivery import rider_links
from markx.delivery.models import RiderLink, Shipment
from markx.notifications import texts
from markx.notifications.models import Outbox
from markx.notifications.push import (
    RETRYABLE_PUSH_ERRORS,
    PushSendError,
    PushStatus,
    get_push_sender,
)
from markx.orders.models import Order, SellerOrder
from markx.sellers.models import SellerMember, Store

logger = logging.getLogger("markx.telegram_bot.rider_link")
TOPIC = "rider.link_to_forward"


def queue(db: Session, user: User, member: SellerMember, seller_order_id: uuid.UUID) -> bool:
    """Whether a message for the rider follows."""
    if not seller_can(member.role, SellerCapability.SEE_BUYER_CONTACT) or get_push_sender() is None:
        return False
    shipment_id = db.scalar(select(Shipment.id).where(Shipment.seller_order_id == seller_order_id))
    link = rider_links.newest(db, shipment_id) if shipment_id is not None else None
    if link is None or link.ended_at is not None:
        return False
    db.add(Outbox(topic=TOPIC, payload={"rider_link_id": str(link.id), "user_id": str(user.id)}))
    return True


def handle(db: Session, row: Outbox) -> None:
    """The worker's handler. What Telegram may have taken is not sent a second time."""
    link = db.get(RiderLink, uuid.UUID(str(row.payload["rider_link_id"])))
    user = db.get(User, uuid.UUID(str(row.payload["user_id"])))
    sender = get_push_sender()
    if link is None or user is None or sender is None:
        return
    if not rider_links.works(link, datetime.now(UTC)):
        return
    if user.telegram_id is None or user.status != UserStatus.ACTIVE:
        return
    seller_id, store, code = db.execute(
        select(SellerOrder.seller_id, Store.name, Order.code)
        .join(Shipment, Shipment.seller_order_id == SellerOrder.id)
        .join(Order, Order.id == SellerOrder.order_id)
        .join(Store, Store.seller_id == SellerOrder.seller_id)
        .where(Shipment.id == link.shipment_id)
    ).one()
    try:
        seller_membership(db, user.id, seller_id, SellerCapability.SEE_BUYER_CONTACT)
    except AppError:
        return
    try:
        sender.send(
            telegram_id=user.telegram_id, template=texts.RIDER_LINK_TEMPLATE,
            params={"store": store, "order_code": code, "link": rider_links.address(link)},
            language=user.language, idempotency_key=str(row.id),
        )  # fmt: skip
    except PushSendError as exc:
        if exc.status is PushStatus.FAILED and exc.code in RETRYABLE_PUSH_ERRORS:
            raise
        logger.info("link for the rider not sent", extra={"why": exc.code.value})
