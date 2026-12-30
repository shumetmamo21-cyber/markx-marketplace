"""What the buyer, the shop and staff do about an order that the shop says did
not reach its buyer (D-134). The rules are in `received` and `talk`; here each
act finds its order, locks it, and tells whom it concerns.

**Deciding.** Only staff who handle cases decide (PROVISIONAL P-134-8), never about a shop they belong to or an order
of their own (D-098), with a written reason, once.

* *Delivered.* It is written beside what the shop said, and the fee is charged
  as for every completed sale (`service.charge_fee_for`), a founding shop's free
  months included. An order that has ended stays as it ended, and is charged at
  once. One that is still open, on the road or after a failed delivery that the
  shop has not taken back, becomes delivered on the usual way: its buyer can
  still report a problem, and it completes, and is charged, when that time is
  over. A wrong decision is put right by taking the fee back (D-116).
* *Not delivered.* Nothing is charged and nothing changes.

**A digital order that was said to be paid** (D-135). The buyer paid the shop,
the shop does not release the item, and the buyer asked MarkX for help
(`paying`). Staff mark the report as looked at, write to both sides, and can end
the order with a reason, which is the last message of the conversation: both are
told and can answer it. Whether money was paid, staff cannot know, and MarkX never
holds it.

Nothing here records a payment, releases an item or moves anybody's money.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from markx.accounts.models import User
from markx.audit import service as audit
from markx.audit.service import Actor
from markx.core import ratelimit, settings_store
from markx.core.errors import Conflict, NotFound
from markx.delivery.models import ShipmentStatus
from markx.orders import paying, received, service, talk
from markx.orders.models import (
    ActorType,
    Order,
    ReceivedAnswer,
    ReceivedDecision,
    SellerOrder,
    SellerOrderStatus,
)
from markx.sellers.models import Seller, SellerMember

# What a guest's link takes in an hour, beside the limits of one order.
GUEST_ACTS_PER_HOUR = 30


def _now() -> datetime:
    return datetime.now(UTC)


def _part(
    db: Session, order: Order, seller_order_id: uuid.UUID, *, lock: bool = True
) -> SellerOrder:
    query = select(SellerOrder).where(
        SellerOrder.id == seller_order_id, SellerOrder.order_id == order.id
    )
    if lock:
        query = query.with_for_update(key_share=True).execution_options(populate_existing=True)
    part = db.scalar(query)
    if part is None:
        raise NotFound("order_not_found", "That order was not found.")
    return part


def buyers_part(
    db: Session, user: User, order_id: uuid.UUID, seller_order_id: uuid.UUID
) -> tuple[Order, SellerOrder]:
    """The signed-in buyer's own part, locked."""
    order = db.scalar(select(Order).where(Order.id == order_id, Order.buyer_user_id == user.id))
    if order is None:
        raise NotFound("order_not_found", "That order was not found.")
    return order, _part(db, order, seller_order_id)


def guests_part(
    db: Session, order_id: uuid.UUID, seller_order_id: uuid.UUID, *, expires: int, signature: str,
    lock: bool = True,
) -> tuple[Order, SellerOrder]:  # fmt: skip
    """A guest's part by the order's own link, locked unless it is only read. A signed-in buyer's link
    does nothing: they have their own page (D-109)."""
    order = service.open_tracking_link(db, order_id, expires=expires, signature=signature)
    if lock:
        ratelimit.hit(f"guest-order:{order.id}", GUEST_ACTS_PER_HOUR, timedelta(hours=1))
    if order.buyer_user_id is not None:
        raise NotFound("order_not_found", "That order was not found.")
    part = _part(db, order, seller_order_id, lock=lock)
    service.refuse_an_ended_link(db, order_id, signature)  # it may have ended meanwhile (D-174)
    return order, part


def say_whether_received(
    db: Session, order: Order, part: SellerOrder, *, got_it: bool, now: datetime | None = None
) -> None:
    """The buyer answers. Of a "yes" the shop hears at once: it may put right
    what it marked, or tell staff what happened."""
    if received.answer(db, part, got_it=got_it, now=now or _now()):
        service._notify_seller(db, part, order, "order.received_after_all_for_seller")


def buyer_writes(
    db: Session, order: Order, part: SellerOrder, user_id: uuid.UUID | None, *, body: str,
    idempotency_key: str | None, now: datetime | None = None,
) -> None:  # fmt: skip
    if talk.write(
        db, part, author=ActorType.BUYER, user_id=user_id, body=body,
        idempotency_key=idempotency_key, now=now or _now(),
    ):  # fmt: skip
        service._notify_seller(db, part, order, "order.talk_for_seller")


def seller_writes(
    db: Session, seller: Seller, member: SellerMember, seller_order_id: uuid.UUID, *, body: str,
    idempotency_key: str | None, now: datetime | None = None,
) -> None:  # fmt: skip
    part = service._own_seller_order(db, seller, member, seller_order_id)
    if talk.write(
        db, part, author=ActorType.SELLER, user_id=member.user_id, body=body,
        idempotency_key=idempotency_key, now=now or _now(),
    ):  # fmt: skip
        service._notify_buyer(db, part, service._parent(db, part), "order.talk")


def staff_write(
    db: Session, actor: Actor, seller_order_id: uuid.UUID, *, body: str,
    idempotency_key: str | None, now: datetime | None = None,
) -> SellerOrder:  # fmt: skip
    part = service._lock_seller_order(db, seller_order_id)
    service._refuse_staff_conflict(db, actor, part, "order.write_to_both")
    if talk.write(
        db, part, author=ActorType.STAFF, user_id=actor.user_id, body=body,
        idempotency_key=idempotency_key, now=now or _now(),
    ):  # fmt: skip
        audit.record_by(db, actor, "order.write_to_both", "seller_order", part.id)
        order = service._parent(db, part)
        service._notify_buyer(db, part, order, "order.talk")
        service._notify_seller(db, part, order, "order.talk_for_seller")
    return part


def look_at_report(
    db: Session, actor: Actor, seller_order_id: uuid.UUID, *, now: datetime | None = None
) -> SellerOrder:
    """Staff have looked at a buyer's report about a digital order (D-135): the
    buyer reads that they have, and it comes back to the list later."""
    assert actor.user_id is not None
    part = service._lock_seller_order(db, seller_order_id)
    service._refuse_staff_conflict(db, actor, part, "order.look_at_report")
    if paying.look_at(db, part, user_id=actor.user_id, now=now or _now()):
        audit.record_by(db, actor, "order.look_at_report", "seller_order", part.id)
    return part


def end_reported(
    db: Session, actor: Actor, seller_order_id: uuid.UUID, *, reason: str,
    now: datetime | None = None,
) -> SellerOrder:  # fmt: skip
    """Staff end a digital order whose buyer asked for help (D-135). The item is
    not released, no payment is recorded, and what is held for it is free."""
    part = service._lock_seller_order(db, seller_order_id)
    service._refuse_staff_conflict(db, actor, part, "order.end_reported")
    now = now or _now()
    paying.ended_by_staff(db, part, now=now)
    service._move(
        db, part, SellerOrderStatus.CANCELLED, actor_type=ActorType.STAFF,
        actor_user_id=actor.user_id, reason="ended_by_staff", now=now,
    )  # fmt: skip
    service._release_everything(
        db, [part.id], actor_type=ActorType.STAFF, actor_user_id=actor.user_id, now=now
    )
    talk.write(
        db, part, author=ActorType.STAFF, user_id=actor.user_id, body=reason,
        idempotency_key=None, now=now, counted=False,
    )  # fmt: skip
    audit.record_by(
        db, actor, "order.end_reported", "seller_order", part.id, after={"reason": reason}
    )
    order = service._parent(db, part)
    days = paying.ANSWER_AFTER_END.days
    service._notify_buyer(db, part, order, "order.ended_by_staff", days=days)
    service._notify_seller(db, part, order, "order.ended_by_staff_for_seller", days=days)
    return part


def handed_over_by_staff(
    db: Session, part: SellerOrder, actor_user_id: uuid.UUID | None, now: datetime, *, reason: str
) -> None:
    """The usual way of a part that is still open: on the road again if its
    delivery had failed, then delivered, with the buyer's usual time to report a
    problem. It completes, and is charged, when that time is over. `reason`: the buyer
    got it after all (D-134), or confirmed it by phone (D-183)."""
    shipment = service._shipment(db, part)
    by: dict[str, Any] = {"actor_type": ActorType.STAFF, "actor_user_id": actor_user_id}
    if part.status == SellerOrderStatus.DELIVERY_FAILED:
        service._move(db, part, SellerOrderStatus.OUT_FOR_DELIVERY, reason=reason, now=now, **by)
        service._track(db, shipment, ShipmentStatus.OUT_FOR_DELIVERY, **by)
    service._move(db, part, SellerOrderStatus.DELIVERED, reason=reason, now=now, **by)
    part.delivered_at = shipment.delivered_at = now
    part.problem_window_ends_at = now + timedelta(
        hours=settings_store.get_int(db, "orders.problem_window_hours")
    )
    service._track(db, shipment, ShipmentStatus.DELIVERED, **by)


def decide_received(
    db: Session, actor: Actor, seller_order_id: uuid.UUID, *, delivered: bool, reason: str,
    now: datetime | None = None,
) -> SellerOrder:  # fmt: skip
    """Staff decide whether an order that the shop calls failed was delivered."""
    part = service._lock_seller_order(db, seller_order_id)
    service._refuse_staff_conflict(db, actor, part, "order.decide_received")
    now = now or _now()
    question = received.latest(db, part.id)
    if (
        question is None
        or question.answer != ReceivedAnswer.YES
        or question.decision is not None
        or part.status not in received.UNDECIDED
    ):
        raise Conflict(
            "received_not_waiting", "This order is not waiting for a decision about its delivery."
        )
    question.decision = (
        ReceivedDecision.DELIVERED if delivered else ReceivedDecision.NOT_DELIVERED
    ).value
    question.decided_at = now
    question.decided_by_user_id = actor.user_id
    question.decision_reason = reason
    db.flush()
    said = part.status
    if delivered:
        if part.status in (SellerOrderStatus.DELIVERY_FAILED, SellerOrderStatus.OUT_FOR_DELIVERY):
            handed_over_by_staff(db, part, actor.user_id, now, reason="received_after_all")
        else:
            service.charge_fee_for(db, part, now=now)
    audit.record_by(
        db, actor, "order.decide_received", "seller_order", part.id,
        before={"status": said, "cause": question.cause},
        after={"decision": question.decision, "reason": reason, "fee_santim": part.commission_santim},
    )  # fmt: skip
    order = service._parent(db, part)
    which = "delivered" if delivered else "not_delivered"
    service._notify_buyer(db, part, order, f"order.decided_{which}")
    service._notify_seller(db, part, order, f"order.decided_{which}_for_seller")
    return part
