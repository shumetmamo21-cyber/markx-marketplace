"""Writing down what came in for MarkX's staff (D-146), and what happens with an order (D-165).

Called in the transaction of the change itself, by the services of shops and orders: so
what is rolled back tells nobody. Who is told, when and how is `ops/staff_news.py`'s.
"""

from __future__ import annotations

import uuid

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from markx.core import settings_store
from markx.ops.models import StaffEvent, StaffEventKind
from markx.orders.models import SellerOrder, SellerOrderStatus

# Told until the first goal is reached (the founder's words of 26 December 2026); afterwards only
# what needs somebody is: a shop that does not answer, and a delivery that did not work.
UNTIL_THE_GOAL = frozenset(
    {
        StaffEventKind.ORDER_CAME,
        StaffEventKind.ORDER_DECLINED,
        StaffEventKind.ORDER_EXPIRED,
        StaffEventKind.ORDER_DONE,
        StaffEventKind.ORDER_PROBLEM,
    }
)
_DONE = (SellerOrderStatus.DELIVERED, SellerOrderStatus.COMPLETED)
# Two orders that are done at the same moment take their numbers one after the other.
_NUMBERING = 1_650_050


def note(
    db: Session, kind: StaffEventKind, *, seller_id: uuid.UUID,
    seller_order_id: uuid.UUID | None = None,
) -> None:  # fmt: skip
    db.add(StaffEvent(kind=kind.value, seller_id=seller_id, seller_order_id=seller_order_id))


def order_news_on(db: Session) -> bool:
    return settings_store.get_bool(db, "staff.order_news")


def _highest_number(db: Session) -> int:
    return int(db.scalar(select(func.max(StaffEvent.number)).where(StaffEvent.number > 0)) or 0)


def note_order(db: Session, kind: StaffEventKind, part: SellerOrder) -> None:
    """What happened with a shop's part of an order. While the founder has it switched off nothing
    is written, so that nothing old is told when it is switched on again.

    An order that is delivered and paid gets its number; one of several shops counts once, with the
    first of them. A number is never given twice, and the goal stays reached once it is told, although
    an order that is counted may still be given back or have a problem afterwards."""
    from markx.admin import goals  # it reads the shops and products too

    if not order_news_on(db):
        return
    goal = goals.ORDERS_DELIVERED_AND_PAID
    done = goals.orders_delivered_and_paid()
    number = None
    if kind == StaffEventKind.ORDER_DONE:
        db.flush()
        if part.paid_at is None or part.status not in _DONE:
            return  # an open problem comes first
        db.execute(select(func.pg_advisory_xact_lock(_NUMBERING)))
        of_this_order = SellerOrder.order_id == part.order_id
        told = select(StaffEvent.id).join(SellerOrder, SellerOrder.id == StaffEvent.seller_order_id)
        if db.scalar(told.where(StaffEvent.kind == kind, of_this_order).limit(1)) or db.scalar(
            done.where(of_this_order, SellerOrder.id != part.id).limit(1)
        ):
            return
    if kind in UNTIL_THE_GOAL:
        highest = _highest_number(db)
        if highest >= goal:
            return
        # No more than the goal are counted, however many there are one day.
        have = int(
            db.scalar(select(func.count()).select_from(done.limit(goal + 1).subquery())) or 0
        )
        if kind == StaffEventKind.ORDER_DONE:
            number = max(have, highest + 1)
        if (number or have + 1) > goal:
            return
    db.add(
        StaffEvent(
            kind=kind.value, seller_id=part.seller_id, seller_order_id=part.id, number=number
        )
    )
