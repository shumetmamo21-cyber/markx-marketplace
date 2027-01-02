"""From whom a shop takes no orders, and when it wants a confirmed number (D-216).

A shop may say no to a buyer who ordered or asked there before. It holds for the account, and for the phone
number: that which Telegram confirmed for the account or for the order, and that with which somebody without
an account ordered. It never holds for a browser or an internet connection, which an honest neighbour may
share; and for a number only for some time, and no longer than it is that person's, for the phone company
gives a number to somebody else one day. What is open goes on. The buyer reads that this shop takes no orders from them as early as MarkX
knows who they are, and never why.

A shop may also say that it takes only orders with a confirmed phone number, for all of them or from a sum
on. Buyers read it before anything is typed, with the button of D-215.
"""

from __future__ import annotations

import uuid
from collections.abc import Collection, Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from markx.accounts.models import User
from markx.core.errors import Conflict
from markx.saying_no.models import BuyerRefusal

Language = Literal["en", "am"]

# PROVISIONAL (P-216-8): so long a number alone is refused. An account is for as long as the shop says so.
A_NUMBER_COUNTS = timedelta(days=180)

WORDS: dict[str, dict[str, str]] = {
    # Before anything is typed a browser says only which number was confirmed there, and not who sits at it.
    "refuses_number": {
        "en": "{shop} takes no orders from the number that ends in {ending}, which was confirmed in this "
        "browser.",
        "am": "{shop} በዚህ አሳሽ ከተረጋገጠውና በ{ending} ከሚያበቃው ቁጥር ትዕዛዝ አይቀበልም።",
    },
    "another_person": {
        "en": "Somebody else who sits here can order with their own number.",
        "am": "በዚህ ስልክ ወይም ኮምፒውተር የሚጠቀም ሌላ ሰው በራሱ ቁጥር ማዘዝ ይችላል።",
    },
    "refuses": {
        "en": "{shop} takes no orders from you.",
        "am": "{shop} ከእርስዎ ትዕዛዝ አይቀበልም።",
    },
    "refuses_rest": {
        "en": "Take its goods out of your cart to order the rest.",
        "am": "የቀረውን ለማዘዝ የዚህን ሱቅ ዕቃዎች ከቅርጫትዎ ያስወግዱ።",
    },
    "only_confirmed": {
        "en": "{shop} takes only orders with a confirmed phone number.",
        "am": "{shop} የተረጋገጠ ስልክ ቁጥር ያላቸውን ትዕዛዞች ብቻ ይቀበላል።",
    },
    "only_confirmed_from": {
        "en": "From {amount} on, {shop} takes only orders with a confirmed phone number.",
        "am": "{shop} ከ{amount} ጀምሮ የተረጋገጠ ስልክ ቁጥር ያላቸውን ትዕዛዞች ብቻ ይቀበላል።",
    },
    "confirm": {
        "en": "Confirm your number in Telegram with one press, and your order goes through. Your cart "
        "stays as it is.",
        "am": "ቁጥርዎን በቴሌግራም በአንድ ቁልፍ ያረጋግጡ፤ ከዚያ ትዕዛዝዎ ይቀጥላል። ቅርጫትዎ እንዳለ ይቆያል።",
    },
    "without": {
        "en": "Without Telegram you can order from another shop.",
        "am": "ያለ ቴሌግራም ከሌላ ሱቅ ማዘዝ ይችላሉ።",
    },
}


@dataclass(frozen=True, slots=True)
class Buyer:
    """Who it is, as far as MarkX knows: an account, and numbers, each as its keyed hash."""

    user_id: uuid.UUID | None = None
    numbers: frozenset[bytes] = field(default_factory=frozenset)

    def __bool__(self) -> bool:
        return self.user_id is not None or bool(self.numbers)


NOBODY = Buyer()


def buyer(
    db: Session, user: User | None, *, here: bytes | None, now: datetime,
    phones: Iterable[str | None] = (),
) -> Buyer:  # fmt: skip
    """`phones`: what was typed for this order. Typed by somebody whose own number is confirmed, it says who
    gets the goods, and not who orders: an honest person may send something to whomever the shop has refused.
    `here`: the browser, for the number that Telegram gave it, where an order has none on it: once one is
    typed, that one alone counts, for a family shares a browser."""
    from markx.orders import number

    own = user.phone if user is not None else None
    typed = [one for one in phones if one]
    known: list[str | None] = [own] if own else [*typed] or [number.confirmed_here(db, here, now)]
    return Buyer(
        user.id if user is not None else None,
        frozenset(number.number_ref(one) for one in known if one),
    )


def _is(who: Buyer) -> Any:
    return or_(
        *([BuyerRefusal.user_id == who.user_id] if who.user_id is not None else []),
        *([BuyerRefusal.phone_hash.in_(who.numbers)] if who.numbers else []),
    )


def who_refuse(db: Session, who: Buyer, sellers: Collection[uuid.UUID]) -> set[uuid.UUID]:
    """Which of these shops take nothing from this buyer."""
    return _refused_by(db, who, BuyerRefusal.seller_id.in_(set(sellers))) if sellers else set()


def all_who_refuse(db: Session, who: Buyer) -> set[uuid.UUID]:
    return _refused_by(db, who)


def _refused_by(db: Session, who: Buyer, *these: Any) -> set[uuid.UUID]:
    from markx.orders import number

    if not who:
        return set()
    since = datetime.now(UTC) - A_NUMBER_COUNTS
    found = set()
    for seller_id, user_id, phone_hash, at, phone in db.execute(
        select(
            BuyerRefusal.seller_id, BuyerRefusal.user_id, BuyerRefusal.phone_hash,
            BuyerRefusal.created_at, User.phone,
        )
        .outerjoin(User, User.id == BuyerRefusal.user_id)
        .where(BuyerRefusal.ended_at.is_(None), _is(who), *these)
    ):  # fmt: skip
        # The number of an account that has another one by now, or none, is somebody else's.
        still = user_id is None or (phone is not None and number.number_ref(phone) == phone_hash)
        if (user_id is not None and user_id == who.user_id) or (at > since and still):
            found.add(seller_id)
    return found


def refusal_words(shop: str, language: Language, *, rest: bool) -> list[str]:
    words = [WORDS["refuses"][language].format(shop=shop)]
    return [*words, WORDS["refuses_rest"][language]] if rest else words


def refused_number_words(shop: str, ending: str, language: Language) -> list[str]:
    return [
        WORDS["refuses_number"][language].format(shop=shop, ending=ending),
        WORDS["another_person"][language],
    ]


def refused(shop: str, language: Language, *, rest: bool) -> Conflict:
    """`rest`: other shops' goods are in the order too."""
    return Conflict(
        "shop_takes_none_from_you", "This shop takes no orders from you.",
        details={"words": refusal_words(shop, language, rest=rest)},
    )  # fmt: skip


def wants_a_number(seller: Any, items_total_santim: int) -> bool:
    """Whether this shop takes such an order only with a confirmed number. While MarkX cannot confirm one,
    it takes it as before: else nobody could order there."""
    from markx.orders import number

    least = seller.confirmed_number_from_santim
    return least is not None and items_total_santim >= least and number.available()


def number_words(shop: str, least: int, language: Language) -> list[str]:
    from markx.orders.limits import birr

    first = WORDS["only_confirmed_from" if least else "only_confirmed"][language]
    return [
        first.format(shop=shop, amount=birr(least, language)),
        WORDS["confirm"][language], WORDS["without"][language],
    ]  # fmt: skip


def number_missing(shop: str, least: int, language: Language, phone: str | None) -> Conflict:
    from markx.orders.limits import steps

    return Conflict(
        "shop_wants_confirmed_number",
        "This shop takes such an order only with a confirmed phone number.",
        details={"words": number_words(shop, least, language), "confirm": steps(phone, language)},
    )
