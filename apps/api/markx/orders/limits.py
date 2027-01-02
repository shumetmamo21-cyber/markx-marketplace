"""What a refusal says when a buyer has as many open orders as MarkX allows (D-183).

An order is open until it is handed over, and a digital one until it is released (`AWAITS_GOODS`,
PROVISIONAL P-183-1); the days in which a problem can be reported after that do not count.

A refusal says what is true for this person: which order is still open, what ends the limit, and the
way to that order. The page that shows it has no room for so many sentences (page weight, D-084), so
they stand here in both languages, as the notice before an order does (D-110), and come with the
refusal alone.

Most of these limits hold only for people whose phone number nobody has confirmed (D-215): `Room` says
which, and each refusal has the way to confirm it, with one press in Telegram, and the way without.
The same words stand on the page of a product and in the cart before anything is typed (`before.py`).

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
from markx.orders import number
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
    # What an account reads whose number nobody has confirmed, beside the way to confirm it (D-183, D-215).
    "from_day_known": {
        "en": "From {day} on these limits are higher for you, once an order has been handed over to "
        "you.",
        "am": "አንድ ትዕዛዝ ከተረከቡ፣ ከ{day} ጀምሮ እነዚህ ገደቦች ለእርስዎ ከፍ ይላሉ።",
    },
    "once_known": {
        "en": "These limits are higher for you once an order has been handed over to you.",
        "am": "አንድ ትዕዛዝ ሲረከቡ እነዚህ ገደቦች ለእርስዎ ከፍ ይላሉ።",
    },
    # The same for somebody whose only order that was handed over has a problem that is still open.
    "from_day_settled": {
        "en": "From {day} on these limits are higher for you, once an order has been handed over to "
        "you and no problem with it is open any more.",
        "am": "አንድ ትዕዛዝ ከተረከቡና በእሱ ላይ ያለ ችግር ሁሉ ከተዘጋ፣ ከ{day} ጀምሮ እነዚህ ገደቦች ለእርስዎ ከፍ ይላሉ።",
    },
    "once_settled": {
        "en": "These limits are higher for you once an order has been handed over to you and no "
        "problem with it is open any more.",
        "am": "አንድ ትዕዛዝ ተረክበው በእሱ ላይ ያለ ችግር ሁሉ ሲዘጋ እነዚህ ገደቦች ለእርስዎ ከፍ ይላሉ።",
    },
    # Who has not confirmed the number (D-215): how many, for how much, and what to do.
    "pieces_product": {
        "en": "With a phone number that nobody has confirmed you can order at most {limit} of one "
        "product before the shop has answered.",
        "am": "ማንም ባላረጋገጠው ስልክ ቁጥር፣ ሱቁ መልስ ከመስጠቱ በፊት ከአንድ ምርት ቢበዛ {limit} ማዘዝ ይችላሉ።",
    },
    "pieces_shop": {
        "en": "With a phone number that nobody has confirmed you can order at most {limit} of all the "
        "goods of one shop together before it has answered.",
        "am": "ማንም ባላረጋገጠው ስልክ ቁጥር፣ ሱቁ መልስ ከመስጠቱ በፊት ከአንድ ሱቅ ዕቃዎች ሁሉ በአንድ ላይ ቢበዛ {limit} ማዘዝ ይችላሉ።",
    },
    "value": {
        "en": "With a phone number that nobody has confirmed you can order for at most {amount} at a "
        "time. The delivery counts too.",
        "am": "ማንም ባላረጋገጠው ስልክ ቁጥር በአንድ ጊዜ ቢበዛ እስከ {amount} ድረስ ማዘዝ ይችላሉ። የማድረሻው ዋጋም ይቆጠራል።",
    },
    "confirm_pieces": {
        "en": "Confirm your number in Telegram with one press, and you can order as many as the shop "
        "has, for up to {more}. Your cart stays as it is.",
        "am": "ቁጥርዎን በቴሌግራም በአንድ ቁልፍ ያረጋግጡ፤ ከዚያ ሱቁ ያለውን ያህል፣ እስከ {more} ድረስ፣ ማዘዝ ይችላሉ። ቅርጫትዎ እንዳለ ይቆያል።",
    },
    "confirm_value": {
        "en": "Confirm your number in Telegram with one press, and you can order for up to {more}. "
        "Your cart stays as it is.",
        "am": "ቁጥርዎን በቴሌግራም በአንድ ቁልፍ ያረጋግጡ፤ ከዚያ እስከ {more} ድረስ ማዘዝ ይችላሉ። ቅርጫትዎ እንዳለ ይቆያል።",
    },
    "confirm_orders": {
        "en": "Confirm your number in Telegram with one press, and you can have {orders} open orders "
        "at a time. Your cart stays as it is.",
        "am": "ቁጥርዎን በቴሌግራም በአንድ ቁልፍ ያረጋግጡ፤ ከዚያ በአንድ ጊዜ {orders} ገና ያልተጠናቀቁ ትዕዛዞች ሊኖሩዎት ይችላሉ። ቅርጫትዎ እንዳለ ይቆያል።",
    },
    "without_pieces": {
        "en": "Without Telegram: order up to {limit} now, and the rest as soon as the shop has "
        "accepted your order.",
        "am": "ያለ ቴሌግራም፦ አሁን እስከ {limit} ይዘዙ፤ ቀሪውን ሱቁ ትዕዛዝዎን እንደተቀበለ ያዝዛሉ።",
    },
    "without_value": {
        "en": "Without Telegram: order for up to {amount} now, and the rest as soon as that order has "
        "been handed over to you.",
        "am": "ያለ ቴሌግራም፦ አሁን እስከ {amount} ድረስ ይዘዙ፤ ቀሪውን ያንን ትዕዛዝ እንደተረከቡ ያዝዛሉ።",
    },
    # One is open, and another is begun (D-215).
    "still_open_one": {
        "en": "An order of yours is still open.",
        "am": "ገና ያልተጠናቀቀ አንድ ትዕዛዝ አለዎት።",
    },
    # Somebody without an account may share the browser: it is said of the browser, and not of them.
    "open_here_one": {
        "en": "An order that was placed in this browser is still open.",
        "am": "በዚህ አሳሽ የታዘዘ አንድ ትዕዛዝ ገና አልተጠናቀቀም።",
    },
    "open_here_many": {
        "en": "{count} orders that were placed in this browser are still open.",
        "am": "በዚህ አሳሽ የታዘዙ {count} ትዕዛዞች ገና አልተጠናቀቁም።",
    },
    "still_open_many": {
        "en": "{count} orders of yours are still open.",
        "am": "ገና ያልተጠናቀቁ {count} ትዕዛዞች አሉዎት።",
    },
    "open_one": {
        "en": "With a phone number that nobody has confirmed you can have one open order at a time.",
        "am": "ማንም ባላረጋገጠው ስልክ ቁጥር በአንድ ጊዜ ሊኖርዎት የሚችለው ገና ያልተጠናቀቀ ትዕዛዝ አንድ ነው።",
    },
    "open_many": {
        "en": "With a phone number that nobody has confirmed you can have at most {limit} open orders "
        "at a time.",
        "am": "ማንም ባላረጋገጠው ስልክ ቁጥር በአንድ ጊዜ ቢበዛ {limit} ገና ያልተጠናቀቁ ትዕዛዞች ሊኖሩዎት ይችላሉ።",
    },
    "without_order": {
        "en": "Without Telegram: as soon as it is handed over to you, you can order again.",
        "am": "ያለ ቴሌግራም፦ እሱን እንደተረከቡ እንደገና ማዘዝ ይችላሉ።",
    },
    "only_order": {
        "en": "As soon as it is handed over to you, you can order again.",
        "am": "እሱን እንደተረከቡ እንደገና ማዘዝ ይችላሉ።",
    },
    "without_orders": {
        "en": "Without Telegram: as soon as one of them is handed over to you, you can order again.",
        "am": "ያለ ቴሌግራም፦ ከእነሱ አንዱን እንደተረከቡ እንደገና ማዘዝ ይችላሉ።",
    },
    "only_orders": {
        "en": "As soon as one of them is handed over to you, you can order again.",
        "am": "ከእነሱ አንዱን እንደተረከቡ እንደገና ማዘዝ ይችላሉ።",
    },
    # The same where no Telegram is there to confirm with.
    "only_pieces": {
        "en": "Order up to {limit} now, and the rest as soon as the shop has accepted your order.",
        "am": "አሁን እስከ {limit} ይዘዙ፤ ቀሪውን ሱቁ ትዕዛዝዎን እንደተቀበለ ያዝዛሉ።",
    },
    "only_value": {
        "en": "Order for up to {amount} now, and the rest as soon as that order has been handed over "
        "to you.",
        "am": "አሁን እስከ {amount} ድረስ ይዘዙ፤ ቀሪውን ያንን ትዕዛዝ እንደተረከቡ ያዝዛሉ።",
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
    # Telegram gave the number: to the account, or for this order (D-215).
    confirmed: bool = False


@dataclass(frozen=True, slots=True)
class Room:
    """What somebody may order (D-215). The founder's decisions of 2 January 2027: whoever has confirmed the
    own number orders as many pieces as the shop has, and while they are new for more than somebody whose
    number nobody has confirmed; and has as many open orders at a time as everybody else."""

    # Pieces of one product, and of one shop, before the shop has answered; None: as many as it has.
    of_product: int | None
    of_shop: int | None
    at_most: int
    open_orders: int
    # What holds for everybody: a refusal speaks of somebody new only below it.
    everybody_at_most: int
    # What confirming the number would give, for the words; None once it is confirmed or not needed.
    confirmed_at_most: int | None = None
    confirmed_orders: int | None = None


def room(db: Session, *, new: bool, known: bool, confirmed: bool) -> Room:
    """`known`: an account with a confirmed number, or one that MarkX knows by time and an order that was
    handed over (D-183). `new`: its first 30 days are not over; a guest always is. `confirmed`: Telegram
    gave the number, to the account or for this order."""

    def number_of(key: str) -> int:
        return settings_store.get_int(db, key)

    everybody = number_of("orders.max_order_value_santim")
    orders = number_of("orders.max_open_direct_orders")
    with_number = min(everybody, number_of("risk.confirmed_max_order_value_santim"))
    if confirmed or known:
        return Room(None, None, everybody if known and not new else with_number, orders, everybody)
    return Room(
        number_of("orders.max_unconfirmed_units_per_offer"),
        number_of("orders.max_unconfirmed_units_per_seller"),
        min(everybody, number_of("risk.new_account_max_order_value_santim")),
        min(orders, number_of("risk.new_account_max_open_orders")),
        everybody,
        confirmed_at_most=with_number,
        confirmed_orders=orders,
    )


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


def birr(santim: int, language: Language) -> str:
    amount = f"{santim // 100:,}"
    return f"{amount} ብር" if language == "am" else f"ETB {amount}"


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
    # The same before anything is typed (D-215): {ending} is the end of the number.
    "confirmed_before": {
        "en": "Your number that ends in {ending} is confirmed. Write it in your order.",
        "am": "በ{ending} የሚያበቃው ቁጥርዎ ተረጋግጧል። በትዕዛዝዎ ላይ ይህንኑ ቁጥር ይጻፉ።",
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


def steps(phone: str | None, language: Language) -> dict[str, str | None]:
    """The words of the way to confirm a number, and the one that they have just sent themselves; None
    where none was typed yet, or none stands on the order."""
    return {"phone": phone, **{key: both[language] for key, both in STEPS.items()}}


def pieces_words(*, of_shop: bool, limit: int, room: Room, language: Language, here: bool) -> list[str]:  # fmt: skip
    """More pieces than somebody may order whose number nobody has confirmed. `here`: Telegram is there to
    confirm it with."""

    def say(key: str) -> str:
        more = birr(room.confirmed_at_most or room.at_most, language)
        return WORDS[key][language].format(limit=limit, more=more)

    return [
        say("pieces_shop" if of_shop else "pieces_product"),
        *([say("confirm_pieces"), say("without_pieces")] if here else [say("only_pieces")]),
    ]


def value_words(*, room: Room, language: Language, here: bool) -> list[str]:
    """Dearer than somebody may order whose number nobody has confirmed."""

    def say(key: str) -> str:
        more = birr(room.confirmed_at_most or room.at_most, language)
        return WORDS[key][language].format(amount=birr(room.at_most, language), more=more)

    return [
        say("value"),
        *([say("confirm_value"), say("without_value")] if here else [say("only_value")]),
    ]


def open_words(
    *, room: Room, open_orders: int, language: Language, here: bool, of_browser: bool = False
) -> list[str]:
    """One order is open, and so many may be at a time, before the next one is begun."""

    def say(key: str, **values: Any) -> str:
        return WORDS[key][language].format(**values)

    return [
        say("open_here_one" if of_browser else "still_open_one")
        if open_orders == 1
        else say("open_here_many" if of_browser else "still_open_many", count=open_orders),
        say("open_one") if room.open_orders == 1 else say("open_many", limit=room.open_orders),
        *([say("confirm_orders", orders=room.confirmed_orders)] if here else []),
        say(f"{'without' if here else 'only'}_{'order' if open_orders == 1 else 'orders'}"),
    ]


def at_most_words(santim: int, language: Language) -> list[str]:
    return [WORDS["too_large"][language].format(amount=birr(santim, language))]


def too_many_pieces(
    code: str, message: str, *, of_shop: bool, limit: int, room: Room, language: Language,
    phone: str | None, details: dict[str, Any],
) -> Conflict:  # fmt: skip
    here = number.available()
    words = pieces_words(of_shop=of_shop, limit=limit, room=room, language=language, here=here)
    confirm = {"confirm": steps(phone, language)} if here else {}
    return Conflict(code, message, details={**details, "limit": limit, "words": words, **confirm})


def too_many(
    code: str, message: str, *, limit: int, who: Who, orders: Sequence[OpenOrder], language: Language,
    room: Room | None = None, phone: str | None = None,
) -> Conflict:  # fmt: skip
    """The refusal of one more order, in words that are true for this person."""
    here = room is not None and (room.confirmed_orders or 0) > limit and number.available()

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
    if here:
        assert room is not None
        words.append(say("confirm_orders", orders=room.confirmed_orders))
    # Three at a time hold for everybody, for good: no day makes more of them (D-215).
    if room is not None and (ends := _ends(who, language)) is not None:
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
    confirm = {"confirm": steps(phone, language)} if here else {}
    return Conflict(code, message, details={"limit": limit, "words": words, **confirm, **way})


def too_large(
    limit: Money, *, who: Who, language: Language, room: Room | None = None, phone: str | None = None,
    total: int = 0,
) -> Conflict:  # fmt: skip
    confirm: dict[str, Any] = {}
    if room is None or room.confirmed_at_most is None:
        words = [WORDS["too_large"][language].format(amount=birr(limit.amount, language))]
        ends = _ends(who, language)
    else:
        # Nobody has confirmed the number: it is the nearest way, for an order that fits then.
        here = number.available() and total <= room.confirmed_at_most
        words = value_words(room=room, language=language, here=here)
        confirm = {"confirm": steps(phone, language)} if here else {}
        ends = None if who.guest else _ends(who, language)
    return Conflict(
        "new_buyer_order_too_large",
        "As a new buyer you can pay at the door for orders up to a smaller total for now.",
        details={
            "limit_santim": limit.amount,
            "words": [*words, *([ends] if ends else [])],
            **confirm,
        },
    )
