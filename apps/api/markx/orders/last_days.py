"""How long an order is kept, and what is said before its time is over (D-184).

An order that a shop has accepted is kept for `orders.fulfilment_hold_days`; then MarkX cancels it
(D-043). Buyer and shop read on the order until which day (`last_days_of`), and nobody is surprised:

* **Picked up at the shop.** Two days after it was packed the buyer hears that it waits, and two days
  before the end both sides hear that it is kept until then.
* **Not sent in the time that was promised.** When that time is over (`promised_until`) the shop is
  reminded once, and the buyer hears it once. The buyer's page no longer says when it is expected; it
  says that it is late, and what the buyer can do: call the shop, or cancel this part, also when
  it is packed already (PROVISIONAL P-184-3). Of goods that are made to order the day counts that the
  shop has named.

Each goes out once (`seller_order_reminders`), and by day alone. A reminder to pick goods up that comes
while the shop is closed says until when (D-186), and one that comes while it takes a break says that (D-187):
as it is when the message goes out, and not when it was written (`as_it_is_now`, D-192).
"""

from __future__ import annotations

import uuid
from collections.abc import Callable, Iterable, Mapping
from dataclasses import replace
from datetime import date, datetime, time, timedelta
from typing import Any

from sqlalchemy import ColumnElement, func, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from markx.core import settings_store
from markx.delivery.models import DeliveryMode, Shipment
from markx.offers.models import InventoryReservation, ReservationStatus
from markx.orders import paying
from markx.orders.deadlines import ADDIS_ABABA
from markx.orders.models import (
    Order,
    OrderItem,
    ReminderKind,
    SellerOrder,
    SellerOrderReminder,
    SellerOrderStatus,
)
from markx.sellers import opening
from markx.sellers.hours import Hours, next_morning

WAITS_AT_THE_SHOP = timedelta(days=2)
BEFORE_THE_END = timedelta(days=2)
BATCH = 200
_KEPT = (SellerOrderStatus.CONFIRMED, SellerOrderStatus.READY)
NOT_SENT = _KEPT

PICK_UP_WAITS = "order.pick_up_waits"
PICK_UP_LAST = "order.pick_up_last_days"
PICK_UP_LAST_FOR_SELLER = "order.pick_up_last_days_for_seller"
LATE = "order.not_sent_in_time"
LATE_FOR_SELLER = "order.not_sent_in_time_for_seller"


def _today(now: datetime) -> date:
    return now.astimezone(ADDIS_ABABA).date()


def last_full_day(ends: datetime) -> date:
    """The last day that is over before this moment: whoever comes on it, at any hour, is in time."""
    return ends.astimezone(ADDIS_ABABA).date() - timedelta(days=1)


def last_days_of(db: Session, parts: Iterable[SellerOrder]) -> dict[uuid.UUID, date]:
    """Until which day each accepted part is kept, as `cancel_overdue_fulfilment` counts. Nothing for
    one that is paid, or whose buyer says so: no job ends it."""
    ids = {part.id: part for part in parts if part.status in _KEPT and part.paid_at is None}
    for part_id in paying.claims_of(db, list(ids)):
        ids.pop(part_id, None)
    if not ids:
        return {}
    days = settings_store.get_int(db, "orders.fulfilment_hold_days")
    held = dict(
        db.execute(
            select(OrderItem.seller_order_id, func.min(InventoryReservation.expires_at))
            .join(InventoryReservation, InventoryReservation.order_item_id == OrderItem.id)
            .where(
                OrderItem.seller_order_id.in_(ids),
                InventoryReservation.status == ReservationStatus.HELD,
            )
            .group_by(OrderItem.seller_order_id)
        ).all()
    )
    digital = set(
        db.scalars(
            select(SellerOrder.id)
            .join(Order, Order.id == SellerOrder.order_id)
            .where(SellerOrder.id.in_(ids), Order.is_digital)
        )
    )
    found: dict[uuid.UUID, date] = {}
    for part_id, part in ids.items():
        ends = [held[part_id]] if part_id in held else []
        if part.ready_by is not None:
            midnight = datetime.combine(part.ready_by + timedelta(days=1), time.min, ADDIS_ABABA)
            ends.append(midnight + timedelta(days=days))
        if part_id in digital and part.confirmed_at is not None:
            ends.append(part.confirmed_at + timedelta(days=days))
        if ends:
            found[part_id] = last_full_day(min(ends))
    return found


# -- late ----------------------------------------------------------------------------------


def promised_until(part: SellerOrder, shipment: Shipment, hours: Hours) -> datetime | None:
    """When the time is over in which these goods should have come: so many hours after the shop
    accepted, without the days on which it is closed all day, as staff count it (D-171). Of goods that
    are made to order the day counts that the shop has named; once they are packed they have so many
    hours from its end on (PROVISIONAL P-184-7). None: nothing was promised."""
    if shipment.mode in (DeliveryMode.SHOP_COLLECTION, DeliveryMode.DIGITAL):
        return None
    # What a shop has accepted goes on while it is away.
    hours = replace(hours, away_since=None, back_on=None)
    if part.ready_by is not None:
        its_day_ends = datetime.combine(part.ready_by + timedelta(days=1), time.min, ADDIS_ABABA)
        if part.status != SellerOrderStatus.READY or not shipment.promised_hours:
            return its_day_ends
        return hours.after(its_day_ends, shipment.promised_hours)
    if part.confirmed_at is None or not shipment.promised_hours:
        return None
    return hours.after(part.confirmed_at, shipment.promised_hours)


def is_late(part: SellerOrder, shipment: Shipment, hours: Hours, now: datetime) -> bool:
    """Accepted, not sent, and the time that was promised is over."""
    if part.status not in NOT_SENT:
        return False
    until = promised_until(part, shipment, hours)
    return until is not None and until <= now


def late_ones(db: Session, parts: Iterable[SellerOrder], now: datetime) -> set[uuid.UUID]:
    waiting = {part.id: part for part in parts if part.status in NOT_SENT}
    if not waiting:
        return set()
    hours = opening.hours_of(db, {part.seller_id for part in waiting.values()})
    return {
        shipment.seller_order_id
        for shipment in db.scalars(select(Shipment).where(Shipment.seller_order_id.in_(waiting)))
        if is_late(
            waiting[shipment.seller_order_id], shipment,
            hours[waiting[shipment.seller_order_id].seller_id], now,
        )
    }  # fmt: skip


def closed_until(db: Session, part: SellerOrder, now: datetime) -> str | None:
    """When its shop opens again, for whoever is told to come there; None when it is open now. Of one
    that has not said its hours it is said on a day of rest alone, as on the pages. What a shop has
    accepted goes on while it is away, and so do its hours."""
    hours = opening.hours_of(db, {part.seller_id})[part.seller_id]
    said = opening.opening(
        replace(hours, away_since=None, back_on=None), opening.rest_days(db), now,
        opening.longest_wait(db),
    )  # fmt: skip
    return said.opens_at.isoformat() if said is not None and said.opens_at is not None else None


def not_there(db: Session, part: SellerOrder, now: datetime) -> dict[str, str]:
    """What a reminder to pick goods up says of the shop when nobody may be there: that it takes a
    break, and on which day it is back where it has said one (D-187); or until when it is closed."""
    hours = opening.hours_of(db, {part.seller_id})[part.seller_id]
    back = hours.back_on
    # On the day on which it is back, its hours count again, also before the job has looked.
    if hours.away_since is not None and (back is None or back > _today(now)):
        return {"away_back_on": back.isoformat() if back is not None else ""}
    until = closed_until(db, part, now)
    return {"closed_until": until} if until is not None else {}


PICK_UP_REMINDERS = frozenset({PICK_UP_WAITS, PICK_UP_LAST, PICK_UP_LAST_FOR_SELLER})


def as_it_is_now(
    db: Session, template: str, params: Mapping[str, Any], now: datetime
) -> dict[str, Any] | None:
    """What a reminder to pick goods up says at the moment when it goes out (D-192). Telegram may have
    been away for hours meanwhile: the shop has opened, takes a break by now, or the goods are not
    there any more. None: it is not true any more, and does not go out. Anything else stays as it is."""
    if template not in PICK_UP_REMINDERS:
        return dict(params)
    part = db.get(SellerOrder, uuid.UUID(str(params["seller_order_id"])), populate_existing=True)
    if part is None or part.status != SellerOrderStatus.READY or part.paid_at is not None:
        return None
    end = last_days_of(db, [part]).get(part.id)
    if end is not None and end < _today(now):
        return None  # its last day is over, and the job that ends it comes at any moment
    if end is None and template != PICK_UP_WAITS:
        return None  # it is not to end any more: the buyer says that it is paid
    said = {
        k: v for k, v in params.items() if k not in ("last_day", "closed_until", "away_back_on")
    }
    if end is not None:
        said["last_day"] = end.isoformat()
    return said | (not_there(db, part, now) if template != PICK_UP_LAST_FOR_SELLER else {})


# -- what is said, once --------------------------------------------------------------------

Tell = Callable[[SellerOrder, str, dict[str, str]], None]


def _not_yet(kind: ReminderKind) -> ColumnElement[bool]:
    return ~(
        select(SellerOrderReminder.seller_order_id)
        .where(
            SellerOrderReminder.seller_order_id == SellerOrder.id,
            SellerOrderReminder.kind == kind.value,
        )
        .exists()
    )


def claim(db: Session, part: SellerOrder, kind: ReminderKind, now: datetime) -> bool:
    """Whether this is the first time: a rule of the database, in the transaction of the message."""
    return (
        db.scalar(
            insert(SellerOrderReminder)
            .values(seller_order_id=part.id, kind=kind.value, sent_at=now)
            .on_conflict_do_nothing()
            .returning(SellerOrderReminder.seller_order_id)
        )
        is not None
    )


def _held(db: Session, *where: ColumnElement[bool]) -> list[SellerOrder]:
    return list(
        db.scalars(
            select(SellerOrder)
            .join(Shipment, Shipment.seller_order_id == SellerOrder.id)
            .where(*where)
            .order_by(SellerOrder.confirmed_at, SellerOrder.id)
            .limit(BATCH)
            .with_for_update(of=SellerOrder, key_share=True, skip_locked=True)
            .execution_options(populate_existing=True)
        )
    )


def remind(db: Session, now: datetime, *, buyer: Tell, shop: Tell) -> int:
    """Scheduled job. `buyer` and `shop` tell each side; `orders/service.py` gives them. Returns how
    many orders something was said of."""
    if next_morning(now) is not None:
        return 0
    return _pick_up(db, now, buyer, shop) + _late(db, now, buyer, shop)


def _pick_up(db: Session, now: datetime, buyer: Tell, shop: Tell) -> int:
    days = settings_store.get_int(db, "orders.fulfilment_hold_days")
    collected = (
        SellerOrder.status == SellerOrderStatus.READY,
        Shipment.mode == DeliveryMode.SHOP_COLLECTION,
        SellerOrder.paid_at.is_(None),
        _not_yet(ReminderKind.PICK_UP_LAST_DAYS),
    )
    # Near its end: asked for a day early, and looked at again below. Made to order: from its day on.
    nearly = now - timedelta(days=days) + BEFORE_THE_END + timedelta(days=2)
    told = 0
    near = _held(
        db, *collected,
        or_(SellerOrder.confirmed_at <= nearly, SellerOrder.ready_by <= _today(nearly)),
    )  # fmt: skip
    ends = last_days_of(db, near)
    for part in near:
        end = ends.get(part.id)
        if end is None or _today(now) < end - BEFORE_THE_END:
            continue
        if not claim(db, part, ReminderKind.PICK_UP_LAST_DAYS, now):
            continue
        # Whoever hears of the last days needs no other reminder.
        claim(db, part, ReminderKind.PICK_UP_WAITS, now)
        said = {"last_day": end.isoformat()}
        buyer(part, PICK_UP_LAST, {**said, **not_there(db, part, now)})
        shop(part, PICK_UP_LAST_FOR_SELLER, said)
        told += 1
    waits = _held(
        db, *collected, _not_yet(ReminderKind.PICK_UP_WAITS),
        SellerOrder.ready_at <= now - WAITS_AT_THE_SHOP,
    )  # fmt: skip
    ends = last_days_of(db, waits)
    for part in waits:
        if part.id in ends and claim(db, part, ReminderKind.PICK_UP_WAITS, now):
            said = {"last_day": ends[part.id].isoformat()}
            buyer(part, PICK_UP_WAITS, {**said, **not_there(db, part, now)})
            told += 1
    return told


def _late(db: Session, now: datetime, buyer: Tell, shop: Tell) -> int:
    hours = func.make_interval(0, 0, 0, 0, func.coalesce(Shipment.promised_hours, 0))
    # By the clock its time is over; the closed days of its shop are looked at below.
    perhaps = _held(
        db,
        SellerOrder.status.in_(NOT_SENT),
        Shipment.mode.not_in((DeliveryMode.SHOP_COLLECTION, DeliveryMode.DIGITAL)),
        or_(
            SellerOrder.ready_by < _today(now),
            SellerOrder.ready_by.is_(None) & (SellerOrder.confirmed_at + hours <= now),
        ),
        _not_yet(ReminderKind.NOT_SENT_IN_TIME),
    )
    late = late_ones(db, perhaps, now)
    told = 0
    for part in perhaps:
        if part.id in late and claim(db, part, ReminderKind.NOT_SENT_IN_TIME, now):
            buyer(part, LATE, {})
            shop(part, LATE_FOR_SELLER, {})
            told += 1
    return told
