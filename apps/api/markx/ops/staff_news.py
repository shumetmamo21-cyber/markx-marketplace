"""MarkX tells its staff (D-146).

**At once,** in Telegram: a shop applied, or came back with what was missing; a problem with
an order was reported; the buyer of a digital product asked MarkX for help. It goes to each
member of staff whose role opens that list (C.4, D-070), by day only (8:00 to 20:00 in Addis
Ababa), at most one message an hour: what comes in meanwhile is in the next one.

**Each morning at 8:30,** "What waits for you": the lists of `ops/waiting.py` that have
something in them. What came in at night stands there. In Telegram; by email to whoever has no
Telegram, or has blocked the bot. When nothing waits, no message.

**Nothing twice.** What a message tells, and that it is written, is one transaction: a worker
that stops in the middle has done all of it or none. Sent, it is at most once, as the
reminders about prices (D-139): one that may have gone out is not sent again.

**Nothing lost to an outage.** One that Telegram certainly did not take is tried again until
the evening, and until it is sent, what comes in meanwhile joins it.

**Nothing late or wrong.** Who the reader is, what they may open and what still waits is asked
again at the moment of sending. Somebody who is no longer staff gets nothing; somebody with
another role, what that role opens.

**Every order,** for the super administrator (D-165), until the first goal of delivered and paid
orders is reached; afterwards what needs somebody. A message of its own for each thing that happens,
in Telegram, by day; what happened at night, and what an outage held back until the evening, comes at
eight in one message. In "Settings" it is switched off and on.

The messages decide nothing: they have links to the lists, behind the staff sign-in. One
about a shop or an order of the reader's own says that another must decide (D-098).
"""

from __future__ import annotations

import logging
import uuid
from datetime import UTC, date, datetime, time, timedelta
from typing import Any

from sqlalchemy import Text, cast, exists, insert, select, text, update
from sqlalchemy.orm import Session

from markx.accounts.models import StaffMember, StaffRole, User, UserStatus
from markx.accounts.permissions import StaffCapability, staff_can
from markx.admin import goals
from markx.core import settings_store
from markx.core.config import get_config
from markx.core.db import session_scope
from markx.notifications import email, email_texts, staff_texts
from markx.notifications import service as notifications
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
from markx.offers.reminders import may_send
from markx.ops import refused, staff_events, waiting
from markx.ops.models import (
    StaffEvent,
    StaffEventKind,
    StaffNotice,
    StaffNoticeEvent,
    StaffNoticeKind,
)
from markx.orders import paying
from markx.orders.deadlines import ADDIS_ABABA
from markx.orders.models import Order, SellerOrder, SellerOrderStatus
from markx.sellers.models import Seller, SellerMember, Store
from markx.sellers.selectors import waits_for_review
from markx.trust.models import CaseStage, DisputeCase

logger = logging.getLogger("markx.ops.staff_news")

TOPIC_EMAIL = "email.staff_waiting"
TEMPLATES = staff_texts.TEMPLATES

# PROVISIONAL (P-146-1): when the day's message goes out, Addis Ababa time. Named by the
# founder. The hours in which anything goes out are those of D-139, 8:00 to 20:00 (P-146-2).
DAILY_AT = time(8, 30)
DAY_BEGINS = time(8)
# PROVISIONAL (P-146-3): at most one message at once in so long a time.
AT_MOST_EVERY = timedelta(hours=1)
# After the first attempts (`delivery.MAX_DELIVERY_ATTEMPTS`), how often one that Telegram
# certainly did not take is tried again, until `to_send` says that its day is over.
TRY_AGAIN_EVERY = timedelta(minutes=10)
_EVENTS_AT_ONCE = 500

# Who hears of what: whoever may open the list it stands on.
OPENS: dict[str, StaffCapability] = {
    StaffEventKind.SHOP_APPLIED.value: StaffCapability.REVIEW_SELLERS,
    StaffEventKind.SHOP_CAME_BACK.value: StaffCapability.REVIEW_SELLERS,
    StaffEventKind.PROBLEM_REPORTED.value: StaffCapability.HANDLE_CASES,
    StaffEventKind.DIGITAL_HELP.value: StaffCapability.HANDLE_CASES,
}


# What happens with an order (D-165). Only the role that sees the first goal hears of it.
ORDER_KINDS = tuple(kind.value for kind in StaffEventKind if kind.value.startswith("order_"))
# How far back the message of eight o'clock looks: a night, and a day on which Telegram was away. What
# is older stands in the list.
NIGHT_REACHES_BACK = timedelta(days=2)


def _now() -> datetime:
    return datetime.now(UTC)


def _today(now: datetime) -> date:
    return now.astimezone(ADDIS_ABABA).date()


def _at(now: datetime, clock: time) -> datetime:
    return datetime.combine(_today(now), clock, ADDIS_ABABA)


def _kinds(role: str) -> list[str]:
    return [kind for kind, capability in OPENS.items() if staff_can(role, capability)]


def _staff(db: Session) -> list[tuple[User, StaffMember]]:
    """Everybody who is staff now."""
    rows = db.execute(
        select(User, StaffMember)
        .join(StaffMember, StaffMember.user_id == User.id)
        .where(StaffMember.is_active, User.status == UserStatus.ACTIVE)
        .order_by(StaffMember.id)
    ).all()
    return [(user, staff) for user, staff in rows]


def _role_now(db: Session, user_id: uuid.UUID) -> str | None:
    """The person's role at this moment; None for whoever is not staff."""
    return db.scalar(
        select(StaffMember.role)
        .join(User, User.id == StaffMember.user_id)
        .where(
            StaffMember.user_id == user_id,
            StaffMember.is_active,
            User.status == UserStatus.ACTIVE,
        )
    )


# -- writing the messages (the scheduled jobs) -------------------------------------------------


def _untold(user_id: uuid.UUID, kinds: list[str]) -> Any:
    return (
        select(StaffEvent.id)
        .where(
            StaffEvent.kind.in_(kinds),
            ~exists().where(
                StaffNoticeEvent.event_id == StaffEvent.id, StaffNoticeEvent.user_id == user_id
            ),
        )
        .order_by(StaffEvent.created_at, StaffEvent.id)
        .limit(_EVENTS_AT_ONCE)
    )


def _write(
    db: Session, user: User, kind: StaffNoticeKind, now: datetime, events: list[uuid.UUID],
    lists: int = 0,
) -> StaffNotice:  # fmt: skip
    notice = StaffNotice(
        user_id=user.id, kind=kind.value, day=_today(now), lists=lists, created_at=now
    )
    db.add(notice)
    db.flush()
    _tell_of(db, notice, events)
    return notice


def _tell_of(db: Session, notice: StaffNotice, events: list[uuid.UUID]) -> None:
    if events:
        db.execute(
            insert(StaffNoticeEvent),
            [
                {"user_id": notice.user_id, "event_id": one, "notice_id": notice.id}
                for one in events
            ],
        )


def _locked(db: Session, notice_id: uuid.UUID) -> StaffNotice | None:
    """The message, held against the worker that sends it (`to_send`), so that nothing
    joins one that is on its way. None: it is on its way, or gone."""
    return db.scalar(
        select(StaffNotice)
        .where(StaffNotice.id == notice_id)
        .with_for_update(key_share=True, skip_locked=True)
    )


def _in_telegram(
    db: Session, notice: StaffNotice
) -> tuple[Notification | None, NotificationDelivery | None]:
    """The message as it was handed on, and what became of it."""
    row = db.execute(
        select(Notification, NotificationDelivery)
        .outerjoin(
            NotificationDelivery,
            (NotificationDelivery.notification_id == Notification.id)
            & (NotificationDelivery.channel == DeliveryChannel.TELEGRAM),
        )
        .where(
            Notification.user_id == notice.user_id,
            Notification.channel == "in_app",
            Notification.template == staff_texts.NEWS,
            Notification.params["notice_id"].astext == str(notice.id),
        )
    ).first()
    return (row[0], row[1]) if row else (None, None)


def _each(db: Session, job: str, tell: Any) -> int:
    """Each member of staff in a savepoint of their own: one that fails is undone alone
    and tried again on the next run."""
    told = 0
    for user, staff in _staff(db):
        try:
            with db.begin_nested():
                told += tell(user, staff)
                db.execute(text("set constraints all immediate"))
        except Exception:
            logger.exception(
                "a member of staff could not be told; tried again next run",
                extra={"staff_id": str(staff.id), "job": job},
            )
        finally:
            db.execute(text("set constraints all deferred"))
    return told


def tell_at_once(db: Session, now: datetime) -> int:
    """The scheduled `staff.tell_at_once` job. Returns how many were told."""
    if not may_send(now):
        return 0
    # What came in before eight is the morning message's.
    today = StaffEvent.created_at >= _at(now, DAY_BEGINS)
    if db.scalar(select(StaffEvent.id).where(today).limit(1)) is None:
        return 0

    def tell(user: User, staff: StaffMember) -> int:
        if user.telegram_id is None:
            return 0
        events = list(db.scalars(_untold(user.id, _kinds(staff.role)).where(today)))
        if not events:
            return 0
        last = db.scalar(
            select(StaffNotice.id)
            .where(
                StaffNotice.user_id == user.id, StaffNotice.kind == StaffNoticeKind.AT_ONCE,
                StaffNotice.day == _today(now),
            )
            .order_by(StaffNotice.created_at.desc())
            .limit(1)
        )  # fmt: skip
        if last is not None:
            before = _locked(db, last)
            if before is None:
                return 0  # on its way this moment: on the next run
            message, sent = _in_telegram(db, before)
            if message is not None and (sent is None or sent.status == DeliveryStatus.RETRYING):
                # Not sent yet: one message with everything.
                _tell_of(db, before, events)
                message.params = {
                    **message.params, "count": int(message.params["count"]) + len(events)
                }  # fmt: skip
                return 1
            if sent is not None and sent.status not in FINAL_DELIVERY_STATUSES:
                return 0  # nobody knows yet whether it went out
            ended = sent.completed_at if sent is not None else None
            if max(before.created_at, ended or before.created_at) > now - AT_MOST_EVERY:
                return 0
        notice = _write(db, user, StaffNoticeKind.AT_ONCE, now, events)
        notifications.notify(
            db, user.id, staff_texts.NEWS, {"notice_id": str(notice.id), "count": len(events)}
        )
        return 1

    return _each(db, "staff.tell_at_once", tell)


# -- every order (D-165) --------------------------------------------------------------------------


def _hears_of_orders(user: User, staff: StaffMember) -> bool:
    return staff.role == StaffRole.SUPER_ADMIN and user.telegram_id is not None


def _held_back(db: Session, user_id: uuid.UUID, since: datetime, today: date) -> list[uuid.UUID]:
    """What a message of an earlier day was to tell and could not: Telegram was away, or the evening
    came first. What was left out by day, because it was not true any more or the founder had
    switched it off, is over; so is what may have gone out."""
    rows = db.execute(
        select(StaffEvent.id, StaffNotice.day, NotificationDelivery)
        .join(StaffNoticeEvent, StaffNoticeEvent.event_id == StaffEvent.id)
        .join(StaffNotice, StaffNotice.id == StaffNoticeEvent.notice_id)
        .join(
            Notification,
            (Notification.user_id == user_id)
            & (Notification.params["notice_id"].astext == cast(StaffNotice.id, Text)),
        )
        .outerjoin(
            NotificationDelivery,
            (NotificationDelivery.notification_id == Notification.id)
            & (NotificationDelivery.channel == DeliveryChannel.TELEGRAM),
        )
        .where(
            StaffNoticeEvent.user_id == user_id,
            StaffEvent.kind.in_(ORDER_KINDS),
            StaffEvent.created_at >= since,
            StaffNotice.day < today,
            Notification.channel == "in_app",
        )
    ).all()

    def stopped(day: date, sent: NotificationDelivery | None) -> bool:
        if sent is None or sent.status in (DeliveryStatus.RETRYING, DeliveryStatus.UNAVAILABLE):
            return True
        ended = sent.completed_at
        return (
            sent.status == DeliveryStatus.SKIPPED
            and ended is not None
            and (not may_send(ended) or _today(ended) != day)
        )

    return [event_id for event_id, day, sent in rows if stopped(day, sent)]


def tell_of_orders(db: Session, now: datetime) -> int:
    """The scheduled `staff.tell_of_orders` job. Returns how many messages were written."""
    if not may_send(now) or not staff_events.order_news_on(db):
        return 0
    begins = _at(now, DAY_BEGINS)
    since = begins - NIGHT_REACHES_BACK
    of_an_order = StaffEvent.kind.in_(ORDER_KINDS)
    if db.scalar(select(StaffEvent.id).where(of_an_order, StaffEvent.created_at >= since).limit(1)) is None:  # fmt: skip
        return 0

    def tell(user: User, staff: StaffMember) -> int:
        if not _hears_of_orders(user, staff):
            return 0
        # Nothing from before somebody was here to be told.
        assert user.telegram_linked_at is not None
        from_then = max(since, user.telegram_linked_at, staff.created_at)
        untold = _untold(user.id, list(ORDER_KINDS)).where(StaffEvent.created_at >= from_then)
        told = 0
        held = _held_back(db, user.id, from_then, _today(now))
        night = list(db.scalars(untold.where(StaffEvent.created_at < begins)))
        if held or night:
            # Written also when none of it is news any more, so that it is over.
            notice = _write(db, user, StaffNoticeKind.ORDERS_AT_NIGHT, now, night)
            db.execute(
                update(StaffNoticeEvent)
                .where(StaffNoticeEvent.user_id == user.id, StaffNoticeEvent.event_id.in_(held))
                .values(notice_id=notice.id)
            )
            db.flush()
            news = _of_orders(db, notice.id, now)
            if news:
                notifications.notify(
                    db, user.id, staff_texts.ORDERS_AT_NIGHT,
                    {"notice_id": str(notice.id), "count": len(news)},
                )  # fmt: skip
                told += 1
        for event_id in list(db.scalars(untold.where(StaffEvent.created_at >= begins))):
            notice = _write(db, user, StaffNoticeKind.ORDER, now, [event_id])
            code = db.scalar(
                select(Order.code)
                .join(SellerOrder, SellerOrder.order_id == Order.id)
                .join(StaffEvent, StaffEvent.seller_order_id == SellerOrder.id)
                .where(StaffEvent.id == event_id)
            )
            notifications.notify(
                db, user.id, staff_texts.ORDER,
                {"notice_id": str(notice.id), "count": 1, "order_code": code},
            )  # fmt: skip
            told += 1
        return told

    return _each(db, "staff.tell_of_orders", tell)


def _of_orders(db: Session, notice_id: uuid.UUID, now: datetime) -> list[dict[str, Any]]:
    """What a message about orders says at this moment, in the order in which it happened. A shop
    that has answered since, and a parcel that goes out again, are no news any more."""
    rows = db.execute(
        select(StaffEvent, SellerOrder, Order.code)
        .join(StaffNoticeEvent, StaffNoticeEvent.event_id == StaffEvent.id)
        .join(SellerOrder, SellerOrder.id == StaffEvent.seller_order_id)
        .join(Order, Order.id == SellerOrder.order_id)
        .where(StaffNoticeEvent.notice_id == notice_id, StaffEvent.kind.in_(ORDER_KINDS))
        .order_by(StaffEvent.created_at, StaffEvent.id)
    ).all()
    out = []
    for event, part, code in rows:
        minutes = None
        if event.kind == StaffEventKind.ORDER_UNANSWERED:
            if part.status != SellerOrderStatus.PLACED or part.response_deadline <= now:
                continue
            minutes = max(1, int((part.response_deadline - now).total_seconds() // 60))
        if event.kind == StaffEventKind.ORDER_FAILED and (
            part.status != SellerOrderStatus.DELIVERY_FAILED
        ):
            continue
        if event.kind == StaffEventKind.ORDER_PROBLEM and part.status != SellerOrderStatus.DISPUTED:
            continue  # settled meanwhile
        # A new order may be from several shops; everything else is about the one of its part.
        shops = select(Store.name).join(SellerOrder, SellerOrder.seller_id == Store.seller_id)
        shops = (
            shops.where(SellerOrder.order_id == part.order_id).order_by(SellerOrder.id)
            if event.kind == StaffEventKind.ORDER_CAME
            else shops.where(SellerOrder.id == part.id)
        )
        out.append(
            {
                "kind": event.kind, "code": code, "minutes": minutes, "number": event.number,
                "of": goals.ORDERS_DELIVERED_AND_PAID,
                "names": [staff_texts.plain(name) for name in db.scalars(shops)],
            }
        )  # fmt: skip
    return out


def day_has_begun(now: datetime) -> bool:
    """Whether the day's message may go out: from 8:30 to 20:00."""
    return may_send(now) and now >= _at(now, DAILY_AT)


def tell_what_waits(db: Session, now: datetime) -> int:
    """The scheduled `staff.what_waits` job: once a day, from 8:30 on. Returns how many
    were told."""
    if not day_has_begun(now):
        return 0

    def tell(user: User, staff: StaffMember) -> int:
        # Whoever became staff during the day begins tomorrow.
        if staff.created_at >= _at(now, DAILY_AT) or db.scalar(
            select(StaffNotice.id).where(
                StaffNotice.user_id == user.id,
                StaffNotice.kind == StaffNoticeKind.DAILY,
                StaffNotice.day == _today(now),
            )
        ):
            return 0
        waits = waiting.what_waits(db, now, user_id=user.id, role=staff.role)
        events = list(db.scalars(_untold(user.id, _kinds(staff.role)))) if waits else []
        # Also written when nothing waits: what comes in later today is told at once, and
        # stands in tomorrow's.
        notice = _write(db, user, StaffNoticeKind.DAILY, now, events, len(waits))
        if not waits:
            return 0
        notifications.notify(
            db, user.id, staff_texts.WAITING, {"notice_id": str(notice.id), "count": len(waits)}
        )
        if user.telegram_id is None:
            _ask_for_email(db, notice.id, user)
        return 1

    return _each(db, "staff.what_waits", tell)


def tell_of_refused(db: Session, now: datetime) -> int:
    """The scheduled `staff.tell_of_refused` job (D-208)."""
    told = refused.tell(db, now)
    for user, notice_id in told:
        if user.telegram_id is None:
            _ask_for_email(db, notice_id, user)
    return len(told)


# -- what is true when it is sent -----------------------------------------------------------------


def _news(db: Session, notice_id: uuid.UUID, user_id: uuid.UUID, role: str) -> list[dict[str, Any]]:
    """The events of a message that this person may still hear of and that still wait."""
    member = exists().where(
        SellerMember.seller_id == StaffEvent.seller_id,
        SellerMember.user_id == user_id,
        SellerMember.is_active,
    )
    rows = db.execute(
        select(
            StaffEvent.kind, StaffEvent.seller_id, StaffEvent.seller_order_id, Store.name,
            Order.code, (member | (Order.buyer_user_id == user_id)).label("own"),
        )
        .join(StaffNoticeEvent, StaffNoticeEvent.event_id == StaffEvent.id)
        .join(Seller, Seller.id == StaffEvent.seller_id)
        .outerjoin(Store, Store.seller_id == Seller.id)
        .outerjoin(SellerOrder, SellerOrder.id == StaffEvent.seller_order_id)
        .outerjoin(Order, Order.id == SellerOrder.order_id)
        .where(
            StaffNoticeEvent.notice_id == notice_id,
            StaffEvent.kind.in_(_kinds(role)),
            (
                StaffEvent.seller_order_id.is_(None)
                & waits_for_review()
            )
            | (
                (StaffEvent.kind == StaffEventKind.PROBLEM_REPORTED)
                & exists().where(
                    DisputeCase.seller_order_id == StaffEvent.seller_order_id,
                    # One that shop and buyer settled meanwhile needs nobody (D-176).
                    DisputeCase.stage == CaseStage.STAFF,
                )
            )
            | ((StaffEvent.kind == StaffEventKind.DIGITAL_HELP) & paying.waiting_for_staff()),
        )
        .order_by(StaffEvent.created_at, StaffEvent.id)
    ).all()  # fmt: skip
    # A shop that applied, was asked for more and came back within the hour is one line.
    last = {(row.seller_id, row.seller_order_id): row for row in rows}
    return [
        {
            "kind": row.kind, "name": staff_texts.plain(row.name),
            "code": row.code, "own": bool(row.own),
        }
        for row in last.values()
    ]  # fmt: skip


def _said(db: Session, notice: StaffNotice, now: datetime) -> tuple[str, dict[str, Any]] | None:
    role = _role_now(db, notice.user_id)
    if role is None:
        return None
    if notice.kind == StaffNoticeKind.PEOPLE_REFUSED:
        who = refused.said(db, now) if role == StaffRole.SUPER_ADMIN else None
        return (staff_texts.PEOPLE_REFUSED, who) if who else None
    if notice.kind in (StaffNoticeKind.ORDER, StaffNoticeKind.ORDERS_AT_NIGHT):
        if role != StaffRole.SUPER_ADMIN or not staff_events.order_news_on(db):
            return None
        of_orders = _of_orders(db, notice.id, now)
        single = notice.kind == StaffNoticeKind.ORDER
        template = staff_texts.ORDER if single else staff_texts.ORDERS_AT_NIGHT
        return (template, {"orders": of_orders}) if of_orders else None
    news = _news(db, notice.id, notice.user_id, role)
    if notice.kind == StaffNoticeKind.AT_ONCE:
        return (staff_texts.NEWS, {"news": news}) if news else None
    waits = waiting.what_waits(db, now, user_id=notice.user_id, role=role)
    if not waits:
        return None
    lists = [
        {
            "key": one.key, "path": one.path, "count": one.count, "own": one.own,
            "since": one.since.isoformat() if one.since else None,
        }
        for one in waits
    ]  # fmt: skip
    return staff_texts.WAITING, {"lists": lists, "new": len(news)}


def _hour_of(notice: StaffNotice, now: datetime) -> bool:
    """Whether it may go out at this hour: a busy evening is told until later (D-208)."""
    return refused.may_tell(now) if notice.kind == StaffNoticeKind.PEOPLE_REFUSED else may_send(now)


def to_send(
    db: Session, notification: Notification, now: datetime
) -> tuple[str, dict[str, Any]] | None:
    """The words and numbers for Telegram at this moment, or None: nothing waits any more,
    the reader is not staff, or the night or another day has begun (what still waits then
    stands in the morning's message)."""
    try:
        notice_id = uuid.UUID(str(notification.params["notice_id"]))
    except (KeyError, ValueError):
        return None
    # Held until the outcome is written: see `_locked`.
    notice = db.get(StaffNotice, notice_id, with_for_update={"key_share": True})
    if notice is None or notice.day != _today(now) or not _hour_of(notice, now):
        return None
    return _said(db, notice, now)


# -- the email in place of Telegram ---------------------------------------------------------------


def _ask_for_email(db: Session, notice_id: uuid.UUID, user: User) -> None:
    if user.email_confirmed_at is None or not get_config().email_on:
        return
    notifications.enqueue(db, TOPIC_EMAIL, {"notice_id": str(notice_id), "deferred": 0})


def email_instead(side: Session, notification: Notification, user: User) -> None:
    """Telegram says that this person has blocked the bot: the day's message goes by email,
    as to somebody without Telegram (D-145 does the same for shops). Called in the
    transaction that writes that down."""
    if notification.template in (staff_texts.WAITING, staff_texts.PEOPLE_REFUSED):
        _ask_for_email(side, uuid.UUID(str(notification.params["notice_id"])), user)


def handle_email(db: Session, row: Outbox) -> None:
    """The worker's handler for `email.staff_waiting`: at most one email for one message.
    It is claimed (`mailed_at`) in the transaction that takes its place in the day's total,
    before the mail server is called. A notice like those of D-130: inside their part of
    the day's total and the account's share. One that cannot go out today is given up:
    tomorrow's says it all."""
    notice_id = uuid.UUID(str(row.payload["notice_id"]))
    deferred = int(row.payload.get("deferred", 0))
    now = _now()
    if not get_config().email_on:
        return

    def _hour(at: datetime) -> bool:
        return waits_for_it is not None and _hour_of(waits_for_it, at)

    def later(when: datetime, why: str, *, deferred: int = deferred) -> None:
        if _today(when) != _today(now) or not _hour(when):
            logger.info("the staff's message is not emailed", extra={"why": why})
            return
        notifications.enqueue(
            db, TOPIC_EMAIL, {**row.payload, "deferred": deferred}, run_after=when
        )

    waits_for_it = db.get(StaffNotice, notice_id)
    if waits_for_it is None or not _hour(now):
        return
    wait = email.pause(db, now)
    if wait is not None:
        later(wait.until, "paused")
        return
    with session_scope() as side:
        notice = side.get(StaffNotice, notice_id, with_for_update=True)
        if notice is None or notice.mailed_at is not None or notice.day != _today(now):
            return
        said = _said(side, notice, now)
        user = side.scalar(
            select(User).where(
                User.id == notice.user_id,
                User.email.is_not(None),
                User.email_confirmed_at.is_not(None),
            )
        )
        if said is None or user is None or user.email is None:
            return
        notice.mailed_at = now
        address = user.email
        record: Any = email.reserve(
            side, purpose=EmailPurpose.NOTICE, address=address, user_id=user.id, now=now
        )
        if isinstance(record, email.NoRoom):
            side.rollback()
        else:
            record_id = record.id
            message = email_texts.staff_email(
                to=address, language=user.language, template=said[0], params=said[1],
                contact=settings_store.get_text(side, "support.contact"),
                origin=get_config().public_origin,
            )  # fmt: skip
    if isinstance(record, email.NoRoom):
        if record is email.NoRoom.TOTAL:
            later(now + timedelta(hours=1), "total_reached")
        return
    try:
        email.send_reserved(record_id, email.get_email_sender(), message)
    except email.EmailSendError as exc:
        if exc.status is not EmailStatus.FAILED:
            return  # it may have gone out: never a second one
        again = email.when_again(db, exc.code, deferred)
        if again is not None:
            with session_scope() as side:  # it certainly did not go out
                side.execute(
                    update(StaffNotice).where(StaffNotice.id == notice_id).values(mailed_at=None)
                )
            later(again.when, exc.code.value, deferred=again.deferred)
