"""Open, closed, away (D-171): what a shop says of its hours, and what follows from it.

* **Its week** (`say_week`): for each day from when to when, with a break if it has one, or closed.
  A new shop begins with the hours of "Settings", Monday to Saturday (`begin`, PROVISIONAL
  P-171-1). A shop that was selling before says them when it wants to; until then nothing changes
  for it, and nothing about it is shown (`opening` is None).
* **"We are away"** (`go_away`), until a day that it chooses. First it answers the orders that wait
  for it; those it has accepted go on. Its goods stay to be seen, behind those that can be ordered,
  and nobody warns it about old prices (`offers/reminders.py`). It comes back by itself on that day
  (`refresh`, the worker), or before with one press (`come_back`).
* **A shop that lets orders pass** (`send_away`): after `sellers.away_after_unanswered` in
  a row without an answer, due on two different days at least (D-184), MarkX says for it that it is away, without a day, and tells it why.
* **Days of rest for everybody** (`say_rest_day`), which the super administrator enters. A shop may
  say that it is open all the same (`say_open_on_rest_day`). Each shop hears of one a week before
  (`tell_of_rest_days`, D-184).
* **When it opens** (`tell_what_waited`, D-184), whoever handles its orders gets one message for all
  that came while it was closed.

`sellers/hours.py` holds the arithmetic. Whether an order can be placed is asked of it at the
checkout; `sellers.orders_from` says the same for lists and the search, a few minutes later at most.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, time, timedelta
from itertools import takewhile
from typing import Any

from sqlalchemy import ColumnElement, case, exists, func, literal, or_, select, true, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from markx.accounts.permissions import SELLER_PERMISSIONS, SellerCapability
from markx.audit.service import Actor, record_by
from markx.core import settings_store
from markx.core.errors import Conflict, NotFound, ValidationFailed
from markx.notifications import service as notifications
from markx.notifications import shop_texts
from markx.offers.models import InventoryReservation, Offer, OfferStatus, ReservationStatus
from markx.orders.models import (
    Order,
    OrderItem,
    ReminderKind,
    SellerOrder,
    SellerOrderReminder,
    SellerOrderStatus,
)
from markx.sellers.hours import (
    ADDIS_ABABA,
    NOBODY_KNOWS,
    Hours,
    NotHours,
    Spans,
    everyday,
    next_morning,
    read_week,
)
from markx.sellers.models import (
    RestDay,
    RestDayNews,
    Seller,
    SellerMember,
    SellerStatus,
    ShopRestDay,
    Store,
)

BY_SHOP, BY_MARKX = "shop", "markx"
AWAY_BY_MARKX = "seller.away_unanswered"
BACK = "seller.back_open"
TEMPLATES = frozenset({AWAY_BY_MARKX, BACK})

WELCOME_FROM = 8
# So long before a day of rest its shops hear of it (the founder, D-184).
TELL_BEFORE = timedelta(days=7)
# So many of the last orders are read to see on how many days the unanswered ones were due.
UNANSWERED_LOOKED_AT = 200

Week = Sequence[Mapping[str, Any] | None]


def _today(now: datetime) -> date:
    return now.astimezone(ADDIS_ABABA).date()


# -- reading -------------------------------------------------------------------------------


def _everyday(db: Session) -> tuple[Spans, ...]:
    return everyday(
        settings_store.get_int(db, "orders.business_open_hour"),
        settings_store.get_int(db, "orders.business_close_hour"),
    )


def rest_days(db: Session) -> dict[date, RestDay]:
    """Those that count, also the past ones: what lay before one is measured without it."""
    return {one.day: one for one in db.scalars(select(RestDay).where(RestDay.is_active))}


def hours_of(db: Session, seller_ids: Iterable[uuid.UUID]) -> dict[uuid.UUID, Hours]:
    """When each of these shops is open."""
    ids = set(seller_ids)
    if not ids:
        return {}
    rest = frozenset(rest_days(db))
    works: dict[uuid.UUID, set[date]] = {}
    if rest:
        for seller_id, day in db.execute(
            select(ShopRestDay.seller_id, ShopRestDay.day).where(
                ShopRestDay.seller_id.in_(ids), ShopRestDay.is_open
            )
        ):
            works.setdefault(seller_id, set()).add(day)
    usual = _everyday(db)
    return {
        seller_id: Hours(
            week=read_week(week) if week is not None else usual,
            own=week is not None,
            rest=rest,
            works=frozenset(works.get(seller_id, ())),
            away_since=away_since,
            back_on=back_on,
        )
        for seller_id, week, away_since, back_on in db.execute(
            select(Seller.id, Store.week_hours, Seller.away_since, Seller.back_on)
            .join(Store, Store.seller_id == Seller.id)
            .where(Seller.id.in_(ids))
        )
    }


def longest_wait(db: Session) -> tuple[timedelta, int, int]:
    """How long an order may wait for its shop to open, the minutes to answer it, and those after
    the opening for one that came while it was closed: what `Hours.takes_orders_from` needs."""
    return (
        timedelta(days=settings_store.get_int(db, "orders.longest_wait_days")),
        settings_store.get_int(db, "orders.response_window_minutes"),
        settings_store.get_int(db, "orders.after_opening_minutes"),
    )


@dataclass(frozen=True, slots=True)
class Opening:
    """What a buyer is told of a shop's hours now."""

    state: str  # "open", "closed" or "away"
    closes_at: datetime | None
    # When it opens and answers; None while it is open, and when nobody knows.
    opens_at: datetime | None
    # Away: the day on which it is back, if there is one.
    back_on: date | None
    takes_orders: bool
    # From when an order can be placed again; None when it can be now, or nobody knows.
    orders_from: datetime | None
    # The day of rest that keeps it closed, in both languages.
    rest_day_en: str | None
    rest_day_am: str | None


def opening(
    hours: Hours, rest: Mapping[date, RestDay], now: datetime, wait: tuple[timedelta, int, int]
) -> Opening | None:
    """None for a shop of which nothing is to be said: it has not said its hours, and neither
    is it away nor does a day of rest keep it closed."""
    closes = hours.closes_at(now)
    away = hours.is_away(now)
    opens = None if closes is not None or (away and hours.back_on is None) else hours.opens_at(now)
    keeps: RestDay | None = None
    if closes is None and opens is not None and not away:
        day = _today(now)
        while keeps is None and day < _today(opens):
            keeps = rest.get(day) if day not in hours.works else None
            day += timedelta(days=1)
    if not hours.own and not away and keeps is None:
        return None
    until = hours.takes_orders_from(now, *wait)
    return Opening(
        state="open" if closes is not None else "away" if away else "closed",
        closes_at=closes,
        opens_at=opens,
        back_on=hours.back_on if away else None,
        takes_orders=until is None,
        orders_from=until if until != NOBODY_KNOWS else None,
        rest_day_en=keeps.name_en if keeps is not None else None,
        rest_day_am=keeps.name_am if keeps is not None else None,
    )


def openings(
    db: Session, seller_ids: Iterable[uuid.UUID], now: datetime | None = None
) -> dict[uuid.UUID, Opening | None]:
    now = now or datetime.now(UTC)
    rest, wait = rest_days(db), longest_wait(db)
    return {
        seller_id: opening(hours, rest, now, wait)
        for seller_id, hours in hours_of(db, seller_ids).items()
    }


def takes_orders() -> ColumnElement[bool]:
    """In a query: an order can be placed with this shop now. On `Seller`."""
    return or_(Seller.orders_from.is_(None), Seller.orders_from <= func.now())


def hours_ago(db: Session, now: datetime, hours: int, seller_id: Any) -> ColumnElement[datetime]:
    """In a query: the moment from which so many hours have passed for the shop `seller_id`,
    without the days on which it was closed all day. While it is away its accepted orders go on,
    so its absence does not count here."""
    plain = now - timedelta(hours=hours)
    begins = _today(plain) - timedelta(days=1)
    rests = any(day >= begins for day in rest_days(db))
    query = select(Store.seller_id)
    if not rests:
        query = query.where(Store.week_hours.is_not(None))
    shops: dict[datetime, list[uuid.UUID]] = {}
    for shop, week in hours_of(db, db.scalars(query)).items():
        moment = replace(week, away_since=None, back_on=None).ago(now, hours)
        if moment != plain:
            shops.setdefault(moment, []).append(shop)
    if not shops:
        return literal(plain)
    return case(*[(seller_id.in_(ids), literal(at)) for at, ids in shops.items()], else_=plain)


# -- what a shop says ----------------------------------------------------------------------


def _locked(db: Session, seller: Seller) -> Seller:
    """An order being placed holds the shops it is from (`orders.load_lines`), so none comes in
    between while a shop goes away."""
    locked = db.scalar(
        select(Seller)
        .where(Seller.id == seller.id)
        .with_for_update(key_share=True)
        .execution_options(populate_existing=True)
    )
    assert locked is not None
    return locked


def _store(db: Session, seller: Seller) -> Store:
    store = db.scalar(select(Store).where(Store.seller_id == seller.id))
    assert store is not None
    return store


def _set_orders_from(db: Session, seller: Seller, now: datetime) -> None:
    db.flush()
    until = hours_of(db, [seller.id])[seller.id].takes_orders_from(now, *longest_wait(db))
    if seller.orders_from != until:
        seller.orders_from = until
        db.flush()


def _checked(week: Week) -> list[dict[str, str] | None]:
    """The week as it is stored: only what the calculation reads."""
    try:
        days = read_week(week)
    except NotHours as problem:
        raise ValidationFailed(
            problem.code, "These opening hours cannot be right.", details={"day": problem.day}
        ) from problem
    if not any(days):
        raise ValidationFailed(
            "hours_closed_all_week",
            "A shop is open on one day at least. To close for some days, say that you are away.",
        )
    keys = ("open", "close", "break_from", "break_to")
    return [None if day is None else {k: day[k] for k in keys if day.get(k)} for day in week]


def say_week(db: Session, actor: Actor, seller: Seller, week: Week) -> Store:
    """Orders that wait for an answer keep the time that their buyers were told."""
    now = datetime.now(UTC)
    seller = _locked(db, seller)
    store = _store(db, seller)
    checked = _checked(week)
    before = store.week_hours
    store.week_hours, store.hours_said_at = checked, now
    _set_orders_from(db, seller, now)
    if checked != before:
        record_by(
            db, actor, "store.hours", "store", store.id,
            before={"week": before}, after={"week": checked},
        )  # fmt: skip
    return store


def usual_week(db: Session) -> list[dict[str, str] | None]:
    """What a new shop begins with: the hours of "Settings" on every day but Sunday
    (PROVISIONAL P-171-1)."""
    ((begins, ends),) = _everyday(db)[0]
    day = {"open": _clock(begins), "close": _clock(ends)}
    sunday = settings_store.get_bool(db, "sellers.new_shop_open_on_sunday")
    return [*([dict(day) for _ in range(6)]), dict(day) if sunday else None]


def _clock(minutes: int) -> str:
    return f"{minutes // 60:02}:{minutes % 60:02}"


def begin(db: Session, seller: Seller) -> None:
    """A shop that was just approved; what it said itself before stays."""
    store = _store(db, seller)
    if store.week_hours is None:
        store.week_hours = usual_week(db)
        _set_orders_from(db, seller, datetime.now(UTC))


def waiting_orders(db: Session, seller_id: uuid.UUID) -> list[tuple[uuid.UUID, str]]:
    """The orders that wait for this shop's answer, the most urgent first."""
    return [
        (row.id, row.code)
        for row in db.execute(
            select(SellerOrder.id, Order.code)
            .join(Order, Order.id == SellerOrder.order_id)
            .where(
                SellerOrder.seller_id == seller_id, SellerOrder.status == SellerOrderStatus.PLACED
            )
            .order_by(SellerOrder.response_deadline, SellerOrder.id)
        )
    ]


def go_away(
    db: Session, actor: Actor, seller: Seller, back_on: date, *, now: datetime | None = None
) -> Seller:
    now = now or datetime.now(UTC)
    seller = _locked(db, seller)
    if seller.status != SellerStatus.ACTIVE:
        raise Conflict("seller_not_active", "Your store must be active for this.")
    days = settings_store.get_int(db, "sellers.away_at_most_days")
    today = _today(now)
    if not today < back_on <= today + timedelta(days=days):
        raise ValidationFailed(
            "away_day_out_of_range",
            f"Choose a day from tomorrow on, at most {days} days ahead.",
            details={"days": days},
        )
    waiting = waiting_orders(db, seller.id)
    if waiting:
        raise Conflict(
            "orders_wait_for_answer",
            "Answer the orders that wait for you first. Then say that you are away.",
            details={
                "orders": [
                    {"seller_order_id": str(one), "order_code": code} for one, code in waiting
                ]
            },
        )
    before = _absence(seller)
    seller.away_since = seller.away_since or now
    seller.back_on, seller.away_by = back_on, BY_SHOP
    _set_orders_from(db, seller, now)
    record_by(
        db, actor, "seller.away", "seller", seller.id, before=before, after=_absence(seller)
    )  # fmt: skip
    return seller


def _absence(seller: Seller) -> dict[str, Any]:
    return {
        "away_since": seller.away_since.isoformat() if seller.away_since else None,
        "back_on": seller.back_on.isoformat() if seller.back_on else None,
        "by": seller.away_by,
    }


def come_back(db: Session, actor: Actor, seller: Seller, *, now: datetime | None = None) -> Seller:
    """Pressed twice, it stays."""
    now = now or datetime.now(UTC)
    seller = _locked(db, seller)
    if seller.away_since is None:
        return seller
    before = _absence(seller)
    seller.away_since = seller.back_on = seller.away_by = None
    seller.returned_at = now
    _set_orders_from(db, seller, now)
    record_by(db, actor, "seller.back", "seller", seller.id, before=before)
    return seller


def _tell(
    db: Session, seller: Seller, template: str,
    *, who: SellerCapability = SellerCapability.HANDLE_ORDERS, **params: Any,
) -> None:  # fmt: skip
    """Whoever is told of the shop's orders; with its name, for somebody who has two."""
    params["shop_name"] = _store(db, seller).name
    roles = [role.value for role in SELLER_PERMISSIONS[who]]
    for user_id in db.scalars(
        select(SellerMember.user_id)
        .where(
            SellerMember.seller_id == seller.id,
            SellerMember.is_active,
            SellerMember.role.in_(roles),
        )
        .order_by(SellerMember.created_at)
    ):
        notifications.notify(db, user_id, template, {"seller_id": str(seller.id), **params})


def send_away(db: Session, now: datetime) -> int:
    """Scheduled job, right after the one that ends unanswered orders, and apart from it: that one
    holds orders and stock, and this one shops. Returns how many shops are away for that now."""
    in_a_row = settings_store.get_int(db, "sellers.away_after_unanswered")
    if not in_a_row:
        return 0
    lately = db.scalars(
        select(SellerOrder.seller_id)
        .join(Seller, Seller.id == SellerOrder.seller_id)
        .where(
            SellerOrder.status == SellerOrderStatus.EXPIRED,
            SellerOrder.response_deadline > now - timedelta(days=2),
            Seller.status == SellerStatus.ACTIVE,
            Seller.away_since.is_(None),
        )
        .distinct()
        .order_by(SellerOrder.seller_id)
    ).all()
    return sum(_after_unanswered(db, seller_id, in_a_row, now) for seller_id in lately)


def _after_unanswered(db: Session, seller_id: uuid.UUID, in_a_row: int, now: datetime) -> bool:
    seller = db.get(Seller, seller_id)
    assert seller is not None
    if not _nobody_answered(db, seller, in_a_row):
        return False
    # Read again with the shop held: somebody may have answered, or come back, just now.
    seller = _locked(db, seller)
    if (
        seller.away_since is not None
        or seller.status != SellerStatus.ACTIVE
        or not _nobody_answered(db, seller, in_a_row)
    ):
        return False
    seller.away_since, seller.back_on, seller.away_by = now, None, BY_MARKX
    _set_orders_from(db, seller, now)
    record_by(
        db, Actor.system(), "seller.away", "seller", seller.id,
        after={**_absence(seller), "unanswered": in_a_row},
    )  # fmt: skip
    _tell(db, seller, AWAY_BY_MARKX, count=in_a_row)
    return True


def _nobody_answered(db: Session, seller: Seller, in_a_row: int) -> bool:
    """Whether the last orders of this shop, so many of them at least, all passed without an
    answer, and were due on two different days: one bad morning is not an absence (D-184; before,
    only for a shop that has never said its hours, P-173-1)."""
    last = db.execute(
        select(SellerOrder.status, SellerOrder.response_deadline)
        .where(
            SellerOrder.seller_id == seller.id,
            # What its buyer cancelled before an answer says nothing.
            or_(
                SellerOrder.status.in_((SellerOrderStatus.EXPIRED, SellerOrderStatus.DECLINED)),
                SellerOrder.confirmed_at.is_not(None),
            ),
            # After it came back it has as many again.
            SellerOrder.created_at > seller.returned_at if seller.returned_at else true(),
        )
        .order_by(SellerOrder.created_at.desc(), SellerOrder.id.desc())
        .limit(max(in_a_row, UNANSWERED_LOOKED_AT))
    ).all()
    missed = list(takewhile(lambda one: one.status == SellerOrderStatus.EXPIRED, last))
    return len(missed) >= in_a_row and len({_today(one.response_deadline) for one in missed}) > 1


def tell_what_waited(db: Session, now: datetime) -> int:
    """Scheduled job (D-184): a shop has opened, after the night, a break or a day of rest, and
    orders wait for it that came before. Each is counted in one such message alone, as each is
    reminded of once. Returns how many shops were told."""
    told = select(SellerOrderReminder.seller_order_id).where(
        SellerOrderReminder.seller_order_id == SellerOrder.id,
        SellerOrderReminder.kind == ReminderKind.SHOP_OPENED.value,
    )
    waiting = list(
        db.scalars(
            select(SellerOrder)
            .where(
                SellerOrder.status == SellerOrderStatus.PLACED,
                SellerOrder.response_deadline > now,
                ~told.exists(),
            )
            .order_by(SellerOrder.id)
            .with_for_update(key_share=True, skip_locked=True)
            .execution_options(populate_existing=True)
        )
    )
    opened = {
        seller_id: hours.opened_at(now)
        for seller_id, hours in hours_of(db, {part.seller_id for part in waiting}).items()
    }
    of: dict[uuid.UUID, list[SellerOrder]] = {}
    for part in waiting:
        since = opened[part.seller_id]
        if since is not None and part.created_at < since:
            of.setdefault(part.seller_id, []).append(part)
    for seller_id, parts in of.items():
        db.execute(
            insert(SellerOrderReminder)
            .values(
                [
                    {
                        "seller_order_id": part.id,
                        "kind": ReminderKind.SHOP_OPENED.value,
                        "sent_at": now,
                    }
                    for part in parts
                ]
            )
            .on_conflict_do_nothing()
        )
        seller = db.get(Seller, seller_id)
        assert seller is not None
        _tell(
            db, seller, shop_texts.WAITED, count=len(parts),
            until=min(part.response_deadline for part in parts).isoformat(),
        )  # fmt: skip
    return len(of)


def refresh(db: Session, now: datetime) -> int:
    """Scheduled job: whoever is back today is open again, and is told so with the button that
    confirms its prices; and `orders_from` is what the hours say now. Returns how many shops
    changed."""
    changed = 0
    today, wait = _today(now), longest_wait(db)
    # Orders are taken from midnight on; the welcome does not wake anybody.
    by_day = now.astimezone(ADDIS_ABABA).hour >= WELCOME_FROM
    ids = db.scalars(select(Seller.id).where(Seller.status == SellerStatus.ACTIVE)).all()
    now_is = dict(db.execute(select(Seller.id, Seller.orders_from).where(Seller.id.in_(ids))).all())
    for seller_id, hours in sorted(hours_of(db, ids).items()):
        back = hours.back_on is not None and hours.back_on <= today and by_day
        if not back and hours.takes_orders_from(now, *wait) == now_is[seller_id]:
            continue
        seller = db.scalar(
            select(Seller)
            .where(Seller.id == seller_id)
            .with_for_update(key_share=True, skip_locked=True)
            .execution_options(populate_existing=True)
        )
        if seller is None:
            continue  # somebody is at it; the next run finds it
        if seller.back_on is not None and seller.back_on <= today and by_day:
            come_back(db, Actor.system(), seller, now=now)
            if seller.bill_paused_at is None:  # else it takes no orders yet (D-116)
                _tell(db, seller, BACK)
        else:
            _set_orders_from(db, seller, now)
        changed += 1
    return changed


def of_shop(db: Session, seller: Seller, now: datetime) -> dict[str, Any]:
    """Everything the shop's own page of its hours shows."""
    store = _store(db, seller)
    ((begins, ends),) = _everyday(db)[0]
    # On the day of its return it takes orders from midnight on; the job writes it down later.
    away = hours_of(db, [seller.id])[seller.id].is_away(now)
    return {
        "week": store.week_hours,
        "said": store.hours_said_at is not None,
        "usual": {"open": _clock(begins), "close": _clock(ends)},
        "opening": openings(db, [seller.id], now)[seller.id],
        "away_since": seller.away_since if away else None,
        "away_by": seller.away_by if away else None,
        "back_on": seller.back_on if away else None,
        "came_back": seller.away_since is None
        and seller.returned_at is not None
        and bool(
            db.scalar(
                select(
                    exists().where(
                        Offer.seller_id == seller.id,
                        Offer.status.in_((OfferStatus.ACTIVE, OfferStatus.STALE)),
                        Offer.price_confirmed_at < seller.returned_at,
                    )
                )
            )
        ),
        "back_at_latest": _today(now)
        + timedelta(days=settings_store.get_int(db, "sellers.away_at_most_days")),
        "waiting": [
            {"seller_order_id": part_id, "order_code": code}
            for part_id, code in waiting_orders(db, seller.id)
        ],
        "rest_days": [
            {"day": one.day, "name_en": one.name_en, "name_am": one.name_am, "is_open": is_open}
            for one, is_open in coming_rest_days(db, now, seller.id)
        ],
    }


# -- days of rest --------------------------------------------------------------------------


def say_rest_day(
    db: Session, actor: Actor, day: date, *, name_en: str, name_am: str, is_active: bool = True
) -> RestDay:
    """Entered, corrected, or switched off. What waits for an answer over it gets the longer time
    at once; a time that its buyer was told never gets shorter."""
    now = datetime.now(UTC)
    if day < _today(now):
        raise ValidationFailed("rest_day_is_over", "Choose today or a day that is still to come.")
    assert actor.user_id is not None
    before = db.get(RestDay, day)
    counted = before is not None and before.is_active
    db.execute(
        insert(RestDay)
        .values(
            day=day, name_en=name_en, name_am=name_am, is_active=is_active,
            updated_by_user_id=actor.user_id,
        )
        .on_conflict_do_update(
            index_elements=[RestDay.day],
            set_={
                "name_en": name_en, "name_am": name_am, "is_active": is_active,
                "updated_by_user_id": actor.user_id, "updated_at": func.now(),
            },
        )
    )  # fmt: skip
    record_by(
        db, actor, "rest_day.set", "rest_day", day.isoformat(),
        after={"name_en": name_en, "name_am": name_am, "is_active": is_active},
    )  # fmt: skip
    if is_active and not counted:
        _longer_time(db, day)
    refresh(db, now)
    row = db.get(RestDay, day, populate_existing=True)
    assert row is not None
    return row


def tell_of_rest_days(db: Session, now: datetime) -> int:
    """Scheduled job (D-184): each active shop hears once of a day of rest for everybody, a week
    before, or at once when it is nearer, by day alone. Not a shop for which nothing changes: it has
    said that it is open, it is away until after that day, or it never opens on that day of the week.
    Returns how many were told."""
    if next_morning(now) is not None:
        return 0
    today = _today(now)
    coming = {
        day: rest for day, rest in rest_days(db).items() if today <= day <= today + TELL_BEFORE
    }
    if not coming:
        return 0
    shops = list(
        db.scalars(select(Seller).where(Seller.status == SellerStatus.ACTIVE).order_by(Seller.id))
    )
    heard = {
        (seller_id, day)
        for seller_id, day in db.execute(
            select(RestDayNews.seller_id, RestDayNews.day).where(RestDayNews.day.in_(coming))
        )
    }
    hours = hours_of(db, [shop.id for shop in shops])
    told = 0
    for day, rest in sorted(coming.items()):
        for shop in shops:
            if (shop.id, day) in heard or not _changes(hours[shop.id], day, now):
                continue
            first = db.scalar(
                insert(RestDayNews)
                .values(seller_id=shop.id, day=day, told_at=now)
                .on_conflict_do_nothing()
                .returning(RestDayNews.seller_id)
            )
            if first is None:
                continue
            _tell(
                db, shop, shop_texts.REST_DAY, who=SellerCapability.EDIT_STORE,
                day=day.isoformat(), name_en=rest.name_en, name_am=rest.name_am,
            )  # fmt: skip
            told += 1
    return told


def _changes(hours: Hours, day: date, now: datetime) -> bool:
    """Whether this shop would be open on that day, from now on, if it were no day of rest."""
    if day in hours.works:
        return False
    usual = replace(hours, rest=frozenset(hours.rest) - {day})
    return any(ends > now for _begins, ends in usual.spans(day))


def _longer_time(db: Session, day: date) -> None:
    """Whoever's time to answer runs over this new day of rest gets again, after its old end, what
    it would have had on it; and never less than an order that comes on such a day (D-184). Any other order keeps the time that its buyer was told, whatever its
    shop has changed since; and its absence does not count, as nowhere for an order it has."""
    begins = datetime.combine(day, time(0), ADDIS_ABABA)
    window = settings_store.get_int(db, "orders.response_window_minutes")
    after_opening = max(window, settings_store.get_int(db, "orders.after_opening_minutes"))
    waiting = list(
        db.scalars(
            select(SellerOrder)
            .where(
                SellerOrder.status == SellerOrderStatus.PLACED,
                SellerOrder.response_deadline > begins,
                SellerOrder.created_at < begins + timedelta(days=1),
            )
            .order_by(SellerOrder.id)
            .with_for_update(key_share=True)
            .execution_options(populate_existing=True)
        )
    )
    hours = hours_of(db, {part.seller_id for part in waiting})
    for part in waiting:
        if part.status == SellerOrderStatus.PLACED:
            shop = replace(hours[part.seller_id], away_since=None, back_on=None)
            start = max(begins, part.created_at)
            end = min(begins + timedelta(days=1), part.response_deadline)
            as_before = replace(shop, rest=frozenset(shop.rest) - {day})
            lost = min(after_opening, as_before.open_minutes(start, end))
            if lost > 0 and day not in shop.works:
                until = max(
                    shop.answer_by(part.response_deadline, lost),
                    shop.answer_until(start, window, after_opening),
                )
                part.response_deadline = until
                # The pieces are held for as long (D-037).
                db.execute(
                    update(InventoryReservation)
                    .where(
                        InventoryReservation.order_item_id.in_(
                            select(OrderItem.id).where(OrderItem.seller_order_id == part.id)
                        ),
                        InventoryReservation.status == ReservationStatus.HELD,
                    )
                    .values(expires_at=until)
                )
    db.flush()


def say_open_on_rest_day(
    db: Session, actor: Actor, seller: Seller, day: date, *, is_open: bool
) -> None:
    now = datetime.now(UTC)
    seller = _locked(db, seller)
    row = db.get(RestDay, day)
    if row is None or not row.is_active or day < _today(now):
        raise NotFound("rest_day_not_found", "There is no such day of rest.")
    assert actor.user_id is not None
    said = {"is_open": is_open, "said_by_user_id": actor.user_id}
    db.execute(
        insert(ShopRestDay)
        .values(seller_id=seller.id, day=day, **said)
        .on_conflict_do_update(
            index_elements=[ShopRestDay.seller_id, ShopRestDay.day],
            set_={**said, "updated_at": func.now()},
        )
    )
    record_by(
        db, actor, "seller.rest_day", "seller", seller.id,
        after={"day": day.isoformat(), "is_open": is_open},
    )  # fmt: skip
    _set_orders_from(db, seller, now)


def coming_rest_days(
    db: Session, now: datetime, seller_id: uuid.UUID | None = None
) -> list[tuple[RestDay, bool]]:
    """From today on, each with whether this shop is open on it all the same."""
    works = (
        set(
            db.scalars(
                select(ShopRestDay.day).where(
                    ShopRestDay.seller_id == seller_id, ShopRestDay.is_open
                )
            )
        )
        if seller_id is not None
        else set()
    )
    rest = rest_days(db)
    return [(rest[day], day in works) for day in sorted(rest) if day >= _today(now)]
