""" "Did you get this order?" (D-134; the audit's M5).

A shop marks an accepted order as failed or returned, or nobody marks it and
it ends by itself after the fulfilment days. Then no fee is charged, because
nothing was sold. Mostly that is so. So the message that the buyer gets also
asks whether they got the order, and the order's page has two buttons for the
answer.

* "No" ends the question.
* "Yes" brings the order into the staff's list, with what both sides say; staff
  can write to both (`talk`), and decide (`aftercare.decide_received`).
* The buyer can answer, and correct the answer, for `ANSWER_WITHIN`
  (PROVISIONAL P-134-3); a guest on the order's own link.
* An attempt at a delivery is asked about once: a parcel that failed and then
  went back to the shop is one attempt, one sent out again is another.
* A parcel that the shop sent out and never spoke of again does not end by itself
  (D-099). Its buyer is asked once its time on the road is over
  (`service.ask_about_the_road`).
* A "yes" stays with staff whatever the shop does next, until they decide or the
  buyer hands over the code: sending it "out again" does not take it away.

What the shop said is never changed by an answer or by a decision. The
question's row is guarded by its seller order's lock, like everything about
the part.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import and_, exists, func, or_, select
from sqlalchemy.orm import Session, aliased

from markx.core.errors import Conflict
from markx.orders.models import (
    OrderStatusEvent,
    ReceivedAnswer,
    ReceivedCause,
    ReceivedDecision,
    ReceivedQuestion,
    SellerOrder,
    SellerOrderStatus,
)

# PROVISIONAL (P-134-3, D-134).
#   Named by the founder as provisional; THE FOUNDER MUST CONFIRM OR CHANGE IT
#   BEFORE MARKX GOES LIVE.
ANSWER_WITHIN = timedelta(days=7)
# While the shop says that the order did not reach the buyer.
NOT_SOLD = (
    SellerOrderStatus.DELIVERY_FAILED,
    SellerOrderStatus.RETURNED,
    SellerOrderStatus.CANCELLED,
)
# Where a "yes" that nobody has decided still waits.
UNDECIDED = (*NOT_SOLD, SellerOrderStatus.OUT_FOR_DELIVERY)


def _stands(question: ReceivedQuestion, status: str) -> bool:
    """Whether the question is still about how the part stands now. One that was
    not answered with "yes" falls away when the part goes out again, but for the
    one about its time on the road."""
    return status in NOT_SOLD or (
        status == SellerOrderStatus.OUT_FOR_DELIVERY
        and (question.answer == ReceivedAnswer.YES or question.cause == ReceivedCause.ON_THE_ROAD)
    )


def latest(db: Session, seller_order_id: uuid.UUID) -> ReceivedQuestion | None:
    return db.scalar(
        select(ReceivedQuestion)
        .where(ReceivedQuestion.seller_order_id == seller_order_id)
        .order_by(ReceivedQuestion.number.desc())
        .limit(1)
    )


def ask(
    db: Session, seller_order: SellerOrder, cause: ReceivedCause, *, now: datetime,
    by_rider: bool = False,
) -> None:  # fmt: skip
    """The caller holds the seller order's lock and tells the buyer. `by_rider`: the rider said
    that it did not work, on the page of the link, and not the shop (D-164)."""
    said_by = None if cause != ReceivedCause.FAILED else "rider" if by_rider else "seller"
    before = latest(db, seller_order.id)
    if before is not None:
        if before.answer == ReceivedAnswer.YES and before.decision is None:
            return  # staff look at it already
        sent_out = db.scalar(
            select(func.max(OrderStatusEvent.occurred_at)).where(
                OrderStatusEvent.seller_order_id == seller_order.id,
                OrderStatusEvent.to_status == SellerOrderStatus.OUT_FOR_DELIVERY,
            )
        )
        if sent_out is None or before.asked_at >= sent_out:
            if cause == ReceivedCause.ON_THE_ROAD:
                return  # asked about it already
            # The same attempt: what was answered stands, and whoever has not
            # answered has the whole time again, because they are told again.
            # But "no" said while it was on its way may have meant "not yet".
            if (before.cause, before.answer) == (ReceivedCause.ON_THE_ROAD, ReceivedAnswer.NO):
                _add(db, seller_order, before.number + 1, cause, now, said_by)
            elif before.answer is None:
                before.cause = cause.value
                before.said_by = said_by
                before.asked_at = now
                before.answer_until = now + ANSWER_WITHIN
                db.flush()
            return
    _add(db, seller_order, 1 if before is None else before.number + 1, cause, now, said_by)


def _add(
    db: Session, seller_order: SellerOrder, number: int, cause: ReceivedCause, now: datetime,
    said_by: str | None,
) -> None:  # fmt: skip
    db.add(
        ReceivedQuestion(
            seller_order_id=seller_order.id,
            number=number,
            cause=cause.value,
            said_by=said_by,
            asked_at=now,
            answer_until=now + ANSWER_WITHIN,
        )
    )
    db.flush()


def may_answer(question: ReceivedQuestion, status: str, now: datetime) -> bool:
    """Whether the buyer can still say if they got it, also once the goods are back in the shop."""
    return question.decision is None and _stands(question, status) and now < question.answer_until


def answer(db: Session, seller_order: SellerOrder, *, got_it: bool, now: datetime) -> bool:
    """The buyer's word. Returns whether the shop is to be told: of the first
    "yes", and not again when it was corrected in between."""
    question = latest(db, seller_order.id)
    if question is None or not may_answer(question, seller_order.status, now):
        raise Conflict(
            "received_question_closed", "This question cannot be answered here any more."
        )
    said = ReceivedAnswer.YES if got_it else ReceivedAnswer.NO
    if question.answer == said:
        return False
    question.answer = said.value
    question.answered_at = now
    tell = got_it and question.shop_told_at is None
    if tell:
        question.shop_told_at = now
    db.flush()
    return tell


def waiting_for_staff() -> Any:
    """The buyer says they got it, the shop says otherwise, and staff have not
    decided: a condition on `SellerOrder`."""
    question, newer = aliased(ReceivedQuestion), aliased(ReceivedQuestion)
    return and_(
        SellerOrder.status.in_(UNDECIDED),
        exists().where(
            question.seller_order_id == SellerOrder.id,
            question.answer == ReceivedAnswer.YES,
            question.decision.is_(None),
            ~exists().where(
                newer.seller_order_id == question.seller_order_id, newer.number > question.number
            ),
        ),
    )


def decided_delivered(seller_order_id: Any = SellerOrder.id) -> Any:
    """Staff decided that it was delivered, whatever the shop had said."""
    question = aliased(ReceivedQuestion)
    return exists().where(
        question.seller_order_id == seller_order_id,
        question.decision == ReceivedDecision.DELIVERED,
    )


def views(
    db: Session, parts: Iterable[SellerOrder], *, now: datetime
) -> dict[uuid.UUID, dict[str, Any]]:
    """The last question about each part, as both sides and staff read it."""
    by_id = {part.id: part for part in parts}
    if not by_id:
        return {}
    newest = (
        select(ReceivedQuestion.seller_order_id, func.max(ReceivedQuestion.number).label("number"))
        .where(ReceivedQuestion.seller_order_id.in_(list(by_id)))
        .group_by(ReceivedQuestion.seller_order_id)
        .subquery()
    )
    out = {}
    for question in db.scalars(
        select(ReceivedQuestion).join(
            newest,
            and_(
                newest.c.seller_order_id == ReceivedQuestion.seller_order_id,
                newest.c.number == ReceivedQuestion.number,
            ),
        )
    ):
        status = by_id[question.seller_order_id].status
        if question.decision is None and not _stands(question, status):
            continue  # it was brought after all: the question is settled
        out[question.seller_order_id] = {
            "cause": question.cause,
            "asked_at": question.asked_at,
            "answer_until": question.answer_until,
            "can_answer": may_answer(question, status, now),
            "answer": question.answer,
            "answered_at": question.answered_at,
            "waits_for_staff": question.answer == ReceivedAnswer.YES and question.decision is None,
            "decision": question.decision,
            "decision_reason": question.decision_reason,
            "decided_at": question.decided_at,
            "by_rider": question.said_by == "rider",
        }
    return out


# -- accepted orders that ended without a sale (D-134) ----------------------------------------

# The founder's: the last 30 days.
WITHOUT_SALE_DAYS = 30
_ENDED = (
    SellerOrderStatus.EXPIRED,
    SellerOrderStatus.CANCELLED,
    SellerOrderStatus.RETURNED,
    SellerOrderStatus.REFUNDED,
)


@dataclass(frozen=True, slots=True)
class WithoutSale:
    """Of the orders accepted in the period: how many there are, how many ended
    without a sale, and of these how many the shop marked as returned and how
    many nobody marked."""

    accepted: int = 0
    without_sale: int = 0
    returned: int = 0
    not_marked: int = 0

    @property
    def share(self) -> float | None:
        return round(self.without_sale / self.accepted, 4) if self.accepted else None


def without_sale(db: Session, now: datetime) -> tuple[dict[uuid.UUID, WithoutSale], WithoutSale]:
    """For each shop that accepted an order in the last 30 days, and for all of
    them together. An order that staff decided was delivered is a sale."""
    ended = and_(
        SellerOrder.status.in_(_ENDED),
        or_(SellerOrder.status == SellerOrderStatus.REFUNDED, ~decided_delivered()),
    )
    rows = db.execute(
        select(
            SellerOrder.seller_id,
            func.count(),
            func.count().filter(ended),
            func.count().filter(and_(ended, SellerOrder.status == SellerOrderStatus.RETURNED)),
            func.count().filter(
                and_(ended, SellerOrder.closed_reason == "fulfilment_hold_expired")
            ),
        )
        .where(
            SellerOrder.confirmed_at >= now - timedelta(days=WITHOUT_SALE_DAYS),
            SellerOrder.confirmed_at <= now,
        )
        .group_by(SellerOrder.seller_id)
    ).all()
    shops = {seller_id: WithoutSale(*map(int, counts)) for seller_id, *counts in rows}
    every = WithoutSale(
        *(
            sum(getattr(shop, field) for shop in shops.values())
            for field in ("accepted", "without_sale", "returned", "not_marked")
        )
    )
    return shops, every
