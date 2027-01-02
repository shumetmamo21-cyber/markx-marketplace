"""The list of orders at the top of the staff's orders desk (D-165).

A line for each shop's part of an order: which order, when, which shop, how many pieces, how much,
and where it stands since when. Nothing about the buyer: who it is and where the goods go stands on
the order's own page, whose reading is written down (D-133).

**What needs somebody,** the most urgent first (`REASONS`): the shop has not answered and its time
is nearly over; the delivery did not work; on its way for too long; accepted, and not sent for a
day; packed, and not picked up for three days (D-184); handed over, and no payment written down for a
day. Where MarkX has a limit for one of these it
is that limit (D-092, D-099). `ops/waiting.py` counts the same for "Today" and the morning message.

When the buyer has said that they got it, not the shop but staff have to act: they decide
(D-134), and the line says so (D-169).

A digital order is none of the last two: its payment comes first, and releases it (D-115). One that
is packed for its buyer to collect waits for the buyer first, and after some days for somebody who
asks. A shop that is closed cannot write down a
payment any more.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

from sqlalchemy import ColumnElement, and_, case, func, or_, select, text
from sqlalchemy.orm import Session

from markx.core import settings_store
from markx.delivery.models import DeliveryMode, Shipment
from markx.orders.amounts import how_much
from markx.orders.deadlines import ADDIS_ABABA
from markx.orders.models import NOT_DONE, Order, SellerOrder, SellerOrderStatus
from markx.orders.received import waiting_for_staff
from markx.orders.stalled import entered_current_status, stalled_on_the_road
from markx.sellers import opening
from markx.sellers.models import Seller, SellerStatus, Store

# `dear_delivery`: its delivery costs more than its goods (D-180, PROVISIONAL P-180-3). The 3% is on
# the goods, so staff look whether a shop hides its price there.
Show = Literal["needs", "on_the_way", "all", "dear_delivery"]
REASONS = ("unanswered", "failed", "on_the_road", "not_sent", "not_picked_up", "not_paid")
# So many of those that need somebody stand on the page at most; the number says how many more.
NEEDS_AT_MOST = 100


def _conditions(db: Session, now: datetime) -> dict[str, ColumnElement[bool]]:
    """Each reason as a condition on `SellerOrder` joined to its `Shipment` and `Seller`."""

    def setting(key: str) -> int:
        return settings_store.get_int(db, key)

    S = SellerOrderStatus
    nearly = now + timedelta(minutes=setting("orders.response_reminder_minutes"))
    # Without the days on which the shop was closed (D-171).
    unsent = opening.hours_ago(
        db, now, setting("orders.not_sent_after_hours"), SellerOrder.seller_id
    )
    unpaid = opening.hours_ago(
        db, now, setting("orders.not_paid_after_hours"), SellerOrder.seller_id
    )
    waited = opening.hours_ago(
        db, now, 24 * setting("orders.waits_at_shop_days"), SellerOrder.seller_id
    )
    today = now.astimezone(ADDIS_ABABA).date()
    collected = Shipment.mode == DeliveryMode.SHOP_COLLECTION
    return {
        "unanswered": and_(
            # Also when its time is over and the worker has not ended it yet.
            SellerOrder.status == S.PLACED,
            SellerOrder.response_deadline <= nearly,
        ),
        "failed": SellerOrder.status == S.DELIVERY_FAILED,
        "on_the_road": stalled_on_the_road(db, now),
        "not_sent": and_(
            or_(
                SellerOrder.status.in_((S.CONFIRMED, S.PAID)),
                and_(SellerOrder.status == S.READY, ~collected),
            ),
            Shipment.mode != DeliveryMode.DIGITAL,
            SellerOrder.confirmed_at <= unsent,
            # Made to order: not before the day that the shop has named is over (D-114).
            or_(SellerOrder.ready_by.is_(None), SellerOrder.ready_by < today),
        ),
        "not_picked_up": and_(
            SellerOrder.status == S.READY, collected, SellerOrder.ready_at <= waited
        ),
        "not_paid": and_(
            SellerOrder.status.in_((S.DELIVERED, S.COMPLETED)),
            SellerOrder.paid_at.is_(None),
            SellerOrder.delivered_at <= unpaid,
            Seller.status != SellerStatus.CLOSED,
        ),
    }


def _some_need(conditions: dict[str, ColumnElement[bool]]) -> ColumnElement[bool]:
    """Any of them. Each is about an order that is not done, which PostgreSQL finds by an index
    instead of going through all that ever were (D-193)."""
    return and_(text(f"({NOT_DONE})"), or_(*conditions.values()))


def _reason(conditions: dict[str, ColumnElement[bool]]) -> Any:
    return case(*[(conditions[one], one) for one in REASONS], else_=None)


def _waits_since(reason: Any) -> Any:
    """Since when it waits for somebody: since the handover for a payment, otherwise since the
    order came to where it stands."""
    return case((reason == "not_paid", SellerOrder.delivered_at), else_=entered_current_status())


def how_many_need_somebody(db: Session, now: datetime) -> tuple[int, datetime | None]:
    """How many, and since when the oldest does."""
    conditions = _conditions(db, now)
    count, since = db.execute(
        select(func.count(), func.min(_waits_since(_reason(conditions))))
        .select_from(SellerOrder)
        .join(Shipment, Shipment.seller_order_id == SellerOrder.id)
        .join(Seller, Seller.id == SellerOrder.seller_id)
        .where(_some_need(conditions))
    ).one()
    return int(count or 0), since


def orders(
    db: Session, *, show: Show, before: uuid.UUID | None, limit: int, now: datetime | None = None
) -> dict[str, Any]:
    now = now or datetime.now(UTC)
    conditions = _conditions(db, now)
    reason = _reason(conditions)
    waits_since = _waits_since(reason)
    query = (
        select(
            SellerOrder, Order.code, Store.name, Seller.contact_phone, Shipment.mode,
            entered_current_status().label("since"),
            reason.label("reason"), waits_since.label("waits_since"),
            waiting_for_staff().label("buyer_got_it"),
        )
        .join(Order, Order.id == SellerOrder.order_id)
        .join(Shipment, Shipment.seller_order_id == SellerOrder.id)
        .join(Seller, Seller.id == SellerOrder.seller_id)
        .join(Store, Store.seller_id == Seller.id)
    )  # fmt: skip
    if show == "needs":
        rank = case(*[(reason == one, at) for at, one in enumerate(REASONS)])
        # Whose time ends first; then whoever has waited longest.
        query = query.where(_some_need(conditions)).order_by(
            rank,
            case((reason == "unanswered", SellerOrder.response_deadline)).asc(),
            waits_since.asc(),
            SellerOrder.id,
        )
        limit = NEEDS_AT_MOST
    else:
        # Keys are time-ordered (D-005): the last one of a page is where the next begins.
        query = query.order_by(SellerOrder.id.desc())
        if show == "on_the_way":
            query = query.where(SellerOrder.status == SellerOrderStatus.OUT_FOR_DELIVERY)
        elif show == "dear_delivery":
            query = query.where(SellerOrder.delivery_fee_santim > SellerOrder.items_total_santim)
        if before is not None:
            query = query.where(SellerOrder.id < before)
    rows = db.execute(query.limit(limit + 1)).all()
    much = how_much(db, [row.SellerOrder.id for row in rows])
    need, _ = how_many_need_somebody(db, now)
    return {
        "need_somebody": need,
        "more": len(rows) > limit,
        "orders": [
            {
                "seller_order_id": row.SellerOrder.id,
                "order_code": row.code,
                "placed_at": row.SellerOrder.created_at,
                "store_name": row.name,
                "shop_phone": row.contact_phone,
                "pieces": sum(many for many, _ in much.get(row.SellerOrder.id, [])),
                "amounts": [
                    {"quantity": many, "unit": unit}
                    for many, unit in much.get(row.SellerOrder.id, [])
                ],
                "total_santim": row.SellerOrder.total_santim,
                "delivery_fee_santim": row.SellerOrder.delivery_fee_santim,
                "status": row.SellerOrder.status,
                "delivery_method": row.mode,
                "since": row.since or row.SellerOrder.created_at,
                "reason": row.reason,
                "buyer_got_it": row.buyer_got_it and row.reason == "failed",
                "answer_until": row.SellerOrder.response_deadline
                if row.reason == "unanswered"
                else None,
                "handed_over_at": row.SellerOrder.delivered_at
                if row.reason == "not_paid"
                else None,
                "accepted_at": row.SellerOrder.confirmed_at if row.reason == "not_sent" else None,
            }
            for row in rows[:limit]
        ],
    }
