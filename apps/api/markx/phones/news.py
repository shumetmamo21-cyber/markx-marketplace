"""Sending news to phones (D-203): an account's own, one message at a time through the outbox.

**One way at a time.** News go to Telegram; to the phone where Telegram certainly did not take them;
and by email where no phone took them either (`delivery`, D-166). Only a shop's new order goes every
way that its people have, at once: whoever must answer within hours shall not miss it.

What it says is what the email says, shorter: the subject and the first lines. So it holds the
order's code, and for a shop its own products (F-26); never a buyer's name, number or place, never the
code for the door, and never the key of a digital product.

**Never twice on one phone.** The delivery is written down as `sending` before anybody outside hears
of it. A phone that may have it, because the answer was lost or the worker was stopped, gets it no
second time, and nor does any other way (PROVISIONAL P-203-7: rather once too few than twice; only a
shop's new order rather twice than never). Where
certainly no phone took it, it goes by email; and where there is none, Telegram is tried on for its
day (D-170; `delivery.no_phone_took_it`).
"""

from __future__ import annotations

import logging
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy.orm import Session

from markx.accounts.models import User
from markx.core.db import session_scope
from markx.notifications import (
    delivery,
    lines,
    order_email,
    order_email_texts,
    shop_texts,
    texts,
)
from markx.notifications import service as notifications
from markx.notifications.models import (
    FINAL_DELIVERY_STATUSES,
    DeliveryChannel,
    DeliveryStatus,
    Notification,
    Outbox,
)
from markx.notifications.service import EVERY_WAY
from markx.orders.models import SellerOrder
from markx.phones import sender, service
from markx.sellers.hours import next_morning

logger = logging.getLogger("markx.phones.news")

TOPIC = "phone.news"
CHANNEL = DeliveryChannel.PHONE
# What can be said on a phone: whatever goes by email, and the news of an order that only Telegram
# had until now. What a shop's prices need, what MarkX's staff are told and what happened to an
# account have their own ways.
TEMPLATES = frozenset(order_email_texts.BY_EMAIL) | frozenset(texts.ORDER_TEXTS)

# What stands above the words of the news that no email brings.
TITLES: dict[str, dict[str, str]] = {
    "order.completed": {"en": "Order {code} is completed", "am": "ትዕዛዝ {code} ተጠናቋል"},
    "order.delivered": {"en": "Order {code} was handed over to you", "am": "ትዕዛዝ {code}ን ተረክበዋል"},
    "order.problem_reported": {
        "en": "Order {code}: your problem report was received",
        "am": "ትዕዛዝ {code}፦ ያሳወቁት ችግር ደርሶናል",
    },
    "order.handover_code_reissued": {
        "en": "Order {code} has a new handover code",
        "am": "ትዕዛዝ {code} አዲስ የማስረከቢያ ኮድ አለው",
    },
}

TRIES = 6
WAITS = tuple(timedelta(seconds=30 * 2**n) for n in range(TRIES))
# As in Telegram (D-170): whom nothing else reaches is tried on for a day.
TRY_ON_EVERY = timedelta(minutes=10)
# The most of the words that go to a phone, in characters; it shows fewer.
MOST = 480


class Reason:
    NO_PHONE = "no_phone_says_yes"


# With these certainly nobody has it, and nothing speaks against another way.
_NOBODY_HAS = frozenset({Reason.NO_PHONE, *(code.value for code in sender.PhoneErrorCode)})


def title(template: str, code: str, language: str) -> str:
    if template in TITLES:
        return TITLES[template][language].replace("{code}", code)
    return order_email_texts.subject(template, code, language)


def takes(db: Session, notification: Notification, user: User) -> bool:
    return notification.template in TEMPLATES and bool(service.of_account(db, user.id))


def ask(side: Session, notification: Notification) -> None:
    notifications.enqueue(
        side, TOPIC, {"notification_id": str(notification.id)},
        line=lines.of_template(notification.template),
    )  # fmt: skip


def short(title: str, said: tuple[str, ...], *, path: str, language: str, tag: str,
          lives: timedelta, urgent: bool) -> sender.Message:  # fmt: skip
    body = "\n".join(line for line in said if line.strip())
    if len(body) > MOST:
        body = body[:MOST].rsplit(" ", 1)[0].rstrip() + "…"
    return sender.Message(
        title=title, body=body, path=path, language=language, tag=tag, lives=lives, urgent=urgent
    )


def _message(db: Session, notification: Notification, user: User, now: datetime) -> sender.Message:
    template, params, language = order_email.what_it_says(db, notification, user)
    lives, urgent = timedelta(days=1), notification.template in order_email.TIME_TO_ANSWER
    if urgent:
        # Of use while the shop can still answer.
        part = db.get(SellerOrder, uuid.UUID(str(params["seller_order_id"])))
        if part is not None:
            lives = max(part.response_deadline - now, timedelta(minutes=1))
    params.pop(order_email_texts.WHERE_TO_PAY, None)  # it stands on the page
    code = str(params.get("order_code", ""))
    return short(
        title(template, code, language),
        order_email_texts.lines(template, params, language),
        path=order_email.path(template, params, language), language=language,
        tag=str(notification.id), lives=lives, urgent=urgent,
    )  # fmt: skip


def handle(db: Session, row: Outbox) -> None:
    """The worker's handler: one notification, on every phone of its reader that says yes."""
    payload: dict[str, Any] = row.payload
    notification = db.get(Notification, uuid.UUID(str(payload["notification_id"])))
    user = db.get(User, notification.user_id) if notification is not None else None
    if notification is None or user is None:
        return  # the account and its messages were deleted
    before = delivery._current(notification.id, CHANNEL)
    if before is not None and before.status in FINAL_DELIVERY_STATUSES:
        return
    # Phones that have it, or may have it: only the others are still tried.
    done: set[str] = set(payload.get("done", []))
    took, perhaps = bool(payload.get("took")), bool(payload.get("perhaps"))

    def end(status: DeliveryStatus, reason: str | None) -> None:
        """How it ends. A phone that has it, or may have it, counts before everything else."""
        if took:
            status, reason = DeliveryStatus.ACCEPTED, None
        elif perhaps:
            status = DeliveryStatus.UNKNOWN
        with session_scope() as side:
            delivery._write(side, notification, CHANNEL, status=status, reason=reason)
            if status in (DeliveryStatus.FAILED, DeliveryStatus.SKIPPED) and reason in _NOBODY_HAS:
                delivery.no_phone_took_it(side, notification, user)
        delivery._log(notification, CHANNEL, status.value, reason)

    # Whoever must answer within hours shall not miss it: a new order rather twice than never, as in
    # Telegram (D-034). Everything else comes once at the most.
    twice = notification.template in EVERY_WAY
    if before is not None and before.status == DeliveryStatus.SENDING and not twice:
        perhaps = True  # the worker was stopped in the middle of it
        end(DeliveryStatus.UNKNOWN, delivery.Reason.INTERRUPTED)
        return
    now = datetime.now(UTC)
    phones = [one for one in service.of_account(db, user.id, now) if str(one.id) not in done]
    if not phones:
        end(DeliveryStatus.SKIPPED, Reason.NO_PHONE)
        return
    refused = delivery.recipient_may_receive(db, notification, user)
    if refused is not None:
        end(DeliveryStatus.SKIPPED, refused)
        return
    if not order_email.still_true(db, notification.template, dict(notification.params or {}), now):
        end(DeliveryStatus.SKIPPED, delivery.Reason.NO_LONGER_TRUE)
        return
    morning = next_morning(now)
    if notification.template == shop_texts.WEEK and morning is not None:
        # The figures of a week wake nobody (D-187).
        notifications.enqueue(db, TOPIC, dict(payload), run_after=morning, line=row.line)
        return
    carrier = sender.get_phone_sender()
    try:
        message = _message(db, notification, user, now)
    except texts.UnsafeText:
        end(DeliveryStatus.FAILED, delivery.Reason.UNSAFE_TEXT)
        return
    assert carrier is not None  # `of_account` found some, so there is a key
    tries = int(payload.get("tries", 0)) + 1
    delivery._record(
        notification, CHANNEL, status=DeliveryStatus.SENDING, new_attempt=True,
        provider=str(getattr(carrier, "provider", "unknown")),
    )  # fmt: skip
    outcome = to_each(carrier, phones, message)
    with session_scope() as side:
        service.forget(side, outcome.gone)
    maybe = bool(outcome.perhaps)
    if twice:
        outcome.again += outcome.perhaps
        outcome.perhaps = []
    took, perhaps = took or bool(outcome.took), perhaps or bool(outcome.perhaps)
    done |= {str(one) for one in (*outcome.took, *outcome.perhaps)}
    wait = _next_try(notification, user, tries, now, others=took or perhaps or maybe)
    if outcome.again and wait is not None:
        # In the transaction of the next try: never one without the other.
        delivery._write(
            db, notification, CHANNEL, status=DeliveryStatus.RETRYING, reason=outcome.reason
        )
        notifications.enqueue(
            db, TOPIC,
            {"notification_id": str(notification.id), "tries": tries, "took": took,
             "perhaps": perhaps, "done": sorted(done)},
            run_after=now + wait, line=row.line,
        )  # fmt: skip
        return
    end(DeliveryStatus.FAILED, outcome.reason)


def _next_try(
    notification: Notification, user: User, tries: int, now: datetime, *, others: bool
) -> timedelta | None:
    if tries < TRIES:
        return WAITS[tries - 1]
    elsewhere = (
        others
        or delivery.goes_by_email(notification, user)
        or (
            delivery.came_in_telegram(notification)
            if notification.template in EVERY_WAY
            else delivery.telegram_was_only_away(notification, user)
        )
    )
    if not elsewhere and now - notification.created_at < delivery.TRY_ON_FOR:
        return TRY_ON_EVERY
    return None


def arrived(notification: Notification) -> bool:
    """A phone of its reader has it."""
    there = delivery._current(notification.id, CHANNEL)
    return there is not None and there.status == DeliveryStatus.ACCEPTED


class _Outcome:
    def __init__(self) -> None:
        self.took: list[uuid.UUID] = []
        self.gone: list[uuid.UUID] = []
        self.again: list[uuid.UUID] = []
        self.perhaps: list[uuid.UUID] = []
        self.reason: str | None = None


def to_each(carrier: sender.PhoneSender, phones: list[Any], message: sender.Message) -> _Outcome:
    out = _Outcome()
    for phone in phones:
        to = sender.Address(phone.endpoint, bytes(phone.point), bytes(phone.secret))
        try:
            carrier.send(to, message)
        except sender.PhoneSendError as exc:
            out.reason = exc.code.value
            if exc.code in sender.PERHAPS:
                out.perhaps.append(phone.id)
            elif exc.code in sender.FORGET:
                out.gone.append(phone.id)
            elif exc.code in sender.AGAIN:
                out.again.append(phone.id)
        except Exception as exc:
            logger.warning("the sender for phones raised", extra={"error": type(exc).__name__})
            out.reason = delivery.Reason.SEND_ERROR
            out.perhaps.append(phone.id)
        else:
            out.took.append(phone.id)
    return out
