"""MarkX staff write to both sides of an order, and both can answer (D-134).

One conversation for each shop's part of an order, which the buyer, the shop
and staff read alike; the pages say so. Staff begin it. It is open while the
part waits for staff: the buyer says they got an order that the shop calls
failed (`received`), or that they paid for a digital item that the shop does not
release (`paying`; D-135); there also for some days after staff ended the order,
so that both can answer. Afterwards it stays to be read.

A problem on a delivered order keeps its own messages (D.17). Nothing here
decides anything, moves money or changes a status. The caller holds the seller
order's lock.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable
from datetime import datetime
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from markx.core.brand import BRAND
from markx.core.errors import Conflict
from markx.orders import paying, received
from markx.orders.models import ActorType, OrderMessage, SellerOrder

# PROVISIONAL (P-134-5, D-134): what one side can write about one order.
#   The engineer's guess; THE FOUNDER MUST CONFIRM OR CHANGE IT BEFORE MARKX
#   GOES LIVE.
MESSAGES_PER_SIDE = 20


def open_now(now: datetime) -> Any:
    """Whether staff are looking at this part, so that it can be spoken about: a
    condition on `SellerOrder`."""
    return or_(
        received.waiting_for_staff(),
        paying.waiting_for_staff(),
        paying.ended_by_staff_lately(now),
    )


def waits(db: Session, seller_order: SellerOrder, now: datetime) -> bool:
    return bool(
        db.scalar(select(SellerOrder.id).where(SellerOrder.id == seller_order.id, open_now(now)))
    )


def _begun(db: Session, seller_order_id: uuid.UUID) -> bool:
    return bool(
        db.scalar(
            select(OrderMessage.id).where(OrderMessage.seller_order_id == seller_order_id).limit(1)
        )
    )


def write(
    db: Session,
    seller_order: SellerOrder,
    *,
    author: ActorType,
    user_id: uuid.UUID | None,
    body: str,
    idempotency_key: str | None,
    now: datetime,
    counted: bool = True,
) -> bool:
    """One message. False: the same one was there already, sent again after an
    answer that was lost (D-128). `counted`: not for the reason staff end an
    order with, which is always said."""
    if idempotency_key is not None and db.scalar(
        select(OrderMessage.id).where(
            OrderMessage.seller_order_id == seller_order.id,
            OrderMessage.author_type == author.value,
            OrderMessage.idempotency_key == idempotency_key,
        )
    ):
        return False
    if not waits(db, seller_order, now):
        raise Conflict(
            "order_talk_closed", f"{BRAND} staff are not looking at this order any more."
        )
    if author != ActorType.STAFF and not _begun(db, seller_order.id):
        raise Conflict("order_talk_not_begun", f"{BRAND} staff have not asked anything yet.")
    said = db.scalar(
        select(func.count())
        .select_from(OrderMessage)
        .where(
            OrderMessage.seller_order_id == seller_order.id,
            OrderMessage.author_type == author.value,
        )
    )
    if counted and int(said or 0) >= MESSAGES_PER_SIDE:
        raise Conflict(
            "order_talk_full", f"Too many messages about one order. Call {BRAND} support instead."
        )
    db.add(
        OrderMessage(
            seller_order_id=seller_order.id, author_type=author.value, author_user_id=user_id,
            body=body, idempotency_key=idempotency_key, created_at=now,
        )
    )  # fmt: skip
    db.flush()
    return True


def views(
    db: Session, parts: Iterable[SellerOrder], *, now: datetime
) -> dict[uuid.UUID, dict[str, Any]]:
    """The conversation about each part that has one, or that staff may begin.
    Authors by role, never by person."""
    ids = [part.id for part in parts]
    if not ids:
        return {}
    waiting = set(db.scalars(select(SellerOrder.id).where(SellerOrder.id.in_(ids), open_now(now))))
    out: dict[uuid.UUID, dict[str, Any]] = {
        part_id: {"open": True, "messages": []} for part_id in waiting
    }
    for message in db.scalars(
        select(OrderMessage)
        .where(OrderMessage.seller_order_id.in_(ids))
        .order_by(OrderMessage.created_at, OrderMessage.id)
    ):
        out.setdefault(message.seller_order_id, {"open": False, "messages": []})["messages"].append(
            {
                "author_type": message.author_type,
                "body": message.body,
                "created_at": message.created_at,
            }
        )
    return out
