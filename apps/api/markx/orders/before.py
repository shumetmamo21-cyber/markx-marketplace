"""What somebody may order, said before anything is typed (D-215).

With a phone number that nobody has confirmed a person may order five pieces of one product, ten of one
shop, and for 50,000 birr, and have one order open at a time. Nobody who wants more is sent away: the page of
the product and the cart say it, with one button that confirms the own number in Telegram, and the way
without Telegram. The order itself is checked again by the same numbers (`limits.Room`), and the same words
come with its refusal.

Nothing here is a promise about one order: the delivery is not known yet, so a page says it from the limit
itself on, as it did before (D-212).
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import and_, false, or_
from sqlalchemy.orm import Session

from markx.accounts.models import User
from markx.core.errors import NotFound
from markx.core.money import Money
from markx.orders import limits, number, service
from markx.orders.limits import Language
from markx.orders.models import Cart, CartItem, Order


def _whose(user: User | None, here: bytes | None, cart: Cart | None) -> Any:
    """Whose orders count beside this one: those of the account; of somebody without one, those that were
    placed in this browser with a number that nobody has confirmed (D-208)."""
    if user is not None:
        return Order.buyer_user_id == user.id
    mine = [
        *([Order.browser_hash == here] if here is not None else []),
        *(
            [Order.guest_browser_hash == cart.anon_token_hash]
            if cart is not None and cart.anon_token_hash is not None
            else []
        ),
    ]
    return and_(or_(*mine), Order.confirmed_phone_hash.is_(None)) if mine else false()


def _lines(
    db: Session, cart: Cart | None, offer_id: uuid.UUID | None, quantity: int
) -> list[service.Line]:
    """The goods in the cart; or, on the page of a product, so many of that one and nothing else."""
    if offer_id is None:
        return service.load_lines(db, cart.id) if cart is not None else []
    line = service.line_of(db, CartItem(offer_id=offer_id, quantity=quantity))
    if line is None:
        raise NotFound("offer_not_found", "That offer was not found.")
    return [line]


def room_of(
    db: Session, user: User | None, cart: Cart | None, *, offer_id: uuid.UUID | None, quantity: int,
    browser_token: str | None, language: Language, now: datetime,
) -> dict[str, Any]:  # fmt: skip
    here = number.browser_ref(browser_token)
    known = user is not None and service.is_known(db, user, now=now)
    new = user is None or limits.new_until(db, user, now) is not None
    # A number of the own account, or one that Telegram gave this browser for its orders.
    proved = None if known else number.confirmed_here(db, here, now)
    confirmed = (user is not None and user.phone is not None) or proved is not None
    room = limits.room(db, new=new, known=known, confirmed=confirmed)

    lines = _lines(db, cart, offer_id, quantity)
    words: list[str] = []
    here_too = number.available()
    total = sum((line.total for line in lines), Money.zero()).amount
    whose = _whose(user, here, cart)
    # In the order in which somebody would meet them; each with its own way out.
    if room.confirmed_at_most is not None:
        above = service.above_the_pieces(db, whose, room, lines)
        if above is not None:
            words = limits.pieces_words(
                of_shop=above.of_shop, limit=above.limit, room=room, language=language,
                here=here_too,
            )  # fmt: skip
        elif lines and total >= room.at_most:
            words = limits.value_words(
                room=room, language=language, here=here_too and total <= room.confirmed_at_most
            )
        elif (open_orders := service.open_orders_of(db, whose, now=now)) >= room.open_orders:
            words = limits.open_words(room=room, open_orders=open_orders, language=language, here=here_too)  # fmt: skip
    elif lines and total >= room.at_most:
        words = limits.at_most_words(room.at_most, language)
    return {
        "confirmed_ending": number.ending(proved) if proved is not None else None,
        "pieces_of_product": room.of_product,
        "pieces_of_shop": room.of_shop,
        "at_most_santim": room.at_most,
        "open_orders_at_most": room.open_orders,
        "words": words,
        "confirm": limits.steps(None, language)
        if words and here_too and room.confirmed_at_most is not None
        else None,
        # Once it is confirmed: which number has to stand in the order.
        "confirmed": limits.STEPS["confirmed_before"][language].format(ending=number.ending(proved))
        if proved is not None
        else None,
    }
