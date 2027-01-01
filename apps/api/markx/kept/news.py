"""Sending to whoever keeps an order without an account (D-167): the order's link by email, what
becomes of the order in Telegram, on the phone (D-203) or by email, and the links of an address's open orders.

The rules are those of the news for a buyer with an account (`order_email`, D-166): once at most
(`kept_order_news` says `sending` before anybody outside hears anything), only while it is still
true, in Telegram, on the phone or by email and never in two of them, inside the same part of the day's emails, where a
shop's new order comes first. No log and no error names a number or an address.
"""

from __future__ import annotations

import logging
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import exists, func, select
from sqlalchemy.orm import Session

from markx.accounts import email_links
from markx.accounts.models import AccountDeletion
from markx.core import settings_store
from markx.core.config import get_config
from markx.core.db import session_scope
from markx.delivery.models import Shipment
from markx.kept import service as keeping
from markx.kept import texts as kept_texts
from markx.notifications import email, order_email, order_email_texts, texts
from markx.notifications import service as notifications
from markx.notifications.delivery import Reason, telegram_is_away
from markx.notifications.models import EmailPurpose, EmailRecord, EmailStatus, Outbox
from markx.notifications.push import (
    RETRYABLE_PUSH_ERRORS,
    PushSendError,
    PushStatus,
    get_push_sender,
)
from markx.orders import last_days, when_sent, whose_part
from markx.orders.models import (
    KeptChannel,
    KeptNewsStatus,
    KeptOrder,
    KeptOrderNews,
    KeptStop,
    Order,
    SellerOrder,
)
from markx.phones import news as phone_news
from markx.phones import service as phones
from markx.phones.sender import get_phone_sender
from markx.telegram_bot import kept as bot

logger = logging.getLogger("markx.kept.news")

# After so many tries the same news goes by email where one is kept. Where none is, Telegram is
# tried on until a day has passed, or the news is no longer true (D-170, as P-170-1).
TELEGRAM_TRIES = 5
TRY_ON_EVERY = timedelta(minutes=10)
WAITS = tuple(timedelta(seconds=30 * 2**n) for n in range(TELEGRAM_TRIES))


def _note(
    news_id: uuid.UUID, status: KeptNewsStatus, reason: str | None = None, *, attempt: bool = False,
    side: Session | None = None,
) -> int:  # fmt: skip
    """How it stands with one message, committed at once unless `side` commits. Returns the tries
    so far."""
    if side is None:
        with session_scope() as own:
            return _note(news_id, status, reason, attempt=attempt, side=own)
    news = side.get(KeptOrderNews, news_id, with_for_update=True)
    if news is None:
        return 0
    news.status, news.reason, news.updated_at = status.value, reason, datetime.now(UTC)
    news.attempts += 1 if attempt else 0
    side.flush()
    logger.info(
        "news of a kept order",
        extra={"news_id": str(news_id), "news_status": status.value, "reason": reason},
    )
    return news.attempts


def _goes_soon(db: Session, order: Order) -> bool:
    """Whether its buyer can still call the deletion back (D-204)."""
    return bool(
        db.scalar(
            select(
                exists().where(
                    AccountDeletion.order_id == order.id,
                    AccountDeletion.called_back_at.is_(None),
                    AccountDeletion.done_at.is_(None),
                )
            )
        )
    )


def _ready(db: Session, row: Outbox) -> tuple[KeptOrderNews, KeptOrder, Order] | None:
    """The message, if it is still to be sent and still true; else it is ended here."""
    news = db.get(KeptOrderNews, uuid.UUID(str(row.payload["news_id"])))
    if news is None or news.status not in (KeptNewsStatus.PENDING, KeptNewsStatus.SENDING):
        return None
    if news.status == KeptNewsStatus.SENDING:
        _note(news.id, KeptNewsStatus.UNKNOWN, "interrupted")  # it may have gone out
        return None
    kept = db.get(KeptOrder, news.kept_order_id)
    order = db.get(Order, kept.order_id) if kept is not None else None
    now = datetime.now(UTC)
    if (
        kept is None
        or order is None
        or kept.stopped_at is not None
        or kept.forgotten_at is not None
    ):
        _note(news.id, KeptNewsStatus.SKIPPED, "stopped")
        return None
    if kept.corrected_at is not None and kept.corrected_at > news.created_at:
        _note(news.id, KeptNewsStatus.SKIPPED, "corrected")
        return None
    true = (
        keeping.is_open(db, order, now)
        if news.template == keeping.LINK
        else _goes_soon(db, order)
        if news.template == keeping.LEAVING
        else order_email.still_true(
            db, news.template, {"seller_order_id": str(news.seller_order_id)}, now
        )
    )
    if not true:
        _note(news.id, KeptNewsStatus.SKIPPED, "no_longer_true")
        return None
    return news, kept, order


def _claim(side: Session, news: KeptOrderNews, kept: KeptOrder) -> int | None:
    """The last look before it goes out, in the transaction that writes `sending`: the number of
    tries, or None when the order was stopped, corrected or forgotten since it was read. Whoever
    does one of these waits for it, or it finds what they did."""
    still = side.scalar(select(KeptOrder).where(KeptOrder.id == kept.id).with_for_update())
    row = side.get(KeptOrderNews, news.id, with_for_update=True)
    if still is None or row is None or row.status != KeptNewsStatus.PENDING:
        return None
    if (
        still.stopped_at is not None
        or (still.telegram_id, still.phone_id, still.email)
        != (kept.telegram_id, kept.phone_id, kept.email)
        or (still.corrected_at is not None and still.corrected_at > row.created_at)
    ):
        _note(news.id, KeptNewsStatus.SKIPPED, "stopped", side=side)
        return None
    return _note(news.id, KeptNewsStatus.SENDING, attempt=True, side=side)


def _again(db: Session, row: Outbox, news: KeptOrderNews, when: datetime, **more: Any) -> bool:
    """Later once more; False when a day has passed."""
    if when - news.created_at > order_email.GIVE_UP:
        return False
    notifications.enqueue(db, row.topic, {**row.payload, **more}, run_after=when)
    return True


# -- Telegram --------------------------------------------------------------------------------------


def _next_place(db: Session, order: Order, channel: KeptChannel) -> KeptOrder | None:
    """Where the order is kept after this one (`keeping.WAYS`), and can be heard of."""
    for way in keeping.WAYS[keeping.WAYS.index(channel) + 1 :]:
        there = keeping.of(db, order, way)
        if keeping.hears(db, there):
            return there
    return None


def _the_next_way(
    db: Session, news: KeptOrderNews, order: Order, channel: KeptChannel = KeptChannel.TELEGRAM
) -> None:
    """This one certainly did not take it: the next, where the order is kept there too. That the
    code is a new one (D-174) no email says: it stands on the page of the order."""
    there = _next_place(db, order, channel)
    if there is None or (news.template == keeping.NEW_CODE and there.channel == KeptChannel.EMAIL):
        if channel is KeptChannel.PHONE:
            _on_with_telegram(db, news, order)
        return
    keeping.tell(db, there, news.template, news.seller_order_id, datetime.now(UTC))


def _given_up_in_telegram(db: Session, news: KeptOrderNews, order: Order) -> KeptOrderNews | None:
    """The same news in Telegram, which was only away when it was given up for the phone."""
    there = keeping.of(db, order, KeptChannel.TELEGRAM)
    if there is None or not keeping.hears(db, there):
        return None
    return db.scalar(
        select(KeptOrderNews)
        .where(
            KeptOrderNews.kept_order_id == there.id,
            KeptOrderNews.template == news.template,
            KeptOrderNews.seller_order_id.is_not_distinct_from(news.seller_order_id),
            KeptOrderNews.status == KeptNewsStatus.FAILED.value,
            KeptOrderNews.reason.in_([code.value for code in RETRYABLE_PUSH_ERRORS]),
            KeptOrderNews.created_at > datetime.now(UTC) - order_email.GIVE_UP,
        )
        .order_by(KeptOrderNews.created_at.desc())
        .limit(1)
        .with_for_update()
    )


def _on_with_telegram(db: Session, news: KeptOrderNews, order: Order) -> None:
    """No phone took it, and no email says it. Where Telegram was only away, it is tried on there for
    a day, as for everybody whom nothing else reaches (D-170)."""
    before = _given_up_in_telegram(db, news, order)
    if before is None:
        return
    before.status, before.updated_at = KeptNewsStatus.PENDING.value, datetime.now(UTC)
    db.flush()
    notifications.enqueue(
        db, keeping.TOPICS[KeptChannel.TELEGRAM],
        {"news_id": str(before.id), "deferred": 0, "only_telegram": True},
        run_after=datetime.now(UTC) + TRY_ON_EVERY,
    )  # fmt: skip


def handle_telegram(db: Session, row: Outbox) -> None:
    ready = _ready(db, row)
    if ready is None:
        return
    news, kept, order = ready
    sender = get_push_sender()
    if sender is None:
        _note(news.id, KeptNewsStatus.FAILED, "telegram_provider_not_configured")
        _the_next_way(db, news, order)
        return
    assert kept.telegram_id is not None
    # The phone was tried already, and did not take it (`_on_with_telegram`).
    another = not row.payload.get("only_telegram") and _next_place(db, order, KeptChannel.TELEGRAM)
    if (
        news.attempts >= TELEGRAM_TRIES
        and not another
        and telegram_is_away(db)
        and _again(db, row, news, datetime.now(UTC) + TRY_ON_EVERY)
    ):
        return
    with session_scope() as side:
        tries = _claim(side, news, kept)
    if tries is None:
        return
    try:
        sender.send(
            telegram_id=kept.telegram_id, template=news.template,
            params=_params(db, news, order), language=kept.language,
            idempotency_key=str(news.id), reply_markup=bot.buttons(kept, order),
        )  # fmt: skip
    except PushSendError as exc:
        if exc.status is PushStatus.UNKNOWN:
            _note(news.id, KeptNewsStatus.UNKNOWN, exc.code.value)  # never a second one
            return
        wait = WAITS[tries - 1] if tries < TELEGRAM_TRIES else TRY_ON_EVERY
        if (
            exc.code in RETRYABLE_PUSH_ERRORS
            and (tries < TELEGRAM_TRIES or not another)
            and _again(db, row, news, datetime.now(UTC) + wait)
        ):
            _note(news.id, KeptNewsStatus.PENDING, exc.code.value)
            return
        _note(news.id, KeptNewsStatus.FAILED, exc.code.value)
        if another:
            _the_next_way(db, news, order)
        return
    except Exception as exc:
        logger.warning("the push adapter raised", extra={"error": type(exc).__name__})
        _note(news.id, KeptNewsStatus.UNKNOWN, "send_error")
        return
    _note(news.id, KeptNewsStatus.ACCEPTED)


# -- on the phone (D-203) --------------------------------------------------------------------------


def handle_phone(db: Session, row: Outbox) -> None:
    ready = _ready(db, row)
    if ready is None:
        return
    news, kept, order = ready
    phone, carrier = phones.of_order(db, kept), get_phone_sender()
    if phone is None or carrier is None:
        _note(news.id, KeptNewsStatus.SKIPPED, phone_news.Reason.NO_PHONE)
        _the_next_way(db, news, order, KeptChannel.PHONE)
        return
    language, params = kept.language, _params(db, news, order)
    message = phone_news.short(
        phone_news.title(news.template, order.code, language),
        order_email_texts.lines(news.template, params, language),
        path=keeping.link_of(kept, order, language).removeprefix(
            get_config().public_origin.rstrip("/")
        ),
        language=language, tag=str(news.id), lives=timedelta(days=1), urgent=False,
    )  # fmt: skip
    with session_scope() as side:
        tries = _claim(side, news, kept)
    if tries is None:
        return
    outcome = phone_news.to_each(carrier, [phone], message)
    if outcome.took:
        _note(news.id, KeptNewsStatus.ACCEPTED)
        return
    # Whom nothing else reaches is tried on for a day (D-170).
    alone = not _next_place(db, order, KeptChannel.PHONE) and not _given_up_in_telegram(
        db, news, order
    )
    wait = phone_news.WAITS[tries - 1] if tries < phone_news.TRIES else TRY_ON_EVERY
    if (
        outcome.again
        and (tries < phone_news.TRIES or alone)
        and _again(db, row, news, datetime.now(UTC) + wait)
    ):
        _note(news.id, KeptNewsStatus.PENDING, outcome.reason)
        return
    if outcome.gone:
        with session_scope() as side:
            phones.forget(side, outcome.gone)
    if outcome.perhaps:  # never a second one
        _note(news.id, KeptNewsStatus.UNKNOWN, outcome.reason)
        return
    _note(news.id, KeptNewsStatus.FAILED, outcome.reason)
    _the_next_way(db, news, order, KeptChannel.PHONE)


def _params(db: Session, news: KeptOrderNews, order: Order) -> dict[str, str]:
    """What the words are filled with: the order's code; and of goods that go to another town the
    day on which they should arrive, as the parcel has it now (D-180)."""
    out = {"order_code": order.code}
    if news.template in texts.SENT_FAR:
        day = db.scalar(
            select(Shipment.arrives_on).where(Shipment.seller_order_id == news.seller_order_id)
        )
        if day is not None:
            out["arrives_on"] = day.isoformat()
    if news.template in texts.WAITS_FOR_AN_ANSWER:
        about = {"seller_order_id": str(news.seller_order_id)}
        now_said = when_sent.as_it_is_now(db, news.template, about, datetime.now(UTC)) or {}
        if "answer_until" in now_said:
            out["answer_until"] = now_said["answer_until"]
    if news.template in texts.SAYS_UNTIL_WHEN and news.seller_order_id is not None:
        part = db.get(SellerOrder, news.seller_order_id, populate_existing=True)
        end = last_days.last_days_of(db, [part]).get(part.id) if part is not None else None
        if end is not None:
            out["last_day"] = end.isoformat()  # D-184
        if part is not None and news.template in texts.SAYS_WHEN_CLOSED:
            out |= last_days.not_there(db, part, datetime.now(UTC))  # D-186, D-187
    if news.seller_order_id is not None:
        shop = whose_part.shops(db, [news.seller_order_id]).get(news.seller_order_id)
        if shop:
            out[texts.PART_PARAM] = shop  # of an order from several shops (D-181)
    return out


# -- email -----------------------------------------------------------------------------------------


def _full(db: Session, ref: bytes, now: datetime) -> bool:
    """Whether this address has had its share of 24 hours of all orders without an account."""
    had = db.scalar(
        select(func.count())
        .select_from(EmailRecord)
        .where(
            EmailRecord.email_ref == ref,
            EmailRecord.user_id.is_(None),
            EmailRecord.purpose == EmailPurpose.ORDER.value,
            EmailRecord.status != EmailStatus.FAILED.value,
            EmailRecord.created_at > now - email.TOTAL_WINDOW,
        )
    )
    return int(had or 0) >= keeping.EMAILS_PER_ADDRESS_PER_DAY


def _around(db: Session) -> dict[str, str]:
    return {
        "contact": settings_store.get_text(db, "support.contact"),
        "origin": get_config().public_origin,
    }


def _message(
    db: Session, news: KeptOrderNews, kept: KeptOrder, order: Order
) -> email.OutgoingEmail:
    assert kept.email is not None
    language = kept.language
    common = {
        "to": kept.email, "language": language,
        "link": keeping.link_of(kept, order, language),
        "stop": keeping.end_link(kept, language),
        "not_mine": keeping.end_link(kept, language, not_mine=True),
        **_around(db),
    }  # fmt: skip
    if news.template == keeping.LINK:
        closed = keeping.when_it_answers(db, order, language, datetime.now(UTC))
        return kept_texts.link_email(closed=closed, code=order.code, **common)
    return kept_texts.news_email(template=news.template, params=_params(db, news, order), **common)


def handle_email(db: Session, row: Outbox) -> None:
    ready = _ready(db, row)
    if ready is None:
        return
    news, kept, order = ready
    if not get_config().email_on:
        _note(news.id, KeptNewsStatus.SKIPPED, "email_off")
        return
    now = datetime.now(UTC)
    wait = email.pause(db, now)
    if wait is not None:
        if not _again(db, row, news, wait.until):
            _note(news.id, KeptNewsStatus.FAILED, "email_gave_up")
        return
    assert kept.email is not None
    assert kept.email_ref is not None
    if keeping.refused_lately(db, kept.email_ref, now):
        _note(news.id, KeptNewsStatus.SKIPPED, "not_mine")
        return
    if _full(db, kept.email_ref, now):
        _note(news.id, KeptNewsStatus.SKIPPED, "email_address_daily_limit")
        return
    message = _message(db, news, kept, order)
    with session_scope() as side:
        if _claim(side, news, kept) is None:
            return
        # Counted for the inbox, as "This is not mine" is.
        record = email.reserve(
            side, purpose=EmailPurpose.ORDER, address=email_links.inbox_of(kept.email),
            user_id=None, now=now,
        )  # fmt: skip
        if isinstance(record, email.NoRoom):
            # The link was promised on the page: it waits until there is room again. News do not.
            waits = news.template == keeping.LINK and _again(
                db, row, news, now + timedelta(hours=1)
            )
            status = KeptNewsStatus.PENDING if waits else KeptNewsStatus.SKIPPED
            _note(news.id, status, Reason.EMAIL_PART_USED, side=side)
            return
        record_id = record.id
    try:
        email.send_reserved(record_id, email.get_email_sender(), message)
    except email.EmailSendError as exc:
        if exc.status is not EmailStatus.FAILED:
            _note(news.id, KeptNewsStatus.UNKNOWN, exc.code.value)
            return
        again = email.when_again(db, exc.code, int(row.payload.get("deferred", 0)))
        if again is not None and _again(db, row, news, again.when, deferred=again.deferred):
            _note(news.id, KeptNewsStatus.PENDING, exc.code.value)
        else:
            _note(news.id, KeptNewsStatus.FAILED, exc.code.value)
        return
    _note(news.id, KeptNewsStatus.ACCEPTED)


# -- "I lost my order" -------------------------------------------------------------------------------


def handle_lost(db: Session, row: Outbox) -> None:
    """One email with the links of the open orders at one address, or none when there is no such
    order: whoever asked was told the same."""
    payload: dict[str, Any] = row.payload
    now = datetime.now(UTC)
    if not get_config().email_on:
        return
    found: list[tuple[KeptOrder, Order]] = []
    for kept_id in payload["kept_ids"]:
        kept = db.get(KeptOrder, uuid.UUID(str(kept_id)))
        order = db.get(Order, kept.order_id) if kept is not None else None
        if kept is None or order is None or kept.email is None:
            continue
        if kept.stop_reason != KeptStop.NOT_MINE and keeping.is_open(db, order, now):
            found.append((kept, order))
    # An address that was corrected since is another one.
    address = found[0][0].email if found else None
    found = [(kept, order) for kept, order in found if kept.email == address]
    if address is None:
        return

    def later(when: datetime, deferred: int) -> None:
        if when - datetime.fromisoformat(str(payload["asked_at"])) <= order_email.GIVE_UP:
            notifications.enqueue(db, row.topic, {**payload, "deferred": deferred}, run_after=when)

    wait = email.pause(db, now)
    if wait is not None:
        later(wait.until, int(payload.get("deferred", 0)))
        return
    ref = keeping.inbox_ref(address)
    if keeping.refused_lately(db, ref, now) or _full(db, ref, now):
        return
    language = str(payload["language"])
    message = kept_texts.lost_email(
        to=address, language=language,
        orders=[
            (order.code, keeping.link_of(kept, order, language),
             keeping.end_link(kept, language, not_mine=True))
            for kept, order in found
        ],
        **_around(db),
    )  # fmt: skip
    with session_scope() as side:
        record = email.reserve(
            side, purpose=EmailPurpose.ORDER, address=email_links.inbox_of(address),
            user_id=None, now=now,
        )  # fmt: skip
        if not isinstance(record, email.NoRoom):
            record_id = record.id
    if isinstance(record, email.NoRoom):
        later(now + timedelta(hours=1), int(payload.get("deferred", 0)))
        return
    try:
        email.send_reserved(record_id, email.get_email_sender(), message)
    except email.EmailSendError as exc:
        if exc.status is EmailStatus.FAILED:
            again = email.when_again(db, exc.code, int(payload.get("deferred", 0)))
            if again is not None:
                later(again.when, again.deferred)
