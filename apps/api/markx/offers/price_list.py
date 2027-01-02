"""A shop's price list for its own Telegram channel (blueprint S-10, D-188).

One place makes it, for the website and for the bot, so that both are the same text. It says what
a buyer can see and order at this moment, at the price that the site shows, and works out neither
by itself: it takes the rows of the shop's public page (`selectors.store_price_list`) and leaves
out what stands there as sold out or cannot be ordered because the shop takes no orders. What is
left out is explained to the shop, never to buyers.

**One line for each offer,** as on the shop's page: the product's name, what tells it apart from
another offer of the same product (its version, that it is used), and its one price
(PROVISIONAL P-188-1). "From" a lowest price would leave out for which version it holds.

**It is one Telegram message.** The Bot API takes a text of 1 to 4096 characters after its entities
are parsed and counts in UTF-16 units (core.telegram.org/bots/api, `sendMessage`, `MessageEntity`;
read on 30 December 2026). How many links one message may carry Telegram does not write there, only
that there can be too many (`ENTITIES_TOO_LONG`); lists of its limits by others say 100, and that
what is over them loses its link. So a list has at most `MOST_PRODUCTS`. What does not fit is
counted at the end, and the shop's link always stands there. A product that would not fit entirely
is not begun.
"""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from markx.catalog import units as sold_by_units
from markx.catalog import visibility
from markx.catalog.models import Product, ProductStatus, ProductVariant
from markx.catalog.selectors import category_tree
from markx.core import settings_store, shell
from markx.core.config import get_config
from markx.core.ethiopian import date_in_words, day_in_words, moment_in_words
from markx.core.money import Money
from markx.inside import links as inside
from markx.offers import digital, family, selectors
from markx.offers.models import Condition, Inventory, Offer, OfferStatus
from markx.sellers import buyer_payments, opening
from markx.sellers.hours import ADDIS_ABABA
from markx.sellers.models import Seller, SellerStatus, Store
from markx.sellers.opening import Opening
from markx.telegram_bot.products import clean as one_line
from markx.telegram_bot.texts import lang_of, say

MESSAGE_LIMIT = 4096
# PROVISIONAL (P-188-2): 100 links are said to be the most; the shop's own link is one of them, and
# Telegram makes links by itself of what looks like an address in a name.
MOST_PRODUCTS = 90
NO_BREAK = "\u00a0"
# Signs that turn the direction of writing: one in a name would turn the price beside it as well.
_TURNS = re.compile("[\u061c\u200e\u200f\u202a-\u202e\u2066-\u2069]")
_CONDITIONS = [one.value for one in Condition]


@dataclass(frozen=True, slots=True)
class Link:
    """A name that opens a page: where it stands, in UTF-16 units."""

    offset: int
    length: int
    url: str


@dataclass(frozen=True, slots=True)
class Group:
    """One category of which something can be ordered now."""

    slug: str
    key: str  # short enough for a button of the bot
    name: str
    count: int


@dataclass(frozen=True, slots=True)
class LeftOut:
    offer_id: uuid.UUID
    product_id: uuid.UUID
    name: str
    details: str
    code: str
    words: str
    is_own_listing: bool


@dataclass(frozen=True, slots=True)
class PriceList:
    shop: str
    # None: there is no list now, and `why` says the reason.
    text: str | None
    links: tuple[Link, ...]
    shown: int
    more: int
    # Of these, so many stand in no list of one category either.
    never: int
    why: str | None
    why_words: str | None
    groups: tuple[Group, ...]
    left_out: tuple[LeftOut, ...]
    # The shop's page on the site, whatever its last line leads to.
    page: str = ""


def clean(name: str) -> str:
    return one_line(_TURNS.sub("", name))


def units(text: str) -> int:
    """The length of a text as Telegram counts it."""
    return len(text.encode("utf-16-le")) // 2


@dataclass(frozen=True, slots=True)
class _Row:
    """One line of the list, before it is one."""

    group: str
    name: str
    details: str
    price: str
    url: str


def _details(label: str, condition: str, made_to_order: bool, digital: bool, language: str) -> str:
    """What tells an offer apart from another one of the same product."""
    return (", " if language == "en" else "፣ ").join(
        part
        for part in (
            clean(label),
            say(f"list_{condition}", language) if condition != Condition.NEW else "",
            say("list_made_to_order", language) if made_to_order else "",
            say("list_digital", language) if digital else "",
        )
        if part
    )


def _written(shop: str, day: str, rows: list[_Row], url: str, language: str) -> PriceList:
    """As many of the rows as fit into one message, in their order."""
    head = f"{shop}\n{say('list_title', language, day=day)}\n"

    def end(more: int) -> str:
        rest = ""
        if more:
            rest = "\n" + (
                say("list_more_one", language)
                if more == 1
                else say("list_more", language, more=more)
            )
            rest += "\n"
        return f"{rest}\n{say('list_link', language)}\n"

    # The text up to and with each product.
    text, links, after = head, [], [(head, 0)]
    group = None
    for row in rows[:MOST_PRODUCTS]:
        if row.group != group:
            text += f"\n{row.group}\n"
            group = row.group
        text += "• "
        links.append(Link(units(text), units(row.name), row.url))
        # The narrow screen of a phone never tears an amount apart.
        amount = f"– {row.price.replace(' ', NO_BREAK)}"
        text += row.name + (f" ({row.details})" if row.details else "") + f" {amount}\n"
        after.append((text, units(text)))
    shown = len(after) - 1
    while shown and after[shown][1] + units(end(len(rows) - shown) + url) > MESSAGE_LIMIT:
        shown -= 1
    more = len(rows) - shown
    body = after[shown][0] + end(more)
    kept = (*links[:shown], Link(units(body), units(url), url))
    return PriceList(shop, body + url, kept, shown, more, more, None, None, (), ())


def _no_orders(
    seller: Seller, hours: Opening | None, min_level: int, language: str
) -> tuple[str, str] | None:
    """Why buyers can order nothing at all from this shop now: a code and the words for the shop."""
    if seller.status != SellerStatus.ACTIVE:
        code = "not_open" if seller.status == SellerStatus.APPLIED else "suspended"
        return code, say(f"no_list_{code}", language)
    if seller.bill_paused_at is not None:
        return "bill", say("no_list_bill", language)
    if seller.verification_level < min_level:
        return "level", say("no_list_level", language)
    if hours is None or hours.takes_orders:
        return None
    if hours.state == "away":
        if hours.back_on is None:
            return "away", say("no_list_away_by_markx", language)
        return "away", say("no_list_away", language, day=day_in_words(hours.back_on, language))
    if hours.orders_from is None:
        return "closed", say("no_list_closed_long", language)
    return "closed", say(
        "no_list_closed", language, when=moment_in_words(hours.orders_from, language)
    )


def _why_left_out(
    db: Session,
    offer: Offer,
    variant: ProductVariant,
    product: Product,
    shown: bool,
    can_be_paid: bool,
    left: int,
) -> str:
    """What is in the way first: each sentence must be true for whoever does what it says."""
    own = product.owner_seller_id is not None
    if offer.removed_by_staff_at is not None:
        return "taken_down"
    if product.status in (ProductStatus.DRAFT, ProductStatus.PENDING_REVIEW):
        return "being_checked"
    if product.status != ProductStatus.APPROVED or not variant.is_active:
        # A shop that ends its own item takes the offer out; only staff leave it there.
        return "taken_down" if own else "not_in_catalogue"
    if not shown:
        return "no_photo" if own else "no_photo_markx"
    if not digital.ready_to_sell(db, offer):
        return "no_file"
    if offer.status == OfferStatus.PAUSED:
        return "paused"
    if offer.status == OfferStatus.STALE:
        return "old_price"
    if offer.digital_delivery is not None and not can_be_paid:
        return "nowhere_to_pay"
    if not offer.unstocked and left <= 0:
        return "sold_out"
    if offer.digital_delivery is not None and not shell.sells_digital():
        return "only_on_the_site"  # D-207
    return "other"  # it was changed while the list was made


def _categories(db: Session, language: str) -> dict[uuid.UUID, tuple[int, str, str]]:
    """Each category's place in the site's own order, its name and its slug."""
    found: dict[uuid.UUID, tuple[int, str, str]] = {}

    def walk(nodes: list[dict[str, Any]]) -> None:
        for node in nodes:
            found[node["id"]] = (len(found), clean(node["name"]), node["slug"])
            walk(node["children"])

    walk(category_tree(db, language, active_only=False))
    return found


def for_telegram(
    db: Session, seller: Seller, language: str, *, category: str | None = None,
    reader: str | None = None, bot: str | None = None,
) -> PriceList:  # fmt: skip
    """The list as it goes to Telegram. `bot`: its links open MarkX inside Telegram, and nothing digital
    stands in it, for nobody can buy it there (D-204, D-207). Without it they lead to the site, which
    sells everything."""
    if bot is None:
        return make(db, seller, language, category=category, reader=reader)
    with shell.as_in_telegram():
        return make(db, seller, language, category=category, reader=reader, bot=bot)


def make(
    db: Session,
    seller: Seller,
    language: str,
    *,
    category: str | None = None,
    reader: str | None = None,
    now: datetime | None = None,
    bot: str | None = None,
) -> PriceList:
    """The list in `language`, of all products or of one `category` (its slug). The names of the
    categories to choose from, and what is said to the shop, are in the language of its `reader`.
    `bot`: it goes to Telegram, and its links open MarkX inside Telegram (D-202, `inside/links.py`)."""
    language, reader = lang_of(language), lang_of(reader or language)
    now = now or datetime.now(UTC)
    store = db.scalars(select(Store).where(Store.seller_id == seller.id)).one()
    shop = clean(store.name)
    hours = opening.openings(db, [seller.id], now)[seller.id]
    min_level = settings_store.get_int(db, "sellers.min_level_to_publish")

    def none(
        why: tuple[str, str], groups: tuple[Group, ...] = (), left: tuple[LeftOut, ...] = ()
    ) -> PriceList:
        return PriceList(shop, None, (), 0, 0, 0, *why, groups, left)

    closed = _no_orders(seller, hours, min_level, reader)
    if closed is not None:
        return none(closed)
    # What buyers see on the shop's page, and of that what can be ordered. A digital product is paid
    # before it is released, and the shop can accept no order of it before it has said where (D-192).
    can_be_paid = buyer_payments.written(db, seller.id)
    orderable = {
        row["id"]: row
        for row in selectors.store_price_list(db, store.slug, language, limit=None)
        if row["in_stock"] and row["takes_orders"]
    }
    mine = db.execute(
        select(Offer, Inventory, ProductVariant, Product)
        .join(Inventory, Inventory.offer_id == Offer.id)
        .join(ProductVariant, ProductVariant.id == Offer.variant_id)
        .join(Product, Product.id == ProductVariant.product_id)
        .where(
            Offer.seller_id == seller.id,
            # What the shop itself took out is not missing.
            (Offer.status != OfferStatus.REMOVED) | Offer.removed_by_staff_at.is_not(None),
            family.stands_for_all(),  # several sizes are one line (D-209)
        )
        .order_by(Offer.id)
    ).all()
    if not can_be_paid:
        for offer, *_ in mine:
            if offer.digital_delivery is not None:
                orderable.pop(offer.id, None)
    order = _categories(db, reader)
    counts: dict[uuid.UUID, int] = {}
    for offer, _, _, product in mine:
        if offer.id in orderable:
            counts[product.category_id] = counts.get(product.category_id, 0) + 1
    groups = tuple(
        Group(order[one][2], one.hex[-12:], order[one][1], counts[one])
        for one in sorted(counts, key=lambda one: order[one][0])
    )
    left = _left_out(
        db, [row for row in mine if row[0].id not in orderable], reader, can_be_paid=can_be_paid
    )
    if not groups:
        code = "nothing" if left else "empty"
        if any(one.code == "only_on_the_site" for one in left):
            code = "digital"  # on the site they can be ordered
        return none((code, say(f"no_list_{code}", reader)), (), left)
    headings = _categories(db, language)
    in_order = sorted(
        (
            (headings[product.category_id], orderable[offer.id], offer, variant)
            for offer, _, variant, product in mine
            if offer.id in orderable and category in (None, headings[product.category_id][2])
        ),
        # Every version of a product together, the cheapest of them first.
        key=lambda one: (
            one[0][0], one[1]["product_name"].casefold(), str(one[3].product_id),
            one[1]["price_santim"], one[3].position, _CONDITIONS.index(one[2].condition),
            str(one[2].id),
        ),
    )  # fmt: skip
    if not in_order:
        return none(("group", say("no_list_group", reader)), groups, left)
    origin = f"{get_config().public_origin.rstrip('/')}/{language}"
    day = date_in_words(now.astimezone(ADDIS_ABABA).date(), language)
    rows = [
        _Row(
            group=heading[1],
            name=clean(row["product_name"]),
            details=_details(
                row["comes_in"] or row["variant_label"], offer.condition,
                offer.made_to_order_days is not None, offer.digital_delivery is not None,
                language,
            ),
            price=_price(row, language),
            # The page with the version that the price is for; of several sizes the buyer chooses.
            url=(
                bot
                and inside.product_link(
                    bot, language, row["product_slug"], None if row["comes_in"] else variant.id
                )
            )
            or f"{origin}/p/{row['product_slug']}"
            + ("" if row["comes_in"] else f"?variant={row['variant_id']}"),
        )
        for heading, row, offer, variant in in_order
    ]  # fmt: skip
    page = f"{origin}/s/{store.slug}"
    shop_page = (bot and inside.shop_link(bot, language, store.slug)) or page
    made = _written(shop, day, rows, shop_page, language)
    never = made.more
    if made.more and category is None and len(groups) > 1:
        never = 0
        for group in groups:
            of_it = [
                row for row, one in zip(rows, in_order, strict=True) if one[0][2] == group.slug
            ]
            never += _written(shop, day, of_it, shop_page, language).more
    return replace(made, never=never, groups=groups, left_out=left, page=page)


def _price(row: dict[str, Any], language: str) -> str:
    price = Money(row["price_santim"], row["currency"]).format("en" if language == "en" else "am")
    if row["prices_differ"]:
        price = say("list_from", language, price=price)
    return sold_by_units.priced(price, row["unit"], language)


def _left_out(
    db: Session, rows: list[Any], reader: str, *, can_be_paid: bool
) -> tuple[LeftOut, ...]:
    shown = visibility.shown_ids(db, {product.id for *_, product in rows})
    names = {
        one["offer_id"]: one
        for one in selectors.names_of(
            db, rows[0][0].seller_id, [offer.id for offer, *_ in rows], reader
        )
    } if rows else {}  # fmt: skip
    several = family.of_products(db, [product for *_, product in rows])
    found = []
    for offer, inventory, variant, product in rows:
        each = several.get(product.id) or [family.Choice(offer, inventory, variant)]
        code = _why_left_out(
            db, offer, variant, product, product.id in shown, can_be_paid,
            sum(one.available for one in each),
        )  # fmt: skip
        found.append(
            LeftOut(
                offer.id, product.id, clean(names[offer.id]["name"]),
                _details(
                    "" if product.choices else names[offer.id]["variant_label"], offer.condition,
                    offer.made_to_order_days is not None, offer.digital_delivery is not None,
                    reader,
                ),
                code, say(f"left_{code}", reader), product.owner_seller_id is not None,
            )
        )  # fmt: skip
    return tuple(found)
