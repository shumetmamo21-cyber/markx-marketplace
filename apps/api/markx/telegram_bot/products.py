"""What was ordered, as the seller bot shows it (F-26, decided by the founder; D-104).

The seller's own Telegram messages about an order (the new-order alert, the
reminder before it expires, every other seller order message, and the
`/orders` inbox) name the products: the store's own public listings, as the
order line copied them when the buyer ordered (`order_items.title_en` and
`title_am`). Product names only: never the buyer's name, phone number,
address or handover code, never a price or a quantity. A product that comes in sizes or
colours says which one was ordered (D-209); a variant of the shared catalogue stays out.

One rule for every message, here:

* the name in the reader's language (the other language when that one is
  empty);
* control characters and line breaks become spaces, runs of spaces one
  space: a name is always one line of plain text (Telegram is sent no
  formatting mode, so nothing in a name is read as markup);
* each name at most `NAME_LIMIT` characters, cut at a word where one is near
  the end, with "…";
* the same product twice (two variants) named once, two sizes of it each (D-209);
* at most `NAMES_SHOWN` names, then "and N more".
"""

from __future__ import annotations

import re
import uuid
from collections.abc import Iterable

from sqlalchemy import case, select
from sqlalchemy.orm import Session

from markx.catalog import units
from markx.catalog.models import ProductVariant
from markx.orders.amounts import how_much
from markx.orders.models import OrderItem, SellerOrder
from markx.telegram_bot.texts import lang_of, say

# PROVISIONAL (P-104-1, D-104): the longest product name a message shows. A
# phone screen shows about 35 to 40 characters a line.
#   The engineer's guess; THE FOUNDER MUST CONFIRM OR CHANGE IT BEFORE MARKX
#   GOES LIVE.
NAME_LIMIT = 40
# PROVISIONAL (P-104-2): names shown for one order; the rest are counted.
NAMES_SHOWN = 3
# The longest text this module can make: the names, their separators and
# "and N more". `notifications.texts` refuses anything longer.
MAX_TEXT = NAMES_SHOWN * (NAME_LIMIT + 2) + 40
# With a size and a colour behind each name (D-209) fewer of them may fit: what a message takes
# (`notifications.texts.MAX_PRODUCTS_TEXT`).
MAX_WITH_CHOICES = 200

_CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f  ]")
_SPACES = re.compile(r"\s+")


def clean(name: str) -> str:
    """One line of plain text."""
    return _SPACES.sub(" ", _CONTROL.sub(" ", name)).strip()


def shorten(name: str, limit: int = NAME_LIMIT) -> str:
    if len(name) <= limit:
        return name
    cut = name[: limit - 1]
    space = cut.rfind(" ")
    if space >= limit * 2 // 3:  # a word ends near the limit: cut there
        cut = cut[:space]
    return cut.rstrip(" ,;:-–—(") + "…"


def describe(names: Iterable[str | tuple[str, str]], language: str | None) -> str:
    """The product names of one order, ready for a message ("" for none). With a name may come the
    size or colour that was ordered."""
    shown: list[str] = []
    seen: set[str] = set()
    for raw in names:
        name, which = (raw, "") if isinstance(raw, str) else raw
        name, which = clean(name), clean(which)
        if not name or f"{name}|{which}".casefold() in seen:
            continue
        seen.add(f"{name}|{which}".casefold())
        shown.append(shorten(name) + (f" ({which})" if which else ""))
    if not shown:
        return ""
    separator = ", " if lang_of(language) == "en" else "፣ "
    for many in range(min(len(shown), NAMES_SHOWN), 0, -1):
        text = separator.join(shown[:many])
        if len(shown) > many:
            text = say("products_more", language, names=text, more=len(shown) - many)
        if len(text) <= MAX_WITH_CHOICES:
            break
    return text


def for_seller_orders(
    db: Session, seller_order_ids: Iterable[uuid.UUID], language: str | None
) -> dict[uuid.UUID, str]:
    """`describe` for each seller order, from its own order lines."""
    ids = list(seller_order_ids)
    if not ids:
        return {}
    english = lang_of(language) == "en"
    names: dict[uuid.UUID, list[str | tuple[str, str]]] = {i: [] for i in ids}
    for seller_order_id, title_en, title_am, which_en, which_am in db.execute(
        select(
            OrderItem.seller_order_id, OrderItem.title_en, OrderItem.title_am,
            case((ProductVariant.choice.is_not(None), OrderItem.variant_label_en), else_=""),
            case((ProductVariant.choice.is_not(None), OrderItem.variant_label_am), else_=""),
        )
        .join(ProductVariant, ProductVariant.id == OrderItem.variant_id)
        .where(OrderItem.seller_order_id.in_(ids))
        .order_by(OrderItem.seller_order_id, OrderItem.id)
    ):  # fmt: skip
        first, other = (title_en, title_am) if english else (title_am, title_en)
        which = which_en if english else which_am
        names[seller_order_id].append((first if clean(first) else other, which))
    return {i: describe(found, language) for i, found in names.items()}


def in_all(db: Session, seller_order_id: uuid.UUID, language: str | None) -> int | str:
    """For the message of a new order: how many pieces, or "12 kilos, 3 pieces" where not all of it is sold
    by the piece."""
    each = how_much(db, [seller_order_id]).get(seller_order_id, [])
    if all(unit == units.Unit.PIECE for _, unit in each):
        return sum(many for many, _ in each)
    return units.in_all(each, lang_of(language))


def for_notification(
    db: Session, seller_id: uuid.UUID, seller_order_id: uuid.UUID, language: str | None
) -> str:
    """The names for a seller order message, only if that order is that store's."""
    owner = db.scalar(select(SellerOrder.seller_id).where(SellerOrder.id == seller_order_id))
    if owner != seller_id:
        return ""
    return for_seller_orders(db, [seller_order_id], language)[seller_order_id]
