"""A store's performance in numbers (blueprint D.4, S-17, S-26, K.5; D-069).

"Performance is shown in numbers, not adjectives" (D.4). `figures` counts,
for one store and one period, what the performance page (S-17) and the
weekly message (S-26) show: the orders MarkX brought and what became of
them, how fast the store answered, delivery success, problems, reviews,
and the offers that need attention. Everything is the store's own business;
no buyer is named.

The weekly message: an hourly job finds the last complete week (Monday to
Sunday, Addis Ababa time), and for every trading store without a report for
it, stores the figures (one row per store and week, so a second run sends
nothing twice) and tells the store's members.

`summary` is what the seller centre opens with (D-124): the orders that wait
for the shop, this month's sales, and MarkX's fees and bills.
"""

from __future__ import annotations

import logging
import statistics
import uuid
from datetime import date, datetime, time, timedelta
from typing import Any

from sqlalchemy import and_, exists, func, or_, select, text, true
from sqlalchemy.orm import Session

from markx.accounts.permissions import SELLER_PERMISSIONS, SellerCapability, seller_can
from markx.billing import service as billing
from markx.core import settings_store
from markx.notifications import service as notifications
from markx.offers import reminders
from markx.offers import selectors as offer_selectors
from markx.orders.deadlines import ADDIS_ABABA
from markx.orders.models import (
    ActorType,
    Order,
    OrderStatusEvent,
    SellerOrder,
    SellerOrderStatus,
)
from markx.performance.models import SellerWeeklyReport
from markx.questions import service as questions
from markx.reviews.selectors import summary as rating_summary
from markx.sellers import opening
from markx.sellers.hours import next_morning
from markx.sellers.models import Seller, SellerMember, SellerStatus, Store
from markx.trust.models import (
    CaseStage,
    DisputeCase,
    DisputeMessage,
    Review,
    ReviewStatus,
    StaffWhy,
)

# A piece: the job goes on with the next one until every shop has its figures, and nobody else's
# message waits for all of them (D-193).
WEEKLY_BATCH = 50
# Accepted by the shop and not packed yet: the seller centre's "Orders to
# prepare" (PROVISIONAL P-124-3, D-124).
_TO_PREPARE = (SellerOrderStatus.CONFIRMED, SellerOrderStatus.PAID)


logger = logging.getLogger("markx.performance")


def _share(part: int, whole: int) -> float | None:
    return round(part / whole, 4) if whole else None


def figures(db: Session, seller_id: uuid.UUID, start: datetime, end: datetime) -> dict[str, Any]:
    """The store's numbers for [start, end)."""
    placed = list(
        db.execute(
            select(
                SellerOrder.status,
                SellerOrder.created_at,
                SellerOrder.confirmed_at,
                SellerOrder.answer_minutes,
            ).where(
                SellerOrder.seller_id == seller_id,
                SellerOrder.created_at >= start,
                SellerOrder.created_at < end,
            )
        ).all()
    )
    received = len(placed)
    # Who ended each cancelled one (D-086): the buyer, or the system because
    # the store did not fulfil it before its hold ran out (D-043). Counting
    # every cancellation as the buyer's blamed buyers for the store's delays.
    cancelled_by = dict(
        db.execute(
            select(OrderStatusEvent.actor_type, func.count())
            .join(SellerOrder, SellerOrder.id == OrderStatusEvent.seller_order_id)
            .where(
                SellerOrder.seller_id == seller_id,
                SellerOrder.created_at >= start,
                SellerOrder.created_at < end,
                OrderStatusEvent.to_status == SellerOrderStatus.CANCELLED,
            )
            .group_by(OrderStatusEvent.actor_type)
        ).all()
    )
    # Only the time in which the shop was open (D-171); the clock for one of before.
    answered = [
        (c - p).total_seconds() / 60 if open_time is None else open_time
        for _, p, c, open_time in placed
        if c is not None
    ]
    outcome = {s: sum(1 for status, *_ in placed if status == s) for s in SellerOrderStatus}
    moves = dict(
        db.execute(
            select(OrderStatusEvent.to_status, func.count())
            .join(SellerOrder, SellerOrder.id == OrderStatusEvent.seller_order_id)
            .where(
                SellerOrder.seller_id == seller_id,
                OrderStatusEvent.occurred_at >= start,
                OrderStatusEvent.occurred_at < end,
            )
            .group_by(OrderStatusEvent.to_status)
        ).all()
    )
    completed_value = db.scalar(
        select(
            func.coalesce(
                func.sum(SellerOrder.items_total_santim - SellerOrder.given_back_santim), 0
            )
        ).where(
            SellerOrder.seller_id == seller_id,
            SellerOrder.status == SellerOrderStatus.COMPLETED,
            SellerOrder.completed_at >= start,
            SellerOrder.completed_at < end,
        )
    )
    # What the shop gave back: all of it, or a part of what was completed, whether the two agreed or staff
    # decided (D-211). The value of completed orders is without that part already.
    given_back = db.scalar(
        select(func.coalesce(func.sum(SellerOrder.given_back_santim), 0)).where(
            SellerOrder.seller_id == seller_id,
            SellerOrder.given_back_santim > 0,
            exists().where(
                OrderStatusEvent.seller_order_id == SellerOrder.id,
                OrderStatusEvent.to_status == SellerOrder.status,
                OrderStatusEvent.to_status.in_(
                    [SellerOrderStatus.REFUNDED, SellerOrderStatus.COMPLETED]
                ),
                OrderStatusEvent.occurred_at >= start,
                OrderStatusEvent.occurred_at < end,
            ),
        )
    )
    settled = db.scalar(
        # Without MarkX's staff: shop and buyer agreed, and it happened (D-176).
        select(func.count())
        .select_from(DisputeCase)
        .join(SellerOrder, SellerOrder.id == DisputeCase.seller_order_id)
        .where(
            SellerOrder.seller_id == seller_id,
            DisputeCase.stage == CaseStage.DONE,
            DisputeCase.settled_by == "both",
            DisputeCase.resolved_at >= start,
            DisputeCase.resolved_at < end,
        )
    )
    delivered = int(moves.get(SellerOrderStatus.DELIVERED, 0))
    failed = int(moves.get(SellerOrderStatus.DELIVERY_FAILED, 0))
    new_reviews = db.execute(
        select(func.count(), func.avg(Review.seller_rating)).where(
            Review.seller_id == seller_id,
            Review.moderation_status == ReviewStatus.PUBLISHED,
            Review.created_at >= start,
            Review.created_at < end,
        )
    ).one()
    offers = offer_selectors.seller_dashboard(db, seller_id)
    rating = rating_summary(db, "seller", [seller_id])
    return {
        "from_time": start.isoformat(),
        "to_time": end.isoformat(),
        "orders_received": received,
        "orders_confirmed": len(answered),
        "orders_declined": outcome[SellerOrderStatus.DECLINED],
        "orders_unanswered": outcome[SellerOrderStatus.EXPIRED],
        "orders_cancelled_by_buyer": int(cancelled_by.get(ActorType.BUYER, 0)),
        "orders_cancelled_unfulfilled": int(cancelled_by.get(ActorType.SYSTEM, 0)),
        "confirmation_share": _share(len(answered), received),
        "median_minutes_to_confirm": round(statistics.median(answered), 1) if answered else None,
        "delivered": delivered,
        "delivery_failed": failed,
        "delivery_success_share": _share(delivered, delivered + failed),
        "completed": int(moves.get(SellerOrderStatus.COMPLETED, 0)),
        "completed_value_santim": int(completed_value or 0),
        "problems_reported": int(moves.get(SellerOrderStatus.DISPUTED, 0)),
        "refunded": int(moves.get(SellerOrderStatus.REFUNDED, 0)),
        "given_back_santim": int(given_back or 0),
        "problems_settled": int(settled or 0),
        "new_reviews": int(new_reviews[0] or 0),
        "new_reviews_average": round(float(new_reviews[1]), 2) if new_reviews[1] else None,
        "rating_count": rating["count"],
        "rating_average": rating["average"],
        "active_offers": offers["active_offers"],
        "prices_to_confirm": offers["prices_to_confirm"],
        "low_stock_offers": offers["low_stock_offers"],
    }


# -- the seller centre's first lines (D-124) ----------------------------------------------


def _problems_to_answer(db: Session, seller_id: uuid.UUID) -> tuple[int, dict[str, Any] | None]:
    """The buyers' problems that wait for this shop: for its answer, for what was
    settled, or for a word after somebody else's (PROVISIONAL P-124-7, D-124, D-176).
    How many, and the one that was reported first."""
    last = (
        select(DisputeMessage.author_type, DisputeMessage.created_at)
        .where(DisputeMessage.case_id == DisputeCase.id)
        .order_by(DisputeMessage.created_at.desc(), DisputeMessage.id.desc())
        .limit(1)
        .lateral()
    )
    # What it offered, or that it does not agree, and "I have done it" are words of the shop too.
    shop_did = func.greatest(DisputeCase.offered_at, DisputeCase.said_done_at)
    first = db.execute(
        select(SellerOrder.id, Order.code, func.count().over().label("waiting"))
        .join(Order, Order.id == SellerOrder.order_id)
        .join(DisputeCase, DisputeCase.seller_order_id == SellerOrder.id)
        .outerjoin(last, true())
        .where(
            SellerOrder.seller_id == seller_id,
            or_(
                # Goods that came back are off its count until it has looked at them.
                and_(
                    DisputeCase.stage == CaseStage.DONE,
                    DisputeCase.goods_back,
                    DisputeCase.goods_good_at.is_(None),
                ),
                # Its answer is not there yet, or what was settled is not done (D-176).
                DisputeCase.stage.in_((CaseStage.SHOP, CaseStage.DOING)),
                # Late: it can still do it, and should.
                and_(
                    DisputeCase.stage == CaseStage.STAFF,
                    DisputeCase.staff_why == StaffWhy.NOT_DONE,
                ),
                # Before anybody has answered, the buyer's report is the last word.
                and_(
                    DisputeCase.stage != CaseStage.DONE,
                    shop_did.is_(None),
                    func.coalesce(last.c.author_type, ActorType.BUYER.value)
                    != ActorType.SELLER.value,
                ),
                and_(
                    DisputeCase.stage != CaseStage.DONE,
                    last.c.author_type != ActorType.SELLER.value,
                    last.c.created_at > shop_did,
                ),
            ),
        )
        .order_by(DisputeCase.created_at, DisputeCase.id)
        .limit(1)
    ).one_or_none()
    if first is None:
        return 0, None
    return int(first.waiting), {"seller_order_id": first.id, "order_code": first.code}


def summary(db: Session, seller: Seller, role: str, now: datetime) -> dict[str, Any]:
    """Each part only for a role that may see it on its own page too (C.3);
    for any other it is None, and the page leaves it out. The month is the
    bills': Addis Ababa time. This month's sales are the items of the orders
    completed in it, without delivery (PROVISIONAL P-124-4). Money given back
    after that takes back MarkX's fee, not the sale (D-116): a completed order
    stays completed (G.6)."""
    month = billing.month_of(now)
    out: dict[str, Any] = {
        "month": month,
        "orders_paused_since": seller.bill_paused_at,
        "opening": opening.openings(db, [seller.id], now)[seller.id],
        "away_by": seller.away_by,
        "questions_waiting": None,
        "orders": None,
        "sales": None,
        "fees": None,
        "prices": None,
    }
    if seller_can(role, SellerCapability.MANAGE_OFFERS):
        # D-139: what the messages say, from the first warning on.
        prices = reminders.where_it_stands(db, seller.id, now)
        out["prices"] = prices.params() if prices.template is not None else None
    if seller_can(role, SellerCapability.HANDLE_ORDERS):
        out["questions_waiting"] = questions.waiting_count(db, seller.id)
        waiting = dict(
            db.execute(
                select(SellerOrder.status, func.count())
                .where(
                    SellerOrder.seller_id == seller.id,
                    SellerOrder.status.in_([SellerOrderStatus.PLACED, *_TO_PREPARE]),
                )
                .group_by(SellerOrder.status)
            ).all()
        )
        # Of the new orders the one whose time runs out first: after it that
        # order is lost.
        first = db.execute(
            select(SellerOrder.id, Order.code, SellerOrder.response_deadline)
            .join(Order, Order.id == SellerOrder.order_id)
            .where(
                SellerOrder.seller_id == seller.id,
                SellerOrder.status == SellerOrderStatus.PLACED,
            )
            .order_by(SellerOrder.response_deadline, SellerOrder.id)
            .limit(1)
        ).one_or_none()
        problems, problem_first = _problems_to_answer(db, seller.id)
        out["orders"] = {
            "problems": problems,
            "problem_first": problem_first,
            "new": waiting.get(SellerOrderStatus.PLACED, 0),
            "answer_first": None
            if first is None
            else {
                "seller_order_id": first.id,
                "order_code": first.code,
                "answer_by": first.response_deadline,
            },
            "to_prepare": sum(waiting.get(status, 0) for status in _TO_PREPARE),
        }
    if seller_can(role, SellerCapability.SEE_PERFORMANCE):
        start, end = billing.month_bounds(month)
        completed, value = db.execute(
            select(
                func.count(),
                func.coalesce(
                    func.sum(SellerOrder.items_total_santim - SellerOrder.given_back_santim), 0
                ),
            ).where(
                SellerOrder.seller_id == seller.id,
                SellerOrder.status == SellerOrderStatus.COMPLETED,
                SellerOrder.completed_at >= start,
                SellerOrder.completed_at < end,
            )
        ).one()
        out["sales"] = {"completed": int(completed), "value_santim": int(value)}
    if seller_can(role, SellerCapability.SEE_STATEMENTS):
        bills, owed, due_at = billing.to_pay(db, seller.id)
        out["fees"] = {
            "month_santim": billing.fees_of_month(db, seller.id, month),
            "bills_to_pay": bills,
            "to_pay_santim": owed,
            "said_paid": billing.said_paid(db, seller.id),
            "due_at": due_at,
            "time_given_until": billing.time_given_until(db, seller.id, due_at),
            "founding_free_until": billing.founding_free_until(db, seller.id),
        }
    return out


# -- the weekly message (S-26) ------------------------------------------------------------


def last_complete_week(now: datetime) -> date:
    """The Monday that starts the last whole week before `now`, Addis time."""
    today = now.astimezone(ADDIS_ABABA).date()
    this_monday = today - timedelta(days=today.weekday())
    return this_monday - timedelta(days=7)


def week_bounds(week_start: date) -> tuple[datetime, datetime]:
    start = datetime.combine(week_start, time.min, ADDIS_ABABA)
    return start, start + timedelta(days=7)


def send_weekly_reports(db: Session, now: datetime) -> int:
    """The scheduled `sellers.weekly_report` job: on Monday morning, and never at night (D-187).
    Returns how many it sent."""
    if next_morning(now) is not None or not settings_store.get_bool(
        db, "sellers.weekly_report_enabled"
    ):
        return 0
    week_start = last_complete_week(now)
    start, end = week_bounds(week_start)
    sent_already = select(SellerWeeklyReport.seller_id).where(
        SellerWeeklyReport.week_start == week_start
    )
    sellers = list(
        db.scalars(
            select(Seller.id)
            .where(
                Seller.status == SellerStatus.ACTIVE,
                Seller.created_at < end,
                Seller.id.not_in(sent_already),
            )
            .order_by(Seller.id)
            .limit(WEEKLY_BATCH)
        )
    )
    roles = [role.value for role in SELLER_PERMISSIONS[SellerCapability.SEE_PERFORMANCE]]
    sent = 0
    for seller_id in sellers:
        # Each store in its own savepoint (D-086, as D-060 does for orders):
        # one that fails is undone alone, logged and tried on the next run,
        # while every other store still gets its report.
        try:
            with db.begin_nested():
                _send_one(db, seller_id, week_start, start, end, roles)
                db.execute(text("set constraints all immediate"))
        except Exception:
            logger.exception(
                "a store's weekly report could not be made; it is tried again next run",
                extra={"seller_id": str(seller_id), "job": "sellers.weekly_report"},
            )
        else:
            sent += 1
        finally:
            db.execute(text("set constraints all deferred"))
    return sent


def _send_one(
    db: Session,
    seller_id: uuid.UUID,
    week_start: date,
    start: datetime,
    end: datetime,
    roles: list[str],
) -> None:
    numbers = figures(db, seller_id, start, end)
    report = SellerWeeklyReport(seller_id=seller_id, week_start=week_start, figures=numbers)
    db.add(report)
    db.flush()
    name = db.scalar(select(Store.name).where(Store.seller_id == seller_id))
    for user_id in db.scalars(
        select(SellerMember.user_id)
        .where(
            SellerMember.seller_id == seller_id,
            SellerMember.is_active,
            SellerMember.role.in_(roles),
        )
        .order_by(SellerMember.created_at)
    ):
        notifications.notify(
            db, user_id, "seller.weekly_report",
            {
                "seller_id": str(seller_id), "report_id": str(report.id),
                "week_start": week_start.isoformat(),
                "orders_received": numbers["orders_received"],
                # D-102: the Telegram text (S-26) also says these two.
                "orders_confirmed": numbers["orders_confirmed"],
                "prices_to_confirm": numbers["prices_to_confirm"],
                "completed": numbers["completed"],
                "completed_value_santim": numbers["completed_value_santim"],
                "shop_name": name,  # on the email alone, for somebody who has two (D-184)
            },
        )  # fmt: skip


def weekly_reports(db: Session, seller_id: uuid.UUID, *, limit: int) -> list[SellerWeeklyReport]:
    return list(
        db.scalars(
            select(SellerWeeklyReport)
            .where(SellerWeeklyReport.seller_id == seller_id)
            .order_by(SellerWeeklyReport.week_start.desc())
            .limit(limit)
        )
    )
