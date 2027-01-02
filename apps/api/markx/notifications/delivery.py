"""Carrying a notification to the channels outside the app (D-092).

The in-app record (`notifications`, channel `in_app`) is written with the
change that caused it and never depends on a provider. Its outbox row
(`notify.push`) then reaches this module through the worker, which tries each
outside channel once per notification:

* **Telegram**, for a person who linked it, when a push provider is
  configured. Every notification is pushed (it costs nothing per message).
* **SMS**, only for order alerts (`texts.ORDER_TEXTS`), only while the
  `notifications.sms_enabled` switch is on (it is OFF by default: N-1), and
  by default only for a person Telegram cannot reach. It has its own daily
  budget, separate from the sign-in codes', a per-person hourly limit and a
  per-number cooldown.

Every outcome is a `notification_deliveries` row with an explicit status and
reason: `accepted`, `failed`, `unknown`, `skipped` or `unavailable`. A missing
provider is `unavailable`, never an exception (the defect D-092 fixes).

**Delivery semantics.** A message that leaves the server cannot join a
database transaction, and no provider MarkX may use is known to refuse a
repeat (Telegram's Bot API has no idempotency key; no SMS provider is chosen,
F-11). So exactly-once delivery is impossible, and this module does not
claim it. Instead, the delivery row is moved to `sending` and **committed
before** the provider is called, and the outcome is committed right after.
A worker that dies in between leaves `sending` behind, and the next attempt
knows the earlier one was interrupted and may or may not have gone out:

* Telegram sends again (at-least-once, D-034: an order alert seen twice is
  harmless, one never sent is not, and a push costs nothing).
* SMS does not: the delivery becomes `unknown` (at-most-once). A repeated SMS
  is a second paid message, the in-app message is always there, and the
  monitoring reports unknown deliveries. An SMS timeout or an unreadable 2xx
  answer is `unknown` for the same reason.

**Email instead (D-166).** News of an order that Telegram certainly did not take goes by email:
to somebody with no Telegram account connected, to one whose Telegram refuses MarkX's messages,
and when no message can go there at all. It is asked for in the transaction that writes down
that Telegram did not take it, so it is one or the other, and never after a try that may have
gone out. `order_email` sends it.

A delivery that certainly did not go out and may succeed later
(a refused connection, a 5xx, a 429) raises `DeliveryRetry`, so the outbox row
is retried after its growing delay. After `MAX_DELIVERY_ATTEMPTS` the news goes by
email where that is a way; to somebody whom only Telegram reaches it is tried on, every
ten minutes for a day, while it is still true (D-170). Otherwise the
delivery is `failed` and the row completes. **The price reminders (D-139) and what
MarkX's staff are told (D-146) are the exception:** one repeated is a nuisance, and the
Seller centre and the staff area say the same all the time, so they are at-most-once like
SMS, go out by day only, and say what is true when they are sent. Those to staff are also
tried on until the evening when Telegram certainly did not take them, and those about prices
for a day, as any news. Nothing personal is
ever written to a log or an error: ids, channels and codes only.
"""

from __future__ import annotations

import logging
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import func, select, text, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from markx.accounts import recovery_codes
from markx.accounts.models import StaffMember, StaffRole, User, UserStatus
from markx.accounts.permissions import SellerCapability, seller_can
from markx.core import ratelimit, settings_store
from markx.core.config import get_config
from markx.core.db import session_scope
from markx.core.errors import RateLimited
from markx.core.ids import uuid7
from markx.images.selectors import main_picture_of_choice
from markx.notifications import (
    lines,
    order_email_texts,
    post_texts,
    question_texts,
    shop_texts,
    sms,
    step_texts,
    texts,
)
from markx.notifications import service as notifications
from markx.notifications.models import (
    FINAL_DELIVERY_STATUSES,
    DeliveryChannel,
    DeliveryStatus,
    Notification,
    NotificationDelivery,
    Outbox,
    SmsMessage,
    SmsPurpose,
    SmsStatus,
)
from markx.notifications.push import (
    RETRYABLE_PUSH_ERRORS,
    PushErrorCode,
    PushSender,
    PushSendError,
    PushStatus,
)
from markx.offers import reminders
from markx.ops import staff_news
from markx.orders import digital, whose_part
from markx.orders.models import (
    KeptChannel,
    KeptNewsStatus,
    KeptOrder,
    KeptOrderNews,
    OrderItem,
    SellerOrder,
)
from markx.sellers.models import Seller, SellerMember, SellerStatus
from markx.telegram_bot import keyboards, products

logger = logging.getLogger("markx.notifications.delivery")

WEEKLY_REPORT = "seller.weekly_report"
# What a member of a shop hears of it, and what they must be allowed to see for it. A bill also
# goes to a shop that is closed: it is to be paid all the same (D-131).
SHOP_NEWS: dict[str, SellerCapability] = {
    WEEKLY_REPORT: SellerCapability.SEE_PERFORMANCE,
    shop_texts.WAITED: SellerCapability.HANDLE_ORDERS,  # D-184
    # A bill stops new orders, and they go on (D-187): whoever handles them.
    shop_texts.STOPPED: SellerCapability.HANDLE_ORDERS,
    shop_texts.GOES_ON: SellerCapability.HANDLE_ORDERS,
    # Whoever may say that the shop is open on it.
    shop_texts.REST_DAY: SellerCapability.EDIT_STORE,
    **dict.fromkeys(order_email_texts.BILLS, SellerCapability.SEE_STATEMENTS),
    **dict.fromkeys(order_email_texts.ABSENCE, SellerCapability.HANDLE_ORDERS),
    question_texts.ASKED: SellerCapability.HANDLE_ORDERS,  # D-172
    post_texts.BROUGHT: SellerCapability.MANAGE_OFFERS,  # D-210
}

# Whoever must answer a new order within hours hears of it in every way there is, at once (the
# founder, D-203): `service.notify` asks for each of them. Everything else goes one way.
EVERY_WAY = notifications.EVERY_WAY

# Fewer than the outbox's own eight, so a delivery always ends with its own
# explicit status before the outbox would give the row up.
MAX_DELIVERY_ATTEMPTS = 6
# PROVISIONAL (P-170-1): how long somebody whom only Telegram reaches is tried on.
TRY_ON_FOR = timedelta(hours=24)

# The rate-limit buckets of notification SMS, never shared with sign-in codes
# (`sms:daily`, D-089), so neither can use up the other's budget.
SMS_BUDGET_BUCKET = "sms:notification:daily"
SMS_PERSON_BUCKET = "sms:notification:user:{user_id}"

RETRYABLE_SMS_ERRORS = frozenset(
    {
        sms.SmsErrorCode.RATE_LIMITED,
        sms.SmsErrorCode.PROVIDER_UNAVAILABLE,
        sms.SmsErrorCode.CONNECTION_FAILED,
    }
)

# The statuses after which a number waits out the notification cooldown.
_SMS_COOLDOWN_STATUSES = tuple(s.value for s in SmsStatus if s is not SmsStatus.FAILED)


class DeliveryRetry(Exception):
    """At least one channel certainly did not go out and should be tried
    again: the outbox retries the row. The text names channels and error
    codes only."""


class Reason:
    """Why a delivery ended as it did. Stable strings, stored and counted."""

    NO_TELEGRAM = "no_telegram_linked"
    # An account made with an email address (D-119) has no phone number yet.
    NO_PHONE = "no_phone_number"
    NUMBER_BEING_REMOVED = "number_being_removed"
    TELEGRAM_UNAVAILABLE = "telegram_provider_not_configured"
    SMS_DISABLED = "sms_notifications_disabled"
    TELEGRAM_PREFERRED = "reached_by_telegram"
    SMS_BUDGET = "sms_budget_spent"
    SMS_PERSON_LIMIT = "sms_person_hourly_limit"
    SMS_COOLDOWN = "sms_cooldown"
    INACTIVE = "recipient_inactive"
    NOT_AUTHORIZED = "recipient_not_authorized"
    INTERRUPTED = "interrupted"
    NO_LONGER_TRUE = "no_longer_true"
    UNSAFE_TEXT = "unsafe_text"
    SEND_ERROR = "send_error"
    # Email (D-166): its part of the day's total is used up, or nobody took it for a day.
    EMAIL_PART_USED = "email_part_used"
    EMAIL_GAVE_UP = "email_gave_up"
    EMAIL_TOO_LATE = "email_too_late"
    EMAIL_PERSON_LIMIT = "email_person_daily_limit"
    NO_CONFIRMED_EMAIL = "no_confirmed_email"


# What an earlier try leaves behind when nobody knows whether it went out.
_PERHAPS = frozenset(
    {
        Reason.INTERRUPTED,
        Reason.SEND_ERROR,
        PushErrorCode.TIMEOUT.value,
        PushErrorCode.CONNECTION_LOST.value,
        PushErrorCode.MALFORMED_RESPONSE.value,
    }
)
# Telegram's own no to this one person: they stopped the bot, or never started it.
_REFUSES = frozenset({PushErrorCode.RECIPIENT_BLOCKED, PushErrorCode.CHAT_NOT_FOUND})


@dataclass(frozen=True, slots=True)
class Senders:
    """Where outside messages go. Factories, so a provider configured (or
    removed) between two attempts is seen at once."""

    push: Callable[[], PushSender | None]
    sms: Callable[[], sms.SmsSender]


# -- the delivery record, in short transactions of its own -------------------------------


def _now() -> datetime:
    return datetime.now(UTC)


# Messages that go out at most once, and ask at the moment of sending what is true then.
_ONCE: dict[str, Any] = {
    **dict.fromkeys(reminders.TEMPLATES, reminders),
    **dict.fromkeys(staff_news.TEMPLATES, staff_news),
}


def _current(notification_id: uuid.UUID, channel: DeliveryChannel) -> NotificationDelivery | None:
    """The delivery as committed now (never the worker's own, older view)."""
    with session_scope() as side:
        row = side.scalar(
            select(NotificationDelivery).where(
                NotificationDelivery.notification_id == notification_id,
                NotificationDelivery.channel == channel.value,
            )
        )
        if row is not None:
            side.expunge(row)
        return row


def _write(
    side: Session,
    notification: Notification,
    channel: DeliveryChannel,
    *,
    status: DeliveryStatus,
    reason: str | None = None,
    provider: str | None = None,
    provider_message_id: str | None = None,
    sms_message_id: uuid.UUID | None = None,
    new_attempt: bool = False,
) -> NotificationDelivery:
    """Create or update the one delivery of a notification on a channel, in
    the given session (the caller commits)."""
    now = _now()
    side.execute(
        insert(NotificationDelivery)
        .values(
            id=uuid7(), notification_id=notification.id, channel=channel.value,
            template=notification.template, status=status.value, reason=reason,
            created_at=now, updated_at=now,
        )
        .on_conflict_do_nothing(index_elements=["notification_id", "channel"])
    )  # fmt: skip
    row = side.scalar(
        select(NotificationDelivery)
        .where(
            NotificationDelivery.notification_id == notification.id,
            NotificationDelivery.channel == channel.value,
        )
        .with_for_update()
    )
    assert row is not None
    row.status = status.value
    row.reason = reason
    if provider is not None:
        row.provider = provider
    if provider_message_id is not None:
        row.provider_message_id = provider_message_id[:128]
    if sms_message_id is not None:
        row.sms_message_id = sms_message_id
    if new_attempt:
        row.attempts += 1
    row.updated_at = now
    row.completed_at = now if status in FINAL_DELIVERY_STATUSES else None
    side.flush()
    return row


def _record(notification: Notification, channel: DeliveryChannel, **values: Any) -> int:
    """`_write` in its own committed transaction. Returns the attempts so far."""
    with session_scope() as side:
        return _write(side, notification, channel, **values).attempts


def _log(
    notification: Notification, channel: DeliveryChannel, status: str, reason: str | None
) -> None:
    logger.info(
        "notification delivery",
        extra={
            "notification_id": str(notification.id),
            "template": notification.template,
            "channel": channel.value,
            "delivery_status": status,
            "reason": reason,
        },
    )


# -- who may receive it ------------------------------------------------------------------


def _is_super_administrator(db: Session, user: User) -> bool:
    """At this moment: a message about the staff, a fee or a setting (D-190) is for nobody else."""
    return (
        db.scalar(
            select(StaffMember.id).where(
                StaffMember.user_id == user.id,
                StaffMember.role == StaffRole.SUPER_ADMIN.value,
                StaffMember.is_active,
            )
        )
        is not None
    )


def recipient_may_receive(db: Session, notification: Notification, user: User) -> str | None:
    """Why this person must not get the message outside the app now, or None.

    A seller's order notification (it names `seller_id` and
    `seller_order_id`) goes only to an active member who may handle that
    store's orders, of a store that is not closed, about one of that store's
    own orders: membership can end between the order and the delivery."""
    if user.status != UserStatus.ACTIVE:
        return Reason.INACTIVE
    params: dict[str, Any] = notification.params or {}
    if "seller_id" in params and "seller_order_id" in params:
        try:
            seller_id = uuid.UUID(str(params["seller_id"]))
            seller_order_id = uuid.UUID(str(params["seller_order_id"]))
        except ValueError:
            return Reason.NOT_AUTHORIZED
        found = db.execute(
            select(SellerMember.role, Seller.status)
            .join(Seller, Seller.id == SellerMember.seller_id)
            .join(SellerOrder, SellerOrder.seller_id == Seller.id)
            .where(
                SellerMember.seller_id == seller_id,
                SellerMember.user_id == user.id,
                SellerMember.is_active,
                SellerOrder.id == seller_order_id,
            )
        ).first()
        if found is None:
            return Reason.NOT_AUTHORIZED
        role, store_status = found
        if store_status == SellerStatus.CLOSED or not seller_can(
            role, SellerCapability.HANDLE_ORDERS
        ):
            return Reason.NOT_AUTHORIZED
    elif notification.template in SHOP_NEWS and "seller_id" in params:
        # The weekly message (S-26, D-102): only to a member who may still see
        # the store's performance, of a store that is not closed, when sent.
        # A bill (D-116): only to one who may still see the statements.
        try:
            seller_id = uuid.UUID(str(params["seller_id"]))
        except ValueError:
            return Reason.NOT_AUTHORIZED
        found = db.execute(
            select(SellerMember.role, Seller.status)
            .join(Seller, Seller.id == SellerMember.seller_id)
            .where(
                SellerMember.seller_id == seller_id,
                SellerMember.user_id == user.id,
                SellerMember.is_active,
            )
        ).first()
        if found is None:
            return Reason.NOT_AUTHORIZED
        role, store_status = found
        if (
            store_status == SellerStatus.CLOSED and notification.template == WEEKLY_REPORT
        ) or not seller_can(role, SHOP_NEWS[notification.template]):
            return Reason.NOT_AUTHORIZED
    elif notification.template in reminders.TEMPLATES:
        # D-139: only to a member who may still confirm the shop's prices.
        try:
            seller_id = uuid.UUID(str(params["seller_id"]))
        except (KeyError, ValueError):
            return Reason.NOT_AUTHORIZED
        may = db.scalar(
            select(SellerMember.role).where(
                SellerMember.seller_id == seller_id,
                SellerMember.user_id == user.id,
                SellerMember.is_active,
            )
        )
        if may is None or not seller_can(may, SellerCapability.MANAGE_OFFERS):
            return Reason.NOT_AUTHORIZED
    elif (
        notification.template in step_texts.TEMPLATES - step_texts.YOU
        and "seller_id" not in params
        and not _is_super_administrator(db, user)
    ):
        return Reason.NOT_AUTHORIZED
    return None


# -- Telegram ----------------------------------------------------------------------------


def _the_next_way(side: Session, notification: Notification, user: User) -> None:
    """The same news on the person's phone, or by email where no phone says yes (D-203): asked for
    in the transaction that writes down that Telegram did not take it."""
    from markx.phones import news

    if news.takes(side, notification, user):
        if notification.template not in EVERY_WAY:
            news.ask(side, notification)
        return
    by_email(side, notification, user)


def by_email(side: Session, notification: Notification, user: User) -> None:
    """The same news by email, asked for in the transaction that writes down that neither Telegram
    nor a phone took it (D-166). The email asks all its own questions again when it is sent."""
    if notification.template not in EVERY_WAY and goes_by_email(notification, user):
        notifications.enqueue(
            side, order_email_texts.TOPIC, {"notification_id": str(notification.id), "deferred": 0},
            line=lines.of_template(notification.template),
        )  # fmt: skip


def telegram_was_only_away(notification: Notification, user: User) -> bool:
    """Whether this news can still come in Telegram, which was given up for the phone: it certainly
    did not go out, and Telegram has nothing against this person."""
    there = _current(notification.id, DeliveryChannel.TELEGRAM)
    return (
        there is not None
        and user.telegram_id is not None
        and there.status == DeliveryStatus.FAILED
        and there.reason in {code.value for code in RETRYABLE_PUSH_ERRORS} - _PERHAPS
        and not _a_day_old(notification)
    )


def came_in_telegram(notification: Notification) -> bool:
    there = _current(notification.id, DeliveryChannel.TELEGRAM)
    return there is not None and there.status == DeliveryStatus.ACCEPTED


def no_phone_took_it(side: Session, notification: Notification, user: User) -> None:
    """Certainly no phone has it (D-203): by email, or, for whoever has no email address, in
    Telegram once more, which is tried on for the day that it is tried on for everybody whom nothing
    else reaches (D-170). A shop's new order goes every way by itself."""
    if notification.template in EVERY_WAY:
        return
    if goes_by_email(notification, user):
        by_email(side, notification, user)
        return
    there = _current(notification.id, DeliveryChannel.TELEGRAM)
    if there is None or not telegram_was_only_away(notification, user):
        return
    _write(
        side, notification, DeliveryChannel.TELEGRAM, status=DeliveryStatus.RETRYING,
        reason=there.reason,
    )  # fmt: skip
    notifications.enqueue(
        side, notifications.TOPIC_PUSH,
        {"notification_id": str(notification.id), "only_telegram": True},
        run_after=_now() + staff_news.TRY_AGAIN_EVERY,
        line=lines.of_template(notification.template),
    )  # fmt: skip


def goes_by_email(notification: Notification, user: User) -> bool:
    return (
        notification.template in order_email_texts.BY_EMAIL
        and user.email_confirmed_at is not None
        and get_config().email_on
    )


def _only_telegram(
    db: Session, notification: Notification, user: User, perhaps_sent: bool, *, alone: bool
) -> bool:
    """Whether to go on trying although the first tries are used up: this news reaches the person
    in no other way, it certainly has not gone out at any of them, and it is less than a day old.
    `alone`: the phones were tried, and none took it. A shop's new order was sent to them at once:
    whether one has it counts, not whether there is one (D-203)."""
    from markx.phones import news

    on_a_phone = (
        news.arrived(notification)
        if notification.template in EVERY_WAY
        else not alone and news.takes(db, notification, user)
    )
    return (
        not perhaps_sent
        and not goes_by_email(notification, user)
        and not on_a_phone
        and not _a_day_old(notification)
    )


def _a_day_old(notification: Notification) -> bool:
    return _now() - notification.created_at >= TRY_ON_FOR


def _still_true(db: Session, notification: Notification, before: NotificationDelivery) -> bool:
    """Asked only of what is late: the first tries follow at once, and go out as they are."""
    from markx.notifications.order_email import still_true

    if before.attempts < MAX_DELIVERY_ATTEMPTS or not (
        notification.template.startswith(("order.", "bill.", "question."))
        or notification.template
        in order_email_texts.ABSENCE | shop_texts.IN_TELEGRAM | order_email_texts.APPLICATIONS
    ):
        return True
    return still_true(db, notification.template, dict(notification.params or {}), _now())


def telegram_is_away(db: Session) -> bool:
    """While Telegram is away for long, one message at a time finds out whether it is back, and the
    others wait for it, those to guests too: each try may keep the worker for seconds."""
    since = _now() - staff_news.TRY_AGAIN_EVERY
    accounts = db.execute(
        select(NotificationDelivery.updated_at, NotificationDelivery.reason)
        .where(
            NotificationDelivery.channel == DeliveryChannel.TELEGRAM.value,
            NotificationDelivery.status.in_(
                (DeliveryStatus.ACCEPTED.value, DeliveryStatus.RETRYING.value)
            ),
            NotificationDelivery.updated_at > since,
        )
        .order_by(NotificationDelivery.updated_at.desc())
        .limit(1)
    ).first()
    guests = db.execute(
        select(KeptOrderNews.updated_at, KeptOrderNews.reason)
        .join(KeptOrder, KeptOrder.id == KeptOrderNews.kept_order_id)
        .where(
            KeptOrder.channel == KeptChannel.TELEGRAM.value,
            KeptOrderNews.attempts > 0,
            KeptOrderNews.status.in_((KeptNewsStatus.ACCEPTED.value, KeptNewsStatus.PENDING.value)),
            KeptOrderNews.updated_at > since,
        )
        .order_by(KeptOrderNews.updated_at.desc())
        .limit(1)
    ).first()
    last = max((one for one in (accounts, guests) if one is not None), default=None,
               key=lambda one: one.updated_at)  # fmt: skip
    return last is not None and last.reason in RETRYABLE_PUSH_ERRORS


def _without_telegram(notification: Notification, user: User) -> None:
    with session_scope() as side:
        _write(
            side, notification, DeliveryChannel.TELEGRAM, status=DeliveryStatus.SKIPPED,
            reason=Reason.NO_TELEGRAM,
        )  # fmt: skip
        _the_next_way(side, notification, user)


def _refuses(side: Session, user: User, now: datetime | None) -> None:
    """Since when this person's Telegram takes nothing from MarkX, or that it does."""
    side.execute(
        update(User)
        .where(
            User.id == user.id,
            User.telegram_refused_at.is_(None) if now else User.telegram_refused_at.is_not(None),
        )
        .values(telegram_refused_at=now)
    )


def _product_names(db: Session, notification: Notification, user: User) -> str:
    """The product names for a store's order message (F-26), else "". Only a
    message about one seller order of one store, to someone
    `recipient_may_receive` already let through for that order."""
    params: dict[str, Any] = notification.params or {}
    if not notification.template.startswith("order.") or not (
        "seller_id" in params and "seller_order_id" in params
    ):
        return ""
    try:
        seller_id = uuid.UUID(str(params["seller_id"]))
        seller_order_id = uuid.UUID(str(params["seller_order_id"]))
    except ValueError:
        return ""
    return products.for_notification(db, seller_id, seller_order_id, user.language)


def question_words(db: Session, notification: Notification, user: User) -> dict[str, Any] | None:
    """What a message about a question says (D-172), read now and stored nowhere: the shop, the
    product and the words. Nothing for any other message; None when there is nothing left to
    say."""
    if notification.template not in question_texts.TEMPLATES:
        return {}
    from markx.questions import news

    return news.words(db, notification.template, dict(notification.params or {}), user)


def _digital_keys(db: Session, notification: Notification, user: User) -> list[str]:
    """The licence keys for a buyer's release message (D-115), else []. Read
    now from the order, only for the account that bought it and only while
    each key may be used; never stored with the notification."""
    params: dict[str, Any] = notification.params or {}
    if notification.template != texts.DIGITAL_KEY_TEMPLATE or "seller_id" in params:
        return []
    try:
        order_id = uuid.UUID(str(params["order_id"]))
        seller_order_id = uuid.UUID(str(params["seller_order_id"]))
    except (KeyError, ValueError):
        return []
    return digital.released_keys(db, user.id, order_id, seller_order_id)


def _order_photo(db: Session, notification: Notification) -> str | None:
    """The picture for a message about one seller order (D-113): the first
    ordered product's public photo, as an `https://` link Telegram can fetch,
    else None (no ready photo, or pictures served from a relative address on
    a laptop). Sent only to someone `recipient_may_receive` let through."""
    params: dict[str, Any] = notification.params or {}
    if not notification.template.startswith("order.") or "seller_order_id" not in params:
        return None
    try:
        seller_order_id = uuid.UUID(str(params["seller_order_id"]))
    except ValueError:
        return None
    variant_id = db.scalar(
        select(OrderItem.variant_id)
        .where(OrderItem.seller_order_id == seller_order_id)
        .order_by(OrderItem.id)
        .limit(1)
    )
    if variant_id is None:
        return None
    url = main_picture_of_choice(db, variant_id)
    return url if url is not None and url.startswith("https://") else None


def _telegram(
    db: Session, row: Outbox, notification: Notification, user: User, senders: Senders
) -> None:
    channel = DeliveryChannel.TELEGRAM
    existing = _current(notification.id, channel)
    if existing is not None and existing.status in FINAL_DELIVERY_STATUSES:
        return  # decided on an earlier attempt of this row
    # Why an earlier try may have gone out, or None: then no email repeats it (D-166).
    perhaps = (
        None
        if existing is None
        else Reason.INTERRUPTED
        if existing.status == DeliveryStatus.SENDING
        else existing.reason
        if existing.reason in _PERHAPS
        else None
    )
    if existing is None:
        if user.telegram_id is None:
            _without_telegram(notification, user)
            return
        refused = recipient_may_receive(db, notification, user)
        if refused is not None:
            _record(notification, channel, status=DeliveryStatus.SKIPPED, reason=refused)
            return
    else:
        # Unlinked, blocked or removed from the store since the last attempt.
        refused = (
            Reason.NO_TELEGRAM
            if user.telegram_id is None
            else recipient_may_receive(db, notification, user)
        )
        if refused == Reason.NO_TELEGRAM and perhaps is None:
            _without_telegram(notification, user)
            return
        if refused is not None:
            _record(notification, channel, status=DeliveryStatus.SKIPPED, reason=refused)
            return
    from markx.notifications.order_email import as_it_stands
    from markx.orders import when_sent

    params = dict(notification.params)
    template = as_it_stands(db, notification.template, params)
    now_said = when_sent.as_it_is_now(db, template, params, _now())
    if now_said is None:
        _record(notification, channel, status=DeliveryStatus.SKIPPED, reason=Reason.NO_LONGER_TRUE)
        return
    params = now_said
    # A price reminder goes out once, or perhaps not at all (D-139).
    # So does a message to MarkX's staff (D-146).
    about = _ONCE.get(template)
    once = about is not None
    if about is not None:
        if existing is not None and existing.status == DeliveryStatus.SENDING:
            _record(notification, channel, status=DeliveryStatus.UNKNOWN, reason=Reason.INTERRUPTED)
            _log(notification, channel, DeliveryStatus.UNKNOWN.value, Reason.INTERRUPTED)
            return
        now_true = about.to_send(db, notification, _now())
        if now_true is None:
            _record(
                notification, channel, status=DeliveryStatus.SKIPPED, reason=Reason.NO_LONGER_TRUE
            )
            return
        template, params = now_true
    sender = senders.push()
    if sender is None:
        with session_scope() as side:
            _write(
                side, notification, channel, status=DeliveryStatus.UNAVAILABLE,
                reason=Reason.TELEGRAM_UNAVAILABLE,
            )  # fmt: skip
            if perhaps is None:
                _the_next_way(side, notification, user)
        _log(notification, channel, DeliveryStatus.UNAVAILABLE.value, Reason.TELEGRAM_UNAVAILABLE)
        return
    assert user.telegram_id is not None
    if existing is not None and not _still_true(db, notification, existing):
        _record(notification, channel, status=DeliveryStatus.SKIPPED, reason=Reason.NO_LONGER_TRUE)
        return
    if (
        existing is not None
        and perhaps is None
        and existing.attempts >= MAX_DELIVERY_ATTEMPTS
        and about is not staff_news
        and _a_day_old(notification)
    ):
        # It waited for its turn until its day was over.
        _record(notification, channel, status=DeliveryStatus.FAILED, reason=existing.reason)
        _log(notification, channel, DeliveryStatus.FAILED.value, existing.reason)
        return
    if existing is not None and existing.attempts >= MAX_DELIVERY_ATTEMPTS and telegram_is_away(db):
        notifications.enqueue(
            db,
            row.topic,
            dict(row.payload),
            run_after=_now() + staff_news.TRY_AGAIN_EVERY,
            line=row.line,
        )
        return
    about_question = question_words(db, notification, user)
    if about_question is None:
        _record(notification, channel, status=DeliveryStatus.SKIPPED, reason=Reason.NO_LONGER_TRUE)
        return
    params |= about_question
    provider = str(getattr(sender, "provider", "unknown"))
    # An earlier attempt left `sending`: it was interrupted and may have gone
    # out. Telegram is at-least-once (D-034), so it is sent again, and the
    # delivery keeps saying so (a possible duplicate) even once accepted.
    interrupted = existing is not None and existing.status == DeliveryStatus.SENDING
    resumed = Reason.INTERRUPTED if interrupted else None
    attempts = _record(
        notification, channel, status=DeliveryStatus.SENDING, reason=resumed,
        provider=provider, new_attempt=True,
    )  # fmt: skip
    names = _product_names(db, notification, user)
    if names:
        # F-26 (D-104): the store's own order messages name the products. Read
        # now, for the person it goes to (checked above), in their language;
        # never stored with the notification and never in an SMS.
        params[texts.PRODUCTS_PARAM] = names
        params[texts.PIECES_PARAM] = products.in_all(
            db, uuid.UUID(str(params["seller_order_id"])), user.language
        )
    shop = whose_part.shop_of(db, template, params)
    if shop:
        params[texts.PART_PARAM] = shop  # of an order from several shops (D-181)
    keys = _digital_keys(db, notification, user)
    if keys:
        # D-115: a released licence key reaches its buyer in Telegram too. Read
        # now, for the buyer only; never stored and never in an SMS.
        params[texts.DIGITAL_KEY_PARAM] = keys
    try:
        result = sender.send(
            telegram_id=user.telegram_id,
            template=template,
            params=params,
            language=user.language,
            idempotency_key=str(row.id),
            # Accept and Decline under a new order, a link to the order page
            # (D-102). Pressed later, each is checked again on the server.
            reply_markup=keyboards.for_notification(
                template, params if once else dict(notification.params), user.language
            ),
            # The ordered product's photo where one fits (D-113).
            photo_url=_order_photo(db, notification),
        )
    except PushSendError as exc:
        ambiguous = exc.status is PushStatus.UNKNOWN
        again = exc.code in RETRYABLE_PUSH_ERRORS and not (once and ambiguous)
        if again and attempts < MAX_DELIVERY_ATTEMPTS:
            _record(
                notification, channel, status=DeliveryStatus.RETRYING,
                reason=perhaps or exc.code.value,
            )  # fmt: skip
            raise DeliveryRetry(f"telegram:{exc.code.value}") from exc
        if again and (
            about is staff_news
            or _only_telegram(
                db,
                notification,
                user,
                ambiguous or perhaps is not None,
                alone=bool(row.payload.get("only_telegram")),
            )
        ):
            # An outage of a few minutes must not cost MarkX's staff their one message of
            # the day (D-146), nor one of half a day somebody who has nothing but Telegram
            # the news of an order (D-170): on with it in a row of its own, which begins when
            # this one ends, until `to_send` or `_still_true` says that it is over.
            _record(notification, channel, status=DeliveryStatus.RETRYING, reason=exc.code.value)
            notifications.enqueue(
                db,
                row.topic,
                dict(row.payload),
                run_after=_now() + staff_news.TRY_AGAIN_EVERY,
                line=row.line,
            )
            return
        final = DeliveryStatus.UNKNOWN if ambiguous else DeliveryStatus.FAILED
        with session_scope() as side:
            _write(side, notification, channel, status=final, reason=exc.code.value)
            if about is not None and exc.code is PushErrorCode.RECIPIENT_BLOCKED:
                about.email_instead(side, notification, user)
            if exc.code in _REFUSES:
                _refuses(side, user, _now())
            # A Telegram that refuses this person took nothing a moment ago either.
            if final is DeliveryStatus.FAILED and (perhaps is None or exc.code in _REFUSES):
                _the_next_way(side, notification, user)
        _log(notification, channel, final.value, exc.code.value)
        return
    except Exception as exc:
        # An adapter bug or an unexpected error: it may or may not have gone
        # out. Sent again, as any Telegram attempt that was interrupted.
        logger.warning(
            "the push adapter raised",
            extra={"notification_id": str(notification.id), "error": type(exc).__name__},
        )
        if attempts < MAX_DELIVERY_ATTEMPTS and not once:
            _record(notification, channel, status=DeliveryStatus.RETRYING, reason=Reason.SEND_ERROR)
            raise DeliveryRetry(f"telegram:{Reason.SEND_ERROR}") from exc
        _record(notification, channel, status=DeliveryStatus.UNKNOWN, reason=Reason.SEND_ERROR)
        _log(notification, channel, DeliveryStatus.UNKNOWN.value, Reason.SEND_ERROR)
        return
    with session_scope() as side:
        _write(
            side, notification, channel, status=DeliveryStatus.ACCEPTED, reason=resumed,
            provider_message_id=result.provider_message_id if result else None,
        )  # fmt: skip
        _refuses(side, user, None)
        # The delivery record D-034 introduced, kept for what reads it: the
        # notification as pushed, in the same commit as the outcome.
        side.add(
            Notification(
                user_id=user.id, channel="telegram",
                template=notification.template, params=notification.params,
            )
        )  # fmt: skip


# -- SMS ---------------------------------------------------------------------------------


def _sms_gate(
    db: Session, side: Session, notification: Notification, user: User, senders: Senders
) -> str | None:
    """Why this order alert is not sent by SMS now (first attempt only), or
    None. Runs under the number's advisory lock, in `side`."""
    # Telegram carries it, unless the person has none or no push provider exists.
    if (
        user.telegram_id is not None
        and settings_store.get_bool(db, "notifications.sms_only_without_telegram")
        and senders.push() is not None
    ):
        return Reason.TELEGRAM_PREFERRED
    refused = recipient_may_receive(db, notification, user)
    if refused is not None:
        return refused
    cooldown = settings_store.get_int(db, "notifications.sms_cooldown_seconds")
    now = _now()
    if cooldown > 0 and user.phone is not None:
        recent = side.scalar(
            select(func.count())
            .select_from(SmsMessage)
            .where(
                SmsMessage.phone_ref == sms.phone_reference(user.phone),
                SmsMessage.purpose == SmsPurpose.NOTIFICATION.value,
                SmsMessage.status.in_(_SMS_COOLDOWN_STATUSES),
                SmsMessage.created_at > now - timedelta(seconds=cooldown),
            )
        )
        if recent:
            return Reason.SMS_COOLDOWN
    # The person's hourly limit first, so one busy seller cannot spend the
    # day's budget; each counts in its own transaction (ratelimit.hit).
    try:
        ratelimit.hit(
            SMS_PERSON_BUCKET.format(user_id=user.id),
            settings_store.get_int(db, "notifications.sms_per_person_per_hour"),
            timedelta(hours=1),
        )
    except RateLimited:
        return Reason.SMS_PERSON_LIMIT
    try:
        ratelimit.hit(
            SMS_BUDGET_BUCKET,
            settings_store.get_int(db, "notifications.sms_daily_budget"),
            timedelta(days=1),
        )
    except RateLimited:
        logger.error("the daily notification SMS budget is spent; notification SMS stopped")
        return Reason.SMS_BUDGET
    return None


def _sms(
    db: Session, row: Outbox, notification: Notification, user: User, senders: Senders
) -> None:
    if not texts.has_text(notification.template):
        return  # not an order alert: SMS is never considered, nothing to record
    channel = DeliveryChannel.SMS
    existing = _current(notification.id, channel)
    if existing is not None and existing.status in FINAL_DELIVERY_STATUSES:
        return
    if existing is not None and existing.status == DeliveryStatus.SENDING:
        # Interrupted between "about to send" and "outcome stored": it may
        # have gone out. Never sent twice (at-most-once for SMS, D-092).
        _record(notification, channel, status=DeliveryStatus.UNKNOWN, reason=Reason.INTERRUPTED)
        _log(notification, channel, DeliveryStatus.UNKNOWN.value, Reason.INTERRUPTED)
        return
    if not get_config().sms_on or not settings_store.get_bool(db, "notifications.sms_enabled"):
        # SMS switched off for the whole server (D-101), or for notifications.
        _record(notification, channel, status=DeliveryStatus.SKIPPED, reason=Reason.SMS_DISABLED)
        return
    phone = user.phone
    if phone is None:
        _record(notification, channel, status=DeliveryStatus.SKIPPED, reason=Reason.NO_PHONE)
        return
    if recovery_codes.telegram_removal_waits(db, user.id):
        # The number goes with the Telegram account: it is somebody else's (D-135).
        _record(
            notification, channel, status=DeliveryStatus.SKIPPED,
            reason=Reason.NUMBER_BEING_REMOVED,
        )  # fmt: skip
        return
    if existing is not None and recipient_may_receive(db, notification, user) is not None:
        _record(notification, channel, status=DeliveryStatus.SKIPPED, reason=Reason.NOT_AUTHORIZED)
        return
    try:
        words = texts.render(notification.template, notification.params, user.language)
    except texts.UnsafeText:
        _record(notification, channel, status=DeliveryStatus.FAILED, reason=Reason.UNSAFE_TEXT)
        _log(notification, channel, DeliveryStatus.FAILED.value, Reason.UNSAFE_TEXT)
        return
    sender = senders.sms()
    with session_scope() as side:
        # Two notifications for one number at once wait for each other here,
        # so the cooldown sees the first before the second is decided.
        side.execute(
            text("select pg_advisory_xact_lock(hashtextextended(:key, 0))"),
            {"key": f"notification-sms:{sms.phone_reference(phone).hex()}"},
        )
        if existing is None:
            refused = _sms_gate(db, side, notification, user, senders)
            if refused is not None:
                _write(side, notification, channel, status=DeliveryStatus.SKIPPED, reason=refused)
                _log(notification, channel, DeliveryStatus.SKIPPED.value, refused)
                return
        record = sms.record_message(
            side,
            purpose=SmsPurpose.NOTIFICATION,
            phone=phone,
            text=words,
            provider=sender.provider,
            now=_now(),
            notification_id=notification.id,
        )
        side.flush()
        attempts = _write(
            side, notification, channel, status=DeliveryStatus.SENDING,
            provider=sender.provider, sms_message_id=record.id, new_attempt=True,
        ).attempts  # fmt: skip
    # Committed: the record says `pending` and the delivery `sending` before
    # the provider hears anything.
    with session_scope() as side:
        record = side.get(SmsMessage, record.id) or record
        try:
            result = sms.send_recorded(side, record, sender, phone=phone, text=words)
        except sms.SmsSendError as exc:
            if exc.status is SmsStatus.UNKNOWN:
                _write(side, notification, channel, status=DeliveryStatus.UNKNOWN,
                       reason=exc.code.value)  # fmt: skip
                _log(notification, channel, DeliveryStatus.UNKNOWN.value, exc.code.value)
                return
            if exc.code in RETRYABLE_SMS_ERRORS and attempts < MAX_DELIVERY_ATTEMPTS:
                _write(side, notification, channel, status=DeliveryStatus.RETRYING,
                       reason=exc.code.value)  # fmt: skip
                side.commit()
                raise DeliveryRetry(f"sms:{exc.code.value}") from exc
            _write(side, notification, channel, status=DeliveryStatus.FAILED, reason=exc.code.value)
            _log(notification, channel, DeliveryStatus.FAILED.value, exc.code.value)
            return
        _write(
            side, notification, channel, status=DeliveryStatus.ACCEPTED,
            provider_message_id=result.provider_message_id,
        )  # fmt: skip


# -- the outbox handler ------------------------------------------------------------------


def deliver(db: Session, row: Outbox, senders: Senders) -> None:
    """Carry one notification to every outside channel it is due on. Raises
    DeliveryRetry when a channel should be tried again; channels already
    decided are never tried twice."""
    payload: dict[str, Any] = row.payload
    notification = db.get(Notification, uuid.UUID(str(payload["notification_id"])))
    if notification is None:
        return  # the person's account, and its notifications, were deleted
    user = db.get(User, notification.user_id)
    if user is None:
        return
    if notification.template in reminders.TEMPLATES and not reminders.may_send(_now()):
        # The worker comes to it late in the evening (D-139): in the morning.
        notifications.enqueue(
            db, row.topic, dict(row.payload), run_after=reminders.next_opening(_now()),
            line=row.line,
        )  # fmt: skip
        return
    retry: list[str] = []
    for channel in (_telegram, _sms):
        try:
            channel(db, row, notification, user, senders)
        except DeliveryRetry as exc:
            retry.append(str(exc))
    if retry:
        raise DeliveryRetry(", ".join(retry))
