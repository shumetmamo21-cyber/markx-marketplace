"""What one browser, and what a whole network address, may have open (D-208).

Phone companies let many phones share one address, so strangers must never use up each other's room:

* **One browser** may have a few open orders without a confirmed number, whichever numbers were typed
  there, and no more pieces that wait for a shop's answer than one number. Each number has its own,
  smaller limit beside it (D-108).
* **A whole address** may have so many that only something unusual reaches the limit. Only what was
  ordered in the last `WINDOW` counts, so whoever meets it can be told from when it is possible again.
  Nobody is sent away: with a number that Telegram confirmed (`orders/number.py`) an order counts for
  that number, and no longer for the address.

The words of a refusal come with it, in both languages, as in `orders/limits.py`: both checkouts are
full (D-084).
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from markx.catalog.models import ProductVariant
from markx.core import ethiopian
from markx.core.errors import Conflict
from markx.offers import family
from markx.offers.models import Offer
from markx.orders import number
from markx.orders.limits import Language
from markx.orders.models import Order, OrderItem, OrderStatusEvent, SellerOrder, SellerOrderStatus

# PROVISIONAL (P-208-2): so far back an address's orders and pieces count.
WINDOW = timedelta(hours=24)

WORDS: dict[str, dict[str, str]] = {
    "address": {
        "en": "Very many orders with a phone number that nobody has confirmed came from your "
        "internet connection, which many phones can share. This has nothing to do with you.",
        "am": "ብዙ ስልኮች ሊጋሩት ከሚችሉት የኢንተርኔት ግንኙነትዎ፣ ማንም ያላረጋገጠው ስልክ ቁጥር ያላቸው እጅግ ብዙ ትዕዛዞች መጥተዋል። ይህ ከእርስዎ ጋር "
        "ግንኙነት የለውም።",
    },
    "confirm": {
        "en": "Confirm your phone number in Telegram with one press, and your order goes through. Your "
        "cart stays as it is.",
        "am": "ስልክ ቁጥርዎን በቴሌግራም በአንድ ቁልፍ ያረጋግጡ፤ ከዚያ ትዕዛዝዎ ይቀጥላል። ቅርጫትዎ እንዳለ ይቆያል።",
    },
    "again_or": {
        "en": "Without Telegram you can order again from {moment}.",
        "am": "ያለ ቴሌግራም ከ{moment} ጀምሮ እንደገና ማዘዝ ይችላሉ።",
    },
    "again": {
        "en": "You can order again from {moment}. Your cart stays as it is.",
        "am": "ከ{moment} ጀምሮ እንደገና ማዘዝ ይችላሉ። ቅርጫትዎ እንዳለ ይቆያል።",
    },
    "browser": {
        "en": "Orders from this browser with a phone number that nobody has confirmed: at most {limit} "
        "can be open at a time.",
        "am": "ማንም ያላረጋገጠው ስልክ ቁጥር ይዘው ከዚህ አሳሽ የታዘዙና ገና ያልተጠናቀቁ ትዕዛዞች በአንድ ጊዜ ቢበዛ {limit} ሊሆኑ ይችላሉ።",
    },
    "browser_ends": {
        "en": "As soon as one of them is handed over, you can order again.",
        "am": "ከእነሱ አንዱ እንደተረከበ እንደገና ማዘዝ ይችላሉ።",
    },
    "number": {
        "en": "At most {limit} orders with this phone number can be open at a time. As soon as one of "
        "them is handed over, you can order again.",
        "am": "በዚህ ስልክ ቁጥር በአንድ ጊዜ ቢበዛ {limit} ገና ያልተጠናቀቁ ትዕዛዞች ሊኖሩ ይችላሉ። ከእነሱ አንዱ እንደተረከበ እንደገና ማዘዝ ይችላሉ።",
    },
    "find": {"en": "Find my order", "am": "ትዕዛዜን ፈልግ"},
}
# What the front door says to whoever it turns away (`ops/router.py`).
DOOR: dict[str, str] = {
    "en": "Very many people are opening pages right now. This page opens by itself in a few seconds.",
    "am": "በአሁኑ ጊዜ በጣም ብዙ ሰዎች ገጾችን እየከፈቱ ነው። ይህ ገጽ ከጥቂት ሰከንዶች በኋላ በራሱ ይከፈታል።",
}
# What stands on the page while the number is confirmed (`ConfirmNumber.tsx`).
STEPS: dict[str, dict[str, str]] = {
    "button": {
        "en": "Confirm my number in Telegram",
        "am": "ቁጥሬን በቴሌግራም አረጋግጥ",
    },
    "waiting": {
        "en": "In Telegram, press “Start” and then “Share my phone number”. Then come back to this page.",
        "am": "በቴሌግራም ውስጥ «Start»ን፣ ከዚያ «ስልክ ቁጥሬን አጋራ»ን ይጫኑ። ከዚያ ወደዚህ ገጽ ይመለሱ።",
    },
    "asking": {
        "en": "Telegram asks whether you share your number. Say yes.",
        "am": "ቴሌግራም ቁጥርዎን ያጋሩ እንደሆነ ይጠይቅዎታል። አዎ ይበሉ።",
    },
    "confirmed": {
        "en": "Your number is confirmed. Now press “Place order”.",
        "am": "ቁጥርዎ ተረጋግጧል። አሁን «ትዕዛዝ አስገባ»ን ይጫኑ።",
    },
    "another": {
        "en": "Your Telegram has another number than your order. Write that number in the order, and "
        "try again.",
        "am": "የቴሌግራምዎ ቁጥር በትዕዛዝዎ ላይ ካለው ይለያል። ያንን ቁጥር በትዕዛዙ ላይ ይጻፉና እንደገና ይሞክሩ።",
    },
    "failed": {
        "en": "That did not work. Please try again.",
        "am": "ይህ አልተሳካም። እባክዎ እንደገና ይሞክሩ።",
    },
}


def _steps(phone: str | None, language: Language) -> dict[str, str | None]:
    """The number that they have just sent themselves, and the words of the way to confirm it."""
    return {"phone": phone, **{key: both[language] for key, both in STEPS.items()}}


def address_full(
    code: str, kind: str, *, limit: int, again_at: datetime, language: Language, phone: str | None
) -> Conflict:
    """The limit of a whole address. It says nothing about whose orders they are, and how this person
    goes on. `phone`: a number stands on the order, which a digital one may not have."""
    here = phone is not None and number.available()
    moment = ethiopian.moment_in_words(again_at, language)
    words = [WORDS["address"][language]]
    if here:
        words.append(WORDS["confirm"][language])
    words.append(WORDS["again_or" if here else "again"][language].format(moment=moment))
    return Conflict(
        code,
        "Very many orders with an unconfirmed phone number came from your connection. Confirm your "
        "number in Telegram, or try again later.",
        details={
            "limit_kind": kind, "limit": limit, "order_again_at": again_at.isoformat(),
            "words": words,
            "confirm": _steps(phone, language) if here else None,
        },
    )  # fmt: skip


def browser_full(
    limit: int, *, guest: bool, language: Language, phone: str | None = None
) -> Conflict:
    """Strangers may share a browser too, in an internet cafe: the own number, confirmed in Telegram,
    takes the order through here as well."""
    here = phone is not None and number.available()
    way = (
        {"link": "/lost-order", "link_words": WORDS["find"][language]}
        if guest
        else {"link": "/orders", "link_words": WORDS["find"][language]}
    )
    return Conflict(
        "browser_open_orders",
        "Too many orders with an unconfirmed phone number are open from this browser.",
        details={
            "limit": limit,
            "words": [
                WORDS["browser"][language].format(limit=limit),
                *([WORDS["confirm"][language]] if here else []),
                WORDS["browser_ends"][language],
            ],
            "confirm": _steps(phone, language) if here else None,
            **way,
        },
    )  # fmt: skip


def number_full(limit: int, *, language: Language) -> Conflict:
    return Conflict(
        "number_open_orders",
        "Too many orders with this phone number are open.",
        details={"limit": limit, "words": [WORDS["number"][language].format(limit=limit)]},
    )


def _frees(moments: Sequence[tuple[datetime, int]], over: int) -> datetime | None:
    """When so many of them no longer count, the oldest first. None: there is room."""
    if over <= 0:
        return None
    for at, many in sorted(moments):
        over -= many
        if over <= 0:
            return at + WINDOW
    return max(at for at, _ in moments) + WINDOW if moments else None


def open_orders_free_at(
    db: Session, whose: Any, takes_a_place: Any, *, limit: int, now: datetime
) -> datetime | None:
    """None: one order more has room."""
    at = db.scalars(
        select(Order.created_at)
        .join(SellerOrder, SellerOrder.order_id == Order.id)
        .where(whose, Order.created_at > now - WINDOW, *takes_a_place)
        .group_by(Order.id)
    ).all()
    return _frees([(one, 1) for one in at], len(at) + 1 - limit)


def waiting_pieces_free_at(
    db: Session, whose: Any, wanted: dict[uuid.UUID, int], *, of_shop: bool, limit: int,
    now: datetime,
) -> datetime | None:  # fmt: skip
    """The same for pieces that wait for a shop's answer: of one product, or of one shop."""
    where = SellerOrder.seller_id if of_shop else family.LINE
    rows = db.execute(
        select(where, Order.created_at, func.sum(OrderItem.quantity))
        .join(SellerOrder, SellerOrder.id == OrderItem.seller_order_id)
        .join(Order, Order.id == SellerOrder.order_id)
        .join(Offer, Offer.id == OrderItem.offer_id)
        .join(ProductVariant, ProductVariant.id == Offer.variant_id)
        .where(
            whose, Order.created_at > now - WINDOW,
            SellerOrder.status == SellerOrderStatus.PLACED, where.in_(list(wanted)),
        )
        .group_by(where, Order.id, Order.created_at)
    ).all()  # fmt: skip
    latest: datetime | None = None
    for one, more in wanted.items():
        of_it = [(at, int(pieces)) for which, at, pieces in rows if which == one]
        free = _frees(of_it, sum(pieces for _, pieces in of_it) + more - limit)
        if free is not None:
            latest = max(latest, free) if latest else free
    return latest


def cancelled_free_at(
    db: Session, whose: Any, *, allowed: int, buyer: Any, not_late: Any, now: datetime
) -> datetime | None:
    """Very many cancellations from one address: from when it may go on. None: it may."""
    cancelled_at = func.max(OrderStatusEvent.occurred_at)
    recent = db.scalars(
        select(cancelled_at)
        .join(SellerOrder, SellerOrder.id == OrderStatusEvent.seller_order_id)
        .join(Order, Order.id == SellerOrder.order_id)
        .where(
            whose, OrderStatusEvent.to_status == SellerOrderStatus.CANCELLED, buyer, not_late,
            OrderStatusEvent.occurred_at > now - WINDOW,
        )
        .group_by(SellerOrder.order_id)
    ).all()  # fmt: skip
    return _frees([(one, 1) for one in recent], len(recent) + 1 - allowed)
