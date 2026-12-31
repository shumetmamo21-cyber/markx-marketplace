"""What a refusal says when a buyer has as many open orders as MarkX allows (D-183).

An order is open until it is handed over, and a digital one until it is released (`AWAITS_GOODS`,
PROVISIONAL P-183-1); the days in which a problem can be reported after that do not count.

A refusal says what is true for this person: which order is still open, what ends the limit, and the
way to that order. The page that shows it has no room for so many sentences (page weight, D-084), so
they stand here in both languages, as the notice before an order does (D-110), and come with the
refusal alone.

A guest is told the order's code, and whatever depends on how it stands or how many there are, only in
the browser that placed it: anybody can type a number.
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any, Literal

from sqlalchemy import select
from sqlalchemy.orm import Session

from markx.accounts.models import User
from markx.core import ethiopian, settings_store
from markx.core.errors import Conflict
from markx.core.money import Money
from markx.orders.deadlines import ADDIS_ABABA
from markx.orders.models import Order, SellerOrder, SellerOrderStatus

Language = Literal["en", "am"]

WORDS: dict[str, dict[str, str]] = {
    "one": {
        "en": "Order {codes} is still open.",
        "am": "ትዕዛዝ {codes} ገና አልተጠናቀቀም።",
    },
    "many": {
        "en": "Orders {codes} are still open.",
        "am": "ትዕዛዞች {codes} ገና አልተጠናቀቁም።",
    },
    "guest": {
        "en": "An order with this phone number is still open.",
        "am": "በዚህ ስልክ ቁጥር የታዘዘና ገና ያልተጠናቀቀ ትዕዛዝ አለ።",
    },
    "guest_code": {
        "en": "It is order {codes}. You find it with the link that you kept, or under “Find my order”.",
        "am": "ትዕዛዙ {codes} ነው። ባስቀመጡት ሊንክ ወይም «ትዕዛዜን ፈልግ» በሚለው ገጽ ያገኙታል።",
    },
    "guest_way": {
        "en": "You find it with the link that you kept, or under “Find my order”.",
        "am": "ባስቀመጡት ሊንክ ወይም «ትዕዛዜን ፈልግ» በሚለው ገጽ ያገኙታል።",
    },
    "at_a_time_one": {
        "en": "You can have one open order at a time.",
        "am": "በአንድ ጊዜ ሊኖርዎት የሚችለው ገና ያልተጠናቀቀ ትዕዛዝ አንድ ነው።",
    },
    "at_a_time_many": {
        "en": "You can have at most {limit} open orders at a time.",
        "am": "በአንድ ጊዜ ቢበዛ {limit} ገና ያልተጠናቀቁ ትዕዛዞች ሊኖሩዎት ይችላሉ።",
    },
    "ends_goods": {
        "en": "As soon as it is handed over to you, you can order again.",
        "am": "ዕቃውን እንደተረከቡ እንደገና ማዘዝ ይችላሉ።",
    },
    "ends_digital": {
        "en": "As soon as the shop has released it, you can order again.",
        "am": "ሱቁ እንደለቀቀልዎት እንደገና ማዘዝ ይችላሉ።",
    },
    "ends_one_of": {
        "en": "As soon as one of them is handed over to you, you can order again.",
        "am": "ከእነሱ አንዱን እንደተረከቡ እንደገና ማዘዝ ይችላሉ።",
    },
    "ends_some": {
        "en": "As soon as {count} of them are handed over to you, you can order again.",
        "am": "ከእነሱ {count}ቱን እንደተረከቡ እንደገና ማዘዝ ይችላሉ።",
    },
    "ends_all": {
        "en": "As soon as all of them are handed over to you, you can order again.",
        "am": "ሁሉንም እንደተረከቡ እንደገና ማዘዝ ይችላሉ።",
    },
    "or_cancel": {
        "en": "You can also cancel it on its page.",
        "am": "በትዕዛዙ ገጽ ላይ መሰረዝም ይችላሉ።",
    },
    "too_large": {
        "en": "For now you can order for at most {amount} at a time.",
        "am": "ለጊዜው በአንድ ጊዜ ማዘዝ የሚችሉት ቢበዛ እስከ {amount} ነው።",
    },
    # What ends the smaller limits, for whom.
    "from_day": {
        "en": "From {day} on these limits are higher for you.",
        "am": "ከ{day} ጀምሮ እነዚህ ገደቦች ለእርስዎ ከፍ ይላሉ።",
    },
    # Connecting Telegram on the account page confirms no number yet: signing in with it does (D-186).
    "from_day_known": {
        "en": "From {day} on these limits are higher for you, once an order has been handed over to "
        "you, or you have connected Telegram and signed in with it once, which confirms your phone "
        "number.",
        "am": "አንድ ትዕዛዝ ከተረከቡ፣ ወይም ቴሌግራም አገናኝተው አንድ ጊዜ በቴሌግራም ከገቡ (ይህ ስልክ ቁጥርዎን ያረጋግጣል)፣ ከ{day} ጀምሮ እነዚህ ገደቦች "
        "ለእርስዎ ከፍ ይላሉ።",
    },
    "once_known": {
        "en": "These limits are higher for you once an order has been handed over to you, or once you "
        "have connected Telegram and signed in with it once, which confirms your phone number.",
        "am": "አንድ ትዕዛዝ ሲረከቡ፣ ወይም ቴሌግራም አገናኝተው አንድ ጊዜ በቴሌግራም ሲገቡ (ይህ ስልክ ቁጥርዎን ያረጋግጣል)፣ እነዚህ ገደቦች ለእርስዎ ከፍ ይላሉ።",
    },
    # The same for somebody whose only order that was handed over has a problem that is still open.
    "from_day_settled": {
        "en": "From {day} on these limits are higher for you, once an order has been handed over to "
        "you and no problem with it is open any more, or you have connected Telegram and signed in "
        "with it once, which confirms your phone number.",
        "am": "አንድ ትዕዛዝ ከተረከቡና በእሱ ላይ ያለ ችግር ሁሉ ከተዘጋ፣ ወይም ቴሌግራም አገናኝተው አንድ ጊዜ በቴሌግራም ከገቡ (ይህ ስልክ ቁጥርዎን ያረጋግጣል)፣ "
        "ከ{day} ጀምሮ እነዚህ ገደቦች ለእርስዎ ከፍ ይላሉ።",
    },
    "once_settled": {
        "en": "These limits are higher for you once an order has been handed over to you and no "
        "problem with it is open any more, or once you have connected Telegram and signed in with it "
        "once, which confirms your phone number.",
        "am": "አንድ ትዕዛዝ ተረክበው በእሱ ላይ ያለ ችግር ሁሉ ሲዘጋ፣ ወይም ቴሌግራም አገናኝተው አንድ ጊዜ በቴሌግራም ሲገቡ (ይህ ስልክ ቁጥርዎን ያረጋግጣል)፣ "
        "እነዚህ ገደቦች ለእርስዎ ከፍ ይላሉ።",
    },
    "guest_limits": {
        "en": "These are the limits for an order without an account.",
        "am": "እነዚህ ያለ መለያ ለሚታዘዝ ትዕዛዝ የተቀመጡ ገደቦች ናቸው።",
    },
    "open_it": {
        "en": "Open order {code}",
        "am": "ትዕዛዝ {code}ን ክፈት",
    },
    "find_it": {
        "en": "Find my order",
        "am": "ትዕዛዜን ፈልግ",
    },
}


@dataclass(frozen=True, slots=True)
class OpenOrder:
    id: uuid.UUID
    code: str
    digital: bool
    can_cancel: bool
    # Placed in this very browser: for a guest.
    here: bool


@dataclass(frozen=True, slots=True)
class Who:
    """What decides which limits hold for this buyer, and what ends them."""

    guest: bool = False
    # The day from which the account counts as new no more; None once it does not.
    new_until: date | None = None
    # Its number is confirmed, or an order has been handed over to it.
    known: bool = True
    # One was handed over, and what holds the limits down is a problem with it that is still open.
    problem_open: bool = False


def open_ones(
    db: Session, whose: Any, *, counts: Any, browser: bytes | None = None
) -> list[OpenOrder]:
    """The orders that take a place now, the oldest first. `counts`: the condition of the count that
    refused, so that no order is named that was not counted."""
    rows = db.execute(
        select(Order, SellerOrder.status, SellerOrder.paid_at)
        .join(SellerOrder, SellerOrder.order_id == Order.id)
        .where(whose, counts)
        .order_by(Order.id, SellerOrder.id)
    ).all()
    out: dict[uuid.UUID, OpenOrder] = {}
    for order, status, paid_at in rows:
        guest = order.buyer_user_id is None
        may = (SellerOrderStatus.PLACED,) if guest else (SellerOrderStatus.PLACED, SellerOrderStatus.CONFIRMED)  # fmt: skip
        before = out.get(order.id)
        # An order gives its place back only when each of its open parts has ended.
        can = status in may and paid_at is None and (before is None or before.can_cancel)
        out[order.id] = OpenOrder(
            order.id, order.code, order.is_digital, can,
            browser is not None and order.guest_browser_hash == browser,
        )  # fmt: skip
    return list(out.values())


def new_until(db: Session, user: User, now: datetime) -> date | None:
    days = settings_store.get_int(db, "risk.new_account_days")
    ends = user.created_at + timedelta(days=days)
    return ends.astimezone(ADDIS_ABABA).date() if days > 0 and ends > now else None


def _ends(who: Who, language: Language) -> str | None:
    """What ends the smaller limits for this person; None for whom they are the usual ones."""
    if who.guest:
        return WORDS["guest_limits"][language]
    if who.new_until is not None:
        day = ethiopian.day_in_words(who.new_until, language)
        key = (
            "from_day"
            if who.known
            else "from_day_settled"
            if who.problem_open
            else "from_day_known"
        )
        return WORDS[key][language].format(day=day)
    if who.known:
        return None
    return WORDS["once_settled" if who.problem_open else "once_known"][language]


def too_many(
    code: str, message: str, *, limit: int, who: Who, orders: Sequence[OpenOrder], language: Language
) -> Conflict:  # fmt: skip
    """The refusal of one more order, in words that are true for this person."""

    def say(key: str, **values: Any) -> str:
        return WORDS[key][language].format(**values)

    named = [one for one in orders if not who.guest or one.here]
    codes = ("፣ " if language == "am" else ", ").join(one.code for one in named)
    words = []
    if who.guest:
        words += [say("guest"), say("guest_code", codes=codes) if named else say("guest_way")]
    elif named:
        words.append(say("one" if len(named) == 1 else "many", codes=codes))
    words.append(say("at_a_time_one") if limit == 1 else say("at_a_time_many", limit=limit))
    if who.guest and len(named) < len(orders):
        # Not all of them were placed here: nothing of how they stand, or how many there are.
        words.append(say("ends_goods"))
    elif len(orders) > 1:
        # So many have to be there before a place is free.
        over = len(orders) - limit + 1
        words.append(
            say("ends_one_of") if over <= 1
            else say("ends_all") if over >= len(orders)
            else say("ends_some", count=over)
        )  # fmt: skip
    else:
        words.append(say("ends_digital" if any(one.digital for one in orders) else "ends_goods"))
    if len(orders) == len(named) == 1 and orders[0].can_cancel:
        words.append(say("or_cancel"))
    if (ends := _ends(who, language)) is not None:
        words.append(ends)
    way: dict[str, Any] = {}
    if who.guest:
        way = {"link_words": say("find_it"), "link": "/lost-order"}
    elif named:
        way = {
            "link_words": say("open_it", code=named[0].code),
            "link": f"/orders/{named[0].id}",
            "order_code": named[0].code,
        }
    return Conflict(code, message, details={"limit": limit, "words": words, **way})


def too_large(limit: Money, *, who: Who, language: Language) -> Conflict:
    amount = f"{limit.amount // 100:,}"
    words = [
        WORDS["too_large"][language].format(
            amount=f"{amount} ብር" if language == "am" else f"ETB {amount}"
        )
    ]
    if (ends := _ends(who, language)) is not None:
        words.append(ends)
    return Conflict(
        "new_buyer_order_too_large",
        "As a new buyer you can pay at the door for orders up to a smaller total for now.",
        details={"limit_santim": limit.amount, "words": words},
    )
