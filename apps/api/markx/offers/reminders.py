"""A shop never disappears without a warning (D-139).

A product whose price nobody confirmed for `offers.stale_after_days` is hidden
from buyers (`service.mark_stale_offers`). Its shop is told three days before,
one day before, and when it has happened: one message for all its products, at
most one a day, between 8:00 and 20:00 in Addis Ababa.

`where_it_stands` is the one answer to "how many, and when": the messages, the
top of the Seller centre and the staff's list all ask it, so they never differ.
What counts is what buyers can order now: a product they see, with a piece free, or
one that is made to order or digital. A shop that is suspended, closed or paused
for an unpaid bill has nothing on sale, and is told nothing.

**Nothing is hidden unannounced.** `may_be_hidden` lets the job that hides products
wait for one whose shop was not told on an earlier day: because the worker stood
still, or because staff shortened the time (at most `WAIT` longer).

**Nothing twice.** A reminder is one row for a shop and a day, and what each
product was told about is noted beside it, both in the transaction that writes the
messages. A worker that stops in the middle has done all of it or none. A message
that has to wait for the morning is that day's message; it is dropped when the day
has more to say.

**Nothing late or wrong.** Between the message and its sending the shop may have
confirmed. So Telegram and email ask again (`still_true`) and send the numbers of
that moment, or nothing.
"""

from __future__ import annotations

import logging
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from typing import Any

from sqlalchemy import Row, Select, and_, case, exists, func, or_, select, text, union_all, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session, aliased

from markx.accounts.models import User, UserStatus
from markx.accounts.permissions import SELLER_PERMISSIONS, SellerCapability
from markx.catalog import visibility
from markx.catalog.models import Product, ProductVariant
from markx.core import settings_store
from markx.core.config import get_config
from markx.core.db import session_scope
from markx.notifications import email, email_texts, texts
from markx.notifications import service as notifications
from markx.notifications.models import EmailPurpose, EmailStatus, Notification, Outbox
from markx.offers import family
from markx.offers.models import Inventory, Offer, OfferStatus, PriceReminder, PriceReminderOffer
from markx.orders.deadlines import ADDIS_ABABA
from markx.sellers import opening
from markx.sellers.models import Seller, SellerMember, SellerRole, SellerStatus, Store

logger = logging.getLogger("markx.offers.reminders")

TOPIC_EMAIL = "email.price_reminder"

ENDING = "seller.prices_ending"
HIDDEN = "seller.prices_hidden"
BOTH = "seller.prices_hidden_and_ending"
TEMPLATES = frozenset({ENDING, HIDDEN, BOTH})

# PROVISIONAL (P-139-1): how many days before.
WARN_DAYS = (3, 1)
# PROVISIONAL (P-139-2): when a message may go out, Addis Ababa time.
OPENS, CLOSES = time(8), time(20)
# PROVISIONAL (P-139-6): how much longer a product that nobody was warned about stays.
WAIT = timedelta(days=7)
# PROVISIONAL (P-139-7): of the notices that may go by email in a day (D-130), at most
# this share is about prices: what changed about somebody's sign-in goes first.
EMAIL_SHARE = 0.5
_BATCH = 200
_AT_ONCE = 1000
# An email that could not go out is given up after this. The Seller centre says it all
# the same, and staff see the shop among those to call.
GIVE_UP = timedelta(hours=24)


# -- the clock ----------------------------------------------------------------------------


def _now() -> datetime:
    return datetime.now(UTC)


def today(now: datetime) -> date:
    return now.astimezone(ADDIS_ABABA).date()


def may_send(now: datetime) -> bool:
    return OPENS <= now.astimezone(ADDIS_ABABA).time() < CLOSES


def next_opening(now: datetime) -> datetime:
    """When a message that may not go out now may go out."""
    local = now.astimezone(ADDIS_ABABA)
    day = local.date() if local.time() < OPENS else local.date() + timedelta(days=1)
    return datetime.combine(day, OPENS, ADDIS_ABABA)


# -- how it stands -------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Prices:
    """A shop's products that are hidden, and that will be within `WARN_DAYS`."""

    hidden: int
    soon: int
    # The first day on which one of `soon` is hidden, and since when one is.
    first_day: date | None
    hidden_from: date | None
    limit_days: int

    @property
    def template(self) -> str | None:
        if self.hidden:
            return BOTH if self.soon else HIDDEN
        return ENDING if self.soon else None

    def params(self) -> dict[str, Any]:
        return {
            "hidden": self.hidden, "soon": self.soon, "limit_days": self.limit_days,
            "first_day": self.first_day.isoformat() if self.first_day else None,
        }  # fmt: skip


def _limit(db: Session) -> int:
    return settings_store.get_int(db, "offers.stale_after_days")


def warn_days(limit: int) -> list[int]:
    """A price that may stand for two days is not warned about three days before."""
    return [days for days in WARN_DAYS if days < limit]


def _confirmed_before(now: datetime, limit: int, days: int) -> datetime:
    """What was confirmed before this is hidden at the latest `days` days from today,
    counted in days of the calendar: "three days before" is three days before."""
    return _day_begins(now, days + 1) - timedelta(days=limit)


def _day_begins(now: datetime, days: int) -> datetime:
    return datetime.combine(today(now) + timedelta(days=days), time.min, ADDIS_ABABA)


def _on_sale() -> Any:
    """What a buyer could order if its price were confirmed."""
    return and_(
        visibility.shown_to_buyers(),
        ProductVariant.is_active,
        or_(
            Offer.made_to_order_days.is_not(None),
            Offer.digital_delivery.is_not(None),
            Inventory.on_hand > Inventory.reserved,
        ),
    )


def _trades() -> Any:
    """PROVISIONAL (P-139-3): a shop paused for an unpaid bill (D-116) sells nothing
    now. What was hidden meanwhile is said on the day it sells again."""
    return and_(
        _is_open_for_trade(),
        Seller.away_since.is_(None),  # D-171: nobody warns a shop that is away
    )


def _is_open_for_trade() -> Any:
    return and_(Seller.status == SellerStatus.ACTIVE, Seller.bill_paused_at.is_(None))


def can_be_ordered(db: Session, product_id: uuid.UUID) -> bool:
    """Whether some shop sells this product at this moment."""
    return db.scalar(sells_now(product_id, Offer.id).limit(1)) is not None


def sells_now(product_id: uuid.UUID, *columns: Any) -> Select[Any]:
    """The offers of this product that a buyer can order at this moment."""
    return (
        select(*columns)
        .select_from(Offer)
        .join(ProductVariant, ProductVariant.id == Offer.variant_id)
        .join(Product, Product.id == ProductVariant.product_id)
        .join(Seller, Seller.id == Offer.seller_id)
        .outerjoin(Inventory, Inventory.offer_id == Offer.id)
        .where(Product.id == product_id, Offer.status == OfferStatus.ACTIVE)
        .where(_on_sale(), _is_open_for_trade(), opening.takes_orders())
    )


def _soon(now: datetime, limit: int) -> Any:
    days = warn_days(limit)
    if not days:
        return text("false")
    return and_(
        Offer.status == OfferStatus.ACTIVE,
        Offer.price_confirmed_at < _confirmed_before(now, limit, max(days)),
    )


def _warned(now: datetime, limit: int) -> Any:
    """On an earlier day the shop was told that this product will be hidden."""
    return exists().where(
        PriceReminderOffer.offer_id == Offer.id,
        PriceReminderOffer.price_confirmed_at == Offer.price_confirmed_at,
        PriceReminderOffer.limit_days == limit,
        PriceReminderOffer.first_told_on < today(now),
        _not_away_since(
            func.timezone("Africa/Addis_Ababa", Seller.returned_at)
            >= PriceReminderOffer.first_told_on + 1
        ),
    )


def _not_away_since(before: Any) -> Any:
    """What a shop was told, or what waited, before it was away counts no more (D-171): it comes
    back, and hears of its prices anew. `before`: that `Seller.returned_at` is later than it."""
    # Of this offer's shop: tied to the offer and to what it was told, wherever it stands.
    return ~(
        exists().where(Seller.id == Offer.seller_id, before).correlate(Offer, PriceReminderOffer)
    )


def may_be_hidden(db: Session, now: datetime, limit: int) -> Any:
    """For the job that hides products (`service.mark_stale_offers`), on `Offer`: its
    shop was warned before today, or nobody has to be, or it has waited long enough
    since the job first found it due (`note_unwarned`)."""
    if not warn_days(limit):
        return _shop_is_there(db, now)
    sells = (
        exists()
        .where(
            Inventory.offer_id == Offer.id,
            ProductVariant.id == Offer.variant_id,
            Product.id == ProductVariant.product_id,
            Seller.id == Offer.seller_id,
            _on_sale(),
            _trades(),
        )
        .correlate(Offer)
    )
    # A size that is sold out goes with the others of its product, and not before them (D-209).
    other, its, left = aliased(Offer), aliased(ProductVariant), aliased(Inventory)
    another_size_sells = (
        exists()
        .where(
            ProductVariant.id == Offer.variant_id,
            Product.id == ProductVariant.product_id,
            Product.choices.is_not(None),
            its.product_id == Product.id,
            other.variant_id == its.id,
            other.status == OfferStatus.ACTIVE,
            left.offer_id == other.id,
            left.on_hand > left.reserved,
        )
        .correlate(Offer)
    )
    waited = and_(
        Offer.due_unwarned_at >= Offer.price_confirmed_at,
        Offer.due_unwarned_at < now - WAIT,
        _not_away_since(Seller.returned_at > Offer.due_unwarned_at),
    )
    return and_(
        _shop_is_there(db, now), or_(waited, _warned(now, limit), and_(~sells, ~another_size_sells))
    )


def _shop_is_there(db: Session, now: datetime) -> Any:
    """On `Offer`: while its shop is away (D-171) its goods stay to be seen, with old prices too.
    A shop says for how long. One that MarkX has as away says nothing: its goods stay for as long
    as a shop can be away at most, and then go as those of any other (D-173)."""
    at_most = timedelta(days=settings_store.get_int(db, "sellers.away_at_most_days"))
    return ~(
        exists()
        .where(
            Seller.id == Offer.seller_id,
            Seller.away_since.is_not(None),
            or_(Seller.away_by == "shop", Seller.away_since > now - at_most),
        )
        .correlate(Offer)
    )


def note_unwarned(db: Session, now: datetime, cutoff: datetime) -> None:
    """After the job has hidden what it may: what is due and stays, because its shop was
    not warned, waits from now on. What is not due any more, because staff let a price
    stand longer again, waits no more. Somebody's hand on the product (a row that is
    locked) is not waited for; the next run notes it."""
    begins = and_(
        Offer.price_confirmed_at < cutoff,
        _shop_is_there(db, now),
        or_(
            Offer.due_unwarned_at.is_(None),
            Offer.due_unwarned_at < Offer.price_confirmed_at,
            ~_not_away_since(Seller.returned_at > Offer.due_unwarned_at),
        ),
    )
    ends = and_(Offer.price_confirmed_at >= cutoff, Offer.due_unwarned_at.is_not(None))
    for change, since in ((begins, now), (ends, None)):
        ids = list(
            db.scalars(
                select(Offer.id)
                .where(Offer.status == OfferStatus.ACTIVE, change)
                .order_by(Offer.id)
                .with_for_update(key_share=True, skip_locked=True)
            )
        )
        for start in range(0, len(ids), _AT_ONCE):
            db.execute(
                update(Offer)
                .where(Offer.id.in_(ids[start : start + _AT_ONCE]))
                .values(due_unwarned_at=since, updated_at=Offer.updated_at)
                .execution_options(synchronize_session=False)
            )


def _figures(now: datetime, limit: int) -> Any:
    """One line for each shop that has something to be told."""
    soon, hidden = _soon(now, limit), Offer.status == OfferStatus.STALE
    # The day it goes: when its time is over, but the day after the first warning at the
    # earliest (`may_be_hidden`); and that comes tomorrow where today's message has gone
    # without it.
    length = timedelta(days=limit)
    _, untold = _untold(now, limit)
    too_late_today = and_(
        untold,
        exists().where(PriceReminder.seller_id == Offer.seller_id, PriceReminder.day == today(now)),
    )
    goes = func.greatest(
        Offer.price_confirmed_at,
        case(
            (_warned(now, limit), _day_begins(now, 0) - length),
            (too_late_today, _day_begins(now, 2) - length),
            else_=_day_begins(now, 1) - length,
        ),
    )
    return (
        select(
            Offer.seller_id,
            # A product in several sizes counts once (D-209).
            func.count(family.LINE.distinct()).filter(hidden).label("hidden"),
            func.count(family.LINE.distinct()).filter(soon).label("soon"),
            func.min(goes).filter(soon).label("first"),
            # Before `hidden_at` was written, the last change was the nearest to it.
            func.min(func.coalesce(Offer.hidden_at, Offer.updated_at))
            .filter(hidden)
            .label("since"),
        )
        .join(Inventory, Inventory.offer_id == Offer.id)
        .join(ProductVariant, ProductVariant.id == Offer.variant_id)
        .join(Product, Product.id == ProductVariant.product_id)
        .join(Seller, Seller.id == Offer.seller_id)
        .where(or_(hidden, soon), _on_sale(), _trades())
        .group_by(Offer.seller_id)
    )


def _prices(row: Row[Any] | None, now: datetime, limit: int) -> Prices:
    if row is None:
        return Prices(0, 0, None, None, limit)

    return Prices(
        row.hidden, row.soon,
        today(row.first + timedelta(days=limit)) if row.first is not None else None,
        today(row.since) if row.since is not None else None, limit,
    )  # fmt: skip


def where_it_stands(db: Session, seller_id: uuid.UUID, now: datetime) -> Prices:
    limit = _limit(db)
    return _prices(
        db.execute(_figures(now, limit).where(Offer.seller_id == seller_id)).one_or_none(),
        now, limit,
    )  # fmt: skip


# -- the messages --------------------------------------------------------------------------


def _untold(now: datetime, limit: int) -> Any:
    """Products that reached a stage their shop was not told about: since the price was
    last confirmed, no message counted them at this stage or a later one. When staff
    change how long a price may stand, the warnings begin anew."""
    days = warn_days(limit)
    # 0: hidden; else for how many days before it is counted now.
    stages = [
        (Offer.price_confirmed_at < _confirmed_before(now, limit, n), n) for n in sorted(days)
    ]
    stage = case((Offer.status == OfferStatus.STALE, 0), *stages, else_=99)
    return stage, ~exists().where(
        PriceReminderOffer.offer_id == Offer.id,
        PriceReminderOffer.price_confirmed_at == Offer.price_confirmed_at,
        PriceReminderOffer.days_before <= stage,
        or_(
            PriceReminderOffer.days_before == 0,
            and_(
                PriceReminderOffer.limit_days == limit,
                _not_away_since(Seller.returned_at > PriceReminderOffer.updated_at),
            ),
        ),
    )


def _reachable(now: datetime, limit: int, *columns: Any) -> Any:
    hidden = Offer.status == OfferStatus.STALE
    return (
        select(*columns)
        .join(Inventory, Inventory.offer_id == Offer.id)
        .join(ProductVariant, ProductVariant.id == Offer.variant_id)
        .join(Product, Product.id == ProductVariant.product_id)
        .join(Seller, Seller.id == Offer.seller_id)
        .where(or_(hidden, _soon(now, limit)), _on_sale(), _trades())
    )


def send_price_reminders(db: Session, now: datetime) -> int:
    """The scheduled `offers.price_reminders` job. Returns how many shops were told."""
    if not may_send(now):
        return 0
    limit = _limit(db)
    _, untold = _untold(now, limit)
    told_today = exists().where(
        PriceReminder.seller_id == Offer.seller_id, PriceReminder.day == today(now)
    )
    sellers: Sequence[uuid.UUID] = db.scalars(
        _reachable(now, limit, Offer.seller_id)
        .where(untold, ~told_today)
        .group_by(Offer.seller_id)
        .order_by(func.min(Offer.price_confirmed_at), Offer.seller_id)
        .limit(_BATCH)
    ).all()
    sent = 0
    for seller_id in sellers:
        # Each shop in its own savepoint (as D-086 does for the weekly reports): one
        # that fails is undone alone and tried again on the next run.
        try:
            with db.begin_nested():
                done = _tell(db, seller_id, now, limit)
                db.execute(text("set constraints all immediate"))
        except Exception:
            logger.exception(
                "a shop could not be told about its prices; it is tried again next run",
                extra={"seller_id": str(seller_id), "job": "offers.price_reminders"},
            )
        else:
            sent += done
        finally:
            db.execute(text("set constraints all deferred"))
    return sent


def _tell(db: Session, seller_id: uuid.UUID, now: datetime, limit: int) -> int:
    prices = where_it_stands(db, seller_id, now)
    template = prices.template
    if template is None:
        return 0  # confirmed a moment ago
    reminder = PriceReminder(
        seller_id=seller_id, day=today(now), template=template, hidden=prices.hidden,
        soon=prices.soon, first_day=prices.first_day, created_at=now,
    )  # fmt: skip
    db.add(reminder)
    db.flush()
    _note(db, reminder, now, limit)
    params = {"seller_id": str(seller_id), "reminder_id": str(reminder.id), **prices.params()}
    roles = [role.value for role in SELLER_PERMISSIONS[SellerCapability.MANAGE_OFFERS]]
    for user, role in db.execute(
        select(User, SellerMember.role)
        .join(SellerMember, SellerMember.user_id == User.id)
        .where(
            SellerMember.seller_id == seller_id,
            SellerMember.is_active,
            SellerMember.role.in_(roles),
            User.status == UserStatus.ACTIVE,
        )
        .order_by(SellerMember.created_at, SellerMember.id)
    ).all():
        notifications.notify(db, user.id, template, params)
        if (
            role == SellerRole.OWNER
            and user.telegram_id is None
            and user.email_confirmed_at is not None
            and get_config().email_on
        ):
            notifications.enqueue(
                db, TOPIC_EMAIL,
                {"reminder_id": str(reminder.id), "user_id": str(user.id), "deferred": 0},
            )  # fmt: skip
    return 1


def _note(db: Session, reminder: PriceReminder, now: datetime, limit: int) -> None:
    """What this message told the shop about each of its products."""
    stage, _ = _untold(now, limit)
    returned = db.scalar(select(Seller.returned_at).where(Seller.id == reminder.seller_id))
    returned_on = today(returned) if returned is not None else date.min
    counted = db.execute(
        _reachable(now, limit, Offer.id, Offer.price_confirmed_at, stage.label("stage"))
        .where(Offer.seller_id == reminder.seller_id)
        .order_by(Offer.id)
    ).all()
    for start in range(0, len(counted), _AT_ONCE):
        note = insert(PriceReminderOffer).values(
            [
                {"offer_id": row.id, "price_confirmed_at": row.price_confirmed_at,
                 "days_before": row.stage, "limit_days": limit, "reminder_id": reminder.id,
                 "first_told_on": reminder.day, "updated_at": now}
                for row in counted[start : start + _AT_ONCE]
            ]
        )  # fmt: skip
        same = and_(
            PriceReminderOffer.price_confirmed_at == note.excluded.price_confirmed_at,
            PriceReminderOffer.limit_days == note.excluded.limit_days,
            PriceReminderOffer.first_told_on >= returned_on,
        )
        db.execute(
            note.on_conflict_do_update(
                index_elements=["offer_id"],
                set_={
                    **{
                        name: note.excluded[name]
                        for name in (
                            "price_confirmed_at", "days_before", "limit_days", "reminder_id",
                            "updated_at",
                        )
                    },
                    # The first warning since the price was confirmed is the one that counts.
                    "first_told_on": case(
                        (same, PriceReminderOffer.first_told_on), else_=note.excluded.first_told_on
                    ),
                },
            )
        )  # fmt: skip


def still_true(db: Session, reminder_id: uuid.UUID, now: datetime) -> Prices | None:
    """How it stands now, for a message made earlier: None when there is nothing left
    to say, the shop does not sell any more, or a newer message says it.

    One that waited for the morning is that day's message from here on, so that the day
    has no second one; unless the day has something new to say: then the job says it all
    in a message of its own."""
    reminder = db.scalar(
        select(PriceReminder).where(PriceReminder.id == reminder_id).with_for_update()
    )
    if reminder is None:
        return None
    newer = db.scalar(
        select(func.count())
        .select_from(PriceReminder)
        .where(PriceReminder.seller_id == reminder.seller_id, PriceReminder.day > reminder.day)
    )
    prices = where_it_stands(db, reminder.seller_id, now)
    if newer or prices.template is None:
        return None
    if reminder.day < today(now):
        limit = _limit(db)
        _, untold = _untold(now, limit)
        if db.scalar(
            _reachable(now, limit, func.count(Offer.id)).where(
                Offer.seller_id == reminder.seller_id, untold
            )
        ):
            return None
        reminder.day = today(now)
        db.flush()
    return prices


def to_send(
    db: Session, notification: Notification, now: datetime
) -> tuple[str, dict[str, Any]] | None:
    """The words and numbers for Telegram at this moment, or None (`still_true`)."""
    params: dict[str, Any] = dict(notification.params or {})
    try:
        reminder_id = uuid.UUID(str(params["reminder_id"]))
    except (KeyError, ValueError):
        return None
    prices = still_true(db, reminder_id, now)
    if prices is None or prices.template is None:
        return None
    # Somebody may have two shops (D-145).
    name = db.scalar(
        select(Store.name)
        .join(PriceReminder, PriceReminder.seller_id == Store.seller_id)
        .where(PriceReminder.id == reminder_id)
    )
    shop = {texts.SHOP_PARAM: " ".join(name.split())[: texts.MAX_SHOP_TEXT]} if name else {}
    return prices.template, {**params, **prices.params(), **shop}


def email_instead(side: Session, notification: Notification, user: User) -> None:
    """Telegram says that this owner has blocked the bot (D-145): the same reminder goes by
    email, as to an owner without Telegram. Called in the transaction that writes that
    down, so it is asked for once; the email itself asks all its own questions again."""
    params: dict[str, Any] = notification.params or {}
    if user.email_confirmed_at is None or not get_config().email_on:
        return
    owner = side.scalar(
        select(SellerMember.id).where(
            SellerMember.seller_id == uuid.UUID(str(params["seller_id"])),
            SellerMember.user_id == user.id,
            SellerMember.is_active,
            SellerMember.role == SellerRole.OWNER,
        )
    )
    if owner is not None:
        notifications.enqueue(
            side, TOPIC_EMAIL,
            {"reminder_id": str(params["reminder_id"]), "user_id": str(user.id), "deferred": 0},
        )  # fmt: skip


# -- the email to an owner without Telegram --------------------------------------------------


def _share_used(db: Session, now: datetime) -> bool:
    """Asked while `email.reserve` holds its lock, with this email counted."""
    mailed = db.scalar(
        select(func.count())
        .select_from(PriceReminder)
        .where(PriceReminder.mailed_at > now - email.TOTAL_WINDOW)
    )
    return int(mailed or 0) > settings_store.get_int(db, "email.daily_notices") * EMAIL_SHARE


def handle_email(db: Session, row: Outbox) -> None:
    """The worker's handler for `email.price_reminder`: at most one email for one
    reminder. It is claimed (`mailed_at`) in the transaction that takes its
    place in the day's total, before the mail server is called: a worker that stops
    in the middle never sends it twice. A notice like those of D-130: inside their
    part of the day's total and the account's share."""
    reminder_id = uuid.UUID(row.payload["reminder_id"])
    user_id = uuid.UUID(row.payload["user_id"])
    deferred = int(row.payload.get("deferred", 0))
    now = _now()
    if not get_config().email_on:
        return

    def later(when: datetime, why: str, *, deferred: int = deferred) -> None:
        if not may_send(when):
            when = next_opening(when)
        made = db.scalar(select(PriceReminder.created_at).where(PriceReminder.id == reminder_id))
        if made is None or when - made > GIVE_UP:
            logger.warning("price reminder not emailed", extra={"why": why})
            return
        payload = {**row.payload, "deferred": deferred}
        notifications.enqueue(db, TOPIC_EMAIL, payload, run_after=when)

    if not may_send(now):
        later(now, "quiet_hours")
        return
    wait = email.pause(db, now)
    if wait is not None:
        later(wait.until, "paused")
        return
    with session_scope() as side:
        prices = still_true(side, reminder_id, now)
        found = side.execute(
            select(User, PriceReminder.seller_id)
            .join(SellerMember, SellerMember.user_id == User.id)
            .join(PriceReminder, PriceReminder.seller_id == SellerMember.seller_id)
            .where(
                PriceReminder.id == reminder_id,
                User.id == user_id,
                User.status == UserStatus.ACTIVE,
                User.email.is_not(None),
                User.email_confirmed_at.is_not(None),
                SellerMember.is_active,
                SellerMember.role == SellerRole.OWNER,
            )
        ).one_or_none()
        if prices is None or prices.template is None or found is None:
            return
        user, seller_id = found
        assert user.email is not None  # asked for above
        address = user.email
        taken = side.scalar(
            update(PriceReminder)
            .where(PriceReminder.id == reminder_id, PriceReminder.mailed_at.is_(None))
            .values(mailed_at=now)
            .returning(PriceReminder.id)
        )
        if taken is None:
            return
        record: Any = email.reserve(
            side, purpose=EmailPurpose.NOTICE, address=address, user_id=user_id, now=now
        )
        if not isinstance(record, email.NoRoom) and _share_used(side, now):
            record = email.NoRoom.TOTAL
        if isinstance(record, email.NoRoom):
            side.rollback()
        else:
            record_id = record.id
            message = email_texts.prices_email(
                to=address, language=user.language, template=prices.template,
                hidden=prices.hidden, soon=prices.soon, first_day=prices.first_day,
                limit_days=prices.limit_days, seller_id=seller_id,
                contact=settings_store.get_text(side, "support.contact"),
                origin=get_config().public_origin,
            )  # fmt: skip
    if isinstance(record, email.NoRoom):
        if record is email.NoRoom.TOTAL:
            later(now + timedelta(hours=1), "total_reached")
        else:
            logger.info("price reminder not emailed", extra={"why": "account_share_used"})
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
                    update(PriceReminder)
                    .where(PriceReminder.id == reminder_id)
                    .values(mailed_at=None)
                )
            later(again.when, exc.code.value, deferred=again.deferred)


# At first, for each reason to call.
SHOPS_SHOWN = 100


# -- the staff's list ------------------------------------------------------------------------


def shops_to_call(db: Session, now: datetime, *, shown: int | None = None) -> dict[str, Any]:
    """The shops whose products are hidden or will be within three days, the longest
    hidden first, with what somebody needs to call them (D-139). `shown`: at most so many for each
    reason; `more` says that one of them has others (D-193)."""
    from markx.orders import went_wrong

    shown = shown or SHOPS_SHOWN
    limit = _limit(db)
    figures = _figures(now, limit).subquery()
    owner = (SellerMember.role == SellerRole.OWNER) & SellerMember.is_active
    told = (
        select(func.max(PriceReminder.day))
        .where(PriceReminder.seller_id == Seller.id)
        .correlate(Seller)
        .scalar_subquery()
    )
    rows = db.execute(
        select(
            figures, Seller.contact_phone, Store.name.label("store_name"),
            User.name.label("owner_name"), User.telegram_id.is_not(None).label("on_telegram"),
            told.label("told_on"),
        )
        .join(Seller, Seller.id == figures.c.seller_id)
        .join(Store, Store.seller_id == Seller.id)
        .outerjoin(SellerMember, and_(SellerMember.seller_id == Seller.id, owner))
        .outerjoin(User, User.id == SellerMember.user_id)
        .order_by(figures.c.since.asc().nulls_last(), figures.c.first, Seller.id)
        .limit(shown + 1)
    ).all()  # fmt: skip
    shops = []
    for row in rows[:shown]:
        prices = _prices(row, now, limit)
        shops.append(
            {
                "seller_id": row.seller_id,
                "store_name": row.store_name,
                "contact_phone": row.contact_phone,
                "owner_name": row.owner_name,
                "owner_on_telegram": bool(row.on_telegram),
                "hidden": prices.hidden,
                "soon": prices.soon,
                "first_day": prices.first_day,
                "hidden_from": prices.hidden_from,
                "told_on": row.told_on,
            }
        )  # fmt: skip
    # First those that let orders pass without an answer: they sell nothing until they are back
    # (D-171).
    away = db.execute(
        select(
            Seller.id.label("seller_id"), Seller.away_since, Seller.contact_phone,
            Store.name.label("store_name"), User.name.label("owner_name"),
            User.telegram_id.is_not(None).label("on_telegram"),
        )
        .join(Store, Store.seller_id == Seller.id)
        .outerjoin(SellerMember, and_(SellerMember.seller_id == Seller.id, owner))
        .outerjoin(User, User.id == SellerMember.user_id)
        .where(*_let_orders_pass())
        .order_by(Seller.away_since, Seller.id)
        .limit(shown + 1)
    ).all()  # fmt: skip
    shops = [
        {
            "seller_id": row.seller_id,
            "store_name": row.store_name,
            "contact_phone": row.contact_phone,
            "owner_name": row.owner_name,
            "owner_on_telegram": bool(row.on_telegram),
            "hidden": 0,
            "soon": 0,
            "first_day": None,
            "hidden_from": None,
            "told_on": today(row.away_since),
            "away_since": row.away_since,
        }
        for row in away[:shown]
    ] + shops
    others = [
        _add_wrong_goods(db, shops, now, shown),
        _add_questions(db, shops, now, shown),
    ]
    return {
        "limit_days": limit, "soon_days": max(warn_days(limit), default=0),
        "more": len(rows) > shown or len(away) > shown or any(others), "wrong_goods_days": went_wrong.DAYS, "shops": shops,
    }  # fmt: skip


def _questions(db: Session, now: datetime) -> Any:
    """Each shop with questions that wait too long: how many, and since when (D-172)."""
    from markx.questions import service as questions
    from markx.questions.models import ProductQuestion

    return (
        select(
            Seller.id.label("seller_id"),
            func.count().label("count"),
            func.min(ProductQuestion.created_at).label("since"),
        )
        .join(ProductQuestion, ProductQuestion.seller_id == Seller.id)
        .where(questions.waits_too_long(db, now))
        .group_by(Seller.id)
    ).subquery()


def _with_whom_to_call(db: Session, waits: Any, shown: int) -> tuple[list[Row[Any]], bool]:
    """The lines of `waits`, the oldest first, with how to reach each shop; and whether there are more
    than so many."""
    owner = (SellerMember.role == SellerRole.OWNER) & SellerMember.is_active
    rows = db.execute(
        select(
            waits, Seller.contact_phone, Store.name.label("store_name"),
            User.name.label("owner_name"), User.telegram_id.is_not(None).label("on_telegram"),
        )
        .join(Seller, Seller.id == waits.c.seller_id)
        .join(Store, Store.seller_id == Seller.id)
        .outerjoin(SellerMember, and_(SellerMember.seller_id == Seller.id, owner))
        .outerjoin(User, User.id == SellerMember.user_id)
        .order_by(waits.c.since, Seller.id)
        .limit(shown + 1)
    ).all()  # fmt: skip
    return list(rows[:shown]), len(rows) > shown


def _one_shop(row: Row[Any], told_on: date | None) -> dict[str, Any]:
    """A shop that is on the list, and not for its prices."""
    return {
        "seller_id": row.seller_id,
        "store_name": row.store_name,
        "contact_phone": row.contact_phone,
        "owner_name": row.owner_name,
        "owner_on_telegram": bool(row.on_telegram),
        "hidden": 0,
        "soon": 0,
        "first_day": None,
        "hidden_from": None,
        "told_on": told_on,
    }


def _add_questions(db: Session, shops: list[dict[str, Any]], now: datetime, shown: int) -> bool:
    """One line for a shop, whatever it is called about. Whether there are more."""
    here = {shop["seller_id"]: shop for shop in reversed(shops)}
    rows, more = _with_whom_to_call(db, _questions(db, now), shown)
    for row in rows:
        shop = here.get(row.seller_id)
        if shop is None:
            shop = _one_shop(row, today(row.since))  # MarkX wrote when somebody asked
            shops.append(shop)
        shop |= {"questions": row.count, "questions_since": row.since}
    return more


def _wrong_goods(now: datetime) -> Any:
    from markx.orders import went_wrong

    return went_wrong.often_wrong(now).subquery()


def _add_wrong_goods(db: Session, shops: list[dict[str, Any]], now: datetime, shown: int) -> bool:
    """The shops whose goods are often wrong (D-189): after those that are away, before the rest."""
    here = {shop["seller_id"]: shop for shop in reversed(shops)}
    first = sum("away_since" in shop for shop in shops)
    rows, more = _with_whom_to_call(db, _wrong_goods(now), shown)
    for row in rows:
        shop = here.get(row.seller_id)
        if shop is None:
            shop = _one_shop(row, None)  # MarkX wrote of each order, and not of this
            shops.insert(first, shop)
            first += 1
        shop["wrong_goods"] = {
            "delivered": row.delivered, "all_back": row.all_back, "part_back": row.part_back,
            "another_piece": row.another_piece, "given_back_santim": int(row.given_back_santim),
        }  # fmt: skip
    return more


def _let_orders_pass() -> tuple[Any, ...]:
    return (Seller.status == SellerStatus.ACTIVE, Seller.away_by == "markx")


def how_many_to_call(db: Session, now: datetime) -> tuple[int, datetime | None]:
    """The shops on that list, each once, and since when the first waits for the call (D-146)."""
    figures = _figures(now, _limit(db)).subquery()
    # A shop that is called about more than one thing stands on the list once.
    reasons = union_all(
        select(figures.c.seller_id, figures.c.since),
        select(Seller.id, Seller.away_since).where(*_let_orders_pass()),
        *(select(one.c.seller_id, one.c.since) for one in (_wrong_goods(now), _questions(db, now))),
    ).subquery()
    count, oldest = db.execute(
        select(func.count(func.distinct(reasons.c.seller_id)), func.min(reasons.c.since))
    ).one()
    return int(count), oldest
