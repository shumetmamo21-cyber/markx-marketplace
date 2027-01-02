"""News of an order by email (D-166), to whoever no message in Telegram reaches: no Telegram
account connected, one that refuses MarkX's messages, or no way to Telegram at all.

`delivery` asks for it in the transaction that writes down that Telegram did not take the
message; `handle` sends it. So it is Telegram or email, never both.

* **Once at most.** The delivery of a notification on the channel `email` is moved to `sending`
  in the transaction that takes a place in the day's total, before the mail server is called. A
  worker that stops in the middle, or a mail server that may have taken it, ends as `unknown`,
  and nothing is sent again.
* **Only what is true and of use when it goes out** (`still_true`): a new order whose time to
  answer is over, or that somebody answered meanwhile, is not sent.
* **Only to a confirmed address** of an account that may still receive it (`recipient_may_receive`:
  in a shop, whoever may answer orders).
* **Few, and a shop's new order first** (`email.parts`). Once the part of the day's total is used
  up the message stands in MarkX alone, and "Operations" counts it (`not_sent_for_want_of_room`).
* A mail server that takes nothing now is tried again until the news is no longer true, or a day
  has passed.

What it says is in `order_email_texts`. No log and no error names an address.
"""

from __future__ import annotations

import logging
import re
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any

from sqlalchemy import exists, func, or_, select
from sqlalchemy.orm import Session, aliased

from markx.accounts.models import User, UserStatus
from markx.billing import service as billing
from markx.billing.models import (
    BillCarried,
    BillClaim,
    BillPayment,
    BillStatus,
    ClaimAnswer,
    SellerBill,
)
from markx.core import settings_store
from markx.core.config import get_config
from markx.core.db import session_scope
from markx.notifications import (
    application_texts,
    delivery,
    email,
    email_texts,
    reach,
    shop_texts,
    texts,
)
from markx.notifications import service as notifications
from markx.notifications.delivery import Reason
from markx.notifications.models import (
    FINAL_DELIVERY_STATUSES,
    DeliveryChannel,
    DeliveryStatus,
    EmailPurpose,
    EmailStatus,
    Notification,
    NotificationDelivery,
    Outbox,
)
from markx.notifications.order_email_texts import (
    ABSENCE,
    APPLICATIONS,
    ASKS_FOR_THE_BILL,
    BILLS,
    BY_EMAIL,
    NEW_ORDER,
    QUESTIONS,
    SHOP_DAYS,
    TOPIC,
    WHERE_TO_PAY,
)
from markx.notifications.question_texts import ASKED
from markx.orders import last_days, received, when_sent, whose_part
from markx.orders.models import (
    KeptChannel,
    KeptNewsStatus,
    KeptOrder,
    KeptOrderNews,
    PaymentClaim,
    SellerOrder,
    SellerOrderStatus,
)
from markx.orders.status import AWAITING_HANDOVER
from markx.sellers.hours import ADDIS_ABABA, next_morning
from markx.sellers.models import RestDay, ReviewState, Seller, SellerStatus, ShopRestDay
from markx.telegram_bot import products
from markx.trust.models import CaseStage, DisputeCase

logger = logging.getLogger("markx.notifications.order_email")

CHANNEL = DeliveryChannel.EMAIL
# PROVISIONAL (P-166-3): how long the worker keeps trying a mail server that takes nothing.
GIVE_UP = timedelta(hours=24)
# PROVISIONAL (P-166-6): news one person gets by email in 24 hours: a buyer of all their orders;
# somebody of a shop of one order, but for the new order itself and its reminder.
BUYER_A_DAY = 15
SHOP_AN_ORDER_A_DAY = 5
# PROVISIONAL (P-172-6): questions that somebody of a shop gets by email in 24 hours.
SHOP_QUESTIONS_A_DAY = 10
# And news of their own questions that a buyer gets, apart from that of orders.
BUYER_QUESTIONS_A_DAY = 10
# PROVISIONAL (P-184-4): the figures of a week go out by day alone, and wait so long for room.
WEEK_WAITS = timedelta(days=3)
WEEK_AGAIN = timedelta(hours=3)
PROVIDER = "smtp"


# -- whether it is still true ----------------------------------------------------------------

_S = SellerOrderStatus
# Where the part must stand for the news to be of use. A template that is not here is an answer
# or a decision: it stays true.
_WHILE: dict[str, frozenset[str]] = {
    NEW_ORDER: frozenset({_S.PLACED}),
    "order.approaching_response_deadline": frozenset({_S.PLACED}),
    "order.cancelled_by_buyer": frozenset({_S.CANCELLED}),
    # D-184: what ended, and what is said before it does.
    "order.expired_unanswered": frozenset({_S.EXPIRED}),
    "order.cancelled_not_fulfilled_for_seller": frozenset({_S.CANCELLED}),
    "order.not_sent_in_time_for_seller": frozenset({_S.CONFIRMED, _S.READY}),
    "order.pick_up_last_days_for_seller": frozenset({_S.READY}),
    "order.not_sent_in_time": frozenset({_S.CONFIRMED, _S.READY}),
    "order.pick_up_waits": frozenset({_S.READY}),
    "order.pick_up_last_days": frozenset({_S.READY}),
    "order.problem_reported_for_seller": frozenset({_S.DISPUTED}),
    "order.digital_problem_for_seller": frozenset({_S.CONFIRMED}),
    "order.digital_paid_for_seller": frozenset({_S.CONFIRMED}),
    "order.rider_handed_over_for_seller": frozenset({_S.DELIVERED}),
    "order.rider_did_not_deliver_for_seller": frozenset({_S.DELIVERY_FAILED}),
    # They ask to report a problem, and to hand the goods over and write the payment down (D-183).
    "order.confirmed_by_phone": frozenset({_S.DELIVERED}),
    "order.confirmed_by_phone_for_seller": frozenset({_S.DELIVERED}),
    "order.placed": frozenset({_S.PLACED}),
    "order.seller_confirmed": frozenset({_S.CONFIRMED, _S.READY}),
    "order.digital_confirmed": frozenset({_S.CONFIRMED}),
    "order.seller_declined": frozenset({_S.DECLINED}),
    "order.seller_did_not_answer": frozenset({_S.EXPIRED}),
    "order.ready_for_collection": frozenset({_S.READY}),
    "order.out_for_delivery": frozenset({_S.OUT_FOR_DELIVERY}),
    "order.sent_by_transport": frozenset({_S.OUT_FOR_DELIVERY}),
    "order.sent_to_another_town": frozenset({_S.OUT_FOR_DELIVERY}),
    "order.delivery_failed": frozenset({_S.DELIVERY_FAILED}),
    "order.delivery_failed_by_rider": frozenset({_S.DELIVERY_FAILED}),
    "order.returned": frozenset({_S.RETURNED}),
    "order.did_you_get_it": frozenset({_S.OUT_FOR_DELIVERY}),
    "order.cancelled_not_fulfilled": frozenset({_S.CANCELLED}),
    "order.digital_ended_nobody_paid": frozenset({_S.CANCELLED}),
    "order.digital_not_received": frozenset({_S.CONFIRMED}),
    "order.problem_seller_replied": frozenset({_S.DISPUTED}),
    "order.problem_buyer_added": frozenset({_S.DISPUTED}),
}
# The same for news that only Telegram brings, and may bring late (D-170). What is not named here
# has happened once and for all, and stays true.
_WHILE_IN_TELEGRAM: dict[str, frozenset[str]] = {
    "order.ready": frozenset({_S.READY}),
    "order.handover_code_reissued": AWAITING_HANDOVER,
    "order.next_best_offer": frozenset({_S.DECLINED, _S.EXPIRED}),
    # A digital order stays confirmed while its buyer waits for help.
    "order.problem_reported": frozenset({_S.DISPUTED, _S.CONFIRMED}),
}
# The steps by which a problem is settled (D-176): each is news while the problem stands there. How it
# ended stays true.
_AT_STAGE: dict[str, CaseStage] = {
    "order.problem_reminder_for_seller": CaseStage.SHOP,
    "order.problem_offer": CaseStage.BUYER,
    "order.problem_offer_again": CaseStage.BUYER,
    "order.problem_agreed_for_seller": CaseStage.DOING,
    "order.problem_decided": CaseStage.DOING,
    "order.problem_decided_for_seller": CaseStage.DOING,
    "order.problem_is_it_there": CaseStage.CHECK,
    "order.problem_is_it_there_again": CaseStage.CHECK,
    "order.problem_not_agreed": CaseStage.STAFF,
    "order.problem_with_staff": CaseStage.STAFF,
    "order.problem_with_staff_for_seller": CaseStage.STAFF,
    "order.problem_not_there_for_seller": CaseStage.STAFF,
}
TIME_TO_ANSWER = (NEW_ORDER, "order.approaching_response_deadline")


_SLUG = re.compile(r"[a-z0-9]+(-[a-z0-9]+)*")


def _uuid(value: Any) -> uuid.UUID | None:
    try:
        return uuid.UUID(str(value))
    except ValueError:
        return None


def still_true(db: Session, template: str, params: dict[str, Any], now: datetime) -> bool:
    """Whether the news of this order, or of this bill, still says how it stands."""
    if template in BILLS:
        return _bill_still(db, template, params, now)
    if template in ABSENCE:
        shop = db.get(Seller, _uuid(params.get("seller_id")), populate_existing=True)
        if shop is None:
            return False
        if template == "seller.away_unanswered":
            return shop.away_by == "markx"
        return shop.away_since is None
    if template in SHOP_DAYS:
        return _of_the_shop_still(db, template, params, now)
    if template in APPLICATIONS:
        return _still_decided(db, template, params)
    if template in QUESTIONS:
        from markx.questions import news

        return news.still_true(db, template, params)
    part_id = _uuid(params.get("seller_order_id"))
    statuses = _WHILE.get(template) or _WHILE_IN_TELEGRAM.get(template)
    if part_id is None:
        # The order as a whole, just placed: of use while no shop has answered.
        order_id = _uuid(params.get("order_id"))
        return order_id is not None and bool(
            db.scalar(
                select(
                    exists().where(
                        SellerOrder.order_id == order_id, SellerOrder.status.in_(statuses or ())
                    )
                )
            )
        )
    part = db.get(SellerOrder, part_id, populate_existing=True)
    if part is None or (statuses is not None and part.status not in statuses):
        return False
    if template in last_days.PICK_UP_REMINDERS | texts.WAITS_FOR_AN_ANSWER:
        return when_sent.as_it_is_now(db, template, params, now) is not None
    if template in _AT_STAGE:
        stage = select(DisputeCase.stage).where(DisputeCase.seller_order_id == part.id)
        return db.scalar(stage) == _AT_STAGE[template]
    if template in TIME_TO_ANSWER:
        return part.response_deadline > now
    if template == "order.rider_handed_over_for_seller":
        return part.paid_at is None  # it asks the shop to write the payment down
    if template == "order.did_you_get_it":
        question = received.latest(db, part.id)
        return question is not None and question.answer is None and now < question.answer_until
    said_paid = PaymentClaim.seller_order_id == part.id
    if template == "order.digital_confirmed":
        # "Now pay the shop": never to somebody who has said that they paid.
        return not db.scalar(select(exists().where(said_paid)))
    if template in ("order.digital_paid_for_seller", "order.digital_not_received"):
        # The shop still has to look; or it has looked, and the buyer has not answered since.
        waits = bool(db.scalar(select(exists().where(said_paid, PaymentClaim.answer.is_(None)))))
        return waits == (template == "order.digital_paid_for_seller")
    return True


def as_it_stands(db: Session, template: str, params: dict[str, Any]) -> str:
    """The words for a message that goes out now: "and your shop takes new orders again" is left out
    when another bill has stopped them since (D-187); and that they stay stopped, when they go on, or
    when what stops them is not what it was (D-189)."""
    how = next((one for one in _AND_THE_ORDERS if template.endswith(one)), None)
    if how is None:
        return template
    shop = db.get(Seller, _uuid(params.get("seller_id")), populate_existing=True)
    true = False
    if shop is not None and shop.status != SellerStatus.CLOSED:
        stopped = shop.bill_paused_at is not None
        true = stopped == (how != "_open_again")
        bill_id = _uuid(params.get("bill_id"))
        bill = db.get(SellerBill, bill_id, populate_existing=True) if bill_id is not None else None
        if true and stopped and bill is not None and template != "bill.more_time_still_stopped":
            true = billing.another_stops(db, bill) == (how == "_another_stops")
    return template if true else template.removesuffix(how)


# What a message about a bill says besides of the shop's new orders.
_AND_THE_ORDERS = ("_open_again", "_still_stopped", "_another_stops")


def _bill_still(db: Session, template: str, params: dict[str, Any], now: datetime) -> bool:
    """A bill that is paid, or whose payment staff look at, is not asked for (D-170, D-175)."""
    bill_id = _uuid(params.get("bill_id"))
    bill = db.get(SellerBill, bill_id, populate_existing=True) if bill_id is not None else None
    if bill is None:
        return False
    if template in ("bill.paid", "bill.paid_open_again", "bill.covered"):
        return bill.status == BillStatus.PAID
    shop = db.get(Seller, bill.seller_id, populate_existing=True)
    if shop is None:
        return False
    closed = shop.status == SellerStatus.CLOSED
    if template == "bill.resumed":
        return shop.bill_paused_at is None and not closed
    said = db.scalar(
        select(BillClaim)
        .where(BillClaim.bill_id == bill.id, BillClaim.replaced_at.is_(None))
        .order_by(BillClaim.id.desc())
        .limit(1)
    )
    if template == "bill.nothing":
        # And nothing has come since either.
        return (
            said is not None
            and said.answer == ClaimAnswer.NOTHING
            and not db.scalar(
                select(
                    or_(
                        *(
                            exists().where(
                                came.bill_id == bill.id, came.created_at > said.answered_at
                            )
                            for came in (BillPayment, BillCarried)
                        )
                    )
                )
            )
        )
    if bill.status == BillStatus.PAID:
        return False
    if template in ("bill.paused", "bill.paused_nothing_came"):
        return bill.paused_at is not None and not closed
    if template.startswith("bill.more_time"):
        return bill.more_time_at is not None and bill.more_time_at > now
    if template == "bill.unpaid_closed":
        return bill.paused_at is not None
    if template in ("bill.overdue", "bill.overdue_nothing_came", "bill.overdue_closed"):
        if closed != (template == "bill.overdue_closed"):
            return False  # it closed since: there is nothing to pause any more
        # Not once a part has moved the day to pay past the reminder.
        if bill.reminded_at is None or bill.pay_by is None or bill.pay_by > bill.reminded_at:
            return False
        return said is None or said.answered_at is not None
    return True


def _still_decided(db: Session, template: str, params: dict[str, Any]) -> bool:
    """D-207: how it stands with an application now: it may have been sent once more."""
    shop = db.get(Seller, _uuid(params.get("seller_id")), populate_existing=True)
    if shop is None:
        return False
    if template == application_texts.REJECTED:  # saying no closes the shop too
        return shop.review_state == ReviewState.REJECTED
    return shop.status != SellerStatus.CLOSED and shop.review_state == (
        ReviewState.APPROVED
        if template == application_texts.APPROVED
        else ReviewState.NEEDS_DOCUMENTS
    )


def _of_the_shop_still(db: Session, template: str, params: dict[str, Any], now: datetime) -> bool:
    """D-184: orders that came while it was closed still wait; the day of rest is still to come and
    holds for this shop; the figures of a week stay true."""
    shop_id = _uuid(params.get("seller_id"))
    if shop_id is None:
        return False
    if template in (shop_texts.STOPPED, shop_texts.GOES_ON):
        shop = db.get(Seller, shop_id, populate_existing=True)
        stopped = template == shop_texts.STOPPED
        return (
            shop is not None and shop.status != SellerStatus.CLOSED
            and (shop.bill_paused_at is not None) == stopped
        )  # fmt: skip
    if template == shop_texts.WAITED:
        return bool(
            db.scalar(
                select(
                    exists().where(
                        SellerOrder.seller_id == shop_id,
                        SellerOrder.status == SellerOrderStatus.PLACED,
                        SellerOrder.response_deadline > now,
                    )
                )
            )
        )
    if template == shop_texts.REST_DAY:
        try:
            day = date.fromisoformat(str(params.get("day")))
        except ValueError:
            return False
        rest = db.get(RestDay, day, populate_existing=True)
        says = db.get(ShopRestDay, (shop_id, day), populate_existing=True)
        return (
            rest is not None and rest.is_active and day >= now.astimezone(ADDIS_ABABA).date()
            and not (says is not None and says.is_open)
        )  # fmt: skip
    return True


def _nobody_answered(db: Session, notification: Notification) -> bool:
    """A new order, or the reminder, that never reached a shop which then never answered."""
    params: dict[str, Any] = notification.params or {}
    part_id = _uuid(params.get("seller_order_id"))
    part = db.get(SellerOrder, part_id) if part_id is not None else None
    return (
        notification.template in TIME_TO_ANSWER
        and part is not None
        and part.status in (SellerOrderStatus.PLACED, SellerOrderStatus.EXPIRED)
    )


def _has_had_enough(db: Session, notification: Notification, now: datetime) -> bool:
    """Whether a person has had their share of 24 hours: a buyer of all their orders, somebody
    of a shop of this one order. A new order, and the reminder of it, have no such end."""
    if notification.template in {*TIME_TO_ANSWER, *BILLS, *ABSENCE, *SHOP_DAYS, *APPLICATIONS}:
        return False
    params: dict[str, Any] = notification.params or {}
    if notification.template in QUESTIONS:
        asked = notification.template == ASKED
        return _questions_today(db, notification, now) >= (
            SHOP_QUESTIONS_A_DAY if asked else BUYER_QUESTIONS_A_DAY
        )
    to_shop = "seller_id" in params
    of, of_a_shop = NotificationDelivery, Notification.params.has_key("seller_id")
    share = (
        (Notification.params["seller_order_id"].astext == str(params.get("seller_order_id")),
         of_a_shop, of.template.not_in(TIME_TO_ANSWER))
        if to_shop
        else (~of_a_shop, of.template.not_in(QUESTIONS))
    )  # fmt: skip
    had = db.scalar(
        select(func.count())
        .select_from(of)
        .join(Notification, Notification.id == of.notification_id)
        .where(
            Notification.user_id == notification.user_id,
            *share,
            of.channel == CHANNEL.value,
            of.status.in_((DeliveryStatus.ACCEPTED.value, DeliveryStatus.UNKNOWN.value)),
            of.updated_at > now - email.TOTAL_WINDOW,
        )
    )
    return int(had or 0) >= (SHOP_AN_ORDER_A_DAY if to_shop else BUYER_A_DAY)


def _questions_today(db: Session, notification: Notification, now: datetime) -> int:
    of = NotificationDelivery
    return int(
        db.scalar(
            select(func.count())
            .select_from(of)
            .join(Notification, Notification.id == of.notification_id)
            .where(
                Notification.user_id == notification.user_id,
                of.template.in_({ASKED} if notification.template == ASKED else QUESTIONS - {ASKED}),
                of.channel == CHANNEL.value,
                of.status.in_((DeliveryStatus.ACCEPTED.value, DeliveryStatus.UNKNOWN.value)),
                of.updated_at > now - email.TOTAL_WINDOW,
            )
        )
        or 0
    )


# -- sending it ------------------------------------------------------------------------------


def _link(template: str, params: dict[str, Any], language: str) -> str:
    return f"{get_config().public_origin}{path(template, params, language)}"


def path(template: str, params: dict[str, Any], language: str) -> str:
    """The order's own page, which asks whoever is not signed in to sign in first."""
    origin = f"/{language}"
    if "bill_id" in params:
        shop, bill = uuid.UUID(str(params["seller_id"])), uuid.UUID(str(params["bill_id"]))
        return f"{origin}/seller/{shop}/bills/{bill}"
    if "question_id" in params and "seller_id" in params:
        return f"{origin}/seller/{uuid.UUID(str(params['seller_id']))}/questions"
    if "question_id" in params:
        slug = str(params["product_slug"])
        if not _SLUG.fullmatch(slug):
            raise texts.UnsafeText("the product of a question needs a plain address")
        return f"{origin}/p/{slug}#questions"
    if template in APPLICATIONS:
        return f"{origin}/seller/{uuid.UUID(str(params['seller_id']))}"
    if template in shop_texts.PATH:
        return f"{origin}/seller/{uuid.UUID(str(params['seller_id']))}{shop_texts.PATH[template]}"
    if "seller_id" in params and "seller_order_id" not in params:
        return f"{origin}/seller/{uuid.UUID(str(params['seller_id']))}/hours"  # away (D-171)
    if "seller_id" in params:
        seller, part = (
            uuid.UUID(str(params["seller_id"])),
            uuid.UUID(str(params["seller_order_id"])),
        )
        return f"{origin}/seller/{seller}/orders/{part}"
    return f"{origin}/orders/{uuid.UUID(str(params['order_id']))}"


def what_it_says(
    db: Session, notification: Notification, user: User
) -> tuple[str, dict[str, Any], str]:
    """The template as it stands now, what its words are filled with, and the reader's language: for
    an email, and for a message to a phone (D-203)."""
    params: dict[str, Any] = dict(notification.params or {})
    names = delivery._product_names(db, notification, user)
    if names:
        params[texts.PRODUCTS_PARAM] = names  # as in Telegram (F-26)
        params[texts.PIECES_PARAM] = products.in_all(
            db, uuid.UUID(str(params["seller_order_id"])), user.language
        )
    shop = whose_part.shop_of(db, notification.template, params)
    if shop:
        params[texts.PART_PARAM] = shop
    if notification.template in ASKS_FOR_THE_BILL:
        where = billing.payment_details(db)
        if where:
            params[WHERE_TO_PAY] = where
    about_question = delivery.question_words(db, notification, user)
    if about_question is None:
        raise texts.UnsafeText("the question is gone")
    params |= about_question
    language = "en" if user.language == "en" else "am"
    template = as_it_stands(db, notification.template, params)
    # What it says of the shop is so now, and was perhaps not when it was written (D-192).
    now_said = when_sent.as_it_is_now(db, template, params, datetime.now(UTC))
    if now_said is None:
        raise texts.UnsafeText("the reminder is not true any more")
    return template, now_said, language


def _message(db: Session, notification: Notification, user: User) -> email.OutgoingEmail:
    template, params, language = what_it_says(db, notification, user)
    assert user.email is not None
    return email_texts.order_email(
        to=user.email,
        language=language,
        template=template,
        params=params,
        link=_link(template, params, language),
        connect=reach.of(db, user).can_connect_telegram,
        telegram=get_config().telegram_linking_enabled,
        contact=settings_store.get_text(db, "support.contact"),
        origin=get_config().public_origin,
    )


def handle(db: Session, row: Outbox) -> None:
    """The worker's handler for `email.order_news`: one notification, at most one email."""
    notification = db.get(Notification, uuid.UUID(str(row.payload["notification_id"])))
    user = db.get(User, notification.user_id) if notification is not None else None
    if notification is None or user is None or notification.template not in BY_EMAIL:
        return  # the account and its messages were deleted
    before = delivery._current(notification.id, CHANNEL)
    if before is not None and before.status in FINAL_DELIVERY_STATUSES:
        return
    end = _Ending(notification)
    if before is not None and before.status == DeliveryStatus.SENDING:
        # The worker stopped after it had taken its place: it may have gone out.
        end(DeliveryStatus.UNKNOWN, Reason.INTERRUPTED)
        return
    if (
        not get_config().email_on
        or user.status != UserStatus.ACTIVE
        or user.email is None
        or user.email_confirmed_at is None
    ):
        if before is not None:
            end(DeliveryStatus.SKIPPED, Reason.NO_CONFIRMED_EMAIL)
        return
    refused = delivery.recipient_may_receive(db, notification, user)
    if refused is not None:
        end(DeliveryStatus.SKIPPED, refused)
        return
    now = datetime.now(UTC)
    if not still_true(db, notification.template, dict(notification.params or {}), now):
        if before is not None and _nobody_answered(db, notification):
            # It waited for the mail server until it was too late: "Operations" counts it.
            end(DeliveryStatus.FAILED, Reason.EMAIL_TOO_LATE)
        else:
            end(DeliveryStatus.SKIPPED, Reason.NO_LONGER_TRUE)
        return
    if _has_had_enough(db, notification, now):
        end(DeliveryStatus.SKIPPED, Reason.EMAIL_PERSON_LIMIT)
        return
    deferred = int(row.payload.get("deferred", 0))
    week = notification.template == shop_texts.WEEK

    def later(when: datetime, why: str, *, deferred: int = deferred) -> None:
        if when - notification.created_at > (WEEK_WAITS if week else GIVE_UP):
            end(DeliveryStatus.FAILED, Reason.EMAIL_GAVE_UP)
            return
        end(DeliveryStatus.RETRYING, why)
        notifications.enqueue(
            db, TOPIC, {"notification_id": str(notification.id), "deferred": deferred},
            run_after=when, line=row.line,
        )  # fmt: skip

    morning = next_morning(now)
    if week and morning is not None:
        later(morning, "night")
        return
    wait = email.pause(db, now)
    if wait is not None:
        later(wait.until, "paused")
        return
    try:
        message = _message(db, notification, user)
    except texts.UnsafeText:
        end(DeliveryStatus.FAILED, Reason.UNSAFE_TEXT)
        return
    # Both records are committed before the mail server is called (D-092, D-122).
    with session_scope() as side:
        record = email.reserve(
            side, purpose=EmailPurpose.ORDER, address=message.to, user_id=user.id, now=now,
            # What came while a shop was closed is new orders too (D-184).
            first=notification.template in (NEW_ORDER, shop_texts.WAITED),
            last=notification.template in QUESTIONS, week=week,
        )  # fmt: skip
        if not isinstance(record, email.NoRoom):
            record_id = record.id
            delivery._write(
                side, notification, CHANNEL, status=DeliveryStatus.SENDING, provider=PROVIDER,
                new_attempt=True,
            )  # fmt: skip
    if isinstance(record, email.NoRoom):
        again_at = next_morning(now + WEEK_AGAIN) or now + WEEK_AGAIN
        if week and again_at - notification.created_at <= WEEK_WAITS:
            later(again_at, Reason.EMAIL_PART_USED)
            return
        end(DeliveryStatus.SKIPPED, Reason.EMAIL_PART_USED)
        return
    try:
        email.send_reserved(record_id, email.get_email_sender(), message)
    except email.EmailSendError as exc:
        if exc.status is not EmailStatus.FAILED:
            end(DeliveryStatus.UNKNOWN, exc.code.value)  # never a second one
            return
        again = email.when_again(db, exc.code, deferred)
        if again is None:
            end(DeliveryStatus.FAILED, exc.code.value)
        else:
            later(again.when, exc.code.value, deferred=again.deferred)
        return
    end(DeliveryStatus.ACCEPTED, None)


class _Ending:
    """How it stands with this email, committed at once and written to the log."""

    def __init__(self, notification: Notification) -> None:
        self._notification = notification

    def __call__(self, status: DeliveryStatus, reason: str | None) -> None:
        delivery._record(self._notification, CHANNEL, status=status, reason=reason)
        delivery._log(self._notification, CHANNEL, status.value, reason)


# -- for "Operations" ------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class News:
    """News of orders by email in the last 24 hours."""

    sent: int
    # How many the part of the day's total holds.
    limit: int
    # The part was used up: they stand in MarkX only.
    no_room: int
    # The mail server did not take them, or not in time, or nobody knows whether it did.
    not_taken: int
    # Of both, a shop's new orders.
    new_orders: int


def news(db: Session, now: datetime) -> News:
    counted: Callable[..., Any] = func.count().filter
    of = NotificationDelivery
    not_taken = (DeliveryStatus.FAILED.value, DeliveryStatus.UNKNOWN.value)
    # A new order goes every way (D-203): one that came in another needs nobody's call.
    other = aliased(NotificationDelivery)
    came = exists().where(
        other.notification_id == of.notification_id,
        other.channel.in_((DeliveryChannel.TELEGRAM.value, DeliveryChannel.PHONE.value)),
        other.status == DeliveryStatus.ACCEPTED.value,
    )
    row = db.execute(
        select(
            counted(of.status == DeliveryStatus.ACCEPTED.value),
            # A question gives way to news of orders on purpose (D-172).
            counted(
                of.reason == Reason.EMAIL_PART_USED,
                of.template.not_in(QUESTIONS | {shop_texts.WEEK}),
                ~came,
            ),
            counted(of.status.in_(not_taken), ~came),
            counted(
                of.template == NEW_ORDER,
                ~came,
                or_(of.reason == Reason.EMAIL_PART_USED, of.status.in_(not_taken)),
            ),
        ).where(of.channel == CHANNEL.value, of.updated_at > now - email.TOTAL_WINDOW)
    ).one()
    # And to whoever keeps an order without an account (D-167).
    to = KeptOrderNews
    guests = db.execute(
        select(
            counted(to.status == KeptNewsStatus.ACCEPTED.value),
            counted(to.reason == Reason.EMAIL_PART_USED),
            counted(to.status.in_((KeptNewsStatus.FAILED.value, KeptNewsStatus.UNKNOWN.value))),
        )
        .join(KeptOrder, KeptOrder.id == to.kept_order_id)
        .where(
            KeptOrder.channel == KeptChannel.EMAIL.value,
            to.updated_at > now - email.TOTAL_WINDOW,
        )
    ).one()
    return News(
        sent=int(row[0]) + int(guests[0]),
        limit=email.parts(db).orders,
        no_room=int(row[1]) + int(guests[1]),
        not_taken=int(row[2]) + int(guests[2]),
        new_orders=int(row[3]),
    )
